# 本轮验证记录

## 2026-10-31 舞台上车准备（电脑上，没有连板子）

- 舞台（私有副本）新增香橙派部署包、车上屏小车状态条、Live2D 帧率限制、费用上限。说明在舞台目录的 `docs/08-香橙派部署.md`。
  - Python 3.12 和 3.11（Debian 12 的版本）下：离线 61 项、入口 4 项通过；JS 7 份通过。
  - 安装落位测试全部通过，shellcheck 0 告警。
  - 依赖按 aarch64 + Python 3.11 + glibc 2.36 解析：只有纯 Python 的 `langdetect` 没有 wheel。
- 本仓库遥控台：从舞台带 `#stage=` 进入时，页头（登录页在底部）显示“回到八千代”。只接受本机回环地址；伪造的 `https://…` 被拒绝，地址存在会话存储里。
  - 内置浏览器 1024×600 实测：舞台 → 遥控台 → 回到八千代，可以来回切换；控制台无报错。
  - `operator_acceptance.py` 22/22 通过。
- 发现：舞台如果用 `localhost` 打开，跳到 `127.0.0.1` 的网关会被拒绝（跨站）。这是网关的安全设计，没有放宽；kiosk 固定用 `127.0.0.1`。

## 2026-10-31 交流舞台接入导航（假千问上游，不计费）

- 舞台是对方的私有交付包，素材授权不允许公开，所以不放进本仓库（本机 `机器人/交流舞台`，只有本地 git）。舞台用的 HTTP 客户端是本仓库 `nav_client.py` 的原样副本（7424444）。
- 舞台自己的回归（Windows，Python 3.12，对方锁定的依赖）：离线 55 项（原有 44 项 + 导航 11 项）、入口 3 项、JS 6 份，全部通过。
- 对真实仿真网关（`operator_port:=18766`，合成助手令牌）联测，舞台的 WebSocket 链路是真的，千问上游是假的：
  - 查状态：LOCKED；
  - 模型提议 (1.0, 0.5)，网关返回待采纳目标；
  - 用户说“停车！”，快速通道先锁停；模型随后调用 `stop_robot`，网关最终为“助手请求软件锁停”；
  - 页面收到三条中文小车日志。
- 未做：真实千问下的工具调用、上游中间转写、香橙派上的舞台、车上麦克风。

## 2026-10-31 语音助手（不调用付费模型、不下载模型）

- VTuber 补丁（`voice/vtuber-robot-nav.patch`，基于上游 `992309c`）：在上游干净的检出上能直接应用，共改 9 个文件。
  - `tests/test_fallback_llm.py` 18 项通过：降级、休息与恢复、首字超时、没有密钥时跳过、全部失败、中途断开、停车快速通道、`ToolManager.disable()`、提示词模式下工具参数为对象 / 空对象 / 字符串。
- 两份默认配置模板（中文、英文）加入 `fallback_llm`，都能通过 VTuber 自己的 `validate_config`。
- `voice/test_make_vtuber_conf.py` 3 项：生成的配置通过校验；只启用 robot-navigation；保留其他 MCP 条目；不读取令牌。
- `voice/test_voice_e2e.py` 12/12。用的是真实 `BasicMemoryAgent` + `fallback_llm`：
  - 无密钥的云端一级被跳过，不通的一级被跳过并进入休息，假的本地模型回答；
  - 问状态会调用查询；“去 1.0 0.5”在仿真网关上生成待采纳的提议，车保持锁停；
  - “快停车”在调用任何模型之前就锁停，网关显示由助手锁停；
  - 全部模型不通时用中文说明；喊“停下”照样锁停并说明是软件锁停。
- `install_voice.sh` 语法检查与暂存安装（`--root`）通过，环境文件权限为 600；服务单元已校验（只差暂存环境里还不存在的 venv Python）。
- 未做：真实 DeepSeek 与本地 `qwen2.5` 的实测、车上麦克风。

## 2026-10-31 网页第二轮完善

- 新增库 uPlot 1.6.32（`vendor/uplot.js` / `uplot.css`，MIT），无 `eval`，在 CSP 下运行。
- 遥控台布局：
  - 状态改为吸顶的紧凑状态条，可横向滑动的状态标签；
  - 下一步引导改为分段进度条；
  - 导航页地图占首屏大部分；
  - 锁停按钮放进底栏正中。
- 新功能：
  - 断线超过 1.5 s 显示红色横幅；
  - 地图上加固定大小的小车方向箭头，任何缩放都能找到车；
  - 手动页有“最近 60 秒”曲线（速度、上限虚线、最近障碍走右轴），状态屏有“最近 2 分钟”曲线；
  - 设置页加事件日志，每 3 s 刷新，动作名翻译成中文（人工清锁、车上启动、交还控制等）。
- 快捷键与手机特性：
  - 车上屏和电脑上，Esc / 空格 = 锁停；手动页按住方向键或 WASD 驾驶，松手或窗口失焦立即发零速；输入框里和对话框打开时不响应；
  - 持有控制权时请求屏幕常亮（Wake Lock），锁停和车上启动时手机振动。
- 内置浏览器实测（390 px，深浅色；状态屏 1280 px）：
  - 键盘驾驶 0.10 m/s 移动 0.15 m，松手归零；
  - 合成的 Esc 事件触发锁停并弹出提示；
  - 曲线有数据，日志为中文。
- 实测中发现并修正：
  - 手动页摇杆遮罩的 `z-index` 高于吸顶状态条，滚动时盖住状态条。改为让主内容自成层叠上下文（`isolation: isolate`）。
  - 启动用的静态加载动画被 Preact 首次渲染接管，之后残留在页面底部，状态屏因此多出 430 px 滚动。改为渲染前先清空容器。
  - 曲线刚打开数据少时被拉满全宽并画出数据点。改为固定时间窗口，不画点。
  - 在用户点过页面之前，键盘锁停会调用振动，被 Chrome 拦截并报错。改为先判断 `userActivation`。
  - 控制页加 `touch-action: manipulation`，防止双击误缩放，双指缩放保留。
- 回归：`operator_acceptance.py` 22/22，网关单元测试 17 项通过。

## 2026-10-31 网页重做（第三方库）

- 库：Preact + htm 3.1.1（单文件版）、Leaflet 1.9.4、nipplejs 0.10.2、Notyf 3.10.0、Lucide 图标 1.50.0。复制到 `web/vendor/`，许可证见 `vendor/LICENSES.md`；均无 `eval` / `new Function`，在网关 CSP（只允许本站脚本）下运行，控制台无报错。
- 网关只提供白名单里的文件，`vendor/` 缓存 1 天；`LICENSES.md` 和旧的 `lib.js` 返回 404。
- 内置浏览器（手机宽度，仿真 + 网关）验证：
  - 令牌登录；
  - 五步引导依次为申请控制 → 人工清锁 → 选目标 → 滑动 → 车上启动 → 导航中；
  - 地图点按后出现“设为目标？”确认条，确认后才设置目标；
  - 速度档位、1.00 m/s 二次确认（取消 / 确认）、锁停按钮（锁停并交还控制）；
  - 设置页（配对 / 设备 / 仿真 / 退出）；
  - 只读大屏：1280 px 两栏、深色模式，只有地图视图按钮。
- **测出并修正一个摇杆方向错误**：nipplejs 的“固定中心”模式在摇杆创建时记下中心坐标。手动标签页隐藏时创建（或之后上方布局变化），中心就是错的，“向上推”会变成后退。改为以手指落点为中心的“动态”模式。复测：任意落点上推 +0.10、下拉 −0.10、左 +0.30、右 −0.30，松手均立即为 0。
- 网关单元测试 17 项通过。

## 2026-10-31 实车检查脚本、录包话题、页面速度显示

- `ep_bench.py` 在仿真（网关 + Gazebo，`--allow-sim`）中跑通：连接、ToF、停车距离（0.10 m/s 滑行 0.02 m，0.30 m/s 滑行 0.08 m）、车轮方向问答；中途输入 `q` 会锁停、交还控制，并保留已完成的结果（退出码 1）。
- 修正：网关的“当前速度”在没人发指令时一直显示最后一条（例如 −0.10），现在超过 0.5 s 没有新指令就显示 0。`operator_acceptance.py` 22/22。
- 修正：录包话题去掉了 ESP32 时代的 8 路超声，加入 `/speed_limit` 和按 `TOF_LAYOUT` 生成的 `/range/tof_*`。`test_deploy.sh` 16/16。
- 网页摇杆：在内置浏览器中用真实指针拖动，摇杆收到按下 / 移动 / 抬起事件，状态进入“手动驾驶”，松手发出零速。持续按住的开动由接口验收覆盖。
- 底盘诊断新增陀螺仪原始值与姿态求导角速度（供 `ep_bench.py` 判断陀螺仪单位）；`base_acceptance.py` 24/24。


## 2026-10-31 EP ToF 限速、断线重连

- `tof.py` 单元测试 6 项（配置解析与写错即报错、远处 / 背离不限、按停车距离限速、无读数或过期只禁朝向该侧、侧向 ToF 不影响直行）；底盘单元测试共 19 项。
- `base_acceptance.py`（假 SDK）24/24：新增 `range/tof_rear` 发布、3 m 外允许 0.3 m/s 倒车、0.28 m 时倒车限到 0.09 m/s 并在页面显示原因、前进不受影响、无有效读数禁止倒车、布防时断线 → 锁定、重连后不清锁不能启动、清锁正常。
- `gateway_sim_acceptance.py` 9/9（未配置 ToF，行为不变）；`test_deploy.sh` 14/14。
- 未验证：真实 EP ToF 的“无目标”读数和实际停车距离。

## 2026-10-30 网页重写、速度可调、碰撞监控改为“接近”区

- 网关单元测试 17 项（新增速度上限：默认 0.10、范围 0.05–3.5、超过 0.5 须二次确认、只有控制者能改、摇杆随之缩放）。
- `base_acceptance.py`（假 SDK）16/16：新增 speed_limit 0.5 被遵守、超过上限被截到 3.5、网关静默 3 s 回到 0.10。
- `gateway_sim_acceptance.py` 9/9。
- Gazebo `sim_acceptance.py` 10/10：低速在方块前 0.36 m 停住、停下后可倒车 0.22 m、上限 1.0 m/s 冲向方块仍停在 0.40 m 外。
- `operator_acceptance.py`（仿真 + 网关）22/22：新增超过 0.5 m/s 须确认、0.30 m/s 遥控 2.5 s 走 0.73 m。
- 新网页（手机 375 px、深浅色）在内置浏览器实测：令牌登录 → 申请控制 → 清锁 → 点地图（障碍处被拒并显示原因）→ 滑动 → 车上启动 → 到达；速度档位、1.00 m/s 二次确认（取消 / 确认）；只读大屏无任何按钮。
- 部署工具包 `test_deploy.sh` 14/14；MCP 客户端测试全部通过。
- 未验证：真实 EP 上的速度、刹车距离与碰撞监控停车距离。


## 2026-10-27 EP 单主控改造（进行中）

- 删除 ESP32：`firmware/esp32/`、`bridge_node.py`、`protocol.py`、`link.py`、`odometry.py`、`fake_esp32.py`、`serial_acceptance.py`、`docs/protocol-v2.md`。
- 新增 `yachiyo_base/rm_base_node.py` + `rm_safety.py`：RoboMaster SDK 连接、LOCKED/IDLE/ARMED/RUNNING 状态机、`base/{clear,arm,stop,press_start}`、`/cmd_vel`（TwistStamped）→ `drive_speed`、`/odom`、`/imu/data`、`diagnostics(name=base)`。
- 网关：`bridge` 默认 `base`；新增 `pressStart`（仅 controller）；车上屏“车上启动”按钮；手机不能启动。
- Nav2：移除 8 路超声 `range_layer` 与碰撞监控 range 源（只用 `/scan`）；足迹改为 0.32×0.24 m 占位。
- SDK：官方 0.1.1.68 vendor 到 `ros2/third_party/robomaster-sdk`，`media.py` 替换为 stub（aarch64 无 `libmedia_codec.so`）；镜像内置，不依赖 pip 公网。
- 本地：`compileall` 通过；`pytest ros2/src/yachiyo_base/test ros2/src/yachiyo_operator/test` **28/28 通过**（新增 7 项状态机 + 2 项 pressStart）。
- **aarch64 镜像重建通过**（`yachiyo-robot:jazzy` 1.33 GB）；容器内 `import robomaster` + `from robomaster import robot` 通过（media stub 生效，不再找 `libmedia_codec.so`）。
- **无硬件验收 12/12 通过**（容器内，SDK 替身）：启动 LOCKED → clear→IDLE → arm→ARMED → press_start→RUNNING → 速度到“EP” → /odom vx=0.053 → 松手归零 → stop→LOCKED → 锁定后运动指令被丢弃。
- `check_debian.sh` 0 failure；唯一 WARN 是 LD19 未插和 `/odom` 无数据（EP 未接）。
- 运行栈节点：`/base`、`/ld19`、`/operator_gateway` 在线；网关页面含“车上启动”按钮。
- 修掉两个实测 bug：IMU 协方差按 4×4 写的导致节点启动崩溃；位置差分落在 20 Hz 空档导致 odom 速度为 0（改为 0.2 s 窗口）。
- 待验证：EP 实机 RNDIS 连接、Nav2 短距点到点、实体手机/屏幕、续航。

## 2026-10-27 Debian / 香橙派 5 Plus 部署适配

环境：Windows 开发机（Node v26.8.1，Python 3.13.7，Git Bash）＋ **实体香橙派 5 Plus**（Debian 12 bookworm，aarch64，内核 6.1.43-rockchip-rk3588，31 GiB RAM，10.168.1.113）。

### 静态与单元检查

| 检查 | 结果 |
| --- | --- |
| `bash -n` 全部部署脚本（含 `ros2/deploy/debian/*.sh`） | 通过 |
| `bash ros2/deploy/test_deploy.sh`（文件落位、重复安装保留 robot.env、录制保留策略） | 通过，0 failure |
| `node --test web/tests/*.test.mjs` | 74/74 通过（与适配前一致） |
| `python -m pytest ros2/src/yachiyo_base/test ros2/src/yachiyo_operator/test` | 29/29 通过 |
| Dockerfile `COPY` 源存在性、`FROM ros:jazzy-ros-base` | 通过（`test_deploy.sh`） |
| `ros:jazzy-ros-base` 官方 manifest 架构 | 含 `arm64`（Docker Hub registry 查询） |
| 21 个 `ros-jazzy-*` 包在 `noble/main/binary-arm64` | 21/21 存在（packages.ros.org 索引） |
| Ubuntu noble arm64 依赖包 | `python3-serial`、`iproute2`、`curl` 存在；`python3-colcon-common-extensions` 在 ROS 源中存在 |
| Dockerfile 依赖瘦身 | 不再安装 `navigation2`/`nav2-bringup`/`slam_toolbox` 元包，避免 Gazebo/RViz/Qt 依赖；镜像 1.31 GB |
| `setup.py build`（4 个 ROS 包） | 4/4 通过 |
| `xacro sim:=false lidar:=true` | 通过，17 links / 16 joints / 0 gz-sim 插件 |
| `nav2_params.yaml` 等 5 个 YAML | 5/5 可解析 |
| `compileall` 全部 ROS Python 源 | 通过 |
| `hadolint` Dockerfile | 0 告警（DL3008 已按镜像滚动策略忽略） |
| `shellcheck -x` 新增部署脚本 | 0 告警 |
| 其余 Python 单测 | `test_nav_mcp` 23、`test_nav_capabilities` 8、`test_nav_stdio` 5、`test_configure_nav_mcp` 10、`test_m10_client` 42（1 项 POSIX 权限跳过）全部通过 |

### 实体香橙派执行结果

| 检查 | 结果 |
| --- | --- |
| `install_debian.sh --user orangepi --no-build` | 通过；udev、`/etc/yachiyo/robot.env`、两个 systemd 服务落位并 enable |
| `docker build -f ros2/deploy/debian/Dockerfile .` | **通过**；arm64 镜像 `yachiyo-robot:jazzy` 1.31 GB |
| `ros:jazzy-ros-base` 基础镜像拉取 | 通过（896 MB，经 `docker.1panel.live` 镜像源；直连 Docker Hub 被 DNS/网络阻断） |
| apt 源 | `packages.ros.org` 走 HTTP、`ports.ubuntu.com` arm64 均可用 |
| `/opt/yachiyo/check_debian.sh` | **0 failure**；仅 `/dev/esp32`、`/dev/ld19` 未插入的 WARN |
| systemd | `yachiyo-robot`、`yachiyo-bag` 均 active 且 enabled |
| ROS 节点 | 21 个在线（Nav2 各服务器、EKF、esp32_bridge、ld19、operator_gateway、rosbag2_recorder 等） |
| `/operator_lock` | `data: true`（10 Hz 心跳存在） |
| 操作网关 HTTP | `GET /` = 200；`/api/capabilities` 返回 `mode=hardware`、`role=controller` |
| 令牌 | `access.json`、`assistant.token` 权限 600，位于 Docker 卷 |
| rosbag2 | `yachiyo-bag` 运行并创建 `~/bags/run-20261027-020110` |
| 假 ESP32（pty）串口链路 | 桥接打开 `/dev/fake-esp32`，`/odom` 正常发布；协议 v2 状态帧/命令往返正常 |
| 网关控制流程 | 租约 → `clearFaults` = IDLE → `startManual` = ARMED → 模拟车上按钮 = RUNNING → 模拟拔插 = 新会话 LOCKED（sessions 1→2） |
| 官方 `serial_acceptance.py`（容器内） | **14/14 通过**：驱动到轮子 39 帧/313 ticks、页面位移 0.15 m、超速限到 100 mm/s、拔插后保持锁定 |
| 恢复真车配置后 | `ESP32_PORT=/dev/esp32`、`NAV=true`，两个服务重启 active，`check_debian.sh` 仍 0 failure |
| 整机重启 | `systemctl reboot` 后 **25 s SSH 恢复**；`yachiyo-robot`/`yachiyo-bag` 自动 active；约 1 min 后 `check_debian.sh` 0 failure。首次在容器刚起 1 s 时检查会误报网页/心跳，已在脚本中加入最多 60 s 等待 |
| 完整 Nav2 栈（`NAV=true` + 假 ESP32） | `controller_server` / `planner_server` / `bt_navigator` 均 **active [3]**；`/odometry/filtered`、`/range/*` 正常发布；说明有里程计后 Nav2 能真正激活 |
| 真实浏览器 E2E（Playwright/Chromium） | 打开页面、令牌配对、申请控制、锁停、`display.html` 全部正常；无 pageerror / console 错误 |
| 6 位手机配对 UI | 车上屏开放配对 → 手机（移动视口）提交 6 位码 → 车上屏允许 → 手机进入实车页面并显示锁停；无 pageerror。实体手机/触摸屏未测 |

### A2 Gazebo 仿真尝试（部分通过，板子失联）

- 在板上构建了独立的 `yachiyo-sim:jazzy`（3.42 GB，含 `ros-jazzy-ros-gz`），未改动真车镜像。
- Ogre2 在 `/dev/dri` + `LIBGL_ALWAYS_SOFTWARE=1` 下崩溃；改为不传 `/dev/dri`、纯 software/llvmpipe + `--headless-rendering` 后 Gazebo 可运行，Nav2 全部 active。
- `sim_acceptance.py` 必须用 `operator:=false`（测试自己发锁心跳）；用 `operator:=true` 时网关默认 LOCKED，会锁住遥控/Nav2（首轮 5/8 即此原因）。
- `operator:=false` 重跑已通过 **6/8**：传感器、遥控 0.22 m、松手停车、锁停优先、无心跳停车、Nav2 到位（status=4，误差 0.10 m，23 s）。在碰撞监控测试阶段 SSH 断开，板子随后完全失联（约 5 分钟未恢复）。
- 结论：**A2 未完成**；最后的碰撞监控/外廓速度两项未取得输出。该板在软件渲染 Gazebo 下高负载失联，不适合跑仿真；应在 PC/WSL 上跑 A2。板子需人工断电重启（机器人服务已 enable，恢复后会自动拉起；sim 容器是 `--rm`，不会自启）。
- PC/WSL 完整跑法与期望的 8/8、20/20 见 [a2-pc-simulation.md](a2-pc-simulation.md)。

### 固件与助手

| 检查 | 结果 |
| --- | --- |
| `firmware/esp32/tests/check_vectors.py`（板上） | **6/6 通过**（协议 v2 独立向量） |
| `firmware/esp32/tests/run_native.py`（板上 g++ 12.2） | **32 组原生 assert 通过**（C++11 `-Werror -pedantic`） |
| PlatformIO `esp32s3` 编译 | **通过**（Windows，PlatformIO 6.2.0，`espressif32@6.9.0`）：`firmware.bin` 生成，1:03，RAM 5.8%（18896 B）、Flash 7.9%（265205 B）。板上因 xtensa toolchain 镜像 404/断连未能下载，属网络问题 |
| `tools/configure_nav_mcp.py` | 修复 venv `bin/python` 被 `resolve()` 成系统解释器的问题；生成配置指向 venv，10 项单测通过 |
| 真实 MCP stdio（板上） | 通过：列出三工具，`get_navigation_state` 返回 `hardwareEnabled: true`、`state: LOCKED` |

**未验证**：实体 ESP32/LD19 串口（板子上未插入）、电机、真实导航、手机配对 UI、断电重启自动恢复、2 小时续航。重启测试未执行，以免中断板上其它服务。

**测试备注**：用 `ros2 service call` 逐条调用桥接服务时，`ros2` 客户端进程的启动抖动曾让假 ESP32 的 250 ms 看门狗超时锁定；改用操作网关的常驻控制流程后状态机全部通过。这说明超时保护本身有效，也说明车上应由网关而不是临时 CLI 来驱动。

**同步修复的 bug**：`serial_acceptance.py` 首轮 12/14，两项失败的原因是 `nav:=false` 手动模式下 `twist_mux` 仍把输出发到 `cmd_vel_muxed`，而碰撞监控节点只在 Nav2 启动时才存在，桥接订阅的 `/cmd_vel` 收不到遥控。`robot.launch.py` 已改为按 `nav` 选择输出话题：完整栈 `cmd_vel_muxed`，手动模式直接 `cmd_vel`。修复后 14/14。

**本轮修复的跨平台问题**：Windows `core.autocrlf=true` 检出的 `record_bag.sh` 带 CRLF，COPY 进镜像后 shebang 变成 `bash\r`，容器以 127 退出。已新增 `.gitattributes`（`*.sh`/`*.service`/`*.env`/`Dockerfile` 强制 LF）并把相关脚本转为 LF。

**瘦身**：`nav2_bringup`/`navigation2` 元包和 `slam_toolbox` 会拉入 Gazebo、RViz、Qt、ffmpeg 等 2–3 GB 依赖；真车镜像改为逐个安装 Nav2 服务器后，apt 包数量和构建时间大幅下降。

> 更早的记录（Node 仿真服务、Android、双主控 M10 节点）随相关代码于 2026-10-30 删除，需要时查 git 历史。
