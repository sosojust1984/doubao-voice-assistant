"""豆包语音助手 —— 菜单栏常驻，本地唤醒，语音对话，本地执行。"""
import logging
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
from logging.handlers import RotatingFileHandler

import numpy as np
import rumps

from config import BASE, CONFIG_PATH, load, save, log_dir
import audio as audio_mod
import agent
import wake as wake_mod
from duplex import RealtimeWorker
import launcher

APP_NAME = "豆包语音"

# ---------- 日志 ----------
LOG_PATH = log_dir() / "app.log"
_log = logging.getLogger()
_log.setLevel(logging.INFO)
_fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%H:%M:%S")
_fh = RotatingFileHandler(LOG_PATH, maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8")
_fh.setFormatter(_fmt)
_log.addHandler(_fh)


def open_path(p):
    subprocess.Popen(["/usr/bin/open", str(p)])


class VoiceApp(rumps.App):
    def __init__(self):
        super().__init__(APP_NAME, title="🎙", quit_button=None)
        self.cfg = load()
        self.state = "idle"
        self.running = True
        self.ai = None
        self.kws = None
        self.kws_stream = None
        self.rt = None
        self.play_q = queue.Queue()
        self.listening = True
        self.last_voice = 0.0
        self.last_any = 0.0
        self.transcript_buf = []
        self.worker = None
        self._build_menu()
        self._key_set = bool(self.cfg.get("api_key"))
        self._key_hinted = False
        self._need_key_prompt = False  # web 模式不用密钥，不再弹窗索要
        threading.Thread(target=self._boot, daemon=True).start()
        threading.Thread(target=self._player_loop, daemon=True).start()
        # rumps 的窗口必须在主线程弹，交给定时器在 runloop 里执行一次
        if self._need_key_prompt and not os.environ.get("DOUBAO_NO_PROMPT"):
            self._prompt_timer = rumps.Timer(self._maybe_prompt_key, 1)
            self._prompt_timer.start()

    # ---------- 菜单 ----------
    def _build_menu(self):
        self.status_item = rumps.MenuItem("状态：启动中…")

        vol = rumps.MenuItem("音量")
        vol.add(rumps.MenuItem("调大 15", callback=self.menu_vol_up))
        vol.add(rumps.MenuItem("调小 15", callback=self.menu_vol_down))
        vol.add(rumps.MenuItem("静音", callback=self.menu_vol_mute))
        vol.add(rumps.MenuItem("查看当前音量", callback=self.menu_vol_query))

        self.key_item = rumps.MenuItem("填写 API Key（可选）…", callback=self.ask_key_now)

        # AI 助手子菜单：按配置动态生成，点选直接打开
        ai_menu = rumps.MenuItem("🤖 AI 助手")
        for a in self.cfg.get("assistants") or []:
            words = "/".join(a.get("wake_words") or [])
            ai_menu.add(rumps.MenuItem(
                f"{a.get('name')}（{words}）",
                callback=lambda _, x=a: launcher.launch_assistant(x),
            ))
        ai_menu.add(None)
        ai_menu.add(rumps.MenuItem("＋ 添加自定义助手…", callback=self.add_assistant))
        ai_menu.add(rumps.MenuItem("查看全部唤醒词", callback=self.show_assistants))

        settings = rumps.MenuItem("⚙️ 设置")
        settings.add(rumps.MenuItem("重新加载配置", callback=self.reload))
        settings.add(rumps.MenuItem("打开设置文件", callback=lambda _: open_path(CONFIG_PATH)))
        settings.add(self.key_item)
        settings.add(rumps.MenuItem("打开日志", callback=lambda _: open_path(LOG_PATH)))
        settings.add(rumps.MenuItem("查看音频设备", callback=self.show_devices))

        self.menu = [
            self.status_item,
            None,
            ai_menu,
            rumps.MenuItem("⏸ 暂停监听 / 继续", callback=self.toggle_listen),
            rumps.MenuItem("🔇 停止播报", callback=lambda _: self.stop_speaking()),
            vol,
            None,
            settings,
            None,
            rumps.MenuItem("退出", callback=self.quit_app),
        ]

    def set_status(self, text, icon=None):
        try:
            self.status_item.title = f"状态：{text}"
            if icon:
                self.title = icon
        except Exception:
            pass

    def toggle_listen(self, _=None):
        self.listening = not self.listening
        self.set_status("监听中" if self.listening else "已暂停", "🎙" if self.listening else "⏸")

    def show_assistants(self, _=None):
        rows = []
        for a in self.cfg.get('assistants') or []:
            rows.append(f"{'/'.join(a.get('wake_words') or [])} -> {a.get('name')} ({a.get('type')}: {a.get('target')})")
        rumps.alert('助手唤醒词', '\n'.join(rows) or '暂无')

    def add_assistant(self, _=None):
        w = rumps.Window(title='添加自定义助手', message='格式：唤醒词|名称|类型|目标\n类型填 app / url / command\n例：你好小克|Claude|url|https://claude.ai/\n例：打开笔记|备忘录|app|备忘录', default_text='', dimensions=(520, 24), ok='添加', cancel='取消')
        r = w.run()
        if not (r.clicked and r.text.strip()):
            return
        parts = [p.strip() for p in r.text.strip().split('|')]
        if len(parts) != 4 or parts[2] not in ('app', 'url', 'command'):
            rumps.alert('格式不对', '请按 唤醒词|名称|类型|目标 填写，类型为 app/url/command')
            return
        word, name, typ, target = parts
        self.cfg.setdefault('assistants', []).append({'name': name, 'wake_words': [word], 'type': typ, 'target': target, 'speak': f'已打开{name}。'})
        save(self.cfg)
        rumps.alert('已添加', f'说「{word}」即可打开{name}。重启助手后唤醒词生效。')

    def reload(self, _=None):
        self.cfg = load()
        self._key_set = bool(self.cfg.get("api_key"))
        self._key_hinted = False
        self.set_status("已重载，可以对话" if self._key_set else "已重载配置，音频项需重启生效")

    def show_devices(self, _=None):
        rows = audio_mod.list_devices()
        rumps.alert("音频设备", "\n".join(rows[:24]) or "没有检测到设备")

    def quit_app(self, _=None):
        self.running = False
        try:
            if self.rt:
                self.rt.close()
            if self.ai:
                self.ai.close()
        except Exception:
            pass
        rumps.quit_application()

    # ---------- 启动 ----------
    def _boot(self):
        try:
            if not self.cfg.get("api_key"):
                self.set_status("需要填写 API Key", "⚠️")
            self._init_kws()
            self._init_audio()
            self.worker = threading.Thread(target=self._loop, daemon=True)
            self.worker.start()
            self.set_status("监听中", "🎙")
        except Exception as e:
            _log.error("boot failed: %s\n%s", e, traceback.format_exc())
            self.set_status(f"启动失败：{e}", "❌")

    def _maybe_prompt_key(self, _=None):
        try:
            self._prompt_timer.stop()
        except Exception:
            pass
        if self.cfg.get("api_key"):
            return
        self._prompt_key()

    def ask_key_now(self, _=None):
        """菜单里随时补填密钥。菜单回调本身就在主线程，可以直接弹窗。"""
        self._prompt_key()

    def _prompt_key(self):
        w = rumps.Window(
            title="填写火山引擎 API Key",
            message=(
                "1. 打开 console.volcengine.com 并登录\n"
                "2. 进入「豆包语音 / 语音技术」→「API Key 管理」\n"
                "3. 复制 Key，粘贴到下面\n\n"
                "不填也能用：唤醒、报时、打开应用、搜文件、调音量。\n"
                "填了才能跟豆包对话。"
            ),
            default_text=self.cfg.get("api_key", ""),
            dimensions=(480, 24),
            ok="保存",
            cancel="以后再说",
        )
        r = w.run()
        if not (r.clicked and r.text.strip()):
            return
        self.cfg["api_key"] = r.text.strip()
        save(self.cfg)
        self._key_set = True
        self._key_hinted = False
        self.set_status("监听中，可以对话了", "🎙")
        rumps.alert("已保存", "密钥已保存。现在说「你好豆包」就能对话了。")

    def _init_kws(self):
        self.set_status("加载唤醒模型…")
        words = launcher.all_wake_words(self.cfg)
        kw_path = BASE / "keywords.txt"
        try:
            wake_mod.build_keywords(words, kw_path)
        except Exception as e:
            _log.warning("build keywords failed: %s", e)
        self.kws = wake_mod.WakeWord(self.cfg, kw_path)
        self.kws_stream = self.kws.new_stream()
        _log.info("kws ready, wake words=%s", words)

    def _init_audio(self):
        self.ai = audio_mod.AudioIO(self.cfg)
        self.ai.open()

    # ---------- 播放线程 ----------
    def _player_loop(self):
        while self.running:
            try:
                data = self.play_q.get(timeout=0.5)
            except queue.Empty:
                continue
            if data:
                self.last_any = time.time()
                self.ai.play(data)

    # ---------- 会话 ----------
    def _on_audio(self, pcm: bytes):
        self.play_q.put(pcm)

    def _on_text(self, t: str):
        self.transcript_buf.append(t)

    def _on_event(self, ev):
        t = ev.get("type", "")
        if "input_audio_transcription" in t and "completed" in t:
            text = ev.get("transcript") or ""
            if text:
                threading.Thread(target=self._try_local_action, args=(text,), daemon=True).start()

    def _try_local_action(self, text):
        """命中本地指令就地执行，用系统语音回，不打断豆包。"""
        try:
            ok, reply, action = agent.handle(text, self.cfg)
            if not ok:
                return
            _log.info("local action: %r -> action=%s reply=%r", text, action, reply)
            if action == "stop":
                self.stop_speaking()
            if reply:
                agent.speak(reply)
        except Exception as e:
            _log.warning("agent error: %s", e)

    def stop_speaking(self):
        """清空待播队列并中断当前播放。"""
        n = 0
        while True:
            try:
                self.play_q.get_nowait()
                n += 1
            except queue.Empty:
                break
        self.ai.flush()
        _log.info("stopped speaking, dropped %d chunks", n)

    # ---------- 菜单里的音量控制 ----------
    def _flash(self, text):
        """在菜单栏短暂显示一个提示，2 秒后恢复图标。"""
        try:
            self.title = text
            def restore(_):
                self.title = "🎙" if self.state == "idle" else "🔵"
                timer.stop()
            timer = rumps.Timer(restore, 2)
            timer.start()
        except Exception:
            pass

    def menu_vol_up(self, _=None):
        v = agent.step_volume(+15)
        self._flash(f"🔊{v}")

    def menu_vol_down(self, _=None):
        v = agent.step_volume(-15)
        self._flash(f"🔉{v}")

    def menu_vol_mute(self, _=None):
        agent.act_mute()
        self._flash("🔇")

    def menu_vol_query(self, _=None):
        v = agent.get_volume()
        self._flash(f"🔊{v}" if v is not None else "🔊?")

    def _start_session(self, hit=None):
        # 多助手：命中哪个唤醒词就拉起对应 AI 程序（WorkBuddy/DeepSeek Harness/豆包等）
        a = launcher.find_assistant(self.cfg, hit) if hit else None
        if a:
            self.state = 'idle'
            ok = launcher.launch_assistant(a)
            name = a.get('name') or '助手'
            self.set_status(f'已打开{name}' if ok else f'打开{name}失败，见日志', '🎙')
            agent.speak((a.get('speak') or f'已打开{name}。') if ok else f'打开{name}失败，请看日志。')
            _log.info('wake %s -> assistant %s ok=%s', hit, name, ok)
            return
        # web 模式：唤醒后拉起豆包/其他大模型网页语音通话，不接大模型 API、不用密钥
        if self.cfg.get("chat_mode", "web") == "web" or not self.cfg.get("api_key"):
            self.state = "idle"
            ok = launcher.launch_chat(self.cfg)
            self.set_status("已打开豆包语音" if ok else "打开豆包失败，见日志", "🎙")
            agent.speak("我在，已打开豆包，点语音通话就能聊了。" if ok else "打开豆包失败，请看日志。")
            _log.info("wake ok, web chat launched ok=%s", ok)
            return

        self.state = "session"
        self.last_voice = time.time()
        self.last_any = time.time()
        self.set_status("对话中", "🔵")
        self.transcript_buf.clear()
        try:
            self.rt = RealtimeWorker(
                self.cfg,
                on_audio=self._on_audio,
                on_text=self._on_text,
                on_event=self._on_event,
            )
            self.rt.connect()
            agent.speak("我在。")
        except Exception as e:
            _log.error("connect failed: %s", e)
            self.set_status("连接失败，见日志", "⚠️")
            self._end_session()
            agent.speak("连不上服务器，请检查密钥和网络。")

    def _end_session(self):
        self.state = "idle"
        try:
            if self.rt:
                self.rt.close()
        except Exception:
            pass
        self.rt = None
        self.ai.flush()
        self.set_status("监听中", "🎙")

    # ---------- 主循环 ----------
    def _loop(self):
        silence = float(self.cfg.get("silence_timeout", 1.2))
        session_timeout = float(self.cfg.get("session_timeout", 45))
        while self.running:
            try:
                chunk = self.ai.read(0.2)
            except Exception as e:
                _log.error("read error: %s", e)
                time.sleep(0.5)
                continue

            rms = float(np.sqrt(np.mean(chunk ** 2)) + 1e-9)

            if self.state == "idle":
                if not self.listening:
                    continue
                hit = None
                try:
                    hit = self.kws.feed(self.kws_stream, chunk)
                except Exception as e:
                    _log.warning("kws error: %s", e)
                if hit:
                    _log.info("wake: %s", hit)
                    self.kws_stream = self.kws.new_stream()
                    self._start_session(hit)
                continue

            # 会话中：上行 16k int16，20ms 分包
            if rms > 0.006:
                self.last_voice = time.time()
            pcm16 = (np.clip(chunk, -1, 1) * 32767).astype("<i2").tobytes()
            if self.rt and self.rt.session.alive:
                for i in range(0, len(pcm16), 640):
                    self.rt.send_audio(pcm16[i:i + 640])

            now = time.time()
            idle_long = now - max(self.last_voice, self.last_any)
            if idle_long > session_timeout:
                _log.info("session timeout")
                self._end_session()
            elif now - self.last_voice > silence and now - self.last_any > silence:
                # 用户静默且模型也没说话 —— 只是放慢，不主动断，避免误判断线
                pass


def main():
    _log.info("=" * 40)
    _log.info("app starting, python %s", sys.version.split()[0])
    try:
        app = VoiceApp()
        app.run()
    except Exception:
        _log.error("fatal: %s", traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
