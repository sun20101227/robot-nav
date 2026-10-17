# 网页原型协作接口 v1

所有新Web代码采用ES modules，Node >=20，无运行时npm依赖。静态资源目录 `web/public`，桌面服务 `web/server.mjs`。始终为SIMULATION，不实现真实串口或电机输出。本文件由总控维护。

## 配置

```json
{
  "schemaVersion": 1,
  "revision": 0,
  "map": "完整的config/demo-map.json对象，不是字符串",
  "safety": {
    "stopDistanceM": 0.5,
    "slowDistanceM": 0.8,
    "criticalDistanceM": 0.25,
    "slowSpeedMps": 0.08,
    "commandTimeoutMs": 250,
    "sensorFreshnessMs": 400,
    "sensorSlotMs": 60,
    "localizationFreshnessMs": 150
  },
  "camera": { "source": "unconfigured", "width": 640, "height": 480, "tagFamily": "tag36h11", "calibrated": false },
  "voice": { "enabled": false, "language": "zh-CN", "rate": 1, "localOnly": true },
  "chat": { "enabled": false, "model": "", "provider": "openai", "systemPrompt": "你是导航教学助手，不控制车辆。" },
  "power": { "displayW": 30, "computerW": 15, "motorW": 20, "otherW": 5, "efficiency": 0.9, "usableFraction": 0.8, "targetHours": 2, "batteryWh": 0 },
  "budget": { "limitCny": 1000, "items": [] }
}
```

`budget.items` 每项 `{id,name,quantity,unitPriceCny,owned,verified,url}`，无密钥。物理地图单位m、角度rad。仅允许map.simulationOnly=true。车辆maxSpeedMps<=0.10（本轮验证基线），maxYawRateRadps<=0.30，maxAccelMps2<=0.10。Web与硬件/构建设置不混淆，任何界面不能解锁电机。

## Core B负责

`public/core/config.js`: `defaultConfig()` 返回深拷贝默认配置；`validateConfig(config)` 返回 `{valid:boolean, errors:string[]}`，严格检查整个schema及地图类型/尺寸/范围，不能抛出非预期异常；拒绝未知危险字段。`public/core/planner.js`: `planPath(map,start,goal)` 返回 `{path:[[x,y],...],error:null|string}`；`isPointFree(map,[x,y])`、`isSegmentFree(map,a,b)`。

`public/core/simulation.js`: `createSimulation(config)` 返回实例，全部同步：
- `snapshot()` 返回 `{state,reason,pose:{x,y,yaw},target:null|[x,y],path:[],linearMps,angularRadps,elapsedS,localizationValid,sensors:[{id,distanceM,valid,ageMs}],faults:string[],simulationOnly:true}`。
- `selectTarget([x,y])`, `plan()`, `start()`, `pause()`, `stop(reason?)`, `clearFaults()`, `injectFault(type)`, `resolveFault(type)`, `updateConfig(config)`, `tick(dtSeconds)` 均返回snapshot；错误用reason/state显示，不依赖UI猜状态。
- state枚举 `IDLE, READY, RUNNING, PAUSED, LOCKED, ARRIVED`。故障 type `obstacle,localization,sensor,communication,estop`。
- clearFaults仅在已resolve的故障全部解除后清锁，仍需重新规划/启动；resolveFault不自行解锁。updateConfig必须停止并清旧路径。首次pose选有效净空位置。仿真允许标注清楚的原地转向模型，但外廓速度上界受限，绝不作为实车可执行证明。
- tick上限0.2s，过大或无效dt锁停；UI采用真实dt不能静默clamp以掩盖卡顿。到达停机。运动段连续净空检查。没有WebSerial/WebUSB。

## 总控负责：API客户端与服务器

`public/api-client.js` 导出 `loadConfig()`, `saveConfig(config)`, `getSystemStatus()`, `sendChat(message,history=[])`, `speak(text,voiceConfig)`, `stopSpeech()`；均Promise（stopSpeech可同步）。loadConfig/saveConfig返回完整config；保存时revision为期望旧版本，成功返回revision+1。不支持接口时明确报错不伪装保存。另有 `exportConfig(config)` 返回不含任何密钥的JSON字符串。

HTTP：GET /api/config，PUT /api/config（JSON）；GET /api/status；POST /api/chat `{message,history}` 返回 `{reply,mode}`；POST /api/stop（只记录软件停止事件、不是硬件急停）；GET /api/logs。错误 `{error,details?}`。默认loopback，写操作同源验证、客户端X-Robot-Request:1头，body上限256KiB。配置全量原子写入web/.data/config.json，不进入git；服务重启不恢复运动。

## A负责界面

`public/index.html`, `public/styles.css`, `public/app.js`，只依赖上述模块。完整中文网页：侧栏导航、常驻仿真安全条、地图/路径与目标坐标输入、规划/开始/暂停/软件锁停、故障注入/原因解除/人工清锁，设置分组表单（车辆安全、相机标记、语音对话、电源预算），地图矩形障碍增删和可视化编辑，导入导出、日志/操作帮助。保存和地图更改先pause/updateConfig；有未保存状态与错误；目标和车辆信息有文本替代。不得在无网络时静默退回假持久化。布局采用浅蓝灰工程工作台，地图主导，红仅危险状态；不用外部CDN/图标字体。不改core/API/server。请使用前端设计及dataviz技能要求。

## D负责Android

在保留原生仿真页面的基础上增加可离线打开同一web/public资源的WebView设置/演示入口。assets由Gradle添加，避免复制分叉。WebView仅可信本地资源，无任意远程导航/文件访问。桥名称 `RobotNative`，若可实现安全可信本地origin：`loadConfig():String` 返回JSON或空串（首次由JS默认配置初始化）；`saveConfig(json):String` 返回成功配置或带error的JSON；`status():String`；`speak(text,rate):String`；`stopSpeech()`。桥不能接真实运动；生命周期暂停通过可信JS触发停止事件 `robot-background`，回前台不自启。持久化配置与核心校验一致性需协调，不能反射绕过验证。APK未构建就明确标记。

## 文件归属

A web/public UI；B web/public/core和web/tests/core*.test.mjs；C firmware/esp32；D nav-core/tests、nav-core安全修正、android-app及Kotlin构建脚本；E docs/hardware.md、docs/open-source.md。总控server/api-client、web/tests/server*.test.mjs、README、使用指南、PDF及整体集成。跨归属先发消息，不并发覆盖。
