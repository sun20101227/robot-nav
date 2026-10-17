# 串口协议 v2（树莓派 ↔ ESP32，四麦轮全向）

依据：《凯伦一号 立项与预算申请书 · 整合评审版 v1.0》第 3、5、9 页，以及 `docs/凯伦一号-软件实施规划-v5.pdf` 第 3 章。v2 **取代** v1/v1.1（两轮协议不再接受）。

## 帧格式

| 偏移 | 字段 | 长度 | 说明 |
| --- | --- | --- | --- |
| 0 | magic | 2 | `A5 5A` |
| 2 | version | u8 | **2** |
| 3 | type | u8 | 见下表 |
| 4 | payload length | u16 LE | ≤ 48 |
| 6 | sequence | u32 LE | 每个方向、每个会话内严格递增 |
| 10 | session | u32 LE | 非零；由 ESP32 开机随机生成，只能通过 STATUS 得知 |
| 14 | payload | 0–48 | |
| 14+n | CRC | u16 LE | CRC16-CCITT-FALSE（poly 0x1021，init 0xFFFF），覆盖 version 到 payload 末尾 |

最大帧长 64 字节。所有多字节整数为小端。

## 帧类型

| type | 名称 | 方向 | 载荷 |
| --- | --- | --- | --- |
| 1 | STOP | 主机 → MCU | 无。任何时候立即锁定，不续看门狗 |
| 2 | ARM_REQUEST | 主机 → MCU | 无。只是申请，不授权运动 |
| 3 | VELOCITY | 主机 → MCU | 6 字节：vx、vy（i16，mm/s，各 −150…150）、ω（i16，mrad/s，−300…300）。只有新鲜合法的 VELOCITY 刷新看门狗 |
| 4 | STATUS | MCU → 主机 | 48 字节，见下；MCU 从不把 STATUS 当命令接受 |
| 5 | CLEAR_REQUEST | 主机 → MCU | 无。仅在遥控启动钥匙打开、无线停机接收链在线且释放、外部故障为零、全零速度新鲜时生效 |
| 6 | START_REQUEST | 主机 → MCU | 无。条件同上，且已清锁并有 ARM_REQUEST |

坐标：x 向前，y 向左，ω 逆时针为正；速度相对车体几何中心。

## STATUS 载荷（48 字节）

| 偏移 | 字段 | 类型 | 说明 |
| --- | --- | --- | --- |
| 0 | state | u8 | 0 锁定 / 1 已清锁未布防 / 2 已申请布防 / 3 运行 |
| 1 | flags | u8 | bit0 遥控启动钥匙、bit1 无线停机接收链在线、bit2 停机链已释放、bit3 驱动故障、bit4 硬件就绪、bit5 IMU 有效 |
| 2 | faults | u16 | 故障位（同固件 `Fault` 低 16 位） |
| 4 | clearance[8] | 8 × u16 | 外廓净距（mm），顺序：前左、前右、右前、右后、后右、后左、左后、左前 |
| 20 | validMask | u8 | 各路测距有效且新鲜 |
| 21 | bumperMask | u8 | 碰撞开关触发位 |
| 22 | encoder[4] | 4 × i32 | 累计计数，顺序：左前、右前、左后、右后 |
| 38 | mcuMs | u32 | MCU 毫秒时钟 |
| 42 | pitch | i16 | 俯仰（mrad，车头抬起为正）；IMU 无效时为 0 |
| 44 | roll | i16 | 横滚（mrad，左侧抬起为正）；IMU 无效时为 0 |
| 46 | yawRate | i16 | 偏航角速度（mrad/s，逆时针为正）；IMU 无效时为 0 |

## 安全约束（MCU 侧）

- 外廓速度：√(vx² + vy²) + |ω|·R ≤ 100 mm/s；任一路净距 ≤ 800 mm 时 ≤ 80 mm/s；超限时三者按比例整体缩放。R 为含屏幕突出部分的扫掠半径（编译参数，按实测设定）。
- 任一路净距 ≤ 500 mm、碰撞开关触发、测距无效或超过 200 ms 未更新：锁定。
- 装有 IMU 时（`ROBOT_TILT_LIMIT_MRAD`，默认 175 = 10°）：俯仰或横滚超限、IMU 无效或超过 200 ms 未更新：锁定。树莓派在 4° 起限速 0.05 m/s，7° 锁停。
- 250 ms 内无新鲜 VELOCITY：锁定；迟到的帧不能恢复。
- 四轮轮速由 MCU 按麦轮逆运动学解算并闭环；轮速超出上限时整体缩放，不单独截断某一轮。

## 黄金向量

由 `firmware/esp32/tests/check_vectors.py` 生成并固定；Kotlin（`CoreChecks`）与 C++（`native_tests.cpp`）必须逐字节一致。
