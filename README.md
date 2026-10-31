# 移动版八千代

DJI RoboMaster EP 底盘 + 香橙派 5 Plus（Debian 12，ROS 2 Jazzy 在 Docker 里）+ LD19 激光雷达 + Nav2，用手机或车上屏操作，语音助手只能提议目标和锁停。

**方案以 [docs/当前方案.md](docs/当前方案.md) 为准**；待办见 [docs/未完成事项.md](docs/未完成事项.md)。

## 目录

| 路径 | 内容 |
| --- | --- |
| `ros2/src/yachiyo_base` | `robomaster_base`（EP 底盘：SDK 连接、锁定/清锁/布防/启动状态机、速度上限、ToF 限速、/odom、/imu/data）、`ld19` 雷达驱动、仿真适配 |
| `ros2/src/yachiyo_operator` | 操作网关：控制租约、手机配对、锁停心跳、速度上限、HTTP 接口与网页（`/` 遥控台，`/display.html` 只读大屏） |
| `ros2/src/yachiyo_bringup` | 启动文件（`robot.launch.py` 真车，`sim.launch.py` Gazebo 仿真）、Nav2 / EKF / twist_mux 参数 |
| `ros2/src/yachiyo_description` | URDF（EP 尺寸，部分为估计值） |
| `ros2/deploy` | 部署：Debian 容器（`install_debian.sh`）或 Ubuntu 原生（`install_pi.sh`）、systemd、录包、自检 |
| `ros2/tools` | 验收脚本：`sim_acceptance.py`、`operator_acceptance.py`、`base_acceptance.py`、`gateway_sim_acceptance.py`；实车检查：`ep_bench.py` |
| `ros2/third_party/robomaster-sdk` | 官方 RoboMaster SDK（aarch64 修补） |
| `tools/nav_mcp.py`、`nav_client.py` | 语音助手的 MCP 工具（查询 / 提议目标 / 锁停） |
| `voice/` | 语音助手：VTuber 补丁（多级模型自动降级、停车快速通道）、人设、配置生成、板上安装脚本与测试，见 [voice/README.md](voice/README.md) |
| `docs/` | 当前方案、操作卡、部署说明、验证记录；PDF 为历次方案存档 |

## 快速开始

- 真车部署：[docs/debian-orangepi5plus.md](docs/debian-orangepi5plus.md)，上车操作：[docs/operation-card.md](docs/operation-card.md)，第一次接真车：[docs/实车检查.md](docs/实车检查.md)
- 电脑仿真（WSL）：[docs/a2-pc-simulation.md](docs/a2-pc-simulation.md)、[ros2/README.md](ros2/README.md)
- 语音助手：[docs/assistant-mcp.md](docs/assistant-mcp.md)

## 安全要点

- 车默认锁定；只有车上屏能按“车上启动”；网关停了车就不能动（锁停心跳）；与 EP 断线即锁定，重连须重新清锁。
- 速度上限在页面上调（默认 0.10 m/s，最高 EP 的 3.5 m/s，超过 0.5 m/s 须二次确认）。
- **还没有物理急停**：软件锁停不是急停。下地、提速之前先补上能切断 EP 动力的开关。

2026-10-30 起，旧的 Node 网页仿真、Android 应用、Kotlin 核心库和 ESP32 固件已删除，需要时查 git 历史。
