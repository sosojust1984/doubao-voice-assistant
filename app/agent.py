"""本地执行层。把一句识别出来的中文指令，变成 Mac 上真的发生的动作。

设计原则：
  - 命中就本地执行，立刻回话，不依赖网络
  - 没命中就交回给语音模型继续聊
  - 危险操作（shell、删除）默认关闭
"""
import logging
import re
import subprocess
from datetime import datetime

log = logging.getLogger("agent")

SAY = "/usr/bin/say"


def speak(text):
    """系统 TTS 兜底播报（豆包没连上时用）。"""
    try:
        subprocess.Popen([SAY, text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:
        log.warning("say failed: %s", e)


def _run(cmd, timeout=8):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()
    except Exception as e:
        return 1, "", str(e)


# ---------- 具体动作 ----------

def act_time(_=None):
    now = datetime.now()
    wd = "一二三四五六日"[now.weekday()]
    return f"现在是{now.hour}点{now.minute:02d}分，星期{wd}。"


def act_date(_=None):
    now = datetime.now()
    return f"今天是{now.year}年{now.month}月{now.day}日。"


APP_ALIAS = {
    "备忘录": "Notes", "文本编辑": "TextEdit", "提醒事项": "Reminders",
    "浏览器": "Safari", "谷歌浏览器": "Google Chrome", "chrome": "Google Chrome",
    "safari": "Safari", "访达": "Finder", "终端": "Terminal",
    "系统设置": "System Settings", "设置": "System Settings",
    "音乐": "Music", "播客": "Podcasts", "日历": "Calendar", "邮件": "Mail",
    "照片": "Photos", "计算器": "Calculator", "地图": "Maps", "预览": "Preview",
    "微信": "WeChat", "企业微信": "WeCom", "飞书": "Lark", "钉钉": "DingTalk",
    "qq": "QQ", "腾讯会议": "TencentMeeting", "剪映": "JianyingPro",
    "代码": "Visual Studio Code", "vscode": "Visual Studio Code",
    "pycharm": "PyCharm", "编辑器": "Visual Studio Code",
}


def act_open_app(name):
    key = name.strip().lower()
    target = APP_ALIAS.get(key) or APP_ALIAS.get(name.strip()) or name
    rc, out, err = _run(["/usr/bin/open", "-a", target])
    if rc == 0:
        return f"好的，打开了{name}。"
    # 再按应用名模糊搜一次
    rc2, out2, _ = _run(["/usr/bin/mdfind",
                         f"kMDItemKind == 'Application' && kMDItemDisplayName == '*{name}*'c"])
    if rc2 == 0 and out2:
        first = out2.splitlines()[0]
        rc3, _, _ = _run(["/usr/bin/open", first])
        if rc3 == 0:
            return f"好的，打开了{name}。"
    return f"没找到叫{name}的应用。"


def act_open_url(url):
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    rc, _, _ = _run(["/usr/bin/open", url])
    return "已经打开了。" if rc == 0 else "打开网址失败了。"


def act_search_files(query):
    rc, out, _ = _run([
        "/usr/bin/mdfind", "-onlyin", str(_home()),
        f"kMDItemDisplayName == '*{query}*'c",
    ])
    if rc != 0 or not out:
        return f"没有搜到和{query}相关的文件。"
    files = out.splitlines()[:5]
    names = "、".join(f.rsplit("/", 1)[-1] for f in files)
    return f"找到{len(files)}个，比如{names}。"


def _home():
    import os
    return os.path.expanduser("~")


def get_volume():
    rc, out, _ = _run(["/usr/bin/osascript", "-e", "output volume of (get volume settings)"])
    s = (out or "").strip()
    return int(s) if rc == 0 and s.lstrip("-").isdigit() else None


def is_muted():
    rc, out, _ = _run(["/usr/bin/osascript", "-e", "output muted of (get volume settings)"])
    return rc == 0 and (out or "").strip().lower() == "true"


def set_volume(v):
    v = max(0, min(100, int(v)))
    _run(["/usr/bin/osascript", "-e", f"set volume output volume {v}"])
    if v > 0 and is_muted():
        _run(["/usr/bin/osascript", "-e", "set volume output muted false"])
    return v


def step_volume(delta):
    cur = get_volume()
    if cur is None:
        cur = 50
    return set_volume(cur + delta)


def act_volume(level):
    try:
        v = set_volume(level)
        return f"音量{v}。"
    except Exception:
        return "音量没调成功。"


def act_volume_up(_=None):
    v = step_volume(+15)
    return f"音量{v}。"


def act_volume_down(_=None):
    v = step_volume(-15)
    return f"音量{v}。"


def act_mute(_=None):
    import time as _t
    speak("好，静音了。")
    _t.sleep(1.0)
    _run(["/usr/bin/osascript", "-e", "set volume output muted true"])
    return None


def act_unmute(_=None):
    _run(["/usr/bin/osascript", "-e", "set volume output muted false"])
    v = get_volume() or 50
    return f"声音恢复了，当前音量{v}。"


def act_volume_query(_=None):
    v = get_volume()
    muted = "，现在是静音状态" if is_muted() else ""
    return f"当前音量{v}{muted}。" if v is not None else "读不到音量。"


def act_note(content):
    from config import BASE
    p = BASE / "notes.md"
    with p.open("a", encoding="utf-8") as f:
        f.write(f"- [{datetime.now():%Y-%m-%d %H:%M}] {content}\n")
    return "记下了。"


# ---------- 意图匹配 ----------

_CN = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
       "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_to_int(s):
    """把「四十」「十五」「一百」这类中文数字转成整型。"""
    if not s:
        return None
    if s in _CN:
        return _CN[s]
    if s == "十":
        return 10
    if s == "一百" or s == "百":
        return 100
    if "十" in s:
        a, b = s.split("十", 1)
        tens = _CN.get(a, 1) if a else 1
        ones = _CN.get(b, 0) if b else 0
        return tens * 10 + ones
    return None


STOP_WORDS = re.compile(r"^(别说了|别讲了|停下|停止播放|不用了|安静|闭嘴)$")


def handle(text, cfg=None):
    """返回 (是否处理, 回复文本, 附加动作)。动作目前只有 "stop"。"""
    if not text:
        return False, None, None

    t = text.strip().strip("。，,.!！?？~～ ")
    t = re.sub(r"^(豆包|小豆|那个)[，,、\s]*", "", t)

    # 1. 打断播报
    if STOP_WORDS.match(t):
        return True, None, "stop"

    # 2. 解除静音（必须先于静音判断，「取消静音」里含「静音」）
    if re.search(r"(取消|解除|关闭|关掉)(静音|无声)|恢复(声音|音量)|打开声音|有声音", t):
        return True, act_unmute(), None

    # 3. 静音
    if re.search(r"静音|别出声|不要说话|别说话|把声音关(了|掉)", t):
        return True, act_mute(), None

    # 4. 查当前音量
    if re.search(r"(音量|声音).{0,3}(多少|多大|是几)", t) or re.fullmatch(r"(现在|当前)?的?(音量|声音)", t):
        return True, act_volume_query(), None

    # 5. 指定数值：音量调到 40 / 音量四十
    m = re.search(r"(?:音量|声音)?\s*(\d{1,3}|[一二两三四五六七八九十])\s*成", t)
    if m:
        raw = m.group(1)
        n = int(raw) if raw.isdigit() else _cn_to_int(raw)
        if n:
            return True, act_volume(n * 10), None
    m = re.search(r"(?:音量|声音)[^0-9零一二三四五六七八九十百]{0,4}(\d{1,3})", t)
    if m:
        return True, act_volume(int(m.group(1))), None
    m = re.search(r"(?:音量|声音)[^0-9零一二三四五六七八九十百]{0,4}([零一二两三四五六七八九十百]{1,4})", t)
    if m:
        n = _cn_to_int(m.group(1))
        if n is not None:
            return True, act_volume(n), None

    # 6. 调大 / 调小
    if re.search(r"大点声|大声点|声音(再)?(大|响)|音量(再)?(大|高)|调大|提高音量|加大音量|增大音量|听不清", t):
        return True, act_volume_up(), None
    if re.search(r"小点声|小声点|声音(再)?小|音量(再)?(小|低)|调小|降低音量|减小音量|太吵|轻一点", t):
        return True, act_volume_down(), None

    # 7. 打开应用 / 网址
    m = re.match(r"^(打开|启动|运行)\s*(?P<x>.+)$", t)
    if m:
        target = m.group("x").strip().strip("。，,. ")
        if re.match(r"^(https?://|www\.)", target) or re.search(r"\.(com|cn|net|org|io)\b", target):
            return True, act_open_url(target), None
        app = target.split("查")[0].strip()
        return True, act_open_app(app or target), None

    # 8. 搜文件
    m = re.match(r"^(搜一下|找一下|查找|搜索)\s*(?P<q>.+)$", t)
    if m:
        q = m.group("q").strip().strip("。，,. ")
        q = re.sub(r"(这个)?(文件|文档)$", "", q)
        return True, act_search_files(q), None

    # 9. 记笔记
    m = re.match(r"^(记一下|记录一下|帮我记|记个)\s*(?P<c>.+)$", t)
    if m:
        return True, act_note(m.group("c")), None

    # 10. 时间日期
    if re.search(r"(现在)?几点|什么时间了", t):
        return True, act_time(), None
    if re.search(r"(今天|现在)(是)?(几号|几月几号|什么日子)", t):
        return True, act_date(), None

    return False, None, None
