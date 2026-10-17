# 双主控＋8节点实现契约

本轮默认仅权威网络仿真，无真实电机/相机。旧server.mjs及单机app.js保留。

## 服务与认证
`web/dual-server.mjs` 端口默认8766，仅127.0.0.1；环境ROBOT_BIND指定私网IP，非loopback明文须ROBOT_ALLOW_INSECURE=1（隔离台架）；TLS由ROBOT_TLS_CERT/ROBOT_TLS_KEY指定。令牌由项目内 `web/.dual-data/access.json` 生成，文件仅本机权限；不在日志/URL返回。桌面本地引导工具展示/重建配对材料，页面输入token。网络不可当真车安全认证。

所有/api接口要求Authorization: Bearer token，写请求Content-Type:application/json及X-Robot-Request:1。同源Host/Origin检查，不CORS。控制token只能用于管理；M10各自token仅允许它自身/api/node/report和/api/node/view。状态JSON永远不返回token。读取不续期租约。

## 管理API
GET /api/state 返回 `{bootId,mode:'network-simulation',hardwareEnabled:false,simulation:<原core快照>,lease:null|{owner,remainingMs},nodes:[{id,role,label,enabled,online,ageMs,report}],configRevision}`。
GET /api/config ->完整原schemaVersion1配置。
PUT /api/config body `{bootId,leaseId,sequence,config}`：需控制租约，保存先停/撤销租约；revision CAS。原车辆schema不加入节点字段。
POST /api/lease body `{owner}`（1..40字）-> `{bootId,leaseId,nextSequence:1,ttlMs:1500}`，已存在控制者返回409，不抢租。取得租约仍锁停。
POST /api/control body `{bootId,leaseId,sequence,action,args}`。sequence正整数严格递增，所有动作包括heartbeat共用序号，客户端串行发送；args缺省[]。允许heartbeat/release/stop/clearFaults/selectTarget/plan/start/pause/injectFault/resolveFault；所有动作返回/api/state格式。动作失败语义在simulation.state/reason（或400/409）。heartbeat仅续期，不解锁。过期/旧boot/租约/replay拒绝且不能恢复；租约过期锁停。tick发生间隔>200ms时锁停撤销租约，不能补帧。网络1500ms只属于人机监督，不更改ESP32控制新鲜度250ms。关闭/后台停止heartbeat并best-effort release。
GET /api/nodes -> `{nodes:[...]}` 同state.nodes。
PUT /api/nodes body `{id,label,enabled}` 只在非RUNNING时允许，id固定M10-01..08，label最长40字符，enabled boolean。metadata单独持久化，节点token不可从此改。role固定不下发任意代码。
GET /api/logs -> `{logs:[{at,type,message}]}` 有界不含token。

## M10 API
POST /api/node/report body `{bootId,nodeId,session,sequence,uptimeS,status,summary,metrics}`；bootId必须为先GET /api/node/view读到的当前服务启动标识，旧服务报告不得重放；session本次进程随机UUID字符串，sequence非负递增整数，uptimeS有限非负；status='ok'|'warning'，summary<=200字符；metrics可选仅cpuTempC/null、freeMemoryMb/null，有限范围。每节点只保留最新report，online由服务端接收单调时钟3000ms判断。拒绝冒名、旧session重放/乱序。辅助离线不接管/阻塞导航。
GET /api/node/view 返回 `{bootId,nodeId,role,label,enabled,simulationOnly:true,state,reason,pose,target,sensors,configRevision}` 不包含控制租约/密码/其它敏感配置。报告与view都不会产生运动命令。

role: M10-01 status;02 mission;03 localization;04 proximity;05 power;06 diagnostics;07 education;08 logs。显示清楚是仿真遥测/未接入真传感器。

## 文件归属与实现
总控：navigation-service.mjs（纯权威状态+节点注册）、dual-server.mjs HTTP/auth、引导与部署、接口测试、集成文档。
UI工作者：仅 `web/public/dual.html`, `dual.js`, `dual.css`；不改原app.js/server/core。完整无触屏控制台、SVG地图/目标坐标、车辆安全表单、地图矩形编辑、8节点状态label/enabled设置、日志、配对token只内存；poll 400ms、heartbeat400ms，不能local tick或失败切demo。可浏览器系统TTS可选但不得宣称离线实测；本轮云端设置仍旧单机功能不混入驾驶。
节点工作者：仅 `nodes/m10_client.py`, `nodes/test_m10_client.py`, `nodes/README.md`；Python3标准库，CLI --server --node-id --token-file --interval(default1s) --once --allow-insecure（非loopback明文必须显式），禁重定向、超时2s/限响应256KiB/验证节点id/HTTPS标准验证，token不日志。读取Linux真实uptime/可用内存/温度（缺失null），输出role对应中文文字状态，无触屏无GPIO假数据；可选本地Tk界面由环境支持，至少控制台完全可跑。每块一进程唯一session，不发任何控制请求；错误不密集重试，KeyboardInterrupt结束。测试mock HTTP不靠真板。完成后停止写入，一次回报。
