# 豆包语音助手 · 多 AI 唤醒

macOS 菜单栏常驻的本地语音唤醒助手，像智能音箱一样喊唤醒词，不同唤醒词拉起不同 AI 程序。**不用连接大模型 API、不用 API Key。**

## 功能

- 本地离线唤醒（sherpa-onnx KWS，不联网、不计费）
- 多助手唤醒：

| 你说 | 打开 |
|---|---|
| 你好豆包 / 豆包豆包 | 豆包网页语音 |
| 你好伙伴 / 打开伙伴 | WorkBuddy |
| 你好深度 / 打开深度 | DeepSeek Harness |
| 你好千问 | 通义千问 |
| 你好基米 | Kimi |
| 你好小智 | ChatGPT |

- 自定义助手：菜单栏「🤖 AI 助手 → ＋ 添加自定义助手…」，按 `唤醒词|名称|类型|目标` 添加，类型支持 `app / url / command`；也可改 `config.json` 的 `assistants` 数组
- 本地指令（不用联网）：报时、打开 App/网址、搜文件、记备忘、音量控制
- 菜单栏 UI：AI 助手子菜单动态生成、设置子菜单、状态显示、暂停监听、停止播报
- 可选 API 模式：`chat_mode: api` + 火山引擎 Key，走豆包实时语音全双工对话

## 安装

```bash
bash install.sh
```

然后双击桌面「豆包语音助手.app」，允许麦克风权限，对着电脑说「你好豆包」。

## 配置

`~/Library/Application Support/DoubaoVoice/config.json`：唤醒词、灵敏度、助手映射、对话模式等，改完在菜单里重新加载（新唤醒词需重启）。

## 结构

```
app/
  main.py      菜单栏 UI + 主循环
  launcher.py  多助手拉起（app/url/command）
  wake.py      本地唤醒词
  agent.py     本地指令
  audio.py     音频读写
  duplex.py    可选：豆包实时语音 API
  config.py    配置与默认助手表
```

详细用法见《使用说明.md》。
