"""Build the next-steps plan (N5-N9) for 移动版八千代 (Chinese PDF).

Usage: .docs-env\\Scripts\\python.exe tools\\build_next_steps.py [--output PATH]
"""
import argparse
from datetime import date
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_full_plan as base  # noqa: E402
from build_full_plan import (S, H2, H3, P, B, table, callout, figure, Heading, Story,  # noqa: E402
                             text, box, arrow, INK, MUTED, ACCENT, AMBER, AMBER_LIGHT,
                             RED, RED_LIGHT, GREEN, GREEN_LIGHT, LINE, BODY_W, MARGIN, PAGE_W, PAGE_H)
from build_full_plan_v2 import H1, PURPLE, GREY  # noqa: E402
from reportlab.graphics.shapes import Drawing, Rect, Line, Polygon
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, PageBreak, NextPageTemplate
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'v1.0'
TODAY = date(2026, 10, 18)
TEAL = colors.HexColor('#dff0f2')


def gateway_diagram():
    W = BODY_W
    d = Drawing(W, 210)
    box(d, 0, 140, 150, 60, '手机 / 低位屏网页', ['令牌登录 · 申请控制', '按住才走 · 锁停'], fill=AMBER_LIGHT, stroke=AMBER)
    box(d, 175, 120, 190, 80, 'operator_gateway（新）', ['HTTP + 令牌 + 租约 + 配对', '沿用现有网页的接口约定', '后台交还 · 速率限制'], fill=TEAL)
    box(d, 390, 140, W - 390, 60, '语音助手（以后）', ['MCP：查询 · 提案 · 停止'], fill=GREY, stroke=MUTED)
    box(d, 0, 15, 120, 70, 'twist_mux', ['/cmd_vel_teleop', '/operator_lock'], fill=TEAL)
    box(d, 135, 15, 120, 70, 'Nav2', ['navigate_to_pose', '（地图点选目标）'], fill=TEAL)
    box(d, 270, 15, 120, 70, 'esp32_bridge', ['~/clear · ~/arm', '/diagnostics'], fill=TEAL)
    box(d, 405, 15, W - 405, 70, '状态', ['/odometry/filtered', '/range/* · 碰撞监控'], fill=TEAL)
    arrow(d, 150, 170, 175, 170, AMBER, 'Wi-Fi', both=True)
    arrow(d, 390, 170, 365, 170, MUTED, dash=[3, 2])
    for x in (60, 195, 330):
        arrow(d, 270, 120, x, 85, ACCENT)
    arrow(d, 455, 85, 330, 120, ACCENT)
    return d


def roadmap():
    W = BODY_W
    weeks = 6
    left = 205
    scale = (W - left - 5) / weeks
    phases = [('N5 操作网关 + 手机网页（前后 + 原地转）', 0, 2, AMBER), ('N5b 语音助手 MCP 接口迁到网关', 1.5, 2.5, PURPLE),
              ('N6 树莓派：备份 → 重装 Ubuntu 24.04 → Jazzy', 1, 2, ACCENT), ('N6b 开机自启、串口别名、rosbag2', 2, 3, ACCENT),
              ('N7 固件硬件驱动（引脚表定稿后）', 2, 4, GREEN), ('N8 台架测试（车轮悬空）', 3.5, 4.5, RED),
              ('N8b 实地测试 10 项 + Nav2 短距导航', 4.5, 6, RED), ('N9 接线表、操作卡、验收报告', 4.5, 6, PURPLE)]
    row = 15
    H = len(phases) * row + 40
    d = Drawing(W, H)
    top = H - 22
    for wk in range(0, weeks + 1):
        x = left + wk * scale
        d.add(Line(x, 8, x, top + 4, strokeColor=LINE, strokeWidth=0.4))
        text(d, x, top + 8, f'W{wk}', 6.8, MUTED)
    for i, (name, a, b, col) in enumerate(phases):
        y = top - (i + 1) * row
        text(d, 0, y + 3, name, 7.2, INK, anchor='start')
        d.add(Rect(left + a * scale, y, (b - a) * scale, 10, rx=2, ry=2, fillColor=col, strokeColor=None))
    for wk, label in ((2.5, '网关 + 树莓派就绪'), (4.5, 'B 台架'), (6, 'C 实地')):
        x = left + wk * scale
        d.add(Line(x, 8, x, top + 4, strokeColor=RED, strokeWidth=0.9, strokeDashArray=[3, 2]))
        d.add(Polygon([x, 10, x - 4, 3, x + 4, 3], fillColor=RED, strokeColor=RED))
        text(d, x - 3, 12, label, 7, RED, True, 'end')
    return d


class PlanDoc(BaseDocTemplate):
    def __init__(self, filename):
        super().__init__(filename, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=22 * mm, bottomMargin=18 * mm,
                         title='移动版八千代 · 下一步实施计划（N5–N9）', author='Robot Nav 项目', subject='下一步实施计划')
        frame = Frame(MARGIN, 18 * mm, BODY_W, PAGE_H - 40 * mm, id='body')
        self.addPageTemplates([PageTemplate('cover', [Frame(0, 0, PAGE_W, PAGE_H, id='c')], onPage=cover_page),
                               PageTemplate('body', [frame], onPage=body_page)])
        self._h = 0

    def beforeDocument(self):
        self._h = 0

    def afterFlowable(self, flowable):
        if isinstance(flowable, Heading) and flowable.toc_level < 2:
            key = f'h{self._h}'; self._h += 1
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(flowable.plain, key, level=flowable.toc_level, closed=flowable.toc_level > 0)
            self.notify('TOCEntry', (flowable.toc_level, flowable.plain, self.page - 1, key))


def cover_page(c, doc):
    c.saveState()
    c.setFillColor(INK); c.rect(0, PAGE_H - 120 * mm, PAGE_W, 120 * mm, stroke=0, fill=1)
    c.setFillColor(ACCENT); c.rect(0, PAGE_H - 123 * mm, PAGE_W, 3 * mm, stroke=0, fill=1)
    c.setFillColor(colors.HexColor('#8fc3cb')); c.setFont('YaHei', 11)
    c.drawString(MARGIN, PAGE_H - 38 * mm, '移动版八千代 · 四驱 + Nav2')
    c.setFillColor(colors.white); c.setFont('YaHeiBold', 30)
    c.drawString(MARGIN, PAGE_H - 60 * mm, '下一步实施计划')
    c.setFont('YaHeiBold', 18); c.drawString(MARGIN, PAGE_H - 74 * mm, 'N5 操作网关 · N6 树莓派 · N7 固件驱动 · N8 测试')
    c.setFont('YaHei', 11.5); c.setFillColor(colors.HexColor('#d6e6ea'))
    c.drawString(MARGIN, PAGE_H - 92 * mm, '承接规划 v7；仿真验收 7/7 已通过')
    y = PAGE_H - 145 * mm
    meta = [('文档版本', f'{VERSION}（{TODAY.isoformat()}）'),
            ('依据', '软件实施规划 v7（四驱滑移转向 + IMU，完全引入 Nav2）'),
            ('本文范围', '当前进度、N5–N9 的具体做法、需要你决定或提供的事项'),
            ('状态', '待确认第 6 章的决定后开工')]
    for k, v in meta:
        c.setFillColor(MUTED); c.setFont('YaHei', 9.5); c.drawString(MARGIN, y, k)
        c.setFillColor(INK); c.setFont('YaHei', 10.5); c.drawString(MARGIN + 26 * mm, y, v)
        y -= 9 * mm
    c.restoreState()


def body_page(c, doc):
    c.saveState()
    c.setStrokeColor(LINE); c.setLineWidth(0.5)
    c.line(MARGIN, PAGE_H - 14 * mm, PAGE_W - MARGIN, PAGE_H - 14 * mm)
    c.setFont('YaHei', 7.8); c.setFillColor(MUTED)
    c.drawString(MARGIN, PAGE_H - 12 * mm, '移动版八千代 · 下一步实施计划（N5–N9）')
    c.drawRightString(PAGE_W - MARGIN, PAGE_H - 12 * mm, f'{VERSION} · {TODAY.isoformat()}')
    c.line(MARGIN, 13 * mm, PAGE_W - MARGIN, 13 * mm)
    c.drawString(MARGIN, 9 * mm, '台架与实体测试未通过前，固件电机输出保持编译期禁用')
    c.drawRightString(PAGE_W - MARGIN, 9 * mm, f'第 {doc.page - 1} 页')
    c.restoreState()


def content():
    st = Story()
    st += [NextPageTemplate('body'), PageBreak()]
    toc = TableOfContents(); toc.levelStyles = [S['toc1'], S['toc2']]
    st += [Paragraph('目录', S['h1']), toc]

    st += H1('1  当前进度（2026-10-18）')
    st += table([['任务', '状态', '证据'],
                 ['N1 ROS 2 工作区、四驱 URDF、Gazebo 场景', '<b>完成</b>', 'WSL2 robotnav-ros：Jazzy + Nav2 1.3.13 + Gazebo 8.15；URDF 校验通过'],
                 ['N2 esp32_bridge（协议 v2 移植）', '<b>完成</b>', '10 项单元测试（黄金向量、拆包、会话、里程计、陀螺仪、有效轮距）'],
                 ['N3 Nav2 + EKF + twist_mux + 碰撞监控', '<b>完成</b>', '仿真验收 7/7：遥控、松手停车、锁停优先、导航误差 0.10 m、方块前 0.58 m 停车、限速 ≤ 0.10 m/s'],
                 ['N4 固件四驱模式', '<b>完成</b>', '32 组原生测试：滑移转向逆解、拒绝横移、已装超声、按钮启动'],
                 ['N5 操作网关 + 手机网页', '下一步', '本文第 2 章'],
                 ['N6 树莓派部署', '下一步（需重装系统）', '本文第 3 章'],
                 ['N7 固件硬件驱动', '等引脚表定稿', '本文第 4 章'],
                 ['N8 台架与实地测试', '等硬件', '本文第 5 章']], [2.4, 1.2, 2.8], bold_first=True)

    st += H1('2  N5 操作网关与手机网页')
    st += figure(gateway_diagram(), '图 2-1  操作网关在 ROS 2 中的位置')
    st += P('Nav2 本身不管“谁有权开车”。操作网关把现有网页的规则搬到 ROS 2：只有一个控制者、短租约、断线即停、锁停任何人都能按。手机通过 HTTP 访问网关，<b>不直接接入 ROS</b>（不带鉴权的 rosbridge 不对手机开放）。')
    st += table([['功能', '做法'],
                 ['登录与角色', '控制令牌（车上屏/电脑）、配对手机（6 位配对码，车上确认）、只读令牌；常量时间比较'],
                 ['申请控制', '单一租约；手机 0.5 s、车上屏 1.5 s 心跳；超时或页面切到后台 → 交还并锁停'],
                 ['按住才走', '网页摇杆（前进/后退 + 原地转，无横移）→ 网关以 20 Hz 发 /cmd_vel_teleop；松手或断线 → twist_mux 0.3 s 后失效'],
                 ['锁停', '任何已登录角色都可按，不需要租约：发 /operator_lock = true，并调用 esp32_bridge 的停止'],
                 ['清锁与启动', '网页“清锁”→ esp32_bridge ~/clear；“准备启动”→ ~/arm；最后必须按<b>车上的启动按钮</b>'],
                 ['导航', '地图点选目标 → Nav2 navigate_to_pose；取消 → 取消动作；进度与失败原因显示在网页'],
                 ['状态显示', '下位机状态与故障中文、急停、超声距离、碰撞监控动作、倾斜角、打滑提示'],
                 ['语音助手（N5b）', '原 MCP 三个工具（查询、提案、请求停止）改连网关；提案仍需人工采纳']], [1.4, 5.0], bold_first=True)
    st += B(['实现：Python（rclpy + 标准库 HTTP 服务），复用现有 web/public/remote 页面，接口改动尽量小。',
             '测试：网关单元测试（租约、配对、速率限制、后台交还）；仿真联调（网页遥控车在 Gazebo 里动、锁停优先）；浏览器实测。'])

    st += H1('3  N6 树莓派部署')
    st += callout('重装系统会清空树莓派现有内容。开工前请你先备份 SD 卡（整卡镜像），并确认可以重装。SSH 密钥和 Wi-Fi 密码由你在烧录工具里自己填写，我不经手。', 'warn', '需要你先做')
    st += table([['步骤', '内容', '谁来做'],
                 ['1', '备份现有 SD 卡（整卡镜像）', '你'],
                 ['2', 'Raspberry Pi Imager 烧录 Ubuntu Server 24.04 LTS 64 位；在烧录工具里设主机名、用户、SSH 公钥、Wi-Fi', '你（约 15 分钟）'],
                 ['3', '运行 ros2/tools/setup_jazzy.sh --no-sim（不装 Gazebo）', '我（远程 SSH）或你按说明执行'],
                 ['4', '复制工作区并编译（树莓派上约 2–5 分钟）', '我'],
                 ['5', 'udev 规则：ESP32 串口固定为 /dev/esp32（按 USB 芯片 ID）', '我'],
                 ['6', 'systemd 服务：开机自动启动 robot.launch.py；崩溃自动重启但保持下位机锁定', '我'],
                 ['7', 'rosbag2 录包服务：按大小滚动，保留最近若干次运行', '我'],
                 ['8', '验收：断电重启后服务自起；拔插串口能重连且保持锁定；手机能登录', '我 + 你']], [0.5, 4.6, 1.3], bold_first=True)
    st += P('硬件检查（你确认）：5.1 V 3 A 电源、散热片或风扇、SD 卡 ≥ 32 GB（A2 级）。')

    st += H1('4  N7 固件硬件驱动与引脚')
    st += callout('四台电机（PWM+方向 8 个）、四路编码器 A/B（8 个）、IMU 与扩展板 I²C（2 个）已占 18 个引脚；6 路超声回波还要 6 个能精确计时的引脚。普通 ESP32 开发板除去开机脚、Flash 脚、USB 串口后，只剩 5 个回波可用，第 6 个只能占开机脚（GPIO0），可能导致无法正常启动。', 'stop', '引脚不够：需要你决定')
    st += table([['方案', '优点', '缺点'],
                 ['A. 换 ESP32-S3 开发板（推荐）', '6 路超声回波、四驱、编码器、IMU 都直连；原生 USB', '约 35 元（从预留出）；固件改编译目标；低速信号仍走扩展板'],
                 ['B. 保留现有 ESP32，超声 4 路', '不花钱', '只有前后各 2 路，侧面盲区，原地转向更要限速'],
                 ['C. 保留 ESP32，6 路，第 6 路用开机脚', '不花钱', '有开机失败风险，不推荐']], [2.2, 2.4, 1.8], bold_first=True)
    st += H3('方案 A 的引脚建议（ESP32-S3，接线前再核对开发板丝印）')
    st += table([['用途', '引脚', '说明'],
                 ['电机 PWM ×4 / 方向 ×4', 'GPIO 4–7 / 15–18', 'LEDC 20 kHz'],
                 ['编码器 A/B ×4', 'GPIO 8–14、21', 'PCNT 硬件计数；5 V 编码器需分压到 3.3 V'],
                 ['超声回波 ×6', 'GPIO 38–42、47', '定时捕获；Echo 5 V 必须分压'],
                 ['I²C（IMU、扩展板）', 'GPIO 1 / 2', '4.7 kΩ 上拉'],
                 ['超声触发 ×3（成对同时触发）', '扩展板 MCP23017', '触发脉冲经 I²C 约 0.1 ms，满足 ≥10 µs；计时以回波上升沿为准'],
                 ['急停状态、启动按钮、驱动故障', '扩展板 MCP23017', '低速信号'],
                 ['不要用', 'GPIO 0、3、45、46；19/20；26–37', '开机脚；USB；Flash/PSRAM（R8 版占用 35–37）']], [2.4, 1.6, 2.4], bold_first=True)
    st += P('直连共 24 个引脚，另有 6 路低速信号走扩展板（采购清单 v4 已列 MCP23017）。')
    st += B(['驱动逐项实现：PCNT 编码器 → 四轮 PI（已测）→ PWM；超声定时捕获（成对触发调度已测）；IMU 读取（I²C）→ 倾斜锁停（已测）；启动按钮消抖。',
             '电机输出仍由编译开关禁止，直到你确认台架测试开始。'])

    st += H1('5  N8 测试')
    st += table([['阶段', '内容', '通过标准'],
                 ['B 台架（车轮悬空）', '单轮方向、编码器正反转、四轮同步、急停断电、拔串口停车、ESP32 重启后锁定、超声停车', '每项有 rosbag 和结论；任何一项失败不落地'],
                 ['C 实地（平整地面）', '直行 3 m、原地转、带电池短时运行、连续原地转 30 s 测温升、有效轮距标定（原地转 10 圈对比 IMU）', '每项有 rosbag；温升可接受'],
                 ['C+ Nav2', '里程计坐标下 2–3 m 短距离点到点；超声碰撞监控实测停车距离', '到达误差 < 0.15 m；停车距离 ≥ 0.5 m']], [1.4, 3.4, 1.6], bold_first=True)

    st += H1('6  需要你决定或提供')
    st += table([['事项', '影响', '建议'],
                 ['引脚方案 A / B / C', 'N7、采购', 'A：ESP32-S3（约 35 元）'],
                 ['树莓派备份并同意重装 Ubuntu 24.04', 'N6', '先整卡备份'],
                 ['超声数量与安装位置', 'URDF、碰撞监控', '6 路：前 2、后 2、侧前 2'],
                 ['四驱轮距、轴距、轮径、编码器每转脉冲数', '里程计、逆解', '到货后量；先用占位值'],
                 ['IMU 型号', '驱动、EKF', 'BNO085 级（带片上融合）'],
                 ['电机驱动板型号（PWM+方向，还是 IN1/IN2）', '引脚表', '优先 PWM+方向，省引脚']], [2.6, 1.4, 2.4], bold_first=True)
    st += figure(roadmap(), '图 6-1  下一步排期（N7、N8 取决于到货与接线时间）')
    return st


def main():
    parser = argparse.ArgumentParser(description='Build next-steps PDF.')
    parser.add_argument('--output', type=Path, default=ROOT / 'docs' / '移动版八千代-下一步实施计划-N5-N9.pdf')
    args = parser.parse_args()
    base.register_fonts(); base.build_styles()
    PlanDoc(str(args.output)).multiBuild(content())
    print(str(args.output).encode('ascii', 'backslashreplace').decode())


if __name__ == '__main__':
    main()
