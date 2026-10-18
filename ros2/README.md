# ROS 2 / Nav2 工作区（移动版八千代 · 四驱验证底盘）

规划依据：`docs/移动版八千代-整合规划-v8.pdf`（v8.1）。ROS 2 Jazzy（Ubuntu 24.04）。

## 功能包

| 包 | 内容 |
|---|---|
| `yachiyo_base` | `ld19`：LD19 激光雷达驱动（/scan；一圈不完整、转速异常、断流时整圈丢弃）。`esp32_bridge`：协议 v2 的 ROS 节点（/cmd_vel → 速度帧，STATUS → /odom、/imu/data、/range/*、/diagnostics；清锁/布防/停止服务）。纯 Python 的协议、链路、四驱里程计（陀螺仪修正转角、有效轮距标定、单轮异常）可脱离 ROS 测试。仿真适配：`sonar_ranges`、`cmd_vel_unstamp`（模拟桥接的 0.3 s 超时与外廓限速）。 |
| `yachiyo_description` | 四驱滑移转向 URDF（尺寸为占位值），含 Gazebo 的 IMU、前置 LD19 激光雷达、8 路超声（后 4、左 2、右 2）。 |
| `yachiyo_bringup` | `sim.launch.py`（Gazebo + 全套）、`robot.launch.py`（真车）、`nav.launch.py`（Nav2）；Nav2 / EKF / twist_mux / 桥接参数；室内测试场景。 |

速度链：Nav2 控制器 → 速度平滑 → twist_mux（锁停 100 > 手机遥控 50 > 导航 10）→ 碰撞监控（激光雷达 + 超声，0.55 m 停车 / 0.85 m 降速）→ /cmd_vel → esp32_bridge（或仿真适配）→ ESP32（最终否决）。全链路使用 TwistStamped。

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
```

验收脚本检查：传感器话题（含 /scan）、遥控开动、松手停车、锁停优先、Nav2 到达目标、碰撞监控在方块前停车（前方靠激光雷达）、实际外廓速度 ≤ 0.10 m/s。2026-10-18：7/7 通过。建图：`sim.launch.py slam:=true`。

## 注意

- 不运行 SLAM 时：map 与 odom 重合（静态变换），两个代价地图都是滚动窗口，由激光雷达与超声填充。
- Gazebo 传感器必须写 gz_frame_id，否则数据坐标系不在 TF 中，Nav2 会拒收（碰撞监控随之停车）。
- 超声“量程内无回波”发布最大量程（4.0 m）；真车上无效读数发布 NaN，碰撞监控会因此停车（失效安全）。
- 真车树莓派：同一脚本加 `--no-sim`（不装 Gazebo）；`robot.launch.py`（默认串口 `/dev/esp32`、激光雷达 `/dev/ld19`，由部署时的 udev 规则建立）。
