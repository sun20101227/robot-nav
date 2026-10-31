# EP 实车验收清单

打印或复制到平板，逐项打勾。**每一项都必须有观察结果，不能以“代码里有”代替“车上验证过”。**
任何一项失败：停在这一项，不要跳到后面的导航测试。

前置：`docs/ep-bringup.md` 第 1–5 节已完成（连接、探针、启动、标定）。

---

## A. 板子与部署

- [ ] `bash /opt/yachiyo/check_debian.sh` → 0 failure（LD19/EP 未接时的 WARN 可接受）
- [ ] `systemctl status yachiyo-robot` → `active`
- [ ] `ros2 node list` 里能看到 `base`、`ld19`、`operator_gateway`、Nav2 各服务器
- [ ] `/operator_lock` 有 10 Hz 心跳：`ros2 topic hz /operator_lock` ≈ 10

## B. 底盘连接与遥测

- [ ] `docker exec yachiyo-robot bash -lc 'source /ws/install/setup.bash; ros2 topic echo /diagnostics --once'`
  - `connected=True`，`state=LOCKED`
  - `position_valid=True`、`attitude_valid=True`、`gyro_valid=True`
  - `battery_percent` 是实际数值，不是 `unknown`
- [ ] `/odom` 有数据且静止时 `twist≈0`
- [ ] `/imu/data` 有数据，`angular_velocity.z` 静止时接近 0（< 0.02 rad/s）
- [ ] 手动转动车身，`/imu/data` 的 z 符号与转向方向一致（不一致先改 `imu_gyro_z_sign`）

## C. 安全联锁（逐条实测）

| 项 | 做法 | 通过标准 |
|---|---|---|
| 上电锁定 | 重启服务 | `state=LOCKED`，不按清锁不动 |
| 清锁 | 页面/接口 `clearFaults` | 变 `IDLE`，仍不动 |
| 布防 | `startManual` | 变 `ARMED`，仍不动 |
| 车上启动 | 车上屏按“启动” | 变 `RUNNING`；**手机端按启动必须 403** |
| 姿态冻结 | 让 `sub_attitude` 停（或拔传感器） | 1 s 内 `attitude_valid=False` 并锁停 |
| 电池缺失 | 订阅失败/`require_battery` 打开 | 30 s 内变 LOCKED，提示“电池数据缺失” |
| 低电量 | 临时把 `min_battery_percent` 调到当前电量之上 | 拒绝清锁；运行中锁停 |
| 倾斜 | 抬起一侧 > `max_tilt_deg` | 锁停，不自动恢复 |
| 断链 | 拔 USB / 断 Wi-Fi | LOCKED；EP 自身在 0.5 s 内停车 |
| 松手 | 摇杆按住后松开 | 0.3 s 内收到零速 |
| 网关心跳 | 杀掉 gateway | twist_mux 锁停，车停 |

## D. 速度与外廓

- [ ] 静止满舵：`/cmd_vel` 角速度 ≤ 0.28 rad/s，底盘不缩放（`envelope_scale=1.000`）
- [ ] 前进 0.08 m/s 同时转向：观察 `/diagnostics` 的 `motion_limited`
  - 短暂 `True` 可接受（转向瞬间）
  - **长期 `True` 且 `envelope_scale` < 0.7 → 降低 `desired_linear_vel`，不要放宽外廓**
- [ ] 实测直行 2 m，实际速度与命令偏差 < 20%（否则先做 `odom_vx_scale` 标定）

## E. 碰撞监控

- [ ] `nav:=false` 手动模式，正前方 0.5 m 放纸箱，缓慢前进 → 在约 0.5 m 净空停车
- [ ] 侧面 0.5 m 放障碍 → 横向也应停（StopZone 横向 0.62 m）
- [ ] 1.8 m 宽的模拟走廊里低速通过 → **不应误停**
- [ ] 触发减速区（0.96/0.92）时速度下降，而不是直接停

## F. Nav2 短距点到点

- [ ] 目标 1–2 m，0.10 m/s，到达误差 < 0.15 m
- [ ] 中途放障碍 → 重新规划或停车，不撞
- [ ] 目标 > 12 m → 规划失败并给出明确错误（这是 24 m 滚动窗口的设计限制，不是 bug）
- [ ] 导航中按锁停 → 立即停，Nav2 目标被取消
- [ ] 恢复行为：人为让车短暂受阻，观察 Spin/BackUp
  - BackUp 后退 ≈ 0.18 m、速度 ≈ 0.06 m/s
  - 不应出现“倒车时没人检查后方”的情况（`simulate_ahead_time=3.5` 覆盖 3.0 s）

## G. 建图与重定位

- [ ] `mapping.launch.py` 建图一圈，`map_saver_cli` 生成 `.pgm/.yaml`
- [ ] `map_mode:=localization` + AMCL，页面“重定位”后粒子收敛
- [ ] 重定位后短距导航正常；全局 costmap 含静态层（`ros2 topic echo /global_costmap/costmap --once` 非全空）

## H. 遥控页面

- [ ] 启动必须包含**车上物理启动**：任何页面入口都不得直接进入 RUNNING
      （`#quick-start` 允许存在，但只能执行 clear+arm；一旦它调用 pressStart 即为**不通过**）
- [ ] 手机上同样三段：最后一段必须失败并提示“只有车上屏可以启动”
- [ ] 按住方向键车动，松开立即停
- [ ] 网络抖动时松开：不应出现“松手后还在走”（前端已丢弃积压的速度帧）
- [ ] 页面切到后台 → 心跳停止 → 租约过期 → 锁停

## I. 续航与热

- [ ] 连续运行 2 小时（含导航/遥控），记录电量曲线
- [ ] `vcgencmd measure_temp`（或 SoC 温度）无持续降频
- [ ] 结束时 `check_debian.sh` 仍 0 failure

---

## 签字

| 项 | 结果 | 日期 | 备注 |
|---|---|---|---|
| A–C | | | |
| D–E | | | |
| F–H | | | |
| I | | | |

**未全部打勾前，不得对外描述为“可自主导航的实车”。**
