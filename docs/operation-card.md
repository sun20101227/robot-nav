# 车上操作卡（一页纸）

> 适用于香橙派 5 Plus / Debian + DJI RoboMaster EP。**软件锁停不是实体急停；EP 只有电源开关，有危险直接关 EP 电源或断电。**

## 1. 开机前（30 秒）

- [ ] 场地平整、干燥、隔离，有人负责断电；路线内无电线、低矮杂物、细杆、软布。
- [ ] EP 电量充足、车轮离地检查时不要站人；LD19 固定牢靠。
- [ ] 香橙派与 EP 的 USB（RNDIS）已连接；`RM_CONN=rndis`（或 Wi-Fi 组网时 `sta`）。
- [ ] `/dev/ld19` 已连接；`lsusb` 能看到 EP 的 USB 网卡（或 `ip -br addr` 有 `usb0`）。
- [ ] 手机与板子在同一隔离网络；不要接校园公共 Wi-Fi 做控制。

## 2. 开机

```bash
# 板上终端（或 SSH）
sudo systemctl status yachiyo-robot yachiyo-bag
bash /opt/yachiyo/check_debian.sh     # 应无 FAIL；EP 没接时只会 WARN
```

看到 `operator page on :8766`、`operator_lock heartbeat present`、`RoboMaster SDK importable` 才继续。EP 已连接时还应有 `/odom publishing`。

## 3. 连接页面

1. 手机/平板浏览器打开 `http://<板卡IP>:8766/`；只读大屏用 `/display.html`。
2. 管理令牌由板上终端显示（不要截图外发）：
   ```bash
   docker exec yachiyo-robot python3 -c 'import json;print(json.load(open("/root/.local/share/yachiyo_operator/access.json"))["controller"])'
   ```
3. 粘贴到页面“管理令牌”，配对并读取状态。
4. 确认页面显示 **实车 / 非仿真**，且当前为 **LOCKED（锁定）**。

## 4. 启动（必须两个人/两只手）

1. 操作者在页面上 **申请控制权**（同一时间只有一个控制者）。
2. **人工清锁**：页面点“清锁”。清锁后仍是 IDLE，不会动。
3. 选择目标并规划（或进入手动模式）。
4. **滑动启动**（手机）→ 页面提示“已布防，请在车上屏按启动”。
5. 另一名操作者确认现场后，在 **车上屏**（controller 角色）点“车上启动”；页面变为 RUNNING。手机不能启动。
6. 手动模式按住摇杆才走，松手立即停；不要用触摸手势作为唯一操作方式。

## 5. 运行中

- 始终保持一人能立即关 **EP 电源**。
- 未知障碍、定位失效、激光雷达失效、页面断线、板子卡顿 → 立即 **软件锁停**；必要时关 EP 电源。
- 锁停后不要立刻重新启动：先确认原因、清理现场、重新规划、重新清锁、重新在车上屏启动。
- 不要把“页面显示停止”当成车已经物理停住；EP 断电后仍可能滑行。

## 6. 停止与关机

```bash
# 页面：软件锁停 → 释放控制
sudo systemctl stop yachiyo-robot      # yachiyo-bag 会随 PartOf 停止
sudo systemctl status yachiyo-robot
sudo poweroff                           # 需要断电时先正常关机
```

危险情况下优先关闭 EP 电源或直接断主电源，不要为保存日志延迟保护。

## 7. 常见故障

| 现象 | 先做什么 | 不要做什么 |
|---|---|---|
| 页面打不开 | 看 `check_debian.sh`、`systemctl status`、IP/端口 | 不要关闭整机防火墙或盲目改 `0.0.0.0` |
| 页面 401/403 | 令牌是否本部署 controller、Host 是否是板卡 IP | 不要把 M10/助手令牌当管理令牌；不要加 CORS |
| 容器反复重启 | `journalctl -u yachiyo-robot -n 100`；SDK 导入 | 不要删掉 `--device-cgroup-rule`（雷达还要用） |
| 清锁失败 | EP 是否连接（`usb0`/`ip addr`）、`check_debian.sh` 的 SDK 项 | 不要改代码绕过“底盘未连接不能清锁” |
| 能清锁但启动不了 | 是否 ARMED、是否在车上屏点“车上启动” | 手机不能启动，不要改前端绕过 |
| 拔插后不动 | EP 断链后默认 LOCKED，需要重新清锁/布防/车上屏启动 | 不要自动重放旧速度或旧许可 |
| 页面数据过期 | 控制租约 1.5 s 过期会锁停 | 不要靠刷新页面续租或自动恢复 |
| `/odom` 没有数据 | `RM_CONN` 是否正确、EP 是否上电、USB 网卡是否 `192.168.42.x` | 不要用假数据冒充底盘状态 |

## 8. 禁止事项

- 不接 EP 做无人监督运行；不在公共跑道“暂时没人”时测试。
- 不绕过 `drive_speed(timeout)`、碰撞监控、软件锁停或 EP 自身保护。
- 不把云端对话/语音回复当成控制命令或安全停车手段。
- 不长时间原地转向、不超 0.10 m/s 外廓速度、不做未验证的倒车/掉头。
- 不把 `simulationOnly` 改成 `false` 来“解锁”实车；实车模式必须走完整部署与接线验收。

---

**记住顺序：先证明能停车，再允许运动。** 任何不确定 → 锁停 / 关 EP 电源。
