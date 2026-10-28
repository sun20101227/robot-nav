# M10 只读辅助节点

8块板使用同一个 `m10_client.py`，每块配置不同的 `--node-id` 和**对应的节点令牌**。Python 3.8+ 标准库，无第三方依赖。默认完整控制台运行，键盘 Ctrl+C 结束；没有触屏、GPIO、电机、相机、超声波或语音依赖。可选 `--tk` 只显示文字，不提供车辆控制按钮。

这是网络仿真辅助客户端，不是实车安全控制器。仅发送 `POST /api/node/report` 和 `GET /api/node/view`，不申请租约、不清锁、不发运动请求，不下载或执行服务端代码。所有主控导航数值醒目标为“仿真、非实测”，断线不会改用本地仿真或把缓存当成当前值。实现遵循 `docs/dual-api.md`，没有修改 server/core。

## 部署与令牌

1. 在可信电脑核验项目源码，再通过受信任介质或已验证主机身份的 SSH/SCP 复制程序到每块板。不要从未知地址获取脚本，更不要执行 `curl … | python`。M10具体系统、联网方式、Python版本、屏幕和供电仍需现场核验。
2. 使用服务端本地配对工具取得各节点自己的64位小写十六进制令牌。只复制这一串到该节点的独立文本文件；**不要分发 controller token 或整个 `web/.dual-data/access.json`**。文件允许末尾一个换行，不允许BOM、空格、JSON包装或额外行。令牌不放URL、命令行值、日志或仓库。
3. Linux 使用当前进程用户拥有的普通文件，权限 `0600`（或 `0400`）；客户端拒绝组/其他用户可读文件、符号链接、硬链接和非普通文件。私有目录也应只允许本人访问。Windows可用于测试/只读投影演示，标准库不在本程序中验证Windows ACL，须操作者用系统权限配置将令牌限制为本人；不要宣称Windows权限已自动核验。
4. 同一nodeId同一时刻只运行一个进程；关闭旧进程后至少等3秒再启动新进程。服务端可能拒绝仍在线旧进程被替换。重配令牌后需重启客户端；运行中不会重读令牌文件。

Linux命令示例，路径和IP按实际部署替换；token文件应事先私密准备，以下命令不包含令牌内容：

```sh
chmod 600 "$HOME/.config/robot-nav/M10-01.token"
python3 nodes/m10_client.py \
  --server https://192.168.50.1:8766 \
  --node-id M10-01 \
  --token-file "$HOME/.config/robot-nav/M10-01.token" \
  --interval 1
```

隔离台架明文联调必须明确接受风险：

```sh
python3 nodes/m10_client.py --server http://192.168.50.1:8766 \
  --node-id M10-02 --token-file "$HOME/.config/robot-nav/M10-02.token" \
  --interval 1 --allow-insecure --once
```

本机服务可用 `http://127.0.0.1:8766`，回环HTTP无需 `--allow-insecure`。其余6块分别使用 `M10-03`…`M10-08` 与对应文件。不共享nodeId/token，不复制一个令牌供8块使用。

## CLI与网络约束

| 参数 | 行为 |
| --- | --- |
| `--server` | 必填，仅接受HTTP(S) origin，不允许路径（单独 `/` 可）、query、fragment、userinfo |
| `--node-id` | 必填，固定 `M10-01`…`M10-08` |
| `--token-file` | 必填，本地节点令牌文件，最多128字节 |
| `--interval` | 默认1秒，有限数，范围1…3600秒；每轮结束后等待，不并发请求 |
| `--once` | 完成一次采集/报告/读取后退出；失败不重试 |
| `--allow-insecure` | 仅允许私网明文HTTP，不关闭HTTPS证书校验 |
| `--tk` | 额外可选Tk只读文字窗；缺tkinter或图形环境自动保留完整控制台 |

- 地址只支持**规范IPv4 literal**：RFC1918（10/8、172.16/12、192.168/16）或127/8回环。不接受 hostname、IPv6、公网、链路本地/云元数据地址、0.0.0.0、整数/十六进制IP。当前服务端也使用IPv4。不进行DNS解析，从根本上避免DNS重绑定；不经环境HTTP代理。
- HTTPS使用Python标准信任库、证书链和IP身份校验；服务端证书需要包含该IP的SAN。私有CA须通过受信任方式预先安装到运行环境的信任库。不使用未经验证的SSL context，不自动信任自签名证书，`--allow-insecure` 不等于跳过证书验证。
- 每个socket操作timeout为2秒；建立连接后按剩余请求时间设置关闭定时器，防止缓慢响应头/响应体无限拖延。响应只允许200与JSON，最多256KiB，不解压，不跟随任何3xx重定向，失败正文不读出、不记录。HTTPS连接/TLS建连仍受各socket阶段2秒超时约束，不是硬实时保证。
- 失败最多连续3轮，每轮最多一次report和一次view；默认失败后等待2秒、4秒再试（若配置更长interval则使用更长间隔），第3轮失败以退出码1停止，需操作者检查并重启。不会后台无限重试或自动替换session。成功轮次重置连续失败计数。
- `--once` 完整成功返回0，采集/report/view任一失败返回1；初始化/schema致命失败返回2；Ctrl+C返回130。缺可选温度/内存不使整轮失败，但报告status为warning。
- 推荐1秒interval；服务端以收到有效报告后3000ms判在线，间隔过长/网络卡顿会显示离线，这是正常且可见的时效判定，不通过伪造心跳掩盖。辅助节点离线不接管导航。

## 数据来源与契约

每次进程启动生成随机UUID `session`；`sequence` 从0单调递增。即使POST的确认丢失，下次也用更大的序号，始终保留同一session，不重发旧序号伪造新在线时刻。每轮先读取并校验view；成功后才携带其中当前 `bootId` 上报。读取失败不使用缓存bootId发报告，服务重启后旧报告被拒绝，不产生任何控制操作。超过JavaScript safe integer范围时停止，不回绕序号。

报告字段为 `bootId, nodeId, session, sequence, uptimeS, status, summary, metrics`；metrics仅使用契约的 **`cpuTempC` / `freeMemoryMb`**，不添加别名或虚构电池值。

| 字段 | 本机真实来源 | 缺失/不合法 |
| --- | --- | --- |
| `uptimeS` | Linux `/proc/uptime` 第一项，秒，0…1e10 | 不伪造0/进程时间；本轮跳过报告，仍尝试读投影，计为失败 |
| `freeMemoryMb` | Linux `/proc/meminfo` 的 `MemAvailable`，kB除1024（以MiB展示），0…1e7 | `null`，不用MemFree/总内存/估计值代替 |
| `cpuTempC` | `/sys/class/thermal/thermal_zone*/type` 含cpu或为x86_pkg_temp的温区，temp毫摄氏度除1000，-50…200 | `null`，不将GPU、电池、环境或无标识温区称为CPU温度 |

温区识别故意保守；M10镜像命名不匹配时显示未接入，需先核验实际温区含义再扩展实现。非Linux下本机三项均不可用，不把宿主进程时长当Linux uptime。

响应严格校验：拒绝NaN/Infinity/溢出数、重复JSON字段、过深JSON、未知/缺失字段、布尔冒充数值、身份/固定role不匹配、非仿真标志、非法状态、重复/未知五路测距ID。服务文字限制长度并拒绝控制字符/终端escape、换行注入、双向控制和孤立代理项。不会打印原始HTTP异常/正文/令牌；输出也遮盖自身令牌的原样回显。

## 八种只读展示

| 编号 / role | 本轮真实实现和明确限制 |
| --- | --- |
| M10-01 / status | 仿真整车模式、状态与原因；不能清锁或控制 |
| M10-02 / mission | 仿真目标与阶段、人工恢复步骤；API无路径进度百分比，不推算 |
| M10-03 / localization | 仿真位姿；真实相机/AprilTag未接入，观测数量/采样时间/标定版本未提供，配置revision不是标定版本 |
| M10-04 / proximity | 五路仿真测距、valid与ageMs；非ESP32实测，真实触边/急停输入未接入 |
| M10-05 / power | 本机真实CPU温度/内存；电池电压、电流、功耗、续航、整车温度未接入；不虚构阈值或BMS能力 |
| M10-06 / diagnostics | 本进程发送序号、已校验投影次数、失败轮次、字段一致性；投影没有服务端序号/采样时间，不能宣称检测真实缺包率或采样新鲜度 |
| M10-07 / education | 本地固定三层职责/导航步骤文字；不是主控聊天回复，API未提供交互内容；无语音实现或已发声声明 |
| M10-08 / logs | 最多64条内存辅助事件，退出不保留；不是权威主控日志，无其他节点在线状态权限，不调用管理API、不执行回放 |

上述限制来自当前固定的节点投影API，不为“完成八节点职责”擅自申请管理权限或伪造缺少的数据。role由nodeId和服务端投影共同验证，不接收远程任意代码。服务器label仅作为安全文本展示。

控制台每轮追加完整文本，历史输出仍留在终端但明确属于该轮接收结果。失败时本轮仅显示“离线/无效”、上次接收距今时间，不重贴旧位姿。接收时刻只是客户端收到响应的时刻，不代表真实传感器采样新鲜度。Tk在发起下一轮请求前清掉旧正文并显示“正在请求”；网络操作期间窗口可能短暂无响应，但无控制功能，命令行仍是默认入口。关闭Tk或Ctrl+C会结束，不依赖触屏。

## 测试

在项目根目录执行（不需要真实M10、网络服务、Tk、GPIO或传感器）：

```sh
python3 -m unittest discover -s nodes -p 'test_m10_client.py' -v
python3 -m py_compile nodes/m10_client.py nodes/test_m10_client.py
```

测试使用fake transport、mock HTTP连接与临时proc/sys/token文件，覆盖8个role、会话/序号、缺失值与单位、schema/finite校验、token文件、端点约束、超时/重定向/响应大小、凭据回显隐藏、连续失败上限和可选Tk降级。POSIX文件权限测试在Windows跳过；Windows测试通过不等于Linux文件权限或8块硬件已经验收。

本交付未进行实体M10登录、8板联网、温区标识、供电/功耗、屏幕、语音或传感器测试；不得将软件测试结果写成硬件实测。
