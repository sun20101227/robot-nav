# ROS 2 / Nav2 工作区（移动版八千代 · RoboMaster EP）

设计依据见 `docs/plan-v8.2-addendum.md`；早期 v8.1 PDF 已归档到 `legacy/docs/`。ROS 2 Jazzy。

主控是 **香橙派 5 Plus / Debian 12/13（arm64）**：Debian 不提供 Jazzy 二进制包，真车栈运行在官方 `ros:jazzy` arm64 容器里，见 [Debian 部署说明](../docs/debian-orangepi5plus.md)。**底盘是 DJI RoboMaster EP，没有 ESP32。**

## 功能包

| 包 | 内容 |
|---|---|
| `yachiyo_base` | `ld19`：LD19 激光雷达驱动（/scan；一圈不完整、转速异常、断流时整圈丢弃）。`robomaster_base`：EP 底盘节点（RoboMaster SDK 连接、LOCKED/IDLE/ARMED/RUNNING 状态机、`clear/arm/stop/press_start` 服务、/cmd_vel → `drive_speed`、/odom、/imu/data、/diagnostics）。仿真适配：`sonar_ranges`、`cmd_vel_unstamp`（模拟 0.3 s 超时与外廓限速）。 |
| `yachiyo_description` | EP 尺寸 URDF（0.32×0.24，待实测确认），含 IMU、LD19、真车 4 路 ToF；仿真时切换为 8 路超声布局。 |
| `yachiyo_operator` | `operator_gateway`：手机 / 车上屏 / 语音助手的入口。控制租约（车上屏 1.5 s、手机 0.5 s，过期即锁停）、手机配对（6 位码 + 车上屏允许，令牌只交付一次、只存哈希）、软件锁停（不限流）、助手只能提案和锁停。启动规则：清锁 → 滑动启动 → **车上屏“车上启动”** → Nav2 导航。网页：`/`（遥控台）、`/display.html`（只读大屏）。规则在纯 Python 的 `core.py`，HTTP 规则在 `http_api.py`。 |
| `yachiyo_bringup` | `sim.launch.py`（Gazebo + 全套）、`robot.launch.py`（真车）、`nav.launch.py`（Nav2）；Nav2 / EKF / twist_mux / 碰撞监控参数；室内测试场景。 |

速度链：Nav2 控制器 → 速度平滑 → twist_mux（锁停 100 > 手机遥控 50 > 导航 10；锁停话题是操作网关的 10 Hz 心跳，0.5 s 收不到即视为锁停）→ 碰撞监控（LD19 /scan，0.50 m 净空停车 / 0.80 m 降速）→ `/cmd_vel` → `robomaster_base` → EP。全链路使用 TwistStamped。

`nav:=false` 手动模式仍经过 collision_monitor（`robot.launch.py` 单独启动它和 lifecycle manager），速度链与完整栈一致。

地图：`map_mode:=none|mapping|localization`。`mapping` 用 slam_toolbox，`localization` 用 map_server + AMCL；两者接管 `map→odom`，`none` 时是静态恒等 + 滚动 costmap。详见根目录 README。

**安全边界：** EP 没有实体急停输入；`robomaster_base` 的软件状态机 + `drive_speed(timeout=0.5)`（节点/Pi 死了 EP 自己停）+ LD19 碰撞监控是当前的三层保护。EP 自身控制器保护继续有效。香橙派侧还补了低电量锁停（默认 <15%）和倾斜锁停（默认 pitch/roll >30°），参数 `min_battery_percent`、`max_tilt_deg`。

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
  - `RM_CONN=rndis`（默认，USB）/ `ap`（EP Wi-Fi 直连）/ `sta`（组网）/ `auto`（依次尝试 USB → AP → STA）
  - `RM_SN=`（可选，多台 EP 时指定序列号）
  - `RM_IP=`（可选，`sta` 模式固定 EP IP，跳过 UDP 45678 广播发现）
- 串口别名只剩 `/dev/ld19`；EP 是 RNDIS 网卡（`usb0`，`192.168.42.x`），不是串口。
- 2026-10-27 已在实体香橙派上跑通旧的串口链路（14/14）；EP 实机链路待接车验证。
- 服务每次重启都会重建容器：**已有文件**通过 `/ws/src` 挂载生效，重启即可；**新增/删除文件**（例如 `web/vendor`）必须重建镜像。`ros2/tools/deploy_ui.sh` 会同步源码、重建镜像并重启。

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

验收脚本检查：传感器话题（含 /scan）、遥控开动、松手停车、锁停优先、无锁停心跳即停车、Nav2 到达目标、碰撞监控在方块前停车、实际外廓速度 ≤ 0.10 m/s。2026-10-18：8/8 通过；`operator_acceptance.py` 2026-10-26：20/20 通过。

## 网页预览（无需 ROS）

只改页面、没有 ROS/EP 时，用假后端把真实网关代码跑起来：

```bash
python ros2/tools/ui_preview.py
# 打开 http://127.0.0.1:8899/ ，密码 demo1234
```

它只监听回环地址，使用假底盘（状态机、租约、地图、导航动画齐全），不连接任何硬件。页面仍是 `yachiyo_operator/web` 的同一套文件，和车上完全一致；可在此验收登录、清锁/布防/车上启动、摇杆、选目标、深浅色和手机布局。`ros2/src/yachiyo_operator/test/test_web_assets.py` 会检查 ID 引用、静态资源白名单和 CSP 内联禁令。

页面组件是第三方栈：Tabler 1.0.0（后台模板，Bootstrap 5 基线）、Tabler Icons 3.50（图标，按用到的字形做了字体子集）、Leaflet 1.9（地图/缩放）、nipplejs 1.0（虚拟摇杆）、noUiSlider 15.8（滑动启动），全部自托管在 `ros2/src/yachiyo_operator/web/vendor`，许可证见 `vendor/THIRD-PARTY.md`。网关 CSP 仍是 `script-src 'self'; style-src 'self'`，运行时不连 CDN。控制租约、手机配对、车上物理启动和锁停链路仍是项目自己的安全逻辑，不由 UI 库提供。

首次上机只读探针（不调用 `drive_speed`，车轮不动）：

```bash
python3 ros2/tools/ep_probe.py --conn auto --duration 5
```

完整上机流程（开机、模式、标定、ToF 映射、安全验证）见 [EP 上机接入清单](../docs/ep-bringup.md)。

本机/CI 还有一层软件在环测试：`ros2/src/yachiyo_base/test/test_node_sil.py` 用假 rclpy + 假 SDK 实例化真实 `RmBase`，验证 /odom、ToF、电池、启动流程和低电量/倾斜锁停，不需要 ROS 或 EP。

无 EP 硬件时验新节点：容器内

```bash
PYTHONPATH=/repo/ros2/tools/fake_robomaster \
  python3 /repo/ros2/tools/base_acceptance.py
```

它用 SDK 替身跑完整状态机与速度链路，不驱动任何真实底盘。

## 注意

- 不运行 SLAM 时：map 与 odom 重合（静态变换），两个代价地图都是滚动窗口，由激光雷达填充。
- **没有 ESP32 的 8 路超声**：`nav2_params.yaml` 的 `range_layer` 与碰撞监控的 8 个 range 源已删除，碰撞监控只用 `/scan`。EP 的 4 路 ToF（`sensor.sub_distance`）留作后续，映射后再加回。
- 足迹先按 EP 车体 0.32 × 0.24 m 占位；车体、屏幕/雷达外伸实测后更新 `nav2_params.yaml` 与 `gateway_node.py` 的 `lengthM/widthM`。
- 横移只在手动遥控中启用：网页摇杆左右是 EP 麦轮横移，网关按 `manualDrive` 下发；Nav2 导航仍按差速路径规划（smoother y=0）。
- `robomaster_base` 还发布 `/range/RF|RB|LF|LB`（EP 的 4 路 ToF，单位 m）和 `/battery_state`；ToF 默认**没有**接入碰撞监控/代价地图，实车确认方向映射后再在 `nav2_params.yaml` 里启用。
- 标定参数在 `robot.launch.py`：`invert_vx`、`invert_wz`（EP 轴与 ROS 相反时）、`odom_vx_scale`、`odom_vy_scale`、`odom_wz_scale`（里程计尺度）。
- 真车必须运行操作网关：它是 twist_mux 锁停话题的心跳来源，网关不在时底盘不会动。
- 真车（Ubuntu 24.04，如树莓派/开发机）：`setup_jazzy.sh --no-sim` + `deploy/install_pi.sh`；`operator_hosts` 要包含手机用的地址。
