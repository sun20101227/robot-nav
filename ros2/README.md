# ROS 2 / Nav2 工作区（移动版八千代 · 四驱验证底盘）

规划依据：`docs/移动版八千代-整合规划-v8.pdf`（v8.1）。ROS 2 Jazzy。

主控已改为 **香橙派 5 Plus / Debian 12/13（arm64）**：Debian 不提供 Jazzy 二进制包，真车栈运行在官方 `ros:jazzy` arm64 容器里，见 [Debian 部署说明](../docs/debian-orangepi5plus.md)。原有 Ubuntu 24.04 / 树莓派路径（`install_pi.sh`）仍保留。

## 功能包

| 包 | 内容 |
|---|---|
| `yachiyo_base` | `ld19`：LD19 激光雷达驱动（/scan；一圈不完整、转速异常、断流时整圈丢弃）。`esp32_bridge`：协议 v2 的 ROS 节点（/cmd_vel → 速度帧，STATUS → /odom、/imu/data、/range/*、/diagnostics；清锁/布防/停止服务）。纯 Python 的协议、链路、四驱里程计（陀螺仪修正转角、有效轮距标定、单轮异常）可脱离 ROS 测试。仿真适配：`sonar_ranges`、`cmd_vel_unstamp`（模拟桥接的 0.3 s 超时与外廓限速）。 |
| `yachiyo_description` | 四驱滑移转向 URDF（尺寸为占位值），含 Gazebo 的 IMU、前置 LD19 激光雷达、8 路超声（后 4、左 2、右 2）。 |
| `yachiyo_operator` | `operator_gateway`：手机 / 车上屏 / 语音助手的入口。控制租约（车上屏 1.5 s、手机 0.5 s，过期即锁停）、手机配对（6 位码 + 车上屏允许，令牌只交付一次、只存哈希）、软件锁停（不限流）、助手只能提案和锁停。启动规则：选目标 → 滑动启动（布防）→ 车上实体按钮 → Nav2 导航。网页：`/`（遥控台：代价地图 / SLAM 地图、选点、滑动启动、按住摇杆遥控）、`/display.html`（只读大屏）。规则在纯 Python 的 `core.py`，HTTP 规则在 `http_api.py`（同源、Host 白名单、无查询参数、写操作需 `X-Robot-Request`、256 KiB 上限、CSP）。 |
| `yachiyo_bringup` | `sim.launch.py`（Gazebo + 全套）、`robot.launch.py`（真车）、`nav.launch.py`（Nav2）；Nav2 / EKF / twist_mux / 桥接参数；室内测试场景。 |

速度链：Nav2 控制器 → 速度平滑 → twist_mux（锁停 100 > 手机遥控 50 > 导航 10；锁停话题是操作网关的 10 Hz 心跳，0.5 s 收不到即视为锁停）→ 碰撞监控（激光雷达 + 超声，0.55 m 停车 / 0.85 m 降速）→ /cmd_vel → esp32_bridge（或仿真适配）→ ESP32（最终否决）。全链路使用 TwistStamped。

`nav:=false` 手动模式没有碰撞监控节点，因此 `robot.launch.py` 会把 twist_mux 输出直接接到 `/cmd_vel`；完整栈仍走 `cmd_vel_muxed`。否则手机摇杆在手动模式下到不了桥接。

## 真车：香橙派 5 Plus / Debian（容器）

Debian 12/13 没有 ROS 2 Jazzy 包，部署脚本用 Docker 运行官方 arm64 Jazzy 镜像；宿主机只安装 Docker、udev 规则和 systemd 服务。

```bash
# 在香橙派的仓库根目录，Debian 12 bookworm / Debian 13 trixie
sudo bash ros2/deploy/install_debian.sh --user robot --start
bash /opt/yachiyo/check_debian.sh
journalctl -u yachiyo-robot -f
```

- 镜像：`ros2/deploy/debian/Dockerfile`（`ros:jazzy-ros-base` + Nav2 各服务器/EKF/twist_mux + 本仓库源码；不含 Gazebo/RViz/slam_toolbox，仿真留在 PC 侧）。
- 服务：`yachiyo-robot.service`（host network/IPC，挂载 `/dev`，只放行串口主设备号）、`yachiyo-bag.service`。
- 配置：`/etc/yachiyo/robot.env`（首次安装生成，不覆盖）。
- 离线：在 arm64 机器上 `docker buildx build --platform linux/arm64 ... --load`，`docker save` 后在板上 `--offline-image` 导入。
- 串口别名仍是 `/dev/esp32`、`/dev/ld19`；拔插后容器内可见，无需重启。
- 2026-10-27 已在实体香橙派 5 Plus（Debian 12 bookworm / aarch64）跑通：镜像构建、两个服务、网关页面/API、21 个 ROS 节点与 `/operator_lock` 心跳；串口/电机未接入。验收清单见 [docs/debian-orangepi5plus.md](../docs/debian-orangepi5plus.md)。

## 电脑上的仿真（WSL2 发行版 `robotnav-ros`）

```bash
# 首次：在发行版里以 root 执行安装脚本
bash ros2/tools/setup_jazzy.sh
# 编译（从 Windows 的 ros2 目录调用；会把 src 复制到 ~/ws 再编译）
wsl.exe -d robotnav-ros -u robot -e bash tools/wsl_build.sh
# 启动（无界面；gui:=true 打开 Gazebo 界面）
ros2 launch yachiyo_bringup sim.launch.py
# 验收（另开终端）
python3 tools/sim_acceptance.py
# 带操作网关与模拟下位机（清锁 / 布防 / 车上按钮 / 停止）：浏览器打开 http://127.0.0.1:8766/
ros2 launch yachiyo_bringup sim.launch.py operator:=true
python3 tools/operator_acceptance.py
```

验收脚本检查：传感器话题（含 /scan）、遥控开动、松手停车、锁停优先、无锁停心跳即停车、Nav2 到达目标、碰撞监控在方块前停车（前方靠激光雷达）、实际外廓速度 ≤ 0.10 m/s（行驶距离按仿真时间判断，不受主机负载影响）。2026-10-18：8/8 通过。建图：`sim.launch.py slam:=true`。

`operator_acceptance.py`（纯 HTTP，像手机一样操作）检查：上电锁停、只读身份不能控制、未清锁不能启动、清锁 → 布防 → 车上按钮 → 运行、按住摇杆开动、松手停车、拒绝横移、障碍物上的目标被拒、网页目标经 Nav2 到达、停止续租即锁停、锁停不限流、手机配对令牌只交付一次、手机租约 0.5 s、手机启动必须滑动确认、撤销后的手机被拒。脚本会等到网格出现（即 Nav2 已激活）才开始。2026-10-26：20/20 通过。

语音助手 MCP 接网关：见 [docs/assistant-mcp.md](../docs/assistant-mcp.md)，联测 `tools/test_gateway_live.py` 2026-10-26 通过。

**电脑上打不开 8766？** Windows 有时会把一段端口保留给 Hyper-V（`netsh interface ipv4 show excludedportrange protocol=tcp`，例如 8729–8828），这时 WSL 无法把 8766 转发到 Windows。换个端口启动：`sim.launch.py operator:=true operator_port:=18766`，浏览器开 `http://127.0.0.1:18766/`，验收脚本加 `OPERATOR_URL=http://127.0.0.1:18766`。树莓派不受影响。

仿真令牌在 WSL 的 `~/.local/share/yachiyo_operator-sim/`（权限 600，不在日志中显示）；真车在 `~/.local/share/yachiyo_operator/`，首次启动自动生成。

## 注意

- 不运行 SLAM 时：map 与 odom 重合（静态变换），两个代价地图都是滚动窗口，由激光雷达与超声填充。
- Gazebo 传感器必须写 gz_frame_id，否则数据坐标系不在 TF 中，Nav2 会拒收（碰撞监控随之停车）。
- 超声“量程内无回波”发布最大量程（4.0 m）；真车上无效读数发布 NaN，碰撞监控会因此停车（失效安全）。
- 真车（Ubuntu 24.04，如树莓派/开发机）：同一脚本加 `--no-sim`（不装 Gazebo）；`robot.launch.py`（默认串口 `/dev/esp32`、激光雷达 `/dev/ld19`，由部署时的 udev 规则建立）。操作网关监听 0.0.0.0:8766，手机用的地址要加进 `operator_hosts`（例如 `operator_hosts:=192.168.1.20:8766,yachiyo.local:8766`）。Debian/香橙派改用上面的容器部署。
- 真车必须运行操作网关：它是 twist_mux 锁停话题的心跳来源，网关不在时底盘不会动。
