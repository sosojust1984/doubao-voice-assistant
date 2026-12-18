"""配置读写。所有可调项都落在这里，改完在菜单里重载即可。"""
import json
import os
from pathlib import Path

BASE = Path(os.path.expanduser("~/Library/Application Support/DoubaoVoice"))
CONFIG_PATH = BASE / "config.json"

DEFAULTS = {
    # 火山引擎控制台 -> 豆包语音 -> API Key
    "api_key": "",
    "app_id": "",
    # 端到端实时语音（Seeduplex）
    "realtime_url": "wss://openspeech.bytedance.com/api/v3/duplex/realtime/dialogue",
    "model": "doubao-realtime",
    # 唤醒
    "wake_words": ["你好豆包", "豆包豆包"],
    "keywords_threshold": 0.15,
    "keywords_score": 1.0,
    # 音频
    "input_device": None,
    "output_device": None,
    "half_duplex": True,
    "mic_gain": 1.0,
    # 本应用播报音量（0.0 ~ 2.0），不影响系统音量
    "soft_volume": 1.0,
    # 会话
    "silence_timeout": 1.2,
    "session_timeout": 45,
    # 对话模式：web=唤醒拉起豆包/其他大模型网页语音（不用 API Key）；api=火山实时语音 API
    "chat_mode": "web",
    "chat_provider": "doubao",
    "chat_url": "",
    "chat_app": "",
    # 多助手：不同唤醒词拉起不同 AI 程序，可自定义增删（菜单里也能添加）
    # type: url=打开网页 / app=打开本地 App / command=执行命令
    "assistants": [
        {"name": "豆包", "wake_words": ["你好豆包", "豆包豆包"], "type": "url", "target": "https://www.doubao.com/chat/", "speak": "我在，已打开豆包，点语音通话就能聊了。"},
        {"name": "WorkBuddy", "wake_words": ["你好伙伴", "打开伙伴"], "type": "app", "target": "WorkBuddy", "speak": "已打开 WorkBuddy。"},
        {"name": "DeepSeek Harness", "wake_words": ["你好深度", "打开深度"], "type": "app", "target": "DeepSeek Harness", "speak": "已打开 DeepSeek Harness。"},
        {"name": "通义千问", "wake_words": ["你好千问"], "type": "url", "target": "https://www.qianwen.com/", "speak": "已打开通义千问。"},
        {"name": "Kimi", "wake_words": ["你好基米"], "type": "url", "target": "https://www.kimi.com/", "speak": "已打开 Kimi。"},
        {"name": "ChatGPT", "wake_words": ["你好小智"], "type": "url", "target": "https://chatgpt.com/", "speak": "已打开 ChatGPT。"},
    ],
    # 本地执行
    "agent_enabled": True,
    "llm": {
        "enabled": False,
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "api_key": "",
        "model": "",
    },
}


def _deep_merge(base, override):
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load():
    BASE.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(json.dumps(DEFAULTS, ensure_ascii=False, indent=2), "utf-8")
        return dict(DEFAULTS)
    try:
        data = json.loads(CONFIG_PATH.read_text("utf-8"))
    except Exception:
        return dict(DEFAULTS)
    return _deep_merge(DEFAULTS, data)


def save(cfg):
    BASE.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), "utf-8")


def app_dir():
    return BASE / "app"


def model_dir():
    return BASE / "models" / "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20"


def log_dir():
    BASE.joinpath("logs").mkdir(parents=True, exist_ok=True)
    return BASE / "logs"
