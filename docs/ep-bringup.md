# EP 上机接入清单

> 目标：把 DJI RoboMaster EP 接到香橙派，先只读确认，再部署栈，最后标定和 Nav2。全程先证明能停，再允许动。

## 1. 开机

1. EP 电池在底盘内，长按电池上的电源键约 2–3 秒，指示灯亮。
2. 智能中控启动，云台会自检；把车放在平整、不会掉落的地方。
3. 电量低于 15% 时香橙派会锁停（`min_battery_percent`），先充电。

## 2. 选连接方式

EP 智能中控侧面有连接模式开关。

| 方式 | EP 侧 | `/etc/yachiyo/robot.env` | 说明 |
|---|---|---|---|
| USB RNDIS | 不需要拨开关 | `RM_CONN=rndis` | 推荐；USB 数据线接中控，出 `usb0` / `192.168.42.x` |
| Wi-Fi 组网 | 拨到**组网** | `RM_CONN=sta` | EP 和香橙派连同一个路由器；可配 `RM_IP` 跳过发现 |
| Wi-Fi 直连 | 拨到**直连** | `RM_CONN=ap` | EP 开热点 `192.168.2.1`；香橙派 Wi-Fi 会离开路由器 |
| 自动 | — | `RM_CONN=auto` | 依次尝试 USB → AP → STA |

组网配置（RoboMaster App）：

1. 手机连 EP 的直连 Wi-Fi（`RoboMaster-XXXX`），打开 App。
2. 设置 → 网络设置 → 组网模式，选香橙派所在的路由器（当前 `Chinaunicom-51Ea`），输入密码。
3. App 显示 EP 的 IP 后，把它填进 `RM_IP`（可选，但推荐，能跳过 UDP 广播发现）。

## 3. 只读探针（不动车轮）

先不上整套栈，只确认链路和传感器：

```bash
# 板上仓库根目录；会自动加载 vendored SDK
python3 ros2/tools/ep_probe.py --conn auto --duration 5
```

输出应包含：

```text
probe: conn=rndis ... (read-only, no drive command)
version: xx.xx.xxxx
pos=(x, y, z) atti=(yaw, pitch, roll) imu=(...) tof_mm=[...] batt=xx%
probe done; no drive command was sent
```

这个脚本**不会调用 `drive_speed`**。看到 `tof_mm` 和 `batt` 有值，说明底盘、ToF、电池都通了。

也可以单独指定：

```bash
python3 ros2/tools/ep_probe.py --conn sta --ip 10.168.1.xxx --duration 10
```

## 4. 启动整套栈

```bash
# 板上仓库根目录，先更新镜像
docker build -f ros2/deploy/debian/Dockerfile -t yachiyo-robot:jazzy .
sudo bash ros2/deploy/install_debian.sh --user orangepi --no-build --start
bash /opt/yachiyo/check_debian.sh
```

EP 已连接时应看到：

```text
PASS RoboMaster SDK importable
PASS /odom publishing (EP connected)
PASS /battery_state publishing
PASS /range/RF publishing (EP ToF)
PASS operator_lock heartbeat present
0 failure(s)
```

打开 `http://<板卡IP>:8766/`，确认 **实车 / LOCKED**。此时车轮不会动；启动需要清锁 → 布防 → 车上屏启动。

## 5. 标定

### 5.1 方向与尺度

在隔离场地、车轮架空或低速下进行：

1. 手动给一个很小的前进指令（摇杆），看 EP 实际方向和 `/odom` 的 vx 符号是否一致。
2. 不一致：在 `robot.launch.py` 的参数里设 `invert_vx: True`。
3. 转向同理：`invert_wz: True`。
4. 走 1 m，比较 `/odom` 位移与实测；偏差用 `odom_vx_scale` 修正。
5. 原地转 90°，比较 `/odom` yaw 与实测；偏差用 `odom_wz_scale` 修正。

这些参数在 `robot.launch.py` 的 `robomaster_base` 节点参数里，改完重启服务。

### 5.2 ToF 方向映射

`sub_distance` 返回 4 路距离，但具体哪一路对应前/后/左/右要在实车上确认：

1. 用纸板依次挡住 EP 的四侧，观察 `/range/RF`、`/range/RB`、`/range/LF`、`/range/LB` 哪一个变化。
2. 如果顺序不对，改 `tof_names`（默认 `RF,RB,LF,LB`），或改代码里的映射。
3. 确认后再启用 Nav2 的 ToF 源（见 6）。

### 5.3 车体尺寸

量 EP 含屏幕/雷达支架的外廓，更新：

- `nav2_params.yaml` 两处 `footprint`
- `robot.launch.py` 的 `envelope_radius_m`
- `gateway_node.py` 的 `lengthM/widthM`

## 6. 启用 ToF 碰撞源

确认方向映射后，在 `ros2/src/yachiyo_bringup/config/nav2_params.yaml`：

1. 把 4 个 `sonar_*` 源的 `enabled: False` 改为 `True`。
2. 在两个 costmap 的 `plugins` 里加回 `range_layer`，并加 4 个 topic：

```yaml
      range_layer:
        plugin: "nav2_costmap_2d::RangeSensorLayer"
        topics: ["/range/RF", "/range/RB", "/range/LF", "/range/LB"]
        input_sensor_type: ALL
        clear_on_max_reading: true
        phi: 1.2
        inflate_cone: 1.0
        clear_threshold: 0.2
        mark_threshold: 0.8
```

先只开一个方向验证，再全开；无效/过期读数发布 NaN，碰撞监控会按失效处理。

## 7. 安全验证（台架/隔离场地）

| 项目 | 做法 | 期望 |
|---|---|---|
| 低电量 | 把 `min_battery_percent` 临时调高到当前电量以上 | 拒绝清锁/布防/启动；运行中锁停 |
| 倾斜 | 抬起 EP 一侧超过 `max_tilt_deg` | 锁停，不自动恢复 |
| 断链 | 拔 USB / 断 Wi-Fi | 状态 LOCKED，EP 自身 `drive_speed` 超时停车 |
| 软件锁停 | 页面“锁停” | 立即 LOCKED，租约撤销 |
| 车上启动 | 手机按启动 | 403，只有车上屏能启动 |
| 松手 | 摇杆松开 0.3 s | EP 收到零速 |

## 8. Nav2 短距点到点

1. 接 LD19，确认 `/scan` 有数据。
2. 页面选目标 → 规划 → 滑动 → 车上屏启动。
3. 目标 1–2 m，速度 0.10 m/s，到达误差 < 0.15 m。
4. 前方放障碍，确认碰撞监控 0.55 m 停车。

## 9. 故障排查

| 现象 | 先查 |
|---|---|
| `usb0` 不出现 | 换数据线/口；EP 是否上电；`lsusb` 是否有 DJI 设备 |
| sta 找不到 | EP 是否在组网模式且连同一个路由器；`RM_IP` 填对；UDP 45678 是否被网络阻断 |
| `proxy_addr` 未定义 | SDK 连接类型映射问题，已修；确认 `RM_CONN` 是 `rndis/ap/sta/auto` |
| `DEFAULT_CONN_PROTO` | 旧的 SDK 失败路径，已修；重建镜像 |
| `/odom` 无数据 | `check_debian.sh`、`journalctl -u yachiyo-robot`、`ep_probe.py` |
| 电量不显示 | `battery_percent` 在 diagnostics；EP 是否连接 |
| ToF 不显示 | `tof_names` 是否为空；EP 固件是否带 ToF；`/range/RF` 是否有消息 |

## 10. 回退

- 板子旧代码：`/home/orangepi/robot-nav/ros2.bak-*`
- ESP32 时代分支：`debian-orangepi5plus-20261027`
- 当前分支：`ep-base-20261027`
