"""Build the v6 software plan for 《移动版八千代：1000元硬上限验证方案 v3》 (Chinese PDF).

Usage: .docs-env\\Scripts\\python.exe tools\\build_plan_v6.py [--output PATH]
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
VERSION = 'v6.0'
TODAY = date(2026, 10, 18)


def architecture():
    W = BODY_W
    d = Drawing(W, 300)
    box(d, 0, 215, 190, 70, '手机（人工遥控）', ['按住才走 · 松手即停', '前进/后退 + 原地转', '租约 0.5 s，断线即停'], fill=AMBER_LIGHT, stroke=AMBER)
    box(d, 210, 215, W - 210, 70, '16 寸便携屏（低位，可选）', ['只读状态页：超声、编码器、故障', '不作为运动安全验证的一部分'], fill=GREY, stroke=MUTED)
    box(d, 40, 112, 330, 80, '树莓派 4B：底盘服务（Kotlin/JVM，底盘验证模式）', ['串口会话/序号/时效 · 串口断开即停', '读超声 → 降速/停车 · 里程计（预留）', '手动遥控接口 · 运行记录 · 台架测试页'], fill=colors.HexColor('#dff0f2'))
    box(d, 390, 112, W - 390, 80, '已写好、本阶段关闭', ['麦轮/全向规划 · LD19', 'RTK · 跟随 · 语音', '（另立预算后启用）'], fill=colors.white, stroke=MUTED)
    box(d, 40, 22, 330, 70, 'ESP32：两轮闭环 + 最终否决', ['协议 v2（vx/vy/ω 保留，vy 必须为 0）', '左右编码器 · PI 轮速 + 加减速限幅', '250 ms 看门狗 · 超声错时触发 · 急停/启动输入'], fill=GREEN_LIGHT, stroke=GREEN)
    box(d, 390, 22, W - 390, 70, '执行', ['2 × 独立 H 桥', '左右 12 V 编码器减速电机'], fill=GREY, stroke=MUTED)
    d.add(Rect(0, 0, W, 16, rx=4, ry=4, fillColor=RED_LIGHT, strokeColor=RED, strokeWidth=0.9))
    text(d, W / 2, 4, '实体急停 → 直流继电器：直接切断电机动力，不经过树莓派或 ESP32', 7.8, RED, True)
    arrow(d, 95, 215, 140, 192, AMBER, 'Wi-Fi', both=True)
    arrow(d, 300, 215, 260, 192, MUTED, dash=[3, 2])
    arrow(d, 205, 112, 205, 92, GREEN, 'USB 串口', both=True)
    arrow(d, 370, 57, 390, 57, GREEN, both=True)
    return d


def roadmap():
    W = BODY_W
    weeks = 8
    left = 205
    scale = (W - left - 5) / weeks
    phases = [('S1 固件两驱模式 + 原生测试', 0, 1, GREEN), ('S2 底盘验证模式（无定位手动遥控）', 0, 2, ACCENT),
              ('S3 树莓派串口 + 部署（Java 17、自启）', 1, 3, ACCENT), ('S4 遥控页两驱版 + 状态/台架页', 1, 3, AMBER),
              ('S5 运行记录（黑匣子）+ 回放', 2, 3, ACCENT), ('S6 固件硬件驱动（引脚表确定后）', 2, 4, GREEN),
              ('S7 阶段 C 测试记录（10 项）', 4, 7, RED), ('S8 文档：接线表、操作卡、验收报告', 5, 8, PURPLE)]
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
    for wk, label in ((3, 'A'), (5, 'B'), (7, 'C')):
        x = left + wk * scale
        d.add(Line(x, 8, x, top + 4, strokeColor=RED, strokeWidth=0.9, strokeDashArray=[3, 2]))
        d.add(Polygon([x, 10, x - 4, 3, x + 4, 3], fillColor=RED, strokeColor=RED))
        text(d, x + 3, 12, label, 7, RED, True, 'start')
    return d


class PlanDoc(BaseDocTemplate):
    def __init__(self, filename):
        super().__init__(filename, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=22 * mm, bottomMargin=18 * mm,
                         title='移动版八千代 · 软件实施规划 v6（1000 元验证版）', author='Robot Nav 项目', subject='软件实施规划')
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
    c.setFont('YaHeiBold', 18); c.drawString(MARGIN, PAGE_H - 74 * mm, '对齐《1000 元硬上限验证方案 v3》')
    c.setFont('YaHei', 11.5); c.setFillColor(colors.HexColor('#d6e6ea'))
    c.drawString(MARGIN, PAGE_H - 92 * mm, '低位两驱 · 安全链 · 串口通信 · 超声停车 · 人工遥控')
    y = PAGE_H - 145 * mm
    meta = [('文档版本', f'{VERSION}（{TODAY.isoformat()}），取代 v5 的本阶段部分'),
            ('依据', '验证方案 v3 与采购清单 v3（硬件与预算以其为准）'),
            ('本文范围', '软件：本阶段任务、已有代码去留、测试支持、待确认事项'),
            ('不涉及', '采购与供电设计（按验证方案执行）'),
            ('状态', '规划，待确认后开工')]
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
    c.drawString(MARGIN, PAGE_H - 12 * mm, '移动版八千代 · 软件实施规划（1000 元验证版）')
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
    st += P('按验证方案 v3，本阶段只回答一个问题：<b>它能不能安全地动起来、停得下来、听得懂底层命令</b>。硬件收缩为低位两驱底盘（左右编码器电机 + 前万向轮）、两路 H 桥、12 V 铅酸电池、实体急停继电器，复用树莓派 4B、ESP32 和 4–6 个超声波。不买雷达、不上四麦轮、不装 24 寸高屏、不接云端语音。')
    st += P('软件的对应调整：<b>① ESP32 改为两驱模式</b>（协议 v2 的 vx / vy / ω 字段保留，本阶段 vy 必须为 0）；<b>② 树莓派新增“底盘验证模式”</b>（不需要定位即可人工遥控，只依靠超声和下位机保护）；<b>③ 为阶段 C 的 10 项实体测试准备工具</b>（台架测试页、运行记录、测试记录表）。')
    st += callout('前几轮已写好的四麦轮、全向规划、LD19 雷达、RTK 定位、胸牌跟随、语音相关代码全部保留在仓库里，测试照常运行，但本阶段关闭，不作为本阶段验收内容，也不占用 1000 元预算。以后另立预算启用时可以直接使用。', 'info', '已有代码不浪费')

    st += H3('本阶段承诺 / 不承诺')
    st += table([['承诺（软件侧）', '不承诺（与验证方案一致）'],
                 ['两轮方向、编码器、PI 轮速、加减速限幅', '四麦轮横移'],
                 ['串口序号/会话/时效，命令超时停车，串口断开停车', '二维雷达建图、SLAM、Nav2'],
                 ['急停状态上报，驱动故障停车，ESP32 重启后保持锁定', '自主导航、定点导航'],
                 ['超声前后近距降速/停车（错时触发，Echo 电平保护）', '自动跟随'],
                 ['手机人工遥控（按住才走）', '带 24 寸高屏运行、过坡、过砖路'],
                 ['运行记录与 10 项测试记录', '实时语音与底盘整合、无人看守运行']], [3.2, 3.2])

    st += H1('1  本阶段架构')
    st += figure(architecture(), '图 1-1  1000 元验证版的软件分工')
    st += B(['<b>ESP32 是最终否决</b>：看门狗、超声停车、急停输入、驱动故障都在下位机本地生效，树莓派失联或死机也能停。',
             '<b>树莓派只做底盘服务</b>：转发人工遥控、读状态、做超声降速、记录运行；不做导航计算。',
             '<b>急停是硬件</b>：急停按钮通过失电释放的直流继电器切断电机动力；软件只读取它的状态并上报。'])

    st += H1('2  与验证方案对照：需要调整的地方')
    st += table([['验证方案 v3 的要求', '现有代码情况', '本阶段调整'],
                 ['两驱，不写四麦轮运动学，协议预留 vx/vy/wz', '协议 v2 已有 vx/vy/ω；固件只有麦轮逆解', '固件加两驱逆解（左 = vx − ω·b/2，右 = vx + ω·b/2）；两驱模式下 vy ≠ 0 视为越限并锁停'],
                 ['4–6 个超声波，前后近距停车', '固件按 8 路设计，任一路无效即锁停', '增加“已安装超声”掩码，只检查实际装的路数；未装的路不算故障'],
                 ['左右编码器测速', 'STATUS 有 4 路编码器', '左右轮占前左/前右两路，其余两路固定为 0 并标注未用'],
                 ['电机驱动故障停车、急停状态上报', '已有驱动故障与急停输入', '保持；接线确定后接实际引脚'],
                 ['人工遥控接口', '手动遥控要求先有定位', '新增底盘验证模式：不需要定位即可遥控；仍受超声、看门狗、外廓限速约束'],
                 ['不买无线急停和遥控启动钥匙', '固件默认“允许手机启动”且要求钥匙和无线接收器', '本阶段关闭手机启动；清锁后须按车上实体启动按钮（约 5 元，线束预算内）'],
                 ['没有 IMU', '近期加了倾斜保护，默认要求 IMU', '本阶段倾斜保护关闭（固件 0、树莓派不要求 IMU）；低位底盘重心低，风险可接受'],
                 ['不装高屏，16 寸屏低位显示', '大屏只读页已有', '复用为低位状态页（超声、编码器、故障、电池电压预留）'],
                 ['预留 ROS 2 包结构', '现有服务是 Kotlin，不是 ROS', '本阶段不引入 ROS；以后加雷达/Nav2 时再写一个薄的 ROS 2 适配节点（/cmd_vel、/odom 与现有串口协议互转）']], [2.1, 2.0, 2.3])
    st += callout('超声只装前后时，两驱原地转向时车角会扫过侧面盲区。软件把原地转向的速度压到外廓 0.10 m/s 以内，并建议在实体测试前在侧前方各补一路（已有 6 路时）。', 'warn', '侧向盲区')

    st += H1('3  软件任务')
    st += figure(roadmap(), '图 3-1  软件排期（A/B/C 对应验证方案的三个阶段；硬件到货时间会影响 S6、S7）')
    st += table([['任务', '内容', '完成标准', '需要硬件'],
                 ['S1', '固件两驱模式：两驱逆解、vy 拒绝、已装超声掩码、左右编码器映射、轮速 PI + 加减速限幅、实体启动按钮输入', '原生测试全部通过；三方黄金向量一致', '否'],
                 ['S2', '树莓派底盘验证模式：无定位手动遥控、只依靠超声 + 下位机、不加载地图', '仿真中遥控、超声停车、串口断开停车全部测试通过', '否'],
                 ['S3', '树莓派串口驱动（Linux tty，无第三方库）、断线重连保持锁定、Java 17 部署与开机自启', '树莓派上用仿真下位机跑通；接 ESP32 后能收到 STATUS', '树莓派'],
                 ['S4', '遥控页两驱版（前进/后退 + 原地转）、低位状态页、台架测试页（单轮点动、方向核对）', '浏览器实测', '否'],
                 ['S5', '运行记录（指令、状态、超声、故障、锁停原因）与回放查看', '仿真运行可回放', '否'],
                 ['S6', '固件硬件驱动：编码器中断、PWM、超声定时捕获、急停/启动/驱动故障输入', '按引脚表编译通过；台架上逐项核对', 'ESP32 + 接线'],
                 ['S7', '阶段 C 测试支持：10 项测试的步骤、判据、记录表', '每项有时间戳记录和结论', '整车'],
                 ['S8', '文档：接线与引脚表模板、操作卡、阶段验收报告', '可交给评审', '否']], [0.5, 3.2, 2.0, 0.8], bold_first=True)

    st += H1('4  阶段 C 测试与软件支持')
    st += table([['#', '测试（验证方案 6 节）', '软件提供', '通过判据（建议）'],
                 ['1', '车轮悬空，单轮方向', '台架页单轮点动（低速、限时 1 s）', '左右轮方向与界面一致'],
                 ['2', '编码器正反转', '状态页实时计数', '正转递增、反转递减，计数与转数相符'],
                 ['3', '两轮同步低速', '台架页直行点动', '左右实测轮速差 < 10%'],
                 ['4', '急停切断动力', '状态页显示急停输入', '按下后电机立即失电，下位机锁定且不能被软件恢复'],
                 ['5', '拔掉串口后停车', '看门狗 250 ms', '250 ms 内停止输出；重插后保持锁定'],
                 ['6', 'ESP32 重启后停车', '新会话号、上电锁定', '重启后保持锁定，须人工清锁和实体启动'],
                 ['7', '前后超声波停车', '超声 ≤ 0.8 m 降速、≤ 0.5 m 停车', '按设定距离停车，记录实测停车距离'],
                 ['8', '空载平地直行', '遥控页 + 运行记录', '直行 3 m 偏差可接受，记录电流/温升（如有）'],
                 ['9', '低速转向', '遥控页原地转/弧线', '转向平稳，无侧倾'],
                 ['10', '带低位电池的短时运行', '运行记录', '短时运行无过热、无异常锁停']], [0.3, 1.9, 2.1, 2.1])
    st += P('任何一项失败：不装高位屏、不接云端自动移动（验证方案原则）。软件侧额外要求：每一项都要在运行记录里留下时间戳和结论，作为是否继续投资的依据。')

    st += H1('5  已有代码去留')
    st += table([['模块', '本阶段', '说明'],
                 ['协议 v2、会话/序号/看门狗、黄金向量', '<b>使用</b>', '字段不变，只加两驱规则'],
                 ['固件安全核、超声调度、轮速 PI', '<b>使用并调整</b>', '加两驱逆解、已装超声掩码、实体启动按钮'],
                 ['NavAuthority：租约、配对、锁停、故障持久化', '<b>使用</b>', '底盘验证模式下只开放手动遥控与锁停'],
                 ['手机遥控页、只读状态页', '<b>使用并调整</b>', '两驱遥控（无横移）；状态页加超声与编码器'],
                 ['差速规划/跟踪（Hybrid A* + 纯追踪）', '保留，关闭', '自主导航不在本阶段'],
                 ['麦轮运动学、全向规划/跟踪、横移遥控', '保留，关闭', '等四麦轮另立预算'],
                 ['LD19 雷达解析', '保留，关闭', '等前置雷达另立预算'],
                 ['AprilTag 定位、胸牌跟随', '保留，关闭', '只保留标定材料（采购清单 P1-14）'],
                 ['RTK 定位（操场）', '保留，关闭', '露天操场部署时另立预算'],
                 ['IMU 倾斜保护', '保留，关闭', '装高屏前必须启用（另购 IMU 约 20–50 元）'],
                 ['语音（DeepSeek/VTuber、千问实时规划）', '搁置', '验证方案明确本阶段不接'],
                 ['Node 旧版仿真服务', '归档', '只作参考，不再维护']], [2.6, 1.0, 2.8], bold_first=True)

    st += H1('6  需要你确认或提供')
    st += table([['事项', '影响'],
                 ['本阶段关闭手机直接启动，改为车上实体启动按钮（推荐）', 'S1、S4；安全链设计'],
                 ['超声实际数量与安装位置（4 路前后各 2，还是 6 路加侧前）', 'S1 已装掩码、侧向盲区处理'],
                 ['驱动轮在车体的前后位置、轮距、轮径、编码器每转脉冲数', '两驱逆解、限速、里程计'],
                 ['ESP32 引脚分配（接线后提供，或由我先出一版建议表）', 'S6'],
                 ['确认本阶段不引入 ROS 2，以后再加适配节点', 'S2、S3'],
                 ['项目名称统一为“移动版八千代”', '文档与界面标题']], [3.6, 2.8], bold_first=True)
    return st


def main():
    parser = argparse.ArgumentParser(description='Build plan v6 PDF.')
    parser.add_argument('--output', type=Path, default=ROOT / 'docs' / '移动版八千代-软件实施规划-v6-1000元验证版.pdf')
    args = parser.parse_args()
    base.register_fonts(); base.build_styles()
    PlanDoc(str(args.output)).multiBuild(content())
    print(str(args.output).encode("ascii", "backslashreplace").decode())


if __name__ == '__main__':
    main()
