"""Build the v7 software plan: four-wheel skid-steer + IMU, ROS 2 Nav2 (Chinese PDF).

Usage: .docs-env\\Scripts\\python.exe tools\\build_plan_v7.py [--output PATH]
"""
import argparse
from datetime import date
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_full_plan as base  # noqa: E402
from build_full_plan import (S, H2, H3, P, B, table, callout, formula, figure, Heading, Story,  # noqa: E402
                             text, box, arrow, INK, MUTED, ACCENT, AMBER, AMBER_LIGHT,
                             RED, RED_LIGHT, GREEN, GREEN_LIGHT, LINE, BODY_W, MARGIN, PAGE_W, PAGE_H)
from build_full_plan_v2 import H1, PURPLE, PURPLE_LIGHT, GREY  # noqa: E402
from reportlab.graphics.shapes import Drawing, Rect, Line, Polygon
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, PageBreak, NextPageTemplate
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'v7.0'
TODAY = date(2026, 10, 18)
TEAL = colors.HexColor('#dff0f2')


def architecture():
    W = BODY_W
    d = Drawing(W, 360)
    box(d, 0, 285, 170, 62, '手机 / 低位屏网页', ['操作网关（令牌、租约、配对）', '按住才走 · 锁停'], fill=AMBER_LIGHT, stroke=AMBER)
    box(d, 190, 285, W - 190, 62, '以后接入（另立预算）', ['LD19 → slam_toolbox / AMCL · RTK → navsat_transform', 'AprilTag → apriltag_ros · 跟随节点'], fill=GREY, stroke=MUTED)
    d.add(Rect(0, 92, W, 178, rx=6, ry=6, fillColor=colors.HexColor('#f4fafb'), strokeColor=ACCENT, strokeWidth=0.8))
    text(d, 8, 257, '树莓派 4B 8 GB · Ubuntu 24.04 · ROS 2 Jazzy', 8.6, ACCENT, True, 'start')
    box(d, 12, 185, 150, 62, 'operator_gateway', ['HTTP + 令牌 · 租约/配对', '→ /cmd_vel_teleop', '锁停 → /base/stop'], fill=TEAL)
    box(d, 175, 185, 150, 62, 'Nav2', ['BT 导航 · 规划器', 'RPP / MPPI 控制器', '代价地图（超声层）'], fill=TEAL)
    box(d, 338, 185, W - 350, 62, 'robot_localization', ['EKF：轮式里程计', '+ IMU 角速度', '→ odom → base_link'], fill=TEAL)
    box(d, 12, 102, 150, 66, 'twist_mux', ['锁停 > 遥控 > 导航', '遥控 0.3 s 超时归零'], fill=TEAL)
    box(d, 175, 102, 150, 66, 'collision_monitor', ['超声 Range → 降速/停车', '+ velocity_smoother'], fill=TEAL)
    box(d, 338, 102, W - 350, 66, 'esp32_bridge', ['协议 v2 · 会话/序号/保活', '/odom · /imu · /range_*', '/base/status · 服务：清锁'], fill=TEAL)
    box(d, 60, 22, 300, 56, 'ESP32：四轮闭环 + 最终否决', ['滑移转向逆解 · 4 编码器 PI · 看门狗 250 ms', 'IMU 倾斜锁停 · 超声 · 急停/启动按钮输入'], fill=GREEN_LIGHT, stroke=GREEN)
    box(d, 380, 22, W - 380, 56, '执行', ['4 × H 桥', '4 × 编码器电机'], fill=GREY, stroke=MUTED)
    d.add(Rect(0, 0, W, 14, rx=4, ry=4, fillColor=RED_LIGHT, strokeColor=RED, strokeWidth=0.9))
    text(d, W / 2, 3.5, '实体急停 → 直流继电器：直接切断全部电机动力，不经过树莓派或 ESP32', 7.6, RED, True)
    arrow(d, 85, 285, 85, 247, AMBER, 'Wi-Fi', both=True)
    arrow(d, 87, 185, 87, 168, ACCENT)
    arrow(d, 250, 185, 220, 168, ACCENT, '/cmd_vel_nav')
    arrow(d, 162, 135, 175, 135, ACCENT)
    arrow(d, 325, 135, 338, 135, ACCENT, '/cmd_vel')
    arrow(d, 420, 168, 420, 185, ACCENT)
    arrow(d, 210, 102, 210, 78, GREEN, 'USB 串口', both=True)
    arrow(d, 360, 50, 380, 50, GREEN, both=True)
    return d


def roadmap():
    W = BODY_W
    weeks = 9
    left = 215
    scale = (W - left - 5) / weeks
    phases = [('N1 ROS 2 工作区 + 四驱 URDF + Gazebo 仿真', 0, 2, ACCENT), ('N2 esp32_bridge（协议 v2 移植 + 测试）', 0, 2, GREEN),
              ('N3 Nav2 + EKF + twist_mux + 碰撞监控', 1, 4, ACCENT), ('N4 固件四驱滑移转向 + IMU + 引脚', 1, 3, GREEN),
              ('N5 操作网关 + 手机/低位屏网页', 2, 4, AMBER), ('N6 树莓派部署（Jazzy、自启、rosbag2）', 3, 5, ACCENT),
              ('N7 固件硬件驱动（接线后）', 4, 6, GREEN), ('N8 阶段 C 测试 + Nav2 实地验证', 6, 8, RED),
              ('N9 文档与验收报告', 7, 9, PURPLE)]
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
    for wk, label in ((4, 'A 仿真通过'), (6, 'B 台架'), (8, 'C 实地')):
        x = left + wk * scale
        d.add(Line(x, 8, x, top + 4, strokeColor=RED, strokeWidth=0.9, strokeDashArray=[3, 2]))
        d.add(Polygon([x, 10, x - 4, 3, x + 4, 3], fillColor=RED, strokeColor=RED))
        text(d, x + 3, 12, label, 7, RED, True, 'start')
    return d


class PlanDoc(BaseDocTemplate):
    def __init__(self, filename):
        super().__init__(filename, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=22 * mm, bottomMargin=18 * mm,
                         title='移动版八千代 · 软件实施规划 v7（四驱 + Nav2）', author='Robot Nav 项目', subject='软件实施规划')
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
    c.drawString(MARGIN, PAGE_H - 38 * mm, '移动版八千代')
    c.setFillColor(colors.white); c.setFont('YaHeiBold', 30)
    c.drawString(MARGIN, PAGE_H - 60 * mm, '软件实施规划')
    c.setFont('YaHeiBold', 18); c.drawString(MARGIN, PAGE_H - 74 * mm, '四驱滑移转向 + IMU · 全面采用 ROS 2 Nav2')
    c.setFont('YaHei', 11.5); c.setFillColor(colors.HexColor('#d6e6ea'))
    c.drawString(MARGIN, PAGE_H - 92 * mm, '验证阶段上限约 1250 元 · ESP32 最终否决 · 树莓派 4B 8 GB · Jazzy')
    y = PAGE_H - 145 * mm
    meta = [('文档版本', f'{VERSION}（{TODAY.isoformat()}），取代 v6'),
            ('依据', '验证方案 v3 + 2026-10-18 决定：四驱、上限约 1250 元、完全引入 Nav2'),
            ('配套', '采购清单 v4（docs/purchase-list-v4-四驱验证版.csv）'),
            ('不涉及', '供电设计（按验证方案执行）'),
            ('状态', '规划已确认方向；仿真环境安装中')]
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
    c.drawString(MARGIN, PAGE_H - 12 * mm, '移动版八千代 · 软件实施规划（四驱 + Nav2）')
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

    st += H1('摘要')
    st += P('2026-10-18 的三项决定改变了 v6：<b>① 底盘改为四驱滑移转向</b>（四个普通轮、四台同型号编码器电机，不用万向轮），并加 <b>IMU</b> 修正转角；<b>② 本阶段预算上限提到约 1250 元</b>，采购 1078 元、预留 172 元；<b>③ 完全引入 ROS 2 Nav2</b>：树莓派 4B（8 GB）装 Ubuntu 24.04 + ROS 2 Jazzy，规划、控制、代价地图、行为树、碰撞监控、状态估计全部采用 Nav2 及其标准组件。')
    st += P('不变的部分：<b>ESP32 仍是最终否决</b>（协议 v2、会话、序号、250 ms 看门狗、全零指令才能启动、上电锁定）；实体急停直接切断动力；手机遥控按住才走。本阶段仍不买雷达、不上高屏、不接语音。')
    st += callout('Kotlin 写的规划、跟踪、定位、仿真将退役，由 Nav2 和 Gazebo 取代；其中的安全规则逐条迁移（第 5 章）。Kotlin 代码和测试在 Nav2 达到同等能力前保留作对照。', 'info', '已有代码怎么办')

    st += H1('1  架构')
    st += figure(architecture(), '图 1-1  Nav2 版软件结构（ROS 2 节点与话题）')
    st += B(['<b>esp32_bridge</b>（新写，Python）：协议 v2 的 ROS 2 节点。把 /cmd_vel 转成 VELOCITY 帧（20 Hz 保活），把 STATUS 转成 /odom（轮式）、/imu、8 个 /range、/base/status；提供清锁、布防服务。',
             '<b>robot_localization</b>：EKF 融合轮式里程计（平移）与 IMU 角速度（转角），解决滑移转向转角不准。',
             '<b>Nav2</b>：BT 导航、规划器、控制器（先用 Regulated Pure Pursuit，后续可换 MPPI）、速度平滑、碰撞监控（超声）。速度上限 0.10 m/s。',
             '<b>twist_mux</b>：锁停 > 手机遥控 > 导航；遥控话题 0.3 s 没有新指令自动失效。',
             '<b>operator_gateway</b>（新写，Python）：沿用现有网页的令牌、租约、配对、锁停规则，替代 Kotlin NavAuthority；不使用不带鉴权的 rosbridge 对手机开放。',
             '<b>rosbag2</b>：运行记录直接用 ROS 标准录包，取代自写黑匣子。'])

    st += H1('2  四驱滑移转向')
    st += formula(['左侧两轮 = vx − ω·B/2，右侧两轮 = vx + ω·B/2（B 为有效轮距，实测标定，通常大于几何轮距）',
                   '外廓速度约束不变：|vx| + |ω|·R ≤ 0.10 m/s；vy 必须为 0（不为 0 → 下位机锁停）',
                   '里程计：平移取四轮平均，转角以 IMU 为准（EKF），轮子转角只作参考'])
    st += table([['问题', '处理'],
                 ['原地转向时轮胎横向拖地，电流大、发热', '限制角速度；驱动和保险按转向电流选；测试项加“连续原地转 30 s 测温升”'],
                 ['转弯时轮子必然打滑，转角不可信', 'IMU 必装；EKF 只信 IMU 的转角；打滑检测（轮速与 IMU 不一致）上报'],
                 ['四台电机速度不一致', '每轮独立 PI 闭环；同侧两轮速度差超过阈值上报“单轮异常”'],
                 ['有效轮距与几何轮距不同', '标定流程：原地转 10 圈，用 IMU 积分角度反推 B']], [2.6, 3.8])

    st += H1('3  没有雷达时 Nav2 能做什么')
    st += table([['能做', '暂时不能做（等雷达）'],
                 ['手机遥控，经碰撞监控（超声）降速/停车', '建图（slam_toolbox）'],
                 ['在里程计坐标下走到相对目标点（短距离、平整地面）', '在已知地图上定位（AMCL）'],
                 ['超声写入局部代价地图，近处障碍会绕/停', '远处障碍感知、全局重规划'],
                 ['完整的 Gazebo 仿真：四驱 + IMU + 超声（+ 预留雷达）', '露天操场长距离导航（还需 RTK）']], [3.2, 3.2])
    st += callout('仿真里会同时放一个“已装雷达”的版本，提前把建图、定位、全局规划的参数调好；雷达一到只需打开开关。', 'ok', '提前准备')

    st += H1('4  软件任务')
    st += figure(roadmap(), '图 4-1  排期（A 仿真通过 / B 台架 / C 实地）')
    st += table([['任务', '内容', '完成标准', '要硬件'],
                 ['N1', 'ROS 2 工作区；四驱 URDF（xacro）；Gazebo 室内测试场景（+ 操场场景）', '仿真中键盘/网页遥控四驱底盘', '否'],
                 ['N2', 'esp32_bridge：协议 v2 移植（Python）、会话/序号/保活、STATUS → 话题、清锁/布防服务', '与固件、Kotlin 共用黄金向量；虚拟串口闭环测试通过', '否'],
                 ['N3', 'Nav2 参数（RPP、速度平滑、碰撞监控超声源、代价地图超声层）、EKF、twist_mux', '仿真中导航到目标、超声停车、遥控优先、锁停优先', '否'],
                 ['N4', '固件四驱：滑移转向逆解、vy 拒绝、已装超声掩码、IMU（I²C）、实体启动按钮、引脚表（含 MCP23017）', '原生测试通过；三方黄金向量一致', '否'],
                 ['N5', '操作网关 + 网页：令牌、租约、配对、锁停、按住才走（无横移）、低位状态页', '浏览器实测；与 twist_mux 联动', '否'],
                 ['N6', '树莓派部署：Ubuntu 24.04 + Jazzy（无 Gazebo）、systemd 开机自启、rosbag2 录包', '树莓派上用仿真下位机跑通', '树莓派'],
                 ['N7', '固件硬件驱动：PCNT 编码器、PWM、超声定时捕获、IMU、扩展板输入', '台架逐项核对', 'ESP32 + 接线'],
                 ['N8', '阶段 C 十项测试 + Nav2 实地短距离导航', '每项有 rosbag 和结论', '整车'],
                 ['N9', '文档：接线表、操作卡、验收报告', '可交评审', '否']], [0.5, 3.2, 2.0, 0.8], bold_first=True)

    st += H1('5  安全规则迁移')
    st += table([['现有规则（Kotlin / 固件）', '迁移到'],
                 ['会话号、序号、250 ms 看门狗、全零指令才能启动、上电锁定', 'ESP32 固件（已有，保留）+ esp32_bridge 遵守'],
                 ['清锁 → 布防 → 实体按钮启动', '固件 + 操作网关（清锁按钮），启动只能按车上按钮'],
                 ['外廓限速 0.10 m/s', '固件（最终）+ Nav2 velocity_smoother / 控制器限速'],
                 ['超声 ≤0.8 m 降速、≤0.5 m 停车', '固件（最终）+ Nav2 collision_monitor'],
                 ['遥控租约、配对、单一控制者、后台交还', '操作网关'],
                 ['定位过期即停', '定位看门狗节点（TF 过期 → 发锁停）'],
                 ['倾斜 4° 限速、7° 锁停（固件 10°）', '固件 + 网关读取 /imu 姿态'],
                 ['打滑/卡住检测', 'esp32_bridge：轮速与 IMU 对比；雷达到货后再加绝对位置对比'],
                 ['锁停原因中文化', '网关显示 /base/status 故障位的中文说明']], [3.0, 3.4])

    st += H1('6  ESP32 引脚预算')
    st += table([['用途', '引脚', '说明'],
                 ['4 路电机（PWM + 方向）', '8', 'LEDC PWM'],
                 ['4 路编码器 A/B', '8', 'PCNT 硬件计数；可用 34–39 仅输入脚'],
                 ['超声回波 ×6', '6', '需要精确计时，直连'],
                 ['超声触发（成对同时触发）', '3', '可放到扩展板'],
                 ['IMU + 扩展板（I²C 共用）', '2', 'SDA/SCL'],
                 ['急停状态、启动按钮、驱动故障', '3+', '放到 MCP23017 扩展板'],
                 ['合计（不用扩展板）', '约 30', '普通 ESP32 开发板可用约 25 个 → <b>不够</b>']], [2.4, 0.8, 3.2], bold_first=True)
    st += P('解决：加 MCP23017 扩展板（约 10 元，已列入采购清单 v4），或换 ESP32-S3 开发板（约 30–40 元）。')

    st += H1('7  采购变化（清单 v4）')
    st += table([['变化', '金额（元）'],
                 ['电机 2 → 4 台、轮子 2 → 4 个、轴承短轴 1 → 2 套、驱动 2 → 4 个', '+294'],
                 ['去掉前万向轮、防倾件', '−41'],
                 ['新增 IMU、实体启动按钮、MCP23017 扩展板', '+65'],
                 ['线束、结构件按四个轮位上调', '+30'],
                 ['新增采购合计', '1078'],
                 ['预留（返工、运费、差价）', '172'],
                 ['本阶段上限', '约 1250']], [4.6, 1.8], bold_first=True)

    st += H1('8  需要你确认或提供')
    st += table([['事项', '影响'],
                 ['超声实际数量与安装位置', 'URDF、代价地图、碰撞监控'],
                 ['四驱轮距、轴距、轮径、编码器每转脉冲数（可先用占位值）', 'URDF、逆解、里程计'],
                 ['IMU 型号（推荐带片上融合的 BNO085 级）', '固件驱动、EKF 参数'],
                 ['MCP23017 扩展板还是 ESP32-S3', '引脚表、N4/N7'],
                 ['树莓派重装 Ubuntu 24.04（会清空现有系统，先备份）', 'N6']], [3.6, 2.8], bold_first=True)
    return st


def main():
    parser = argparse.ArgumentParser(description='Build plan v7 PDF.')
    parser.add_argument('--output', type=Path, default=ROOT / 'docs' / '移动版八千代-软件实施规划-v7-四驱Nav2.pdf')
    args = parser.parse_args()
    base.register_fonts(); base.build_styles()
    PlanDoc(str(args.output)).multiBuild(content())
    print(str(args.output).encode('ascii', 'backslashreplace').decode())


if __name__ == '__main__':
    main()
