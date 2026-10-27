# A2 仿真验收（PC / WSL2，不在香橙派上跑）

> 结论先说：**不要在香橙派上跑 Gazebo**。实测软件渲染会把板子打到高负载失联；A2 应在 PC 或 WSL2（Ubuntu 24.04）上跑。

## 1. 环境

- Windows 11 + WSL2 Ubuntu 24.04（已装 Docker），或一台 x86_64 Ubuntu 24.04 机器。
- Docker 可用；首次构建会下载 ROS 2 Jazzy/Gazebo 依赖（约 2–3 GB）。
- 不需要在主机装 ROS；全部在容器内。
- 有桌面/GPU 时可看 Gazebo 界面；无桌面用 `gui:=false`。

## 2. 构建镜像（仓库根目录）

```bash
# 真车运行时镜像（也是 sim 的基础镜像）
docker build -f ros2/deploy/debian/Dockerfile -t yachiyo-robot:jazzy .

# 仿真镜像：在上面的基础上加 ros-jazzy-ros-gz
docker build -f ros2/deploy/debian/Dockerfile.sim -t yachiyo-sim:jazzy .
```

`Dockerfile.sim` 的 `FROM yachiyo-robot:jazzy` 在 x86_64 上会拉 amd64 的 `ros:jazzy-ros-base`，无需改文件。

## 3. 启动仿真（无操作网关，跑 sim_acceptance）

```bash
# 终端 A：headless Gazebo + Nav2；operator:=false 让验收脚本自己发锁心跳
docker run --rm --name yachiyo-sim \
  --network host --ipc host \
  -v "$PWD":/repo \
  yachiyo-sim:jazzy \
  ros2 launch yachiyo_bringup sim.launch.py gui:=false operator:=false

# 等日志出现 "Managed nodes are active"（约 10–30 s）
```

```bash
# 终端 B：跑官方验收（8 项）
docker exec yachiyo-sim bash -lc \
  'source /opt/ros/jazzy/setup.bash; source /ws/install/setup.bash; python3 /repo/ros2/tools/sim_acceptance.py'
```

期望：`8/8 checks passed`（传感器、遥控、松手停车、锁停优先、无心跳停车、Nav2 到位、碰撞监控停车、外廓速度）。

## 4. 启动操作网关，跑 operator_acceptance（20 项）

```bash
# 终端 A：operator:=true 才会启动网关；换端口避免 Windows 保留区
docker run --rm --name yachiyo-sim \
  --network host --ipc host \
  -v "$PWD":/repo \
  yachiyo-sim:jazzy \
  ros2 launch yachiyo_bringup sim.launch.py gui:=false operator:=true operator_port:=18766

# 终端 B：等网页出现
OPERATOR_URL=http://127.0.0.1:18766 \
docker exec -e OPERATOR_URL=http://127.0.0.1:18766 yachiyo-sim bash -lc \
  'source /opt/ros/jazzy/setup.bash; source /ws/install/setup.bash; python3 /repo/ros2/tools/operator_acceptance.py'
```

期望：`20/20 checks passed`。脚本使用仿真自己的凭据目录，不打印令牌。

## 5. 常见问题

| 现象 | 处理 |
|---|---|
| Gazebo 启动即崩 | 不要加 `--device /dev/dri` + `LIBGL_ALWAYS_SOFTWARE`；PC 有 GPU 时让 Ogre2 用硬件 EGL；无 GPU 时用 `LIBGL_ALWAYS_SOFTWARE=1` 且不传 DRI 设备 |
| `base_link→odom` 超时 | 等 Gazebo 先发布 `/clock`、`/odom`、`/imu/data`；Nav2 lifecycle 会自动重试 |
| 遥控/Nav2 不动 | 检查是不是 `operator:=true` 把默认 LOCKED 带进来；跑 `sim_acceptance.py` 时用 `operator:=false` |
| 8766 端口被 Windows 保留 | 用 `operator_port:=18766`，验收脚本设 `OPERATOR_URL` |
| 容器退出 | `docker logs yachiyo-sim`；首次构建/启动较慢，先等 30 s |

## 6. 结果记录

跑通后把 `8/8`、`20/20` 和 `docs/verification.md` 的 A2 段更新。**不要**把 PC 仿真结果当成实车验收；实车仍需 ESP32/LD19/电机/2 小时独立验收。
