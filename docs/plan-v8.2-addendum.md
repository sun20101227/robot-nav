# 整合规划 v8.2 增补（2026-10-27）

> **已过时（2026-10-30）**：本文写于 ESP32 底盘时期，第 4–6 节的串口别名、ESP32 看门狗、实体按钮、串口验收都已不适用。现行方案见 [当前方案.md](当前方案.md)。

> v8.1 PDF 尚未重新生成；本文件补齐 N5/N5b/N6、锁停心跳和 Debian 迁移的内容。正式 PDF 仍以 `docs/移动版八千代-整合规划-v8.pdf` 为基础。

## 1. 主控系统变更：Debian 12/13

- 原“保留官方 Android 12”约束取消；主控为 **香橙派 5 Plus（RK3588，arm64）+ Debian 12 bookworm / 13 trixie**。
- Debian 不提供 ROS 2 Jazzy 二进制包，真车栈运行在官方 `ros:jazzy-ros-base` arm64 容器中。
- 镜像 `yachiyo-robot:jazzy`：Nav2 各服务器、`robot_localization`、`twist_mux`、`slam_toolbox` **不装**、Gazebo/RViz **不装**；当前 1.31 GB。
- 宿主只负责 Docker、udev、systemd、串口设备；导航与安全逻辑没有分叉。
- 部署入口：`ros2/deploy/install_debian.sh`；自检：`/opt/yachiyo/check_debian.sh`；说明：`docs/debian-orangepi5plus.md`。

## 2. N5：操作网关

- `yachiyo_operator` 提供手机/车上屏页面：`/` 遥控台、`/display.html` 只读大屏。
- 唯一控制租约：车上屏 1.5 s、手机 0.5 s；到期锁停；心跳只续租，不清故障。
- 启动规则：选目标 → 滑动启动 → **车上实体按钮** → Nav2 导航；手机不能单独启动。
- 软件锁停不限流；锁停不是实体急停。
- 页面同源、Host 白名单、无查询参数、写操作 `X-Robot-Request: 1`、256 KiB 上限、CSP。
- 令牌：`~/.local/share/yachiyo_operator/access.json`（容器内为 `/root/...`，Docker 卷）；权限 600。

## 3. N5b：语音助手接网关

- MCP 服务 `tools/nav_mcp.py` 暴露三工具：`get_navigation_state`、`propose_navigation_goal`、`stop_navigation`。
- 助手只能**提案**和**软件锁停**，不能清锁、布防、启动或控制电机。
- 配置生成：`tools/configure_nav_mcp.py --allow-hardware`；生成 JSON 只引用令牌路径，不读取内容。
- 2026-10-27 板上实测：真实 stdio 列出三工具，`get_navigation_state` 返回 `hardwareEnabled: true`、`LOCKED`。
- 未启动 LLM/前端；需要模型与密钥。

## 4. N6：部署工具包与验收

- Ubuntu 24.04 原生路径：`tools/setup_jazzy.sh --no-sim` + `deploy/install_pi.sh`。
- Debian 容器路径：`deploy/install_debian.sh` + `deploy/debian/*`。
- 串口别名：`/dev/esp32`（ESP32-S3 原生 USB，303a:1001）、`/dev/ld19`（CP2102，10c4:ea60）。
- `check_debian.sh`：系统、Docker、镜像、容器、串口、网页、心跳、录制、磁盘、温度；开机后最多等待 60 s 让 ROS 起来。
- 录制：`yachiyo-bag.service` 每次启动一段，按大小/数量/剩余空间清理。

## 5. 锁停心跳（关键安全链）

```text
operator_gateway --10 Hz /operator_lock--> twist_mux
```

- 网关停、页面断线、容器重启、板子卡死 → 心跳消失 → twist_mux 不再放行任何速度。
- 网关重启后保持 LOCKED；ESP32 在 250 ms 无有效速度帧时也自行锁停。
- 因此“网关不在”不是小事：车不会动，必须先恢复网关再清锁/布防/按按钮。

## 6. 2026-10-27 实机结果摘要

- 实体香橙派 5 Plus / Debian 12 / aarch64：镜像构建成功，两个服务 enabled+active，重启后 25 s 恢复、约 1 min 自检 0 failure。
- `check_debian.sh` 0 failure（仅未插 ESP32/LD19 的 WARN）。
- `serial_acceptance.py` **14/14**：清锁→布防→按钮→运行、驱动到轮子、EKF 位移、超速限幅、拔插新会话锁定。
- `NAV=true` + 假 ESP32：`controller_server`/`planner_server`/`bt_navigator` active。
- 固件：协议向量 6/6、C++ 原生 32 组、`pio run -e esp32s3` 成功（RAM 5.8% / Flash 7.9%）。
- 浏览器端：令牌配对、6 位手机配对、申请控制、锁停、只读大屏已用 Playwright/Chromium 实测。
- Gazebo A2：已尝试，`sim_acceptance.py` 6/8；板上软件渲染高负载后失联，最后两项未取得输出。**A2 应在 PC/WSL 跑，勿在板上跑 Gazebo。**
- 未完成：真实 ESP32/LD19/电机、真实导航、2 小时续航、实体手机/触摸屏。
