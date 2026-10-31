# 香橙派 5 Plus / Debian 部署说明

适用范围：**Orange Pi 5 Plus（RK3588，arm64）+ Debian 12 bookworm 或 Debian 13 trixie**（推荐）。Debian 11 bullseye 也能走容器路径，但已 EOL，安装脚本会给出警告。
本文替代 README 中“保留官方 Android 12”的旧前提；Android/Kotlin 相关章节仅作历史记录。

> 状态（2026-10-27）：已在实体 **香橙派 5 Plus（Debian 12 bookworm，aarch64，内核 6.1.43-rockchip-rk3588）** 上执行 `install_debian.sh`、构建 arm64 镜像、启动两个服务，并通过 `check_debian.sh` **0 failure**；操作网关页面与 API、ROS 节点和 `/operator_lock` 心跳均正常。旧的 ESP32 串口链路已用 `fake_esp32.py` 验证（历史记录）。当前底盘改为 **DJI RoboMaster EP**：SDK 已随镜像内置，节点为 `robomaster_base`。整机重启已验证；浏览器端令牌配对、6 位手机配对、申请控制/锁停也已实测。**真实 EP、LD19、真实导航、实体手机/触摸屏和 2 小时续航仍未验证**。下方验收项仍需在接线后逐项完成。

## 1. 为什么用 Docker

Debian 12/13 不提供 ROS 2 Jazzy 的软件包（Jazzy 只发布 Ubuntu 24.04 noble 的二进制包），而现有导航栈按 Jazzy API 编写。直接把 Ubuntu 包混装进 Debian 会引入 ABI 与依赖风险。

因此采用：

```text
Debian 12/13 (arm64)
├─ udev：/dev/ld19（EP 是 RNDIS 网卡，不需要串口别名）
├─ systemd：yachiyo-robot / yachiyo-bag
└─ Docker（host network + host IPC）
   └─ ros:jazzy-ros-base (Ubuntu 24.04, arm64)
      ├─ Nav2 各服务器 / robot_localization / twist_mux（不含 Gazebo、RViz、slam_toolbox）
      └─ /ws 里由本仓库源码 colcon build 出的 yachiyo_* 包
```

- 容器与宿主机共享网络命名空间：手机访问 `<板卡IP>:8766`，ROS 2 仍只走 loopback（`ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST`）。
- 容器挂载 `/dev`，并用 device cgroup 只放行串口主设备号（ttyS/ttyACM/ttyUSB/ttyAMA），所以**拔插雷达后无需重建容器**；EP 的 USB 网卡由宿主机拉起 `usb0`。
- 令牌数据放在 Docker 命名卷 `yachiyo-operator-data`，不写进镜像，也不会被 `--rm` 删除。
- 底盘运动由镜像内的 RoboMaster SDK 驱动（`RM_CONN=rndis/ap/sta`）。启动后网关保持 LOCKED，清锁 + 布防 + 车上屏启动后才允许运动。

## 2. 部署前检查

在板子上以普通用户执行：

```bash
cat /etc/os-release          # 期望 ID=debian，VERSION_CODENAME=bookworm 或 trixie
uname -m                     # 期望 aarch64
free -h                      # 建议 ≥ 4 GiB；镜像构建/导航峰值内存需实测
df -h /                      # 首次构建至少预留 8–10 GiB
ip -br addr                  # 记录实际网卡名和地址，不要假设 eth0
```

确认：

- 板子使用官方或可靠来源的 Debian 镜像，已能正常联网更新（首次构建需要下载 ROS 包）。
- 供电满足板卡官方要求；不要用显示器的 19 V 直接给板子供电。
- 散热片/风扇已安装。RK3588 长时间跑 Nav2 会发热，`check_debian.sh` 会读 `thermal_zone*`。
- 若完全离线部署，先在能联网的同架构机器上构建并导出镜像，见第 6 节。

## 3. 安装

把仓库放到板上（`git clone` 或可信方式复制），在仓库根目录执行：

```bash
# 如果没有 robot 用户，先建一个；也可以用板上已有的普通用户（--user 改成它）
sudo useradd -m -s /bin/bash robot 2>/dev/null || true
sudo bash ros2/deploy/install_debian.sh --user robot --start
```

> 不要用 `root` 作为 `--user`；服务本身以 root 运行容器，`--user` 只决定谁加入 `dialout`/`docker` 组、以及 `BAG_DIR` 的默认位置。

脚本会：

1. 检查系统是 Debian 12/13；
2. 若没有 Docker，安装 Debian 的 `docker.io` 并启动 `docker.service`；
3. 安装 `/etc/udev/rules.d/99-yachiyo-serial.rules`（`/dev/ld19`）；
4. 安装 `/opt/yachiyo/{run_robot_container.sh,run_bag_container.sh,check_debian.sh,record_bag.sh}`，并把 `--user` 加入 `dialout`、`docker` 组（`docker` 组等价 root，仅限操作者账号）；
5. 安装 `/etc/yachiyo/robot.env`（**已存在则不覆盖**）；
6. 安装并启用 `yachiyo-robot.service`、`yachiyo-bag.service`；
7. 用 `ros2/deploy/debian/Dockerfile` 构建 `yachiyo-robot:jazzy`。

常用参数：

| 参数 | 作用 |
|---|---|
| `--user NAME` | 操作者用户（加入 `dialout`/`docker` 组），默认 `robot`；该用户必须已存在 |
| `--no-build` | 跳过镜像构建（镜像已存在或稍后手动构建） |
| `--start` | 安装后立即启动两个服务 |
| `--offline-image FILE` | 用 `docker load` 导入离线镜像，不构建 |

首次构建会从 `ros:jazzy-ros-base` 拉取 arm64 基础镜像并安装 Nav2 等依赖，下载量约 1 GB，耗时取决于网络。构建失败时先解决网络/磁盘问题，不要改成在 Debian 上源码编译整套 ROS。

安装完成后，**重新登录**（让 `dialout` / `docker` 组生效），然后：

```bash
bash /opt/yachiyo/check_debian.sh
journalctl -u yachiyo-robot -f
```

`check_debian.sh` 全部 PASS 才继续。重点确认：

- `container yachiyo-robot running`
- `operator_lock heartbeat present`
- `operator page on :8766`
- 每个 `thermal_zone*` 温度正常

## 4. 串口与设备

| udev 别名 | 设备 | 说明 |
|---|---|---|
| `usb0`（EP） | RoboMaster EP 的 USB RNDIS 网卡，`192.168.42.x` | `RM_CONN=rndis`；Wi-Fi 组网时用 `sta` |
| `/dev/ld19` | LD19 雷达的 CP2102 转接板（`10c4:ea60`） | 若同芯片设备冲突，改按序列号匹配 |

检查：

```bash
ls -l /dev/ld19; ip -br addr show usb0
udevadm info -a -n /dev/ttyACM0 | grep -E 'idVendor|idProduct|serial'
groups
```

如果设备别名不对：

1. 确认 VID:PID 与上表一致；
2. 修改 `/etc/udev/rules.d/99-yachiyo-serial.rules`；
3. `sudo udevadm control --reload-rules && sudo udevadm trigger --subsystem-match=tty`；
4. `sudo systemctl restart yachiyo-robot`。

容器里的设备权限由 device cgroup 控制；即使宿主机用户不在 `dialout`，容器内以 root 运行也能打开串口。宿主机用户加入 `dialout` 仍建议保留，便于直接用 `screen`/`python` 排查。

## 5. 日常运行

```bash
sudo systemctl status yachiyo-robot yachiyo-bag
sudo systemctl restart yachiyo-robot
docker ps --filter name=yachiyo
docker logs -f yachiyo-robot
```

- 手机/平板：`http://<板卡IP>:8766/`，显示大屏用 `/display.html`。
- 同网段的旧浏览器页面不会自动获得控制权；仍然需要配对、申请租约、清锁、滑动启动、车上实体按钮。
- 服务重启、容器重建、EP 断链恢复都不会自动续跑，网关回到 LOCKED。
- 停止：`sudo systemctl stop yachiyo-robot`（`yachiyo-bag` 会随 `PartOf` 停止）。

### 5.1 车载大屏

**默认显示八千代交流舞台**（2026-10-31 起）。舞台的安装脚本 `delivery/orangepi/install.sh`（在舞台目录里，说明见它的 `docs/08-香橙派部署.md`）会装好开机自启的全屏 kiosk。舞台页头有“小车”状态、“锁停小车”和“遥控台”按钮；点“遥控台”就打开 `http://127.0.0.1:8766/`，在那里采纳目标、清锁、按“车上启动”。遥控台的页头（登录页在底部）有“回到八千代”按钮。两边都必须用 `127.0.0.1` 打开，不能用 `localhost`：网关拒绝跨站请求。

没装舞台时，导航页面本身是普通网页，**不需要安装 APK**。Debian 桌面版可这样全屏显示只读大屏：

```bash
sudo apt-get install -y chromium
chromium --kiosk --noerrdialogs --disable-infobars http://127.0.0.1:8766/display.html
```

- 交互遥控页是 `http://127.0.0.1:8766/`，大屏只读页是 `/display.html`。
- 是否自动登录桌面、用 Wayland/X11、开机自启浏览器，取决于所装 Debian 镜像，本仓库不自动改显示管理器。
- 没有桌面环境时，页面仍可从手机/平板访问；不要把“浏览器没起来”当成服务没启动，先看 `check_debian.sh`。
- 触屏不是必需；鼠标/键盘即可完成配对、清锁、选点和滑动启动。

`/etc/yachiyo/robot.env` 可配置：

| 变量 | 默认 | 说明 |
|---|---|---|
| `YACHIYO_IMAGE` | `yachiyo-robot:jazzy` | 镜像名 |
| `YACHIYO_DATA_VOLUME` | `yachiyo-operator-data` | 令牌命名卷 |
| `ESP32_PORT` / `LIDAR_PORT` | `/dev/esp32` / `/dev/ld19` | 串口别名 |
| `NAV` | `true` | `false` = 仅手机遥控，不启动 Nav2 |
| `OPERATOR_HOSTS` | `auto` | 页面 Host 白名单；`auto` = 容器名、`name.local`、本机 IPv4。容器 hostname 不是板名，若用主机名访问需追加，如 `auto,orangepi5.local:8766` |
| `ROS_DOMAIN_ID` | `42` | 与调试用 PC 一致才能跨机看话题 |
| `BAG_DIR` 等 | `/home/robot/bags` | 宿主机路径，原样挂进录制容器 |

修改后 `sudo systemctl restart yachiyo-robot`。

## 6. 离线/批量部署

在能联网的 **arm64** 机器（另一块香橙派、arm64 服务器或带 QEMU 的 PC）上：

```bash
# 原生 arm64 机器：
docker build -f ros2/deploy/debian/Dockerfile -t yachiyo-robot:jazzy .
# 只有在 x86 上交叉构建时才需要 buildx + QEMU：
# docker buildx build --platform linux/arm64 -f ros2/deploy/debian/Dockerfile -t yachiyo-robot:jazzy --load .
docker save yachiyo-robot:jazzy | gzip > yachiyo-robot-jazzy-arm64.tar.gz
```

复制到目标板后：

```bash
gunzip -c yachiyo-robot-jazzy-arm64.tar.gz | docker load
sudo bash ros2/deploy/install_debian.sh --user robot --no-build --start
```

注意：在 x86 PC 上构建 arm64 镜像需要 `binfmt_misc`/QEMU；若不可用，直接在香橙派上构建最省事。

## 7. 与 Ubuntu / 树莓派方案的关系

- `ros2/deploy/install_pi.sh` 仍用于 **Ubuntu 24.04 (noble) + 原生 ROS 2 Jazzy** 的主机（原树莓派/开发机方案），行为不变。
- Debian 上运行 `install_pi.sh` 会直接报错并提示改用 `install_debian.sh`。
- 两套部署共用同一份 `ros2/src`、`99-yachiyo-serial.rules` 和 `record_bag.sh`；导航与安全逻辑没有分叉。

## 8. 验收（必须在实板执行）

- [x] `check_debian.sh` 无 FAIL（实体板：0 failure，仅串口未插入的 WARN）。
- [x] 手动 `systemctl restart` 后两个服务恢复，网关重新监听 `:8766`（实体板已执行）。
- [x] 断电重启后 `yachiyo-robot`、`yachiyo-bag` 自动启动，网关 LOCKED（实体板已做整机重启：25 s SSH 恢复，约 1 min 后自检 0 failure）。
- [ ] `/dev/esp32`、`/dev/ld19` 指向正确设备；拔插 ESP32 后桥接自动重连且保持锁定（板上未接串口设备）。
- [x] 手机能打开 `http://<板卡IP>:8766/`（实体板 `10.168.1.113:8766` 返回 200）；配 UI 尚未实际操作。
- [ ] 关闭 Wi-Fi、断开开发电脑后，本机页面与导航仍可使用（不依赖云端）。
- [ ] 容器重启、服务重启、整机重启后都不会自动运动（无电机，无法验证运动许可）。
- [ ] 连续运行 2 小时，记录温度、供电、内存与导航延迟。

## 9. 已知限制

- **已验证启动，未验证接线**：Docker/镜像/服务/网关已在实体香橙派上跑通；ESP32、LD19、电机、真实导航和 2 小时续航仍待硬件接入。
- 容器以 root 运行并挂载 `/dev`；这是为串口热插拔做的取舍。若要求更严格的隔离，可改为固定 `--device`，代价是拔插后需重启服务。
- 操作者账号被加入 `docker` 组（便于 `check_debian.sh` 查看容器），该组等价 root；不要给访客账号这个组。
- 镜像基于 Ubuntu 24.04 用户空间，不是 Debian 原生包；Debian 只承担宿主机角色。
- `rosbridge`、RViz 等调试工具未默认启动；需要时进入容器手动运行。
- 真实电机、超声、碰撞开关仍未接入固件；本部署只证明软件栈可在 Debian 上启动与交互，不证明实车安全。
- **不要在香橙派上跑 Gazebo 仿真**：软件渲染/EGL 不稳定，实测高负载后板子失联。Gazebo 仿真验收（A2）应在 PC/WSL 上做；板上只跑真车栈。
- 若板子在跑 Gazebo 后完全失联：需要**人工断电重启**；机器人两个服务已 enable，恢复供电后会自动拉起；仿真容器用 `--rm` 启动且未 enable，不会自启。重启后先 `bash /opt/yachiyo/check_debian.sh`，再决定是否继续实验。
