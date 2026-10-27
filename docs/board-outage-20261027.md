# 香橙派失联与恢复记录（2026-10-27）

## 1. 事件

- 在板上运行软件渲染的 Gazebo（`yachiyo-sim:jazzy`）做 A2 仿真验收。
- `sim_acceptance.py` 已通过 6/8（传感器、遥控 0.22 m、松手停车、锁停优先、无心跳停车、Nav2 到位误差 0.10 m）。
- 随后 SSH 断开，`10.168.1.113` 完全 ping 不通；用户断电重启一次后仍未回到网络（10.168.1.0/24 与 192.168.137.0/24 均未发现板子）。
- LAN 直连 TCP（绑定 10.168.1.x 源地址）也超时，不是本机代理问题。

## 2. 最后已知良好状态（失联前）

- Debian 12 bookworm / aarch64 / 内核 6.1.43-rockchip-rk3588。
- `yachiyo-robot:jazzy` 1.31 GB；`yachiyo-sim:jazzy` 3.42 GB（仿真用，非自启）。
- `yachiyo-robot`、`yachiyo-bag` **enabled + active**；`/etc/yachiyo/robot.env` 为 `ESP32_PORT=/dev/esp32`、`NAV=true`。
- `check_debian.sh` 0 failure（仅未插 ESP32/LD19 的 WARN）。
- 串口验收 14/14；浏览器令牌配对/6 位手机配对/申请控制/锁停通过。
- 控制令牌在失联前刚轮换过（旧令牌因测试日志泄露已失效）；新令牌在 Docker 卷 `yachiyo-operator-data`。

## 3. 恢复步骤（板子能上电后）

1. 确认电源灯/网口/Wi-Fi 灯；优先用**网线直连**路由器，避免 Wi-Fi 重连失败。
2. 在路由器后台或 `ping`/`arp -a` 找板子新 IP；主机名 `orangepi5plus`。
3. SSH `orangepi@<IP>`（密码为用户设置的 `orangepi`，或原密钥）。
4. 先看是否只是仿真容器/高负载：
   ```bash
   uptime
   docker ps -a --format '{{.Names}} {{.Status}}' | grep -E 'yachiyo|1Panel'
   systemctl status yachiyo-robot yachiyo-bag --no-pager
   ```
   若 `yachiyo-sim` 还在跑，先 `sudo docker rm -f yachiyo-sim`；仿真镜像可保留或删除（`sudo docker rmi yachiyo-sim:jazzy`，释放 3.42 GB）。
5. 机器人栈应已 enabled 自启；跑：
   ```bash
   bash /opt/yachiyo/check_debian.sh
   ```
   若网页/心跳未就绪，等一下（脚本已内置最多 60 s 等待），仍失败看 `journalctl -u yachiyo-robot -n 100`。
6. 取新的管理令牌（旧令牌已失效，不要外发）：
   ```bash
   docker exec yachiyo-robot python3 -c 'import json;print(json.load(open("/root/.local/share/yachiyo_operator/access.json"))["controller"])'
   ```
7. 浏览器打开 `http://<IP>:8766/`，确认“实车 / 锁定”；插上 ESP32/LD19 后再做串口/电机验收。

## 4. 如果系统起不来

- 断电、拔 SD 卡，在 PC 上备份并检查分区；必要时重新烧录 Debian 12。
- 重新部署：
  ```bash
  sudo useradd -m -s /bin/bash robot 2>/dev/null || true
  sudo bash ros2/deploy/install_debian.sh --user robot --start
  bash /opt/yachiyo/check_debian.sh
  ```
- 令牌会重新生成；旧配对全部失效，需要重新配对手机。
- 固件/ROS 代码不受影响；本仓库分支 `debian-orangepi5plus-20261027` 有完整改动。

## 5. 重要限制

- **不要在这块板上跑 Gazebo/软件渲染仿真**；已验证会导致高负载失联。A2 请用 PC/WSL（Ubuntu 24.04 + ROS 2 Jazzy + Gazebo）。
- 仿真容器用 `--rm` 启动且未 enable，恢复供电不会自启；机器人服务会自启。
- 失联前 A2 只完成 6/8，最后两项（碰撞监控停车、外廓速度）没有输出，不能算通过。
