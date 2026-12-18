"""唤醒后拉起豆包/其他大模型网页语音通话，不接大模型 API。"""
import logging
import subprocess

_log = logging.getLogger(__name__)

# 可切换的网页版入口（免费语音通话）
CHAT_URLS = {
    "doubao": "https://www.doubao.com/chat/",
    "qianwen": "https://www.qianwen.com/",
    "kimi": "https://www.kimi.com/",
    "chatgpt": "https://chatgpt.com/",
}


def launch_chat(cfg):
    """打开配置的聊天入口。优先本地 App，其次网页。返回 True/False。"""
    app = (cfg.get("chat_app") or "").strip()
    if app:
        r = subprocess.run(["/usr/bin/open", "-a", app], capture_output=True, text=True)
        if r.returncode == 0:
            _log.info("launched chat app: %s", app)
            return True
        _log.warning("chat app launch failed: %s %s", app, r.stderr.strip())
    url = (cfg.get("chat_url") or "").strip() or CHAT_URLS.get(cfg.get("chat_provider", "doubao"), CHAT_URLS["doubao"])
    r = subprocess.run(["/usr/bin/open", url], capture_output=True, text=True)
    ok = r.returncode == 0
    _log.info("launched chat url: %s ok=%s", url, ok)
    return ok


def all_wake_words(cfg):
    words = list(cfg.get('wake_words') or [])
    for a in cfg.get('assistants') or []:
        for w in a.get('wake_words') or []:
            if w not in words:
                words.append(w)
    return words or ['你好豆包']


def find_assistant(cfg, hit):
    for a in cfg.get('assistants') or []:
        if hit in (a.get('wake_words') or []):
            return a
    return None


def launch_assistant(a):
    t = (a.get('type') or 'url').strip()
    target = (a.get('target') or '').strip()
    if not target:
        return False
    if t == 'app':
        cmd = ['/usr/bin/open', '-a', target]
    elif t == 'command':
        cmd = ['/bin/zsh', '-lc', target]
    else:
        cmd = ['/usr/bin/open', target]
    r = subprocess.run(cmd, capture_output=True, text=True)
    ok = r.returncode == 0
    _log.info('launched assistant %s type=%s target=%s ok=%s', a.get('name'), t, target, ok)
    return ok
