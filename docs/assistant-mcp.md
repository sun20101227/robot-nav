# 语音助手导航接入（Open-LLM-VTuber MCP）

> 部署、模型降级和停车快速通道见 [voice/README.md](../voice/README.md)；本文只讲 MCP 工具和网关接口。

本接入让 Open-LLM-VTuber 的大模型通过 MCP 工具**查询状态、提交待人工采纳的目标、请求软件锁停**。助手不能清锁、启动、续租或直控电机。

服务端是 ROS 2 操作网关（旧 Node 仿真服务已于 2026-10-30 删除；客户端仍兼容其 v1 契约）：

| 服务端 | 契约 | 默认 |
| --- | --- | --- |
| **ROS 2 操作网关**（`ros2/src/yachiyo_operator`，见 [ros2/README.md](../ros2/README.md)） | apiVersion 2.x，状态另有 ARMED（等车上按钮）/NAVIGATING/MANUAL | 仿真；实车须显式 `--allow-hardware` |

## 接入 ROS 2 操作网关（2026-10-26 实测）

- 助手令牌：仿真在 WSL `~/.local/share/yachiyo_operator-sim/assistant.token`，实车在树莓派 `~/.local/share/yachiyo_operator/assistant.token`（首次启动自动生成，权限 600）。
- 提案只把目标放进 30 秒单槽；人必须在页面“采纳” → 滑动启动 → **按车上启动按钮**，车才会走。
- 所有目标（页面点选与助手提案）都要过地图净空检查：有 SLAM 地图时目标 0.35 m 内不能有障碍；只有代价地图时目标格代价须低于内切代价。不通过返回 422“目标不可用：…”。
- 锁停：网关立即发布 operator_lock（twist_mux 最高优先级）、取消 Nav2 目标并请求下位机停止，再回报 `LOCKED`。这不是实体急停。
- 实车（树莓派上的语音助手）：`nav_mcp.py --url http://127.0.0.1:8766 --token-file ~/.local/share/yachiyo_operator/assistant.token --allow-hardware`；配置生成器同样有 `--allow-hardware`。没有该开关时，客户端遇到 `hardwareEnabled: true` 一律拒绝。
- 联测（不调用模型）：`python -I -B tools/test_gateway_live.py --url http://127.0.0.1:8766 --access-file <access.json> --token-file <assistant.token>`：真实 MCP stdio → 网关 → 障碍内提案被拒 → 有效提案 → 人工采纳/滑动/按钮 → 导航中 → 助手锁停（LOCKED、租约撤销、Nav2 目标取消）→ 未知工具被拒。2026-10-26 全部通过。

## 安装与测试

```powershell
py -3.11 -m venv .tools
av-mcp-venv
.tools
av-mcp-venv\Scripts\python.exe -m pip install -r requirements-nav-mcp.lock.txt
.tools
av-mcp-venv\Scripts\python.exe -I -B tools	est_nav_mcp.py          # 客户端（标准库）
.tools
av-mcp-venv\Scripts\python.exe -I -B tools	est_nav_stdio.py        # 真实 SDK stdio
```

默认令牌路径为 `~/.local/share/yachiyo_operator/assistant.token`（网关首次启动生成）。配置生成：`tools/configure_nav_mcp.py --python <venv python> --url http://127.0.0.1:8766 --token-file <assistant.token> [--allow-hardware]`。助手不能调速度，速度只能由持有控制权的人在页面上改。
