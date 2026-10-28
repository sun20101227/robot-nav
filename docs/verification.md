# 本轮验证记录

> **阅读顺序**：只有「2026-10-27 EP 单主控改造」及之后的章节描述当前代码。其后的 Debian 部署章节里出现的
> `esp32_bridge`、`/dev/esp32`、串口协议 v2、14/14 串口验收等条目属于 **已删除的 ESP32 一代**，保留仅为历史记录，
> 不代表当前仓库存在这些组件。当前底盘是 RoboMaster EP（`robomaster_base`）。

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

**同步修复的 bug**：`serial_acceptance.py` 首轮 12/14，两项失败的原因是 `nav:=false` 手动模式下 `twist_mux` 仍把输出发到 `cmd_vel_muxed`，而碰撞监控节点只在 Nav2 启动时才存在，桥接订阅的 `/cmd_vel` 收不到遥控。当时 `robot.launch.py` 改为按 `nav` 选择输出话题。**该做法已被取代（2026-10-28）**：手动模式现在单独启动 `collision_monitor` + lifecycle manager，输出恒为 `cmd_vel_muxed`，手动与导航共用同一条速度链。

**本轮修复的跨平台问题**：Windows `core.autocrlf=true` 检出的 `record_bag.sh` 带 CRLF，COPY 进镜像后 shebang 变成 `bash\r`，容器以 127 退出。已新增 `.gitattributes`（`*.sh`/`*.service`/`*.env`/`Dockerfile` 强制 LF）并把相关脚本转为 LF。

**瘦身**：`nav2_bringup`/`navigation2` 元包和 `slam_toolbox` 会拉入 Gazebo、RViz、Qt、ffmpeg 等 2–3 GB 依赖；真车镜像改为逐个安装 Nav2 服务器后，apt 包数量和构建时间大幅下降。

## 2026-10-16 助手接入复核（项目迁至 C:\Users\ronfu\Desktop\机器人）

环境：Windows，Node v22.23.1，Python 3.11（`py -3.11`；本机 `python` 为应用商店占位符），Java 21，无 C++ 编译器。

| 检查 | 结果 |
| --- | --- |
| Node 全量 `node --test tests/*.test.mjs` | 74/74 通过（修复前73，跨语言测试因调用 `python` 占位符失败；现 Windows 优先 `py -3`，可用 `PYTHON` 覆盖） |
| `tools/test_nav_mcp.py` | 21/21 通过 |
| `tools/test_nav_stdio.py`（mcp 1.30.0） | 5/5 通过；此前4项因缺SDK跳过 |
| `tools/test_nav_capabilities.py` | 7/7 通过 |
| `tools/test_configure_nav_mcp.py` | 7通过，1项符号链接测试在本机跳过 |
| `tools/run-live-nav-tests.mjs`（新增） | `test_nav_live.py` 通过：真实 stdio MCP→HTTP→提案→合成控制者清锁/采纳/启动→助手停车→LOCKED且租约/提案清空；`test_vtuber_nav.py` 通过：上游 ServerRegistry→ToolAdapter→ToolExecutor 调用三工具，`start_navigation` 被拒 |
| `nodes/test_m10_client.py` | 42项，41通过，1项POSIX权限跳过 |
| 协议黄金向量 | 3/3 通过 |
| Kotlin `tools/test-core.ps1` | 325＋155 全部通过（修复：Java 在 en-US 系统代码页下无法解析含中文的绝对类路径，改用项目根相对路径） |
| C++ 原生测试 | NOT RUN，本机无 g++/clang++/cl |

处理事项：

- 原 `.tools/nav-mcp-venv` 指向不存在的 `C:\Users\Administrator` Python 且仅含 pip（上次安装未完成）；已改名为 `nav-mcp-venv.stale-20261015` 保留，用 Python 3.11 重建并安装 mcp 1.30.0、loguru 0.7.3，锁定于 `requirements-nav-mcp.lock.txt`。
- 暂停时审查候选复核：①助手停车共用限流——代码已豁免停车请求，HTTP回归覆盖；②同步规划阻塞——实测默认地图约47ms，配置上限地图最坏约300ms，规划时车辆不在 RUNNING，最坏结果为保守锁停，记录为已知限制；③卡顿日志不可达——属实，`check()` 先锁停而未记日志，`tick()` 分支为死代码。已先写失败断言，再将日志移入 `check()` 并删除死分支。
- `.claude/launch.json` robot-nav 三项及 VTuber `mcp_servers.json` 中 `D:\Desktop\机器人` 路径改为当前位置；fixture 改用 PATH 中的 node。
- 浏览器界面端到端（通过）：首次尝试时面板隐藏，页面按设计拒绝续租，未伪造可见性；面板可见后在 `robot-nav-assistant-test`（8767，临时数据、fixture 合成控制凭据，338px 窄视口）实际操作：配对→显示 VTuber 目标提案→申请控制→人工清锁（启动仍禁用）→采纳并规划→READY 且未自动启动→手动启动→RUNNING→助手经 nav_client 软件锁停→界面显示锁停及“助手请求软件锁停；不是实体急停”、租约撤销、启动禁用，新提案在无租约时不可采纳。无横向溢出，控制台无错误。
- Open-LLM-VTuber 导航专用配置：生成 `conf.robot-nav.yaml`（基于中文模板，仅 `use_mcpp: True`、`mcp_enabled_servers: ["robot-navigation"]`），用上游 `validate_config` 校验通过；LLM 仍为模板默认 `ollama_llm`，本机未安装 Ollama，未启动 VTuber 服务或任何模型调用。

## 2026-10-14 双主控＋8节点增量验收

- Node全量59项通过：含原42项、14项双控/权限/锁存测试、1项启动真实回环HTTP并依次连接8个Python客户端的跨语言测试，以及2项部署自检测试。跨语言测试使用明确的测试采样器，不代表8块实体M10在线。
- Python客户端42项测试：41通过，1项仅POSIX文件权限检查在Windows跳过。报告现在先取得view的bootId，再上报；旧服务启动代号报告拒绝，读取失败不发缓存报告。
- 修复并测试：服务重启保存活动故障原因、损坏配置明确警告且禁止清锁/启动、节点禁用再启用保留反重放序号、pause不能掩盖已发生的导航循环卡顿、20ms导航调度兼容50ms最小配置超时。
- 双控服务8766真实启动，未配对界面正常显示，控制按钮禁用；1280px/375px下未见页面横向溢出，控制台无错误。
- **未完成已配对浏览器操作验收**：向页面填入本机配对凭据被应用权限分类器拒绝，未通过脚本注入、改接口或关闭认证绕过。需要用户自行配对后继续操作验收。
- 配对后控制流程由HTTP集成测试覆盖，不应将它写成浏览器端到端验证。TLS证书部署、树莓派/香橙派和8块M10实机、Tk显示、真实相机/传感器/电机均未测试。
- M10节点会话替换最多保留64个退役session，超过后需停止服务并维护重启；这是当前有界防重放设计的可用性限制，不能用于无限运行保证。辅助故障不授予运动许可。

下文为上一轮单机原型记录，不自动等于新增网络功能验证。

记录日期：2026-10-13。本报告只记录真实执行结果，不将源码、计划或模拟数据视为硬件验证。本轮开发与集成窗口从约12:35持续至15:35以后（UTC+08），已超过三小时。

## 1. 已实际执行

| 检查 | 结果 | 说明 |
| --- | --- | --- |
| Web核心与服务自动测试 | 42/42通过 | Node.js v26.8.1；几何、A*、运动状态机、锁存、配置持久化、并发版本、HTTP边界、凭据与模拟云端接口 |
| Web服务启动 | 通过 | 本机127.0.0.1:8765，未向局域网开放 |
| 浏览器选点与A*规划 | 通过 | 默认6×5m地图，目标(5,4)，显示绕过已知障碍路径 |
| 浏览器模拟运动与暂停 | 通过 | 实际观察位置改变和暂停后停止；无硬件连接 |
| 浏览器卡顿保护 | 通过 | 后续运行触发>0.2s真实帧间隔，保持原位置并锁停；未放宽阈值使演示强行继续 |
| 地图编辑及标记表单 | 通过 | 矩形障碍添加、越界拒绝、放弃草稿；新增标签保存并重启服务后仍保留，测试数据随后从表单删除 |
| 故障解除与清锁 | 通过 | 注入定位失效锁停，未解除时不能清锁；解除后仍锁停，人工清锁后仍未启动 |
| 刷新后故障锁存 | 通过 | 定位故障跨页面刷新保留；重新解除和人工清锁后删除锁存 |
| 非法速度输入 | 通过 | 输入0.2m/s被拒绝，错误字段标注且保留草稿 |
| 配置持久化 | 通过 | 0.09m/s保存为revision1，刷新后仍为0.09，状态未恢复运行 |
| 375px窄屏布局 | 通过当前页面检查 | 根节点无横向溢出；不是所有设备的兼容性认证 |
| 浏览器控制台 | 无未解释的运行时错误 | 对话禁用测试故意触发一次HTTP409并显示可理解错误；不是网络回归 |
| Python协议黄金向量 | 3/3通过 | STOP、ARM_REQUEST、VELOCITY，仅独立Python编码向量 |
| C++原生测试 | NOT RUN | 本机未找到可执行的g++/clang++/MSVC；退出码2，不能算通过 |
| Android APK构建 | NOT RUN | JDK17/Android SDK/Gradle工具链不完整；本轮没有安装或真机验证 |
| Kotlin检查 | 325项核心＋155项配置检查全部通过 | 17:24暂停并行写入后重跑最新源码；官方Maven依赖、本机Java8；修复中的JsonParser未解析错误已不存在 |

## 2. 自动测试内容

- 完整配置的默认值、深拷贝、未知字段、错误类型、非有限数、地图限制、无凭据HTTP(S)链接。
- 自交、多边形折返、边界穿越、薄障碍、整车外廓、净空相切拒绝和斜角穿越。
- A*已知障碍绕行、无路拒绝、路径每段连续净空与到达后停止。
- 不经规划不能启动、人工暂停、五类故障、原因解除不清锁、清锁后重新规划。
- 无效dt和过大更新间隔锁停，调用方修改快照不改变运行状态。
- 配置保存重启持久化、多窗口版本冲突、坏文件保留与备份、非法配置不覆盖。
- Host/Origin与跨站请求拒绝、JSON类型/大小限制、路径限制及安全响应头。
- 云端对话默认禁用/无凭据不请求、仅文本合同、日志不记录消息或密钥、网页凭据仅存内存。
- 刷新恢复活动故障及锁停、存储损坏不当作健康状态。
- 导入不能把停车距离降到0.5m以下、五路时隙超限、续航低于2h、预算上限高于1000元。

云端测试使用模拟HTTP响应，没有真实OpenAI付费调用，不能宣称某模型账户或联网对话已验证。

## 3. 已发现并处理的集成问题

- Node26的fetch会忽略测试中伪造的Host；已使用原始HTTP客户端验证服务器拒绝，而非降低预期状态码。
- 初版只显示三条合成测距，已改五条并使轮询时序校验按五路核算；这些仍是几何合成值，不是声学传感器仿真。
- 初版允许导入更小停车距离、更短续航或更高预算；已在共享校验及服务/API边界收紧。
- 初版刷新会丢失故障状态；新增可测试锁存模块，存储失败禁止启动。
- 初版相机/提供方枚举错误地生成文本输入；改为明确下拉选项。
- 增加网页临时凭据设置，避免要求用户编辑文件；密钥不持久化。
- Android网页引用的WebConfigCodec缺文件；总控补齐严格schema边界源码，并实际通过其编译和20项专项校验；Android界面与SharedPreferences仍未设备验证。
- 独立审查发现对话历史条数和单条长度与服务端不一致；已统一最多12条、助手回复20000字范围，并按UTF-8体积移除最旧完整历史消息，新增回归通过。
- Android损坏配置原先无法从网页有效保存恢复；已增加显式保存时备份坏值并重新生成revision的源码路径，尚未设备验证。
- 新增30轮确定性随机目标/速度仿真，检查每步连续净空、前进-only与外廓速度上界；均到达或明确拒绝不可达目标。

### 最后收尾复核

- Android TTS成功仅表示排队与引擎声称本地能力，`offlineVerified=false`；未作断网播放验收。
- Android导出按钮不会被后续状态刷新重新启用。
- 运行中提交空白目标坐标实测立即锁停并撤销旧路径；纹理模式改用同源CSS而非被CSP禁止的内联样式，控制台无错误。
- 载入/保存期间的新表单编辑由版本序号保留；地图尺寸输入纳入编辑序号。
- Android配置已改为私有文件原子替换，仍未完成设备断电耐久性与原子移动兼容验证。

## 4. 未验证或未实现的真实能力

| 能力 | 状态 |
| --- | --- |
| 摄像头权限、UVC/Camera2取流 | 未接入真实设备 |
| AprilTag图像检测与真实坐标定位 | 未接通；只有地图/标签参数与可信度设计 |
| Android USB串口设备驱动 | 未接入；协议编解码不等于传输 |
| 电机驱动/编码器闭环 | 无已审查真实HAL，不启用GPIO输出 |
| 实体急停/碰撞触边/电池保护 | 未接线、未实测 |
| 满载停止位移、转弯扫掠及抗风稳定性 | 未实测 |
| Android离线中文TTS | 源码接口存在，设备语音包/音频未验证 |
| 独立本地TTS模型 | 未打包；许可、ABI、内存与功耗待核验 |
| 云端ChatGPT真实响应 | 未调用付费服务，只做模拟接口测试 |
| 两小时整机续航与≤1000元采购 | 未闭合；预算与能量仅算例 |

## 5. 复现命令

从项目根目录执行：

```bash
node --test web/tests/*.test.mjs
```

```bash
node web/server.mjs
```

```bash
python firmware/esp32/tests/check_vectors.py
```

各测试结果只适用于对应代码版本及执行环境。修改配置、算法或硬件后必须重新验证；本报告不构成安全认证或公开场地运行许可。
