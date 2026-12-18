#!/bin/bash
# 安装/更新豆包语音助手到 ~/Library/Application Support/DoubaoVoice
set -e
BASE="$HOME/Library/Application Support/DoubaoVoice"
mkdir -p "$BASE/app" "$BASE/logs"
cp "$(dirname "$0")"/app/*.py "$BASE/app/"
if [ ! -d "$BASE/venv" ]; then
  python3 -m venv "$BASE/venv"
fi
"$BASE/venv/bin/pip" install -q -r "$(dirname "$0")/requirements.txt"
echo "已安装到 $BASE"
echo "唤醒模型需放入 $BASE/models/（sherpa-onnx KWS zh-en），详见使用说明.md"
