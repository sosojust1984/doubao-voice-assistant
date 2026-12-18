"""本地唤醒词检测（sherpa-onnx KWS，完全离线、不联网、不计费）。"""
import logging
from pathlib import Path

import numpy as np
import sherpa_onnx

from config import model_dir, BASE

log = logging.getLogger("wake")

CHUNK = "chunk-16-left-64"


class WakeWord:
    def __init__(self, cfg, keywords_file=None):
        md = model_dir()
        self.md = md
        self.kws = sherpa_onnx.KeywordSpotter(
            tokens=str(md / "tokens.txt"),
            encoder=str(md / f"encoder-epoch-13-avg-2-{CHUNK}.int8.onnx"),
            decoder=str(md / f"decoder-epoch-13-avg-2-{CHUNK}.onnx"),
            joiner=str(md / f"joiner-epoch-13-avg-2-{CHUNK}.int8.onnx"),
            keywords_file=str(keywords_file or (BASE / "keywords.txt")),
            num_threads=2,
            keywords_score=float(cfg.get("keywords_score", 1.0)),
            keywords_threshold=float(cfg.get("keywords_threshold", 0.25)),
            provider="cpu",
        )
    def new_stream(self):
        return self.kws.create_stream()

    def feed(self, stream, samples: np.ndarray):
        """喂一段 16k float32 音频，返回命中的唤醒词（没有则 None）。"""
        stream.accept_waveform(16000, samples)
        while self.kws.is_ready(stream):
            self.kws.decode_stream(stream)
        result = self.kws.get_result(stream)
        if isinstance(result, str) and result.strip():
            return result.strip()
        return None


def build_keywords(words, out_path=None):
    """把中文唤醒词转成 KWS 需要的拼音 token 文件。"""
    from sherpa_onnx import text2token

    md = model_dir()
    tokens_txt = str(md / "tokens.txt")
    out_path = Path(out_path or (BASE / "keywords.txt"))
    lines = []
    for w in words:
        toks = text2token(texts=[w], tokens=tokens_txt, tokens_type="ppinyin")[0]
        lines.append(" ".join(toks) + " @" + w)
    out_path.write_text("\n".join(lines) + "\n", "utf-8")
    log.info("keywords written: %s", lines)
    return out_path
