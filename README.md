# Robot Nav｜RoboMaster EP 导航验证车

香橙派 5 Plus（Debian 12/13）+ Docker + ROS 2 Jazzy + Nav2。底盘是 DJI RoboMaster EP（麦轮，经 RoboMaster SDK 驱动），前置 LD19 激光雷达，板载 4 路 ToF。

> **当前状态（2026-10-28）：代码层完成，单测与 CI 通过；EP 实车尚未接入，上机标定与验收未做。**
> 这不是一台可以直接开机导航的车。上机步骤见 [EP 接入清单](docs/ep-bringup.md)。

## 快速入口

- [ROS 2 工作区说明](ros2/README.md)：功能包、速度链、部署命令
- [EP 上机接入清单](docs/ep-bringup.md)：开机 → 连接 → 标定 → 建图 → 验收
- [实车验收清单](docs/ep-acceptance-checklist.md)：逐项打勾，未全过不得称“可自主导航”
- [Debian / 香橙派部署](docs/debian-orangepi5plus.md)
- [车上操作卡](docs/operation-card.md) · [用户指南](docs/user-guide.md)
- [验收记录](docs/verification.md) · [未完成事项](docs/未完成事项.md)
- [项目进度（EP 改造）](docs/项目进度-2026-10-27-EP改造.md) · [项目进度（安全加固）](docs/项目进度-2026-10-28-加固.md)

## 架构

```
手机 / 车上屏 / 语音助手
        │ HTTP :8766（租约、配对、限速、锁停）
   operator_gateway ──10 Hz operator_lock──┐
        │ cmd_vel_teleop                   │
        ▼                                  ▼
   Nav2 controller → velocity_smoother → twist_mux → collision_monitor → /cmd_vel
        │                                                              │
   nav2_planner / bt_navigator / behaviors                             ▼
        │                                                    robomaster_base（状态机）
   LD19 /scan ──┐                                                    │
   EP ToF range/* ─┴→ costmaps                                  RoboMaster SDK
   /odom + /imu/data → EKF (odom→base_link)                           │
                                                                    EP 底盘
```

- **速度链**：controller → smoother → twist_mux（锁停 100 > 遥控 50 > 导航 10）→ collision_monitor → `/cmd_vel`。全链路 TwistStamped。
- **安全**：LOCKED/IDLE/ARMED/RUNNING 状态机；启动必须“清锁 → 滑动 → 车上屏按启动”；`drive_speed(timeout=0.5)` 让 EP 在网络/主机失联时自己停；低电量 <15%、倾斜 >30° 锁停；姿态或电池数据过期按故障处理（不会当成“水平且有电”）；网关心跳消失即锁停。
- **手动模式**（`nav:=false`）同样经过 collision_monitor，不再绕过障碍停车。
- **登录与暴露面**：网页用密码登录，服务端只存 PBKDF2 哈希，登录签发 12 小时会话令牌（不是长期控制端令牌），并按来源 IP 限制每分钟 5 次尝试。页面走明文 HTTP，只在受信任的局域网使用；不要把 8766 映射到公网。
- **网页遥控**：`http://<板子IP>:8766/`，令牌登录后顶栏「遥控」直达手动面板。摇杆上下=前后、左右=横移（EP 麦轮），下方按钮按住转向，松手立即停。启动仍需 清锁 → 布防 → **车上按启动**，网页不会替你跳过最后一步。

## 已知限制

| 限制 | 影响 | 规避 |
|---|---|---|
| 底盘外廓约束 `\|vx\|+\|vy\|+\|wz\|·R ≤ 0.10`（R=0.35） | smoother 只按轴限幅，转弯/斜行时底盘会按比例缩小速度，实际速度低于 Nav2 命令 | 已在 `rm_util.limit_envelope` 单点实现；驻车转向 0.28 rad/s 刚好不触发缩放。调参时以实测速度为准 |
| 全局 costmap 为 24 m 滚动窗口 | 目标距车 >12 m 时规划失败 | 长距离改用 `map_mode:=localization` + 已保存地图 |
| LD19 量程 12 m，`track_unknown_space: false` | 窗口外圈可能被当成自由空间 | 只用小范围已验证区域 |
| 操作网关是明文 HTTP | 同网段可嗅探控制令牌 | 仅限隔离网络；台架用 `bind:=127.0.0.1` + SSH 隧道 |
| EP 无实体急停输入 | 三层保护全部是软件 | 必须有人在场，不允许无人监督运行 |
| `safety_lidar:=false` 只用于无雷达台架 | 碰撞监控/代价地图没有观测源，导航被启动脚本直接拒绝 | 只能 `nav:=false` 遥控，且必须有人看护 |

## 地图模式

`robot.launch.py` 用 `map_mode` 决定 `map→odom` 的唯一发布者：

| 模式 | 用途 | 命令 |
|---|---|---|
| `none`（默认） | 无地图，滚动 costmap；仿真与初次上机 | `ros2 launch yachiyo_bringup robot.launch.py` |
| `mapping` | slam_toolbox 建图 | `ros2 launch yachiyo_bringup mapping.launch.py` |
| `localization` | map_server + AMCL 重定位 | `ros2 launch yachiyo_bringup robot.launch.py map_mode:=localization map:=/home/robot/maps/site.yaml` |

建图结束后用 `map_saver_cli` 保存 pgm/yaml（`serialize_map` 只出 posegraph，map_server 读不了）：

```bash
docker exec yachiyo-robot bash -lc 'source /ws/install/setup.bash; ros2 run nav2_map_server map_saver_cli -f /home/robot/maps/site'
```

网页上的“重定位”按钮把 AMCL 初始位姿放到地图点击处。

## 构建与运行

```bash
# 板上（香橙派，仓库根目录）
sudo bash ros2/deploy/install_debian.sh --user robot --start
bash /opt/yachiyo/check_debian.sh
journalctl -u yachiyo-robot -f
```

```bash
# PC / WSL 仿真（需要 ROS 2 Jazzy + Gazebo）
sudo bash ros2/tools/setup_jazzy.sh
ros2 launch yachiyo_bringup sim.launch.py slam:=true
```

```bash
# 单元测试（仓库根目录，无需 ROS）
pytest
```

## 目录

| 路径 | 内容 |
|---|---|
| `ros2/src/` | 主线：`yachiyo_base`（EP 底盘、LD19）、`yachiyo_bringup`（launch/参数）、`yachiyo_description`（URDF）、`yachiyo_operator`（网关/网页） |
| `ros2/deploy/` | Docker、systemd、板上自检、部署脚本 |
| `ros2/tools/` | 验收脚本、`ep_probe.py` 只读探针、假 SDK |
| `tools/` | 语音助手 MCP 桥（`nav_mcp.py`、`nav_client.py` 在根目录） |
| `legacy/` | 已归档的旧代代码与历史文档：ESP32 固件、Kotlin nav-core、Node web 仿真、Android 工程、M10 客户端、旧 PDF |

## 硬约束

- 首版只验证小范围导航，不承诺全操场可靠运行。
- 新增硬件总支出不超过 1000 元；整机续航目标 ≥ 2 小时。
- EP 没有实体急停输入；软件状态机 + `drive_speed` 超时 + 激光碰撞监控是当前的三层保护。
