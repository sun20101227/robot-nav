# 开源参考、许可核对与 Android 集成边界

查阅日期：**2026-10-13**。适用条件：香橙派 5 Plus 官方 Android 12、车载显示器/相机、离线导航、ESP32 独立停车保护。本文记录选型依据，不代表已经集成、构建、安装或完成实体兼容测试。没有下载运行第三方项目代码，没有引入第三方二进制或模型。

> **2026-10-27 注：** 主控系统已改为 Debian 12/13，Android 相关许可核对仅作历史参考；真车栈使用 ROS 2 Jazzy 容器，见 [Debian 部署说明](debian-orangepi5plus.md)。

## 1. 推荐组合及本轮边界

| 领域 | 推荐方向 | 采纳理由 | 当前决定 |
| --- | --- | --- | --- |
| 标签检测 | AprilRobotics/apriltag 3 核心 C 库，后续通过 Android NDK/JNI 接入 | 成熟标签检测与位姿估计实现，依赖小；不用自己重写检测器 | **后续隔离验证**，不是官方 Android 即用组件 |
| USB 串口 | mik3y/usb-serial-for-android | Java 实现、标准 Android USB Host、常见串口芯片支持、MIT | **后续无动力台架集成**，先测设备/权限/重连，不接电机 |
| 中文语音 | 首轮使用系统 TTS 的经验证离线中文 voice；专用引擎优先评估 sherpa-onnx | 先分离用户提示与运动控制；没有可用离线语音时明确禁用 | 不默认下载音色、不宣称官方镜像预装中文；专用模型许可须单独核对 |
| Piper | 作为 TTS 比较候选，不作当前默认引擎 | 需要区分新旧仓库、许可证、Android 构建和每个音色 | 不照搬旧 MIT 印象，不把桌面可运行当 Android 已支持 |
| 导航架构 | 参考 ROS 2 Nav2 的地图/代价、规划/控制分层、生命周期与碰撞监测概念 | 借鉴成熟分工，避免把规划成功等同于可安全执行 | **只借鉴概念**，保留现有 Kotlin/JS 原型，不装 ROS 2 到 Android |

立即适合集成本轮的内容是仿真配置、状态/锁停流程、预算与能量计算、离线资源、可选且可失败的语音提示；任何真实相机、串口或电机功能仍须经过独立验证。TTS、聊天、网络和网页都不参与授权运动，播报失败不能延迟停车。

## 2. AprilTag：已读上游 README 与 LICENSE

来源：[上游 README](https://github.com/AprilRobotics/apriltag/blob/master/README.md)、[LICENSE.md](https://github.com/AprilRobotics/apriltag/blob/master/LICENSE.md)、[tag36h11.h](https://github.com/AprilRobotics/apriltag/blob/master/tag36h11.h)。本次通过 GitHub Contents API 读取原文。

### 已核实事实

- 上游为 **AprilTag 3**，包含标签检测、灵活标签布局与位姿估计，核心为小型 C 库。README 称核心无外部依赖，但图像采集仍由应用提供；OpenCV 是一种可选集成路径，不是相机驱动。
- README 明确写：**“Officially only Linux operating systems are supported”**，并提及用户在 Windows 成功安装。它**没有给出该香橙派 Android 12 镜像的支持承诺**。NDK/JNI 是本项目拟做的移植工作，不是上游 Android 官方支持证明。
- 根许可证是 **BSD-2-Clause**。源码分发保留版权、条件与免责声明；二进制分发也须在文档/随附材料中保留。所读 `tag36h11.h` 同样有相应 BSD 条款。引入其它第三方文件/封装仍需逐文件核对，不自动继承主仓库许可结论。
- 打印素材有独立的 [apriltag-imgs README](https://github.com/AprilRobotics/apriltag-imgs/blob/master/README.md) 与 [LICENSE](https://github.com/AprilRobotics/apriltag-imgs/blob/master/LICENSE)，本次同样读得 **BSD-2-Clause**；README 说明其为维护模式。只使用匹配族/ID的素材，缩放后测量实物且防止模糊插值/裁切，分发素材时保留适用许可通知。
- README 当前一般推荐 `tagStandard41h12`；本项目配置约定是 `tag36h11`，上游确有该 family。这里不擅自改配置或重印标签：标签族、ID、尺寸、地图/标定必须一致。以后换族需同步配置与全部实物，不能混用。
- 位姿估计接口需要 `tagsize`、`fx/fy/cx/cy`。`tagsize` 是检测角点间黑白边界对应长度，**不是整张纸或最外圈白边尺寸**。
- 相机坐标约定：原点相机中心，x 向图像右、y 向图像下、z 从镜头向外；应用需显式转换到地图/车体坐标，不直接把相机位置当车辆中心。

### 采纳范围与必须后续验证

1. 固定经审查 release/commit 与 ABI，构建 native 库并写小范围 JNI 适配；审查线程、缓冲区寿命、异常和 native 内存释放。RK3588 有 64 位 CPU 不代表当前 Android 用户空间/应用 ABI 已验证。
2. Camera2 能否访问目标 USB 摄像头要由该镜像验证；UVC 名称或 Linux 驱动可用不保证 Camera2 枚举。未采纳未经许可/稳定性审查的随机 UVC 封装。
3. 标定内参/畸变/实际分辨率与固定外参，检测正确 ID/族/尺寸，并测独立点定位误差、姿态歧义、多标记一致性与反光/遮挡/模糊场景。
4. 用采集时间戳检查总延迟、帧冻结与过期，不能以处理完成时间刷新旧帧。检测器“找到标签”不是定位可信的充分条件。
5. JNI 吞吐、帧率、延迟、内存、温升与双小时运行都须实测；不承诺某个帧率/识别距离，不因超时频繁而直接放宽定位门控。

未采纳“全操场单摄像头稳定定位”“只装 AprilTag 就有自动 SLAM”“靠丢标后的无限编码器外推继续运动”等假设。

## 3. Android USB 串口：已读 README、LICENSE 与构建配置

来源：[README](https://github.com/mik3y/usb-serial-for-android/blob/master/README.md)、[LICENSE.txt](https://github.com/mik3y/usb-serial-for-android/blob/master/LICENSE.txt)、[库构建配置](https://github.com/mik3y/usb-serial-for-android/blob/master/usbSerialForAndroid/build.gradle)。本次经 GitHub API 读取。

### 已核实事实

- 上游使用 Android USB Host/OTG API，README 说明该 API 自 Android 3.1 存在、自 4.2 起可靠工作；所读库构建文件为 **minSdkVersion 17、compile/targetSdkVersion 35、Java 8**。
- 驱动以 Java 实现，不需 root、ADK 或特殊内核串口驱动；并不意味着不需要系统 USB Host 支持、设备权限或正确供电。
- README 列出 FTDI、PL2303、CP210x、CH340/CH341A 等驱动，并列出 CDC/ACM 设备（包括 CH343/CH9102）。ESP32 板必须按实际 USB 芯片/接口识别，不能仅凭“ESP32”确定驱动。
- 许可证为 **MIT**，需保留版权与许可文本。不要把它与别的串口库（例如不同作者的 native serial 库）混为一谈。
- README 依赖示例当日为 **3.11.0**，这是上游示例而非本项目已锁定、已构建或已验收的版本。本项目原配置 compileSdk 34，与所读上游构建环境不同；接入前检查选定发布包的 AAR 元数据和工具链兼容，不能凭最低 API 推定 Gradle 直接通过。
- README 示例明确对 `openDevice()` 返回空的情况留出 `UsbManager.requestPermission` 处理；当前项目不能复制“取第一个设备就打开”的演示当成设备身份验证。

### 推荐接入边界

- 先实现无动力设备枚举、权限拒绝、授权、读写、拔插、错误设备、多设备和应用生命周期测试；识别预期设备/端口并做应用层会话确认。
- Android 只产生有时效的速度请求；过期发送队列必须丢弃，UI/定位卡死不能由独立发送线程继续发送旧速度。真实串口接通也不等于当前 STOP/ARM/VELOCITY 协议已完成会话建立或状态回传。
- USB 重连、Android 重启或权限恢复必须新建可信会话并保持锁停；串口库不能替代协议的时效/防重放/本地启动限制。
- 单独测试打开端口的 DTR/RTS 是否令具体 ESP32 板复位、USB 供电是否反灌、鼠标/相机/串口共享接口是否拥塞。
- 不采纳上游终端示例“后台保持连接”作为后台允许运动的理由；本项目后台仍应停止并要求显式重新授权。

## 4. 离线中文 TTS：应用、引擎与音色分开验收

本轮不需要通过引入大型语音库才能展示界面。系统 Android TTS 可作为**有条件的可选输出**：列出本机中文 voice，排除需要网络的 voice，在断网条件下验证实际合成；没有通过验证的 voice 就显示“离线中文语音不可用”，不能静默回退云端。Web Speech API 的可用性与离线能力依赖浏览器/系统，不可凭 `speechSynthesis` 存在就宣称离线中文完成。

### 4.1 sherpa-onnx：优先评估，但没有获准默认打包的中文模型

本次已读取 [README](https://github.com/k2-fsa/sherpa-onnx/blob/master/README.md)、[LICENSE](https://github.com/k2-fsa/sherpa-onnx/blob/master/LICENSE)、[Android README](https://github.com/k2-fsa/sherpa-onnx/blob/master/android/README.md)、[独立 TTS APK 文档](https://k2-fsa.github.io/sherpa/onnx/tts/apk.html)、[系统 TTS 引擎 APK 文档](https://k2-fsa.github.io/sherpa/onnx/tts/apk-engine.html)、[独立应用 Gradle](https://github.com/k2-fsa/sherpa-onnx/blob/master/android/SherpaOnnxTts/app/build.gradle)。

- 引擎代码许可证为 **Apache-2.0**，不是所有模型的许可证。
- 官方有独立 TTS 应用和可注册为系统 TTS 引擎的 Android 路径；文档列出 `arm64-v8a`、`armeabi-v7a`、`x86_64`、`x86`。所读独立应用当前源码为 `minSdk 21`、`targetSdk 32`、`versionName "1.13.8"`；系统引擎最低 SDK 本次未核实。这些信息不能证明任意版本 APK 都适配本项目，更不能证明香橙派镜像已安装/注册成功。
- 官方引擎页面特别要求 **“Please check the license of your selected model.”** 实际打包的 ONNX Runtime、音素化器、词典和模型须逐项审查，不能给整个 APK 统一贴上 Apache-2.0。
- 可追溯的研究候选是 [官方 `vits-melo-tts-zh_en` 说明](https://k2-fsa.github.io/sherpa/onnx/tts/pretrained_models/vits.html#vits-melo-tts-zh-en-chinese-english-1-speaker)：单音色中英混合，源自 `myshell-ai/MeloTTS-Chinese`；英文发音受 `lexicon.txt` 中词条限制。
- **模型许可核验未完成：**[源模型卡](https://huggingface.co/myshell-ai/MeloTTS-Chinese/blob/main/README.md)本次因域名解析失败未读取成功；不能把 MeloTTS 源码的 MIT 许可当成权重/音色授权。获准可打包的中文模型名单目前为**空**，不下载、不打包。要补齐源模型/转换制品/词典/训练数据或音色权利边界的证据后再选型。

相较 Piper 直接移植，优先评估 sherpa 的理由是已有明确 Android 官方应用/引擎集成文档；并非已经验证质量、功耗或 NPU 性能。正式采用前仍须锁定版本与构建选项，完成 ABI、安装、断网与长时间中文合成测试。

### 4.2 Piper：不能混用旧 MIT 与新 GPLv3

- 旧 [rhasspy/piper README](https://github.com/rhasspy/piper/blob/master/README.md) 与 [LICENSE.md](https://github.com/rhasspy/piper/blob/master/LICENSE.md)已读；[仓库 API](https://api.github.com/repos/rhasspy/piper)返回 `archived: true`。其代码许可证为 **MIT**，README 明确写 “Development has moved” 并指向 `OHF-Voice/piper1-gpl`，不作为当前默认维护线推荐。
- 当前 [OHF-Voice/piper1-gpl README](https://github.com/OHF-Voice/piper1-gpl/blob/main/README.md) 与 [COPYING](https://github.com/OHF-Voice/piper1-gpl/blob/main/COPYING)已读，后者为 **GNU GPL version 3**；README 明确引擎嵌入 `espeak-ng`。发布含这些组件的产品必须评估适用 GPL 条款及对应源码等义务，而不能标为“Piper 全部 MIT”。
- [当前构建说明](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/BUILDING.md)列出的 Python wheel 平台是 Linux、Mac、Windows；本次没有找到直接 Android 支持承诺。Linux ARM64 二进制不等于 Android ARM64 二进制，仍需 NDK/JNI、音素器、文件/线程与音频集成。
- [音色文档](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/VOICES.md)明确每个 voice 的 `MODEL_CARD` 含重要许可信息。[华严中文音色卡](https://huggingface.co/rhasspy/piper-voices/blob/main/zh/zh_CN/huayan/medium/MODEL_CARD)本次未取得，因此也不批准打包。sherpa 能运行某些 Piper 来源模型，不会消除模型或词典许可义务，也不证明 Piper 自身支持 Android。

独立读取的依赖许可：[ONNX Runtime LICENSE](https://github.com/microsoft/onnxruntime/blob/main/LICENSE)为 **MIT**，[espeak-ng COPYING](https://github.com/espeak-ng/espeak-ng/blob/master/COPYING)为 **GPLv3**。某条中文模型路径是否实际链接/打包 espeak-ng，必须检查所选版本的真实构建；既不能假定每条 sherpa 路径都包含它，也不能未经检查声称完全没有 GPL 组件。

### 4.3 共同验收要求

- 引擎源码、JNI/AAR、ONNX Runtime、分词/音素化器、模型、词典和音色数据逐项记录来源与许可；推理框架许可不能覆盖所有模型。
- 验证中文普通话、数字/坐标/单位、标点、长文本、打断/停止、前后台切换与队列上限；新危险状态不得排在大量旧播报后。
- 测 Android 12 实际 ABI、首帧延迟、实时率、CPU/RAM、持续功耗和热降频；不默认使用 RK3588 NPU，也不把上游 APK 存在当本机兼容证明。
- 预先准备获准离线资源；正式运行断网且无需账号、首次远程授权或下载。音频设备失败只影响提示，必须保留可见状态，不能影响独立停车保护。

## 5. Nav2：只借鉴概念，不能标成 Android 直接可用

来源：[ros-navigation/navigation2 README](https://github.com/ros-navigation/navigation2/blob/main/README.md)、[根 LICENSE](https://github.com/ros-navigation/navigation2/blob/main/LICENSE)。本次经 GitHub API 读取；[Nav2 文档入口](https://docs.nav2.org/)本次 WebFetch 未成功，README 确实指向该官方文档。

README 指向 ROS 发行版、ROS 构建/安装和导航插件，列出的构建状态为 ROS/Ubuntu 路径，没有证据表明它是该 Android 镜像可直接安装的原生导航包。本文只建议借鉴全局规划与局部控制分工、地图障碍膨胀/外廓、生命周期和独立碰撞监测的设计概念；**没有移植、复制或运行 Nav2 源码**。

特别注意：本次根 LICENSE **不是单一“全部 Apache-2.0”**，而是列出 `LGPL-2.1-or-later`、`Apache-2.0`、`BSD-3-Clause`、`Apache-2.0 AND BSD-3-Clause`，要求查看每个包的 `package.xml`，未另标文件为 Apache-2.0。将来若复制实现，须审查具体包、文件与依赖，不能把概念参考升级成无条件代码复用许可。

未采纳 Nav2 直接运行方案的原因是本项目当时必须保留官方 Android 12，且没有验证 ROS 2/中间件/驱动/部署链路；为小型原型移植整套系统也不能自动解决相机驱动、三维屏幕扫掠或物理急停。Nav2 的任何软件碰撞功能同样不能取代独立硬件保护。**（2026-10-27 更新：主控已改为 Debian，Nav2 成为真车主线；本段保留历史决策理由。）**

## 6. 可追溯性与发布清单

本次 WebFetch/普通 raw 下载最初失败，随后用 HTTPS GitHub Contents API 取得下列原文；未关闭 TLS 证书验证。表内 SHA 是 **Git blob 内容 SHA，不是仓库 commit，也不是发布版本**。默认分支会变化，真正集成时必须另锁定经审查 commit/release 与制品哈希，不能把本表当依赖锁文件。

| 仓库/文件 | 本次读得的 blob SHA |
| --- | --- |
| AprilRobotics/apriltag `README.md` | `14655475f0a6e8737052a0b8f990be3e2e374d7d` |
| AprilRobotics/apriltag `LICENSE.md` | `dbbce27054fefb56539eaa785c5df4eaa6dfbd51` |
| AprilRobotics/apriltag `tag36h11.h` | `620387822dfd1a43fac265dd3609ead848bdeb2e` |
| AprilRobotics/apriltag-imgs `README.md` | `89a1687144d0c5a3739e40941df9c84cb05643ae` |
| AprilRobotics/apriltag-imgs `LICENSE` | `7321310a1d446cf0c992e97aa2f88316e283aabe` |
| mik3y/usb-serial-for-android `README.md` | `89678416c7dd04ef2ff7b990eca95a06c226298c` |
| mik3y/usb-serial-for-android `LICENSE.txt` | `98e65da7057768fcbdb823370cd6fe767814e2ff` |
| mik3y/usb-serial-for-android `usbSerialForAndroid/build.gradle` | `5e4719ffa0f926f1b3280cda73f4e81df45649d1` |
| ros-navigation/navigation2 `README.md` | `cf4dfd1495da9c542adf11f51eddc2d7b956545d` |
| ros-navigation/navigation2 `LICENSE` | `ce2ed3dff819a38de11b17883e38dace87fb4922` |

引入任一第三方制品前应完成：

1. 锁定精确版本/commit、下载来源、SHA-256，保留对应 README/LICENSE/NOTICE 和修改说明。
2. 区分“用于研究”“复制源码”“静态/动态链接”“分发 APK/音色”；分别评估 BSD/MIT 的保留要求、Apache NOTICE/修改声明、GPL/LGPL 可能触发的对应源码/链接等义务，不以本文替代法律判断。
3. 在 APK 的随附许可页面/材料和构建归档中保留适用通知；本轮尚未引入第三方库，不能伪造已分发清单。
4. 先无动力测试兼容，再做真实传感器与时效/停止验证，最后通过[硬件验收关口](hardware.md)；所有阶段都保留硬件禁用与失败显式可见。
