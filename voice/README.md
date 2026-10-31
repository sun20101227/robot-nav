# 语音助手（八千代）

> **2026-10-31 停用。** 语音改用对方的“交流舞台”（千问 Omni Realtime），导航已经接入，也不用本地模型，见 [docs/当前方案.md](../docs/当前方案.md)。本目录留作备份；`nav_client.py` 仍在使用。

把 Open-LLM-VTuber 装在车上的香橙派上：车旁的人对着麦克风说话，助手能查小车状态、提议导航目标、请求锁停。它**不能**清锁、启动、调速度或直接开车；提议必须有人在车上屏采纳、滑动启动并按“车上启动”才会生效。

## 组成

| 部分 | 说明 |
| --- | --- |
| 语言模型 `fallback_llm` | 按顺序尝试：DeepSeek 云端 → 电脑上的 Ollama（可选）→ 车上的 Ollama（默认 `qwen2.5:1.5b`）。某一级出错、超时或首个字迟迟不来就换下一级，并暂停用它 60 秒；全部不通时用中文说明，不念英文报错。 |
| 停车快速通道 | 话里有“停车 / 停下 / 停住 / 锁停 / 急停 / 刹车 / 别动 / stop”等词时，**先不问模型**，直接调用锁停工具。模型全部不通时也照样锁停，并告诉对方这是软件锁停。宁可多停，不会漏停。 |
| 工具 | `tools/nav_mcp.py`（MCP）→ 操作网关 `:8766`，只有三个工具：查状态、提议目标、锁停。 |
| 人设 | [persona_zh.txt](persona_zh.txt)：只提议不出发；有人喊停立即锁停；回答一两句、适合念出来。 |
| 语音 | 识别：sherpa-onnx SenseVoice（离线，首次启动自动下载）；合成：MeloTTS 中文（离线，默认）或 Edge TTS（`--tts edge`，需要联网）。 |
| 页面 | 车上的全屏浏览器打开 `http://127.0.0.1:12393`。本机地址算安全来源，浏览器才允许用麦克风。 |

VTuber 的改动在 [vtuber-robot-nav.patch](vtuber-robot-nav.patch)，基于上游提交 `992309c`：
- 新增 `fallback_llm`；
- 修复上游两个提示词模式的问题：缺少 `ToolManager.disable()`；工具参数是对象或空对象时，调用被丢掉。后一个问题会导致不支持原生工具调用的本地模型**无法执行停车**。
- 附 18 项单元测试。

## 安装（香橙派，Debian 12，机器人服务已经装好）

```bash
cd ~/robot-nav && git pull
sudo bash voice/install_voice.sh --user "$USER"            # 加 --pc-ollama http://<电脑IP>:11434/v1 可多一级
sudoedit /etc/yachiyo/voice.env                             # 可选：DEEPSEEK_API_KEY=你的密钥（只有你自己写）
sudo systemctl restart yachiyo-voice
```

脚本会做这些事：
1. 克隆 VTuber 并打补丁；
2. 安装依赖（`uv sync`）和离线中文语音合成模型（约 170 MB）；
3. 安装 Ollama 并下载 `qwen2.5:1.5b`（约 1 GB）；
4. 从机器人容器复制助手令牌（不显示），生成 `conf.robot-nav.yaml` 和 `mcp_servers.json`；
5. 安装开机自启服务，以及登录桌面后自动打开的全屏页面。

日志：`journalctl -u yachiyo-voice -f`，其中 `answering with tier 'xxx'` 表示是哪一级模型在回答。

## 在电脑上试

1. 用 WSL 仿真启动网关：`sim.launch.py operator:=true operator_port:=18766`。
2. 在 VTuber 目录（`robot-nav` 分支）运行：
   ```bash
   .venv/Scripts/python <robot-nav>/voice/make_vtuber_conf.py --vtuber . --gateway http://127.0.0.1:18766 --token-file <仿真 assistant.token> --tts edge
   ```
3. 把 `conf.robot-nav.yaml` 复制为 `conf.yaml`，再运行 `uv run run_server.py`。

## 测试（不调用付费模型、不下载模型）

| 命令 | 内容 |
| --- | --- |
| `PYTHONPATH=src python -m pytest tests -q`（VTuber 目录） | `fallback_llm` 18 项：逐级降级、休息与恢复、首字超时、没有密钥时跳过、全部失败、中途断开、停车快速通道、两个上游修复 |
| `python voice/test_make_vtuber_conf.py <VTuber 目录>` | 生成的配置能通过 VTuber 自己的校验；只启用 robot-navigation；保留其他 MCP 条目；不读取令牌 |
| `python voice/test_voice_e2e.py --vtuber … --url … --token-file … --observer-file …` | 真实 VTuber 代理 + 假的本地模型 + 真实 MCP + 仿真网关，共 12 项：无密钥和不通的一级都被跳过；“现在什么状态”会查询状态；“去 1.0 0.5”在网关上生成待采纳的提议，车不动；“快停车”不等模型就锁停；全部模型不通时用中文说明，喊“停下”照样锁停 |

## 还没做 / 需要你确认

- **付费的 DeepSeek 实测**：密钥由你填。要不要跑一次真实对话测试，等你确认。
- **本地模型实测**：在电脑或板子上真的跑 `qwen2.5`，看它会不会正确调用工具、回答是否简短。需要下载 Ollama 和模型（约 1–5 GB）。
- **麦克风和音箱**：在车上用 USB 麦克风试识别率（户外有风噪）。
- **虚拟形象**：现在用的是 VTuber 自带的模型，八千代的形象以后再做。
