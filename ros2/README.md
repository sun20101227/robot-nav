# ROS 2 / Nav2 工作区（移动版八千代 · RoboMaster EP）

规划依据：`docs/移动版八千代-整合规划-v8.pdf`（v8.1）。ROS 2 Jazzy。

主控是 **香橙派 5 Plus / Debian 12/13（arm64）**：Debian 不提供 Jazzy 二进制包，真车栈运行在官方 `ros:jazzy` arm64 容器里，见 [Debian 部署说明](../docs/debian-orangepi5plus.md)。**底盘是 DJI RoboMaster EP，没有 ESP32。**

## 功能包

| 包 | 内容 |
|---|---|
| `yachiyo_base` | `ld19`：LD19 激光雷达驱动（/scan；一圈不完整、转速异常、断流时整圈丢弃）。`robomaster_base`：EP 底盘节点（RoboMaster SDK 连接、LOCKED/IDLE/ARMED/RUNNING 状态机、`clear/arm/stop/press_start` 服务、/cmd_vel → `drive_speed`、/odom、/imu/data、/diagnostics）。仿真适配：`cmd_vel_unstamp`（模拟 0.3 s 超时与外廓限速）。断线（任何状态）即锁定，重连后须重新清锁。 |
| `yachiyo_description` | 四轮 URDF（EP 尺寸为占位值），含 IMU、前置 LD19 激光雷达；Gazebo 仿真用。 |
| `yachiyo_operator` | `operator_gateway`：手机 / 车上屏 / 语音助手的入口。控制租约（车上屏 1.5 s、手机 0.5 s，过期即锁停）、手机配对（6 位码 + 车上屏允许，令牌只交付一次、只存哈希）、软件锁停（不限流）、助手只能提案和锁停。启动规则：清锁 → 滑动启动 → **车上屏“车上启动”** → Nav2 导航。网页（2026-10-31 重做）：Preact + htm 组件、Leaflet 地图（缩放 / 拖动 / 跟随，点按后确认才设目标）、nipplejs 摇杆、Notyf 提示、Lucide 图标、uPlot 速度 / 障碍曲线；全部固定版本放在 `web/vendor/`（许可见 `vendor/LICENSES.md`），由网关自己提供，离线可用、符合 CSP（无 eval）。`/` 遥控台：状态卡、五步启动引导（控制权 → 清锁 → 布防 → 启动 → 运行）、导航 / 手动 / 速度 / 设置四个标签、底栏正中的锁停按钮、断线横幅、事件日志；键盘 Esc / 空格 = 锁停，手动页方向键或 WASD 驾驶；`/display.html` 只读大屏（大屏两栏，含最近 2 分钟曲线）。速度上限：页面可调 0.05 m/s 至 `max_speed`（默认 EP 上限 3.5 m/s），每次开机为 `default_speed`（0.10 m/s），超过 0.5 m/s 需二次确认；网关经 `/speed_limit`（nav2_msgs/SpeedLimit）下发，Nav2 控制器与 `robomaster_base` 都照此限速，网关停发 3 s 后底盘回到默认值。规则在纯 Python 的 `core.py`，HTTP 规则在 `http_api.py`。 |
| `yachiyo_bringup` | `sim.launch.py`（Gazebo + 全套）、`robot.launch.py`（真车）、`nav.launch.py`（Nav2）；Nav2 / EKF / twist_mux / 碰撞监控参数；室内测试场景。 |

速度链：Nav2 控制器 → 速度平滑 → twist_mux（锁停 100 > 手机遥控 50 > 导航 10；锁停话题是操作网关的 10 Hz 心跳，0.5 s 收不到即视为锁停）→ 碰撞监控（LD19 /scan：按当前速度预测 1.5 s、外廓加 0.35 m 的“接近”停车区，速度越快越早停，停下后仍可倒车离开；另有降速区）→ `/cmd_vel` → `robomaster_base` → EP。全链路使用 TwistStamped。

`nav:=false` 手动模式没有碰撞监控节点，因此 `robot.launch.py` 会把 twist_mux 输出直接接到 `/cmd_vel`；完整栈仍走 `cmd_vel_muxed`。

**安全边界：** EP 没有实体急停输入；`robomaster_base` 的软件状态机 + `drive_speed(timeout=0.5)`（节点/Pi 死了 EP 自己停）+ LD19 碰撞监控是当前的三层保护。EP 自身控制器保护继续有效。

## 真车：香橙派 5 Plus / Debian（容器）

```bash
# 在香橙派的仓库根目录，Debian 12 bookworm / Debian 13 trixie
sudo bash ros2/deploy/install_debian.sh --user robot --start
bash /opt/yachiyo/check_debian.sh
journalctl -u yachiyo-robot -f
```

- 镜像：`ros2/deploy/debian/Dockerfile`（`ros:jazzy-ros-base` + Nav2 各服务器/EKF/twist_mux + 本仓库源码；不含 Gazebo/RViz/slam_toolbox）。
- **RoboMaster SDK 随镜像内置**：`ros2/third_party/robomaster-sdk`（官方 0.1.1.68，`media.py` 替换为 stub，避开 x86_64-only 的 `libmedia_codec.so`）。当前只支持底盘/传感器，不支持相机/音频。
- 服务：`yachiyo-robot.service`（host network/IPC，挂载 `/dev`，只放行串口主设备号）、`yachiyo-bag.service`。
- 配置：`/etc/yachiyo/robot.env`（首次安装生成，不覆盖）。新增：
  - `RM_CONN=rndis`（默认，USB）/ `ap`（EP Wi-Fi 直连）/ `sta`（组网）
  - `RM_SN=`（可选，多台 EP 时指定序列号）
- 串口别名只剩 `/dev/ld19`；EP 是 RNDIS 网卡（`usb0`，`192.168.42.x`），不是串口。
- 2026-10-27 已在实体香橙派上跑通旧的串口链路（14/14）；EP 实机链路待接车验证。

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
# 带操作网关与模拟下位机（清锁 / 布防 / 车上屏启动 / 停止）：浏览器打开 http://127.0.0.1:8766/
ros2 launch yachiyo_bringup sim.launch.py operator:=true
python3 tools/operator_acceptance.py
```

仿真里的启动替代：`cmd_vel_unstamp` 以 `emulate_mcu:=true` 扮演底盘，服务/诊断前缀都是 `base`，`/api/sim {"name":"pressStart"}` 代替车上屏启动。

验收脚本检查：传感器话题（含 /scan）、遥控开动、松手停车、锁停优先、无锁停心跳即停车、Nav2 到达目标、碰撞监控在方块前停车、默认外廓速度 ≤ 0.10 m/s、停下后能倒车离开、速度上限 1.0 m/s 时仍在方块前停住。2026-10-30：10/10 通过（低速停车间隙 0.36 m，1.0 m/s 时 0.40 m）。`operator_acceptance.py` 2026-10-30：22/22 通过（新增：超过 0.5 m/s 须二次确认、0.30 m/s 时遥控确实更快）。

无 EP 硬件时验新节点：容器内

```bash
PYTHONPATH=/repo/ros2/tools/fake_robomaster \
  python3 /repo/ros2/tools/base_acceptance.py
```

它用 SDK 替身跑完整状态机与速度链路，不驱动任何真实底盘。

## 注意

- 不运行 SLAM 时：map 与 odom 重合（静态变换），两个代价地图都是滚动窗口，由激光雷达填充。
- **没有 ESP32 的 8 路超声**：`nav2_params.yaml` 的 `range_layer` 与碰撞监控的 8 个 range 源已删除，碰撞监控只用 `/scan`。EP 的 ToF（`sensor.sub_distance`）由 `robomaster_base` 直接用（`tof_layout` / `TOF_LAYOUT` 配置装在哪个端口、朝哪）：朝该方向的速度按停车距离限速，读数发布为 `range/tof_<name>`。`base_acceptance.py` 2026-10-31：24/24。
- 足迹先按 EP 车体 0.32 × 0.24 m 占位；车体、屏幕/雷达外伸实测后更新 `nav2_params.yaml` 与 `gateway_node.py` 的 `lengthM/widthM`。
- 横移暂未启用：Nav2 反非全向配置、smoother y=0、网关拒绝横移，驱动 `y` 恒 0。
- 真车必须运行操作网关：它是 twist_mux 锁停话题的心跳来源，网关不在时底盘不会动。
- 真车（Ubuntu 24.04，如树莓派/开发机）：`setup_jazzy.sh --no-sim` + `deploy/install_pi.sh`；`operator_hosts` 要包含手机用的地址。
