"""Build plan v8.2: v8.1 plus the 2026-10-27 Debian migration and real-board acceptance.

Usage: .docs-env\\Scripts\\python.exe tools\\build_plan_v8_2.py [--output PATH]
Requires the same reportlab environment as build_plan_v8.py (reportlab + the project's fonts).
"""
import argparse
from datetime import date
from pathlib import Path

import build_plan_v8 as v8
from build_plan_v8 import B, H2, P, callout, table
from build_plan_v8 import ROOT

VERSION = "v8.2"
TODAY = date(2026, 10, 27)


def content():
    st = v8.content()

    st += v8.H1("14  v8.2 增补：Debian 迁移与实机验收（2026-10-27）")

    st += H2("14.1  主控系统改为 Debian")
    st += B([
        "原“保留官方 Android 12”的约束取消。主控为香橙派 5 Plus（RK3588，arm64）+ Debian 12 bookworm / 13 trixie。",
        "Debian 不提供 ROS 2 Jazzy 二进制包，真车栈运行在官方 ros:jazzy-ros-base arm64 容器中；宿主只负责 Docker、udev、systemd 和 USB 串口。",
        "镜像 yachiyo-robot:jazzy 只装真车需要的 Nav2 服务器、robot_localization、twist_mux、rosbag2；不装 Gazebo/RViz/slam_toolbox，当前 1.31 GB。",
        "部署入口 ros2/deploy/install_debian.sh；自检 /opt/yachiyo/check_debian.sh；完整说明 docs/debian-orangepi5plus.md。",
    ])
    st += table([
        ["项目", "结果"],
        ["系统", "Debian 12 bookworm / aarch64 / 内核 6.1.43-rockchip-rk3588"],
        ["镜像", "yachiyo-robot:jazzy 1.31 GB；基础镜像 ros:jazzy-ros-base 896 MB"],
        ["服务", "yachiyo-robot、yachiyo-bag 均 enabled + active"],
        ["重启", "systemctl reboot 后 25 s SSH 恢复，约 1 min 后自检 0 failure"],
        ["自检", "check_debian.sh 0 failure（仅未插 ESP32/LD19 的 WARN）"],
    ], [1.3, 5.3], bold_first=True)

    st += H2("14.2  N5 操作网关与 N5b 语音助手")
    st += B([
        "操作网关提供手机/车上屏页面：/ 遥控台、/display.html 只读大屏；唯一控制租约（车上屏 1.5 s、手机 0.5 s），过期锁停。",
        "启动规则不变：选目标 → 滑动启动 → 车上实体按钮 → Nav2 导航；手机不能单独启动。软件锁停不限流，且不是实体急停。",
        "锁停心跳：operator_gateway 以 10 Hz 发布 /operator_lock；网关停、页面断线或板子卡死时 twist_mux 不再放行任何速度。",
        "语音助手 MCP 三工具（查询、提案、请求停止）通过 tools/nav_mcp.py 接入；2026-10-27 在板上真实 stdio 验证，返回 hardwareEnabled=true、LOCKED。",
    ])
    st += table([
        ["验收", "结果"],
        ["令牌浏览器配对", "Playwright/Chromium：加载、配对、申请控制、锁停、只读大屏；无 pageerror/console 错误"],
        ["6 位手机配对", "车上屏开放 → 手机提交 → 车上屏允许 → 手机进入实车页面并显示锁停"],
        ["MCP", "三工具可列出；get_navigation_state 返回实车锁定状态；配置不读取/打印令牌"],
    ], [1.6, 5.0], bold_first=True)

    st += H2("14.3  N6 部署与串口验收")
    st += B([
        "udev 固定 /dev/esp32（ESP32-S3 原生 USB，303a:1001）与 /dev/ld19（CP2102，10c4:ea60）；容器以 host network/IPC 运行并挂载 /dev。",
        "官方 serial_acceptance.py 在容器内用 fake_esp32.py 跑 14/14：串口建立、上电锁定、清锁 IDLE、布防 ARMED、车上按钮 RUNNING、驱动到轮子、编码器→EKF→页面位移、松手归零、超速限幅、拔线锁定、重插新会话锁定、重插后无人自走、重新清锁、页面 STOP 到 MCU。",
        "修复：nav:=false 手动模式下 twist_mux 原固定输出 cmd_vel_muxed，而碰撞监控节点只在 Nav2 启动时存在，桥接订阅的 /cmd_vel 收不到遥控；现在按 nav 选择输出话题，手动模式直接 cmd_vel。",
        "有里程计后 Nav2 完整栈可激活：controller_server、planner_server、bt_navigator 均 active [3]。",
    ])
    st += table([
        ["测试", "证据"],
        ["串口级联测", "14/14；驱动 39 帧 / 313 ticks；页面位移 0.15 m；超速限到 100 mm/s"],
        ["整机重启", "25 s SSH 恢复；两个服务自动 active；约 1 min 后自检 0 failure"],
        ["浏览器 E2E", "令牌配对、申请控制、锁停、只读大屏；移动视口 6 位配对通过"],
        ["代码回归", "Node 74/74；Python 29/29；部署脚本 0 failure；shellcheck/hadolint 0"],
    ], [1.6, 5.0], bold_first=True)

    st += H2("14.4  固件与测试证据")
    st += table([
        ["项目", "结果"],
        ["协议向量", "firmware/esp32/tests/check_vectors.py 6/6（板上）"],
        ["C++ 原生", "run_native.py 32 组（g++ 12.2，C++11，-Werror -pedantic，板上）"],
        ["PlatformIO", "Windows pio run -e esp32s3 成功：firmware.bin 265205 B；RAM 5.8% / Flash 7.9%"],
        ["修复", "Windows CRLF 导致 record_bag.sh 在容器内 shebang 失败；新增 .gitattributes 强制脚本 LF"],
        ["镜像瘦身", "去掉 Nav2 元包/slam_toolbox 后不再拉入 Gazebo/RViz/Qt/ffmpeg，构建约 5 分钟"],
        ["助手配置", "修复 configure_nav_mcp.py 把 venv bin/python resolve 成系统解释器的问题；10 项单测通过"],
    ], [1.4, 5.2], bold_first=True)

    st += H2("14.5  仍未完成（硬件/环境边界）")
    st += table([
        ["事项", "状态"],
        ["真实 ESP32/LD19 串口、电机、实车运动", "未接线；串口协议已用 fake_esp32.py 验证"],
        ["真实导航、2 小时续航、实体手机/触摸屏", "未测"],
        ["Gazebo 仿真回归（A2）", "已尝试：sim_acceptance 6/8；板上软件渲染高负载后失联，应在 PC/WSL 跑，勿在板上跑"],
        ["N7 硬件驱动、N8/N9 台架/实地", "需引脚表、到货与接线"],
        ["付费语音模型、Git 历史改写、删除旧代码", "需项目所有者确认/密钥"],
    ], [2.2, 4.4], bold_first=True)
    st += callout("结论：软件、Debian 部署、串口协议、网关/助手、固件编译与浏览器操作已在本轮完成并留下证据；"
                  "凡需要真实传感器/电机、第二台设备或付费密钥的项目，仍必须按第 11 章独立验收，不能因本轮通过而放行实车运动。")

    st += H2("14.6  版本结论")
    st += B([
        "v8.2 取代 v8.1 作为当前实施依据；v8.1 PDF 保留作对照。",
        "安全边界不变：ESP32 最终否决、250 ms 看门狗、实体急停独立、软件锁停不等于实体急停。",
        "下一步按 N7（接线/驱动）→ N8（台架）→ N9（实地）推进，不跳过任何验收关口。",
    ])
    return st


class PlanDoc(v8.PlanDoc):
    def __init__(self, filename):
        super().__init__(filename)
        self.title = "移动版八千代 · 整合规划 v8.2"


def main():
    parser = argparse.ArgumentParser(description="Build the consolidated plan v8.2 PDF.")
    parser.add_argument("--output", type=Path, default=ROOT / "docs" / "移动版八千代-整合规划-v8.2.pdf")
    args = parser.parse_args()

    v8.VERSION = VERSION
    v8.TODAY = TODAY
    v8.base.register_fonts()
    v8.base.build_styles()
    PlanDoc(str(args.output)).multiBuild(content())
    print(str(args.output).encode("ascii", "backslashreplace").decode())


if __name__ == "__main__":
    main()
