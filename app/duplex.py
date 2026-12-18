"""豆包端到端实时语音（Seeduplex / Realtime API）客户端。

协议要点（来自火山引擎《接入必读》）：
  - wss://openspeech.bytedance.com/api/v3/duplex/realtime/dialogue
  - 鉴权：HTTP Header  X-Api-Key
  - 纯 JSON 文本帧
  - 上行：PCM / 16000Hz / 单声道 / int16 / 小端，建议 20ms 一包（640 字节），
          音频字节 Base64 后放进 audio 字段
  - 下行：PCM / 24000Hz

不同版本的事件名可能不同。本文件把事件名集中放在 EVENTS 里，
连不上或没反应时，把 log_raw 打开（配置 raw_log=true），
日志里会打印服务器返回的原始帧，照着改下面的常量即可。
"""
import asyncio
import base64
import json
import logging
import uuid

import websockets

log = logging.getLogger("duplex")

# 事件名。若与你的账号版本不符，改这里。
EVENTS = {
    "session_update": "session.update",
    "audio_append": "input_audio_buffer.append",
    "audio_commit": "input_audio_buffer.commit",
    "response_create": "response.create",
    "response_cancel": "response.cancel",
    "audio_delta": "response.audio.delta",
    "text_delta": "response.text.delta",
    "response_done": "response.done",
    "error": "error",
}


class RealtimeSession:
    """一条实时语音会话。唤醒时建立，静默超时后关闭。"""

    def __init__(self, cfg, on_audio=None, on_text=None, on_event=None):
        self.cfg = cfg
        self.url = cfg["realtime_url"]
        self.api_key = cfg.get("api_key", "")
        self.model = cfg.get("model", "doubao-realtime")
        self.on_audio = on_audio or (lambda b: None)
        self.on_text = on_text or (lambda t: None)
        self.on_event = on_event or (lambda e: None)
        self.raw_log = bool(cfg.get("raw_log", False))
        self.ws = None
        self.alive = False
        self._reader = None
        self.session_id = uuid.uuid4().hex

    async def connect(self):
        if not self.api_key:
            raise RuntimeError("还没有填 API Key，请在菜单里打开设置文件填写 api_key")
        headers = {
            "X-Api-Key": self.api_key,
            "X-Api-Resource-Id": self.model,
            "X-Api-Connect-Id": uuid.uuid4().hex,
        }
        self.ws = await websockets.connect(
            self.url,
            additional_headers=headers,
            max_size=None,
            ping_interval=20,
            ping_timeout=20,
            open_timeout=10,
        )
        self.alive = True
        await self._send({
            "type": EVENTS["session_update"],
            "session": {
                "model": self.model,
                "modalities": ["text", "audio"],
                "instructions": (
                    "你是豆包，用户通过语音和你对话。回答要口语化、简短，"
                    "一般不超过三句话，除非用户明确要求详细说明。"
                ),
                "audio": {
                    "input": {"format": {"type": "pcm", "rate": 16000}},
                    "output": {"format": {"type": "pcm", "rate": 24000}, "speed": 0},
                },
            },
        })
        self._reader = asyncio.create_task(self._read_loop())
        log.info("realtime connected: %s", self.url)

    async def _send(self, obj):
        if self.ws is None:
            return
        await self.ws.send(json.dumps(obj, ensure_ascii=False))

    async def send_audio(self, pcm16: bytes):
        """推 20ms 一包的 16k int16 PCM。"""
        if not self.alive or not pcm16:
            return
        await self._send({
            "type": EVENTS["audio_append"],
            "audio": base64.b64encode(pcm16).decode(),
        })

    async def send_text(self, text: str):
        if not self.alive or not text:
            return
        await self._send({"type": "conversation.item.create", "item": {
            "type": "message", "role": "user",
            "content": [{"type": "input_text", "text": text}],
        }})
        await self._send({"type": EVENTS["response_create"]})

    async def _read_loop(self):
        try:
            async for raw in self.ws:
                if isinstance(raw, (bytes, bytearray)):
                    self.on_audio(bytes(raw))
                    continue
                try:
                    msg = json.loads(raw)
                except Exception:
                    log.warning("non-json frame: %r", raw[:200])
                    continue
                if self.raw_log:
                    log.info("RAW<- %s", raw[:800])
                await self._dispatch(msg)
        except Exception as e:
            log.warning("reader stopped: %s", e)
        finally:
            self.alive = False

    async def _dispatch(self, msg):
        t = msg.get("type", "")
        self.on_event(msg)

        if t == EVENTS["audio_delta"]:
            b64 = msg.get("delta") or msg.get("audio") or ""
            if b64:
                try:
                    self.on_audio(base64.b64decode(b64))
                except Exception:
                    pass
            return

        if t == EVENTS["text_delta"]:
            d = msg.get("delta") or msg.get("text") or ""
            if d:
                self.on_text(d)
            return

        if t == EVENTS["error"] or t.endswith(".error"):
            log.error("server error: %s", json.dumps(msg, ensure_ascii=False)[:600])
            return

        if t == EVENTS["response_done"] or t.endswith("done"):
            self.on_event({"type": "turn_done"})

    async def close(self):
        self.alive = False
        if self._reader:
            self._reader.cancel()
        if self.ws is not None:
            try:
                await self.ws.close()
            except Exception:
                pass
            self.ws = None


class RealtimeWorker:
    """把异步会话包成可以在普通线程里同步调用的小工具。"""

    def __init__(self, cfg, on_audio=None, on_text=None, on_event=None):
        self.cfg = cfg
        self.loop = asyncio.new_event_loop()
        import threading
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.session = RealtimeSession(cfg, on_audio, on_text, on_event)
        self.thread.start()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def _submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def connect(self, timeout=15):
        return self._submit(self.session.connect()).result(timeout=timeout)

    def send_audio(self, pcm16: bytes):
        if self.session.alive:
            self._submit(self.session.send_audio(pcm16))

    def send_text(self, text: str):
        if self.session.alive:
            self._submit(self.session.send_text(text))

    def close(self):
        try:
            self._submit(self.session.close()).result(timeout=5)
        except Exception:
            pass
        self.loop.call_soon_threadsafe(self.loop.stop)
