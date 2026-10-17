# 语音助手导航接入（Open-LLM-VTuber MCP）

本接入让 Open-LLM-VTuber 的大模型通过 MCP 工具**查询仿真状态、提交待人工采纳的目标、请求软件锁停**。仅限网络仿真，`hardwareEnabled` 恒为 false；助手不能清锁、启动、续租或直控电机。

## 角色与接口

助手使用独立凭据 `web/.dual-data/assistant.token`（服务首次启动自动生成，64位十六进制，必须与控制/节点凭据不同）。所有请求 `Authorization: Bearer <token>`；写请求另需 `Content-Type: application/json` 与 `X-Robot-Request: 1`。

| 接口 | 作用 |
| --- | --- |
| `GET /api/capabilities` | 角色能力声明（三个操作、单位、提案30秒、租约1.5秒、`requiresHumanApproval:true`） |
| `GET /api/assistant/state` | `{bootId,configRevision,simulationOnly,hardwareEnabled,state,reason,pose,target,pendingGoal}` |
| `POST /api/assistant/goal` | body `{bootId,configRevision,target:[x,y]}`；版本须与当前一致，目标须满足外廓净空。只生成单槽 `pendingGoal`（30秒单调期限），不改变运动或租约 |
| `POST /api/assistant/stop` | body `{}`；软件锁停并撤销控制租约与提案。**不受每秒6次限流约束**，查询突发不会使停车被429拒绝 |

人工控制端（`dual.html`）持租约并人工清锁后，可用 `acceptGoal` 采纳提案：服务调用原有 `selectTarget`/`plan`，成功进入 READY，**不自动启动**；须再手动“启动”。

## MCP 桥

- [tools/nav_mcp.py](../tools/nav_mcp.py)：官方 FastMCP，stdio 传输，三个工具 `get_navigation_state`、`propose_navigation_goal(x,y)`、`stop_navigation`；拒绝未知工具与多余参数。
- [nav_client.py](../nav_client.py)：标准库 HTTP 客户端；URL 与令牌文件仅由启动参数指定，禁代理/重定向，2秒超时、256KiB响应上限、严格 schema；停车须确认 LOCKED 才报成功。
- 依赖：[requirements-nav-mcp.txt](../requirements-nav-mcp.txt)，实测环境锁定见 `requirements-nav-mcp.lock.txt`。

### 安装（Windows）

```powershell
py -3.11 -m venv .tools\nav-mcp-venv
.tools\nav-mcp-venv\Scripts\python.exe -m pip install -r requirements-nav-mcp.lock.txt
```

上游 Open-LLM-VTuber 要求 Python ≥3.10、<3.13。

### 接入 VTuber

用生成器得到独立配置片段（不读取令牌内容、不覆盖已有文件）：

```powershell
py -3.11 tools\configure_nav_mcp.py --python .tools\nav-mcp-venv\Scripts\python.exe --url http://127.0.0.1:8766 --token-file web\.dual-data\assistant.token
```

把 `robot-navigation` 条目合并进 VTuber 的 `mcp_servers.json`，并在角色配置中启用该 MCP 服务器。导航专用运行配置建议**只启用 robot-navigation**，不同时启用联网搜索等工具。

VTuber 源码目录中已生成 `conf.robot-nav.yaml`（中文模板＋仅启用 robot-navigation，已通过上游 `validate_config`）。选定 LLM 提供商并填好参数后，复制为 `conf.yaml`，再 `uv run run_server.py`。

## 测试

| 命令 | 内容 |
| --- | --- |
| `cd web && node --test tests/*.test.mjs` | 含助手权限、提案生命周期、停车不受限流等 |
| `.tools\nav-mcp-venv\Scripts\python.exe -I -B tools\test_nav_mcp.py` | 桥单元测试（标准库） |
| `.tools\nav-mcp-venv\Scripts\python.exe -I -B tools\test_nav_stdio.py` | 真实 SDK stdio 握手、list/call、参数拒绝 |
| `node tools\run-live-nav-tests.mjs --python .tools\nav-mcp-venv\Scripts\python.exe --vtuber-source <VTuber源码目录>` | 临时回环服务＋合成控制凭据：MCP→HTTP→提案→人工规划/启动→助手停车；以及上游 ServerRegistry→ToolAdapter→ToolExecutor 调用三工具 |

## 已知限制

- 同步 A* 规划：默认地图约 50ms；地图上限（4万栅格）最坏约 300ms，会阻塞事件循环。规划期间车辆不处于 RUNNING，不会移动；最坏影响是紧随其后的启动被判定为调度卡顿而保守锁停。
- 未启动 VTuber 的语音、模型、Live2D 前端；未进行付费模型调用。
- 浏览器“采纳并规划”界面需页面保持前台：页面进入后台即停止续租并锁停，这是设计行为。2026-10-16 已在前台完成配对→采纳→启动→助手停车的界面端到端。
