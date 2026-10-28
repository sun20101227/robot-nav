# Android 离线原型：SIMULATION · 仅仿真（历史）

> 2026-10-27 起主控改为 Debian 12/13，本文 Android 内容仅作历史/备选记录；真车栈见 [Debian 部署说明](debian-orangepi5plus.md)。

## 2026-10-13 网页集成更新

新增 `OfflineWebActivity.kt`，从原生界面打开共享 `web/public` 本地网页资源；Gradle assets同时包含config与web/public。固定HTTPS本地origin、资源白名单、不声明INTERNET权限，不允许任意远程页面、文件访问或USB/电机接口。`RobotNative`提供严格配置校验、私有文件原子替换与版本CAS保存和条件可用的系统离线TTS；DOM存储仅用于该可信页面故障锁存，退出页面销毁JS上下文，返回不恢复运动。文件选择/下载当前禁用，桌面网页版支持导入导出；Android页面会明确提示限制。

Kotlin核心与共享配置校验在本机已实际通过325项检查，**不包含Android Activity运行测试**。APK尚未构建、未安装，设备WebView、本地中文语音、Android存储故障恢复路径均待真机验证。损坏配置通过显式保存安全默认草稿备份旧值并恢复，不静默覆盖。

以下章节主要说明保留的原生仿真页面；网页操作见[使用指南](user-guide.md)，最新测试见[验证记录](verification.md)。

> **本模块只是软件仿真，不是真实机器人导航，也不是硬件安全系统。**
> 页面和地图持续显示 **SIMULATION / 仅仿真**。不连接 USB、不发送电机命令、不采集相机、不访问网络、不使用真实定位、不启用前台服务。`actual simulated speed` 是已接受的模拟位姿变化除以仿真步长，不是电机反馈或实测车速。

## 1. 模块与父工程约定

- Android 12+：`minSdk = 31`；`compileSdk = 34`；`targetSdk = 34`。
- `namespace` / `applicationId`：`cn.robotnav.prototype`。
- Java/JVM target 17；父工程提供 **Kotlin 1.9.24、AGP 8.5.2** 的插件版本及仓库，不在子模块重复设置插件版本。AGP 8.5.2 对应的 Gradle/JDK 环境由父工程统一准备。
- 父工程包含 `:android-app` 和 `:nav-core`；本模块仅 `implementation(project(":nav-core"))`，没有 Compose、AppCompat 或第三方 Android UI/相机/native 依赖。
- [Android 构建文件](../android-app/build.gradle.kts) 将 `../config` 加入 `main.assets.srcDirs`。入口通过 `assets.open("demo-map.json")` 调用 `MapCodec.decode`，**不复制、不在代码里伪造回退地图**。
- [Manifest](../android-app/src/main/AndroidManifest.xml) 不声明网络、相机、位置、前台服务权限；不声明 USB host feature、USB 设备发现 intent/filter、相机 feature 或 Service。USB host 通信本身并不依赖普通 Manifest 权限，因此“无 USB 命令”的保证来自代码完全没有 USB/串口访问及电机发送路径，不只来自权限表。

本模块直接使用 `cn.robotnav.core` 的 `Vec2`、`Pose2`、`MapData`、`MapCodec`、`GridMap`、`AStarPlanner`、`PathFollower`、`wrapAngle`。地图标签及标定字段可由核心解码，但 Android 原型**不进行标签识别、不读取真实相机、不根据标签定位**。

默认输入由父工程 [demo-map.json](../config/demo-map.json) 提供：6 m × 5 m 边界，矩形障碍 `x=2.7..3.3, y=1.5..3.0`；车辆半径 0.35 m、安全余量 0.10 m；默认初始模拟位姿固定为 `(1.0 m, 1.0 m, 0 rad)`。应用要求 `simulationOnly=true`，验证有限数值、基本几何/车辆参数及初始点安全性。加载/解码失败显示 **NO MAP / 地图故障**、明确故障原因并禁止运行；修复资源后重新启动，不在原位置默默换一张地图。

## 2. 文件职责

| 文件 | 职责 |
| --- | --- |
| [MainActivity.kt](../android-app/src/main/java/cn/robotnav/prototype/MainActivity.kt) | 系统 `Activity`、程序化布局、按钮、Handler UI tick、生命周期停机；不恢复 RUNNING 状态。 |
| [SimulationMapView.kt](../android-app/src/main/java/cn/robotnav/prototype/SimulationMapView.kt) | 自定义 `View` + `Canvas`；世界坐标 y 向上；触摸或鼠标左键选目标；绘制边界、已知障碍、车辆、安全圈、朝向箭头、路径、目标。不是相机画面。 |
| [SimulationController.kt](../android-app/src/main/java/cn/robotnav/prototype/SimulationController.kt) | 显式状态、暂停锁存、离线规划/跟踪、模拟位姿积分、故障注入与 RESET。类内没有硬件输出接口。 |

横屏采用地图/控制面板并排，竖屏上下排列；控制面板可滚动。大字仿真提示始终位于顶栏，地图另有仿真水印。状态面板显示 map id、vehicle x/y、heading、path 点数、target、状态、暂停锁存、模拟定位状态、注入障碍状态、**actual simulated speed（m/s）**与模拟角速度（rad/s）。

## 3. 操作与停机顺序

1. 确认顶栏 **SIMULATION · 仅仿真**，地图加载成功。
2. 鼠标左键点击或触摸地图选择目标。点击边界外、障碍物内或安全膨胀区内的目标不会规划。运行中重新选点会先停止、清除旧路径；不会直接改动行进目标后继续运行。
3. 点击 **规划**。`AStarPlanner` 成功后进入 `READY`，仍不移动。规划失败保持停止并显示原因；执行前复核路径点、连接段、终点误差。
4. 点击 **开始** 才释放暂停锁存并安排第一个 tick。**暂停**立即清除 tick 并将模拟线速度/角速度归零，必须再次点击开始。
5. 点击 **模拟定位失效** 或 **模拟未知障碍** 是手工注入，不是传感器检测。未知障碍按钮直接代表“已确认的未知障碍”：**先 STOP LOCK**、清掉旧路径、速度归零、暂停锁存。不能靠重新选点、规划、前后台切换绕开闭锁。
6. 点击 **清故障 / RESET（不启动）** 才清除模拟故障输入和闭锁；仍然停止、旧路径作废。保留目标，须**重新规划 → 显式开始**。没有“障碍消失后自动续跑”逻辑，也没有自动倒计时恢复。RESET 只是模拟条件清除，绝不代表真实区域已安全。
7. 距离目标 ≤ 0.08 m 即暂停并归零，不自动启动下一段。

### 状态转换

| 来源/事件 | 结果 | 是否自动移动 |
| --- | --- | --- |
| 地图加载失败 | `NO_MAP`，运行/规划/RESET 禁用 | 否 |
| 成功加载 / 选择新目标 | `IDLE`，暂停锁存 | 否 |
| 规划成功 | `READY`，暂停锁存 | 否 |
| READY/PAUSED + 用户开始且安全条件满足 | `RUNNING` | 仅模拟 |
| 用户暂停 / 到达目标 / Activity 离开前台 | `PAUSED`，速度归零、暂停锁存 | 否 |
| 定位失效 / 已确认未知障碍 / 超时 / 安全步失败 / 执行异常 | `FAULT_LOCKED`，路径作废、暂停锁存 | 否 |
| FAULT_LOCKED + 用户 RESET | `IDLE`，清模拟故障、路径仍空 | 否，须规划和开始 |
| 返回前台 | 保持暂停或故障闭锁 | **不自启** |

`onPause`、`onStop`、`onDestroy` 都清空本 Activity 的 Handler 回调并锁存暂停，模拟速度立即归零。`onResume` 也先清循环，只恢复界面，不安排 tick。旋转、Activity 重建或进程重建从初始模拟位姿开始，既不保存也不恢复运行授权；这不是后台导航或前台服务。

为避免旋转或进程重建成为 RESET 的旁路，**仅模拟故障锁存**及其注入条件写入本地 `SharedPreferences`，重建后恢复 `STOP LOCK`；不保存路径、目标、速度或 RUNNING 授权。只有显式 RESET 会删除该锁存。同步落盘仅在已经停止之后进行；写入失败时当前会话保持闭锁，不能宣称存储故障/断电情况下仍具硬件级持久安全性。清除应用数据/卸载会删除该软件记录，故它不是防篡改硬件安全锁。

## 4. 仿真时间与运动边界

- 在主线程通过 `SystemClock.elapsedRealtime()` 计算相邻 tick 的单调时间差，约每 33 ms 请求更新。
- 单次积分 `dt ≤ 0.05 s`；落后时间不积累、不补算。若相邻 UI tick **超过 200 ms**，先进入 `STOP LOCK`，不应用一个大的位置跳跃；必须 RESET、重规划、显式开始。
- 这是软件事件循环：UI 线程真的阻塞时，应用无法在阻塞期间执行停机代码；下一次获得调度时会在积分之前拒绝过期 tick。**不是实时硬件 watchdog**，不得拿 200 ms 判据作物理停车时延保证。
- `PathFollower.update` 输出仅作为内存中的参考值。线速度限制在 `[0, maxSpeedMps]`，角速度限制在 `±maxYawRateRadps`，加速限制为 `maxAccelMps2`，减速立即接受更低请求，以尊重核心的“先停后转”语义；暂停/故障为离散软件归零，不模拟物理制动过程。
- 使用显式前向 Euler 积分：`x += v*cos(yaw)*dt`、`y += v*sin(yaw)*dt`、`yaw = wrapAngle(yaw + omega*dt)`。允许 `v=0` 的原地转向，**仅为仿真运动学选择，未宣称真实底盘具备能力**。
- 接受每一步之前必须 `GridMap.isPointFree(next)` 且 `isSegmentFree(current,next)`。失败时不提交该步，闭锁、归零、路径作废。车辆采用圆模型，依赖核心以 `radiusM + safetyMarginM` 膨胀边界及障碍；不是车体精确扫掠或真实避障证明。
- `actual simulated speed = distance(acceptedPose, previousPose) / cappedDt`。它是接受的模拟位移速度，不是 follower 的请求值，也不是按实际墙钟区间测得的硬件速度。发生时间截断时仿真有意变慢而非追赶。

## 5. native camera 接口：仅文档占位，全部待实现

**当前不存在 Camera2/CameraX、JNI、C/C++、NDK、`.so`、OpenCV、AprilTag 或 USB/UVC 库集成；没有摄像头权限、预览或 frame 回调。** 以下只是未来接口设计示意，不是本模块已实现的可用 API，不应复制后宣称可采集/可导航：

```kotlin
// DOCUMENTATION PLACEHOLDER ONLY — not compiled, not implemented, not a library binding.
interface PendingNativeCameraGateway {
    // 后续须明确线程、单调时间戳、frame buffer 所有权、标定一致性及关闭语义。
    fun open(request: PendingCameraRequest, onFrame: (PendingFrame) -> Unit)
    fun close()
}
// PendingCameraRequest / PendingFrame 同样尚未定义或实现。
```

真实硬件启用前至少以下关口均为 **PENDING / 未通过**：

| 关口 | 当前状态 |
| --- | --- |
| 摄像头选择、权限、Camera2/UVC 能力验证、生命周期释放、帧格式/时间戳与背压 | PENDING；无任何实现或设备验证 |
| native ABI/JNI 边界、内存所有权、线程关闭、NDK 构建 | PENDING；未引入 native 库 |
| 相机内参/畸变、相机-车体外参、坐标轴及 map/calibration id 一致性 | PENDING |
| 标签尺寸/布局、检测质量、真实定位误差、失效检测与恢复授权 | PENDING |
| 未知障碍的真实检测、确认、覆盖盲区、持久闭锁与人工复位准则 | PENDING；当前仅按钮注入 |
| USB/串口协议、设备身份、授权、命令限速、校验/序号/ACK、断连安全、独立 watchdog | PENDING；当前没有发送路径 |
| 底盘运动学、可否原地转向、制动距离、实际速度回读、急停和失电安全 | PENDING |
| 后台/断电/重启故障注入、封闭场地验收、独立安全审核 | PENDING |

不能仅将 `simulationOnly` 改为 false、添加一个“真实模式”开关或实现相机回调就启用硬件。当前应用会拒绝 `simulationOnly=false`；真实模式需要独立设计、验证与明确授权。

## 6. 待执行的构建与手工验收

这次交付只编写/静态复核源文件，**未声称 APK 已生成、已安装、Android 编译通过或仪器/设备测试通过**。检查时环境变量 `JAVA_HOME`、`ANDROID_HOME`、`ANDROID_SDK_ROOT` 未设置，常见 `%LOCALAPPDATA%/Android/Sdk` 路径不存在，PATH 只找到 Java 8 启动器而未找到 `javac`、`kotlinc` 或 `gradle`。这并不能证明其他目录不存在 SDK/JDK。没有下载、安装或更改本机环境。

由父工程完成所需 JDK 17、SDK 34 和 Gradle 配置后，可以从仓库根执行（前提是父工程已提供 wrapper）：

```powershell
.\gradlew.bat :android-app:assembleDebug
```

设备/模拟器必须 Android 12/API 31 或以上。以下清单是**待执行**，不是测试结果：

- [ ] 首屏/横竖屏都清楚显示 SIMULATION；不存在真实相机画面/网络/USB权限请求。
- [ ] 合法目标规划并显式开始；车辆、朝向、路径、目标及实际模拟速度随接受步更新。
- [ ] 无效目标/不可达路径不运行；缺失、无效或 `simulationOnly=false` 地图显示故障且不回退。
- [ ] 暂停立即显示 0；恢复必须点击开始；到目标 ≤ 0.08 m 停止。
- [ ] 未知障碍注入立即 STOP LOCK；等待、改目标、切后台、旋转、进程重建都不能解除；RESET 后依然停止，须重规划、开始。
- [ ] 定位失效同样闭锁；RESET 只恢复模拟状态。
- [ ] Home、任务切换、锁屏触发离前台后循环停止；返回不动；旋转/进程重建不恢复 RUNNING。
- [ ] 模拟 UI 调度延迟 > 200 ms 后闭锁，不产生补算位置跳跃；碰撞步不被应用。

## 7. 核心 API 集成关注点

1. `MapCodec.decode` 必须接受父工程 JSON schema；Android 不自定义第二套 schema，也不制造 `TagDefinition` 实例。
2. `GridMap` 必须提供膨胀后的 `isPointFree` / `isSegmentFree`；若只验证中心点，Android 的圆形车体与安全余量假设不成立。
3. `AStarPlanner.plan` 应返回世界米制路径且末点在指定目标 0.08 m 内；Android 会拒绝不满足此条件的成功路径，避免“沿半条路径永远跑不到目标”。
4. `PathFollower.update` 的正线速度表示沿 `pose.yaw` 前进、正角速度为世界 xy 平面逆时针；yaw 单位为弧度。新规划、闭锁、RESET 会 reset；普通暂停/返回前台保留 follower 的路径进度，防止再次开始时回头追逐已通过的第一个 waypoint。恢复的线速度从零按上限重新加速。
5. planner 当前同步在 UI 线程执行，6×5 m demo 场景为目标规模；扩大地图前须增加有界规划/取消机制。规划时车辆保持停止；运行期间的过期 tick 仍会闭锁，但 UI 线程阻塞不是实时停机保障。
6. 这是单 Activity 内存模型，只有模拟故障锁存持久化；无后台任务、持久导航会话、真实传感器失效恢复或硬件命令桥。
