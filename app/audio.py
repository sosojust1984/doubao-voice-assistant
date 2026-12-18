"""音频输入输出。输入 16k（唤醒 + 上行），输出 24k（豆包下行）。"""
import logging
import threading

import numpy as np
import sounddevice as sd

log = logging.getLogger("audio")

IN_RATE = 16000
OUT_RATE = 24000


def list_devices():
    rows = []
    for i, d in enumerate(sd.query_devices()):
        rows.append(
            f"[{i}] in={d['max_input_channels']} out={d['max_output_channels']} "
            f"{d['name']} ({int(d['default_samplerate'])}Hz)"
        )
    return rows


class AudioIO:
    def __init__(self, cfg):
        self.cfg = cfg
        self.half_duplex = bool(cfg.get("half_duplex", True))
        self.gain = float(cfg.get("mic_gain", 1.0))
        self.soft_volume = float(cfg.get("soft_volume", 1.0))
        self._in = None
        self._out = None
        self._playing = threading.Event()
        self._lock = threading.Lock()

    def open(self):
        self._in = sd.InputStream(
            samplerate=IN_RATE,
            channels=1,
            dtype="float32",
            device=self.cfg.get("input_device"),
            blocksize=int(IN_RATE * 0.2),
            latency="low",
        )
        self._in.start()
        self._out = sd.RawOutputStream(
            samplerate=OUT_RATE,
            channels=1,
            dtype="int16",
            device=self.cfg.get("output_device"),
            latency="low",
        )
        self._out.start()
        log.info("audio opened: in=%s out=%s", self._in.device, self._out.device)

    def close(self):
        for s in (self._in, self._out):
            try:
                if s is not None:
                    s.stop()
                    s.close()
            except Exception:
                pass

    def read(self, seconds=0.2) -> np.ndarray:
        """读一段 16k float32。半双工模式下播放期间返回静音。"""
        frames = int(IN_RATE * seconds)
        if self._in is None:
            return np.zeros(frames, dtype=np.float32)
        data, overflowed = self._in.read(frames)
        if overflowed:
            log.debug("input overflow")
        mono = data[:, 0].copy()
        if self.gain != 1.0:
            np.clip(mono * self.gain, -1.0, 1.0, out=mono)
        if self.half_duplex and self._playing.is_set():
            return np.zeros_like(mono)
        return mono

    def play(self, pcm_bytes: bytes):
        """播放 24k int16 裸 PCM。"""
        if self._out is None or not pcm_bytes:
            return
        with self._lock:
            self._playing.set()
            try:
                arr = np.frombuffer(pcm_bytes, dtype=np.int16)
                if self.soft_volume != 1.0 and arr.size:
                    f = arr.astype(np.float32) * self.soft_volume
                    arr = np.clip(f, -32768, 32767).astype(np.int16)
                if arr.size:
                    self._out.write(arr.reshape(-1, 1))
            except Exception as e:
                log.warning("play error: %s", e)
            finally:
                self._playing.clear()

    def set_soft_volume(self, v):
        """只影响本应用播出的声音，不动系统音量。0.0 ~ 2.0"""
        self.soft_volume = max(0.0, min(2.0, float(v)))
        log.info("soft volume -> %.2f", self.soft_volume)
        return self.soft_volume

    def flush(self):
        try:
            if self._out is not None:
                self._out.stop()
                self._out.start()
        except Exception:
            pass
