"""Build the v5 software implementation plan aligned with 凯伦一号 立项与预算申请书 (Chinese PDF).

Usage: .docs-env\\Scripts\\python.exe tools\\build_plan_v5.py [--output PATH]
"""
import argparse
from datetime import date
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_full_plan as base  # noqa: E402
from build_full_plan import (S, H2, H3, P, B, N, table, callout, formula, figure, Heading, Story,  # noqa: E402
                             text, box, arrow, INK, MUTED, ACCENT, ACCENT_LIGHT, AMBER, AMBER_LIGHT,
                             RED, RED_LIGHT, GREEN, GREEN_LIGHT, LINE, BODY_W, MARGIN, PAGE_W, PAGE_H)
from build_full_plan_v2 import H1, PURPLE, PURPLE_LIGHT, GREY  # noqa: E402
from reportlab.graphics.shapes import Drawing, Rect, Line, Polygon
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, PageBreak, NextPageTemplate
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'v5.0'
TODAY = date(2026, 10, 17)


def architecture():
    W = BODY_W
    d = Drawing(W, 330)
    box(d, 0, 250, 170, 72, '骁龙870 平板（车上）', ['采音 · 回声消除 · 播放 · 打断', '千问实时语音（经外网连云端）', '本机操作页（连树莓派）'], fill=PURPLE_LIGHT, stroke=PURPLE)
    box(d, W - 150, 250, 150, 72, '云端 Qwen-Omni-Realtime', ['视听理解与对话', '断网不影响车上安全'], fill=GREY, stroke=MUTED)
    box(d, 190, 250, W - 360, 72, '手机（遥控）', ['配对 · 全向摇杆 · 锁停', '租约 0.5 s，断线即停'], fill=AMBER_LIGHT, stroke=AMBER)
    box(d, 60, 140, 280, 82, '树莓派 4B：唯一导航权威（Kotlin/JVM）', ['NavAuthority · 全向规划/跟踪 · 定位', 'LD19 雷达 · USB 摄像头(AprilTag) · IMU', 'HDMI → 原大屏（只读：形象/字幕/状态）'], fill=colors.HexColor('#dff0f2'))
    box(d, 360, 140, W - 360, 82, '本地控制网（车载路由器）', ['平板 · 手机 · 大屏页', '失联 → 锁停'], fill=colors.white, stroke=MUTED)
    box(d, 60, 38, 280, 76, 'ESP32：四轮闭环 + 最终否决', ['协议 v2：vx / vy / ω · 四编码器 STATUS', '250 ms 看门狗 · 近距超声 · 碰撞开关'], fill=GREEN_LIGHT, stroke=GREEN)
    box(d, 360, 38, W - 360, 76, '执行', ['4 × H 桥 → 4 × 编码器电机', '四麦轮（矩形轮位）'], fill=GREY, stroke=MUTED)
    d.add(Rect(0, 0, W, 26, rx=4, ry=4, fillColor=RED_LIGHT, strokeColor=RED, strokeWidth=0.9))
    text(d, W / 2, 9, '硬线急停 + 钥匙 + 独立无线停机接收链：直接撤销动力，不经过树莓派或 ESP32', 8, RED, True)
    arrow(d, 85, 250, 140, 222, PURPLE, '工具调用 · 状态', both=True)
    arrow(d, 300, 250, 260, 222, AMBER, 'Wi-Fi', both=True)
    arrow(d, W - 75, 250, W - 120, 222, MUTED, dash=[3, 2])
    arrow(d, 340, 181, 360, 181, MUTED, both=True)
    arrow(d, 200, 140, 200, 114, GREEN, 'USB 串口', both=True)
    arrow(d, 340, 76, 360, 76, GREEN, both=True)
    return d


def roadmap():
    W = BODY_W
    weeks = 10
    left = 190
    scale = (W - left - 5) / weeks
    phases = [('V1 协议 v2 + 三方黄金向量', 0, 1, GREEN), ('V2 麦轮运动学 + 仿真 + 全向手动遥控', 0, 2, ACCENT),
              ('V3 树莓派部署（JVM 服务、开机自启）', 1, 2, ACCENT), ('V4 LD19 雷达驱动（录制数据回放）', 1, 2, ACCENT),
              ('V5 千问实时语音 PC 原型 + 费用计量', 0, 2, PURPLE), ('V6 固件四轮 PID + 安全核 v2（架空）', 2, 4, GREEN),
              ('V7 平板应用：语音 + 本机操作页', 2, 5, PURPLE), ('V8 全向规划/跟踪 + 定点导航（N1）', 3, 6, ACCENT),
              ('V9 原大屏只读页 + 形象口型', 4, 6, PURPLE), ('V10 佩戴码跟随（F1）', 6, 8, ACCENT),
              ('V11 联调回归 · 文档 · 操作卡', 7, 9, RED)]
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
    for wk, label in ((2, 'G0'), (4, 'G1'), (9, 'G2')):
        x = left + wk * scale
        d.add(Line(x, 8, x, top + 4, strokeColor=RED, strokeWidth=0.9, strokeDashArray=[3, 2]))
        d.add(Polygon([x, 10, x - 4, 3, x + 4, 3], fillColor=RED, strokeColor=RED))
        text(d, x + 3, 12, label, 7, RED, True, 'start')
    return d


class PlanDoc(BaseDocTemplate):
    def __init__(self, filename):
        super().__init__(filename, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=22 * mm, bottomMargin=18 * mm,
                         title='凯伦一号 · 软件实施规划 v5', author='Robot Nav 项目', subject='软件实施规划')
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
    c.drawString(MARGIN, PAGE_H - 38 * mm, '凯伦一号 · Always 八千代一号')
    c.setFillColor(colors.white); c.setFont('YaHeiBold', 30)
    c.drawString(MARGIN, PAGE_H - 60 * mm, '软件实施规划')
    c.setFont('YaHeiBold', 18); c.drawString(MARGIN, PAGE_H - 74 * mm, '对齐《立项与预算申请书 · 整合评审版 v1.0》')
    c.setFont('YaHei', 11.5); c.setFillColor(colors.HexColor('#d6e6ea'))
    c.drawString(MARGIN, PAGE_H - 92 * mm, '原大屏 · 四麦轮全向 · 树莓派导航权威 · 870 平板千问实时语音 · 协议 v2')
    y = PAGE_H - 145 * mm
    meta = [('文档版本', f'{VERSION}（{TODAY.isoformat()}），取代 v4 的软件部分'),
            ('依据', '申请书 v1.0（硬件、预算、关口以申请书为准）'),
            ('本文范围', '软件：已有代码去留、改造任务、关口对应、验证方法'),
            ('不涉及', '供电与采购（按申请书执行）'),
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
    c.drawString(MARGIN, PAGE_H - 12 * mm, '凯伦一号 · 软件实施规划')
    c.drawRightString(PAGE_W - MARGIN, PAGE_H - 12 * mm, f'{VERSION} · {TODAY.isoformat()}')
    c.line(MARGIN, 13 * mm, PAGE_W - MARGIN, 13 * mm)
    c.drawString(MARGIN, 9 * mm, '安全关口未通过，不启用实车动力')
    c.drawRightString(PAGE_W - MARGIN, 9 * mm, f'第 {doc.page - 1} 页')
    c.restoreState()


def content():
    st = Story()
    st += [NextPageTemplate('body'), PageBreak()]
    toc = TableOfContents(); toc.levelStyles = [S['toc1'], S['toc2']]
    st += [Paragraph('目录', S['h1']), toc]

    st += H1('摘要')
    st += P('按申请书调整后，软件的三条主线是：<b>① 树莓派上的导航权威</b>（沿用已写好的 Kotlin 服务，搬到树莓派运行，改为四麦轮全向运动）；<b>② ESP32 协议 v2 与四轮闭环</b>（vx / vy / ω、四编码器，保留会话号、序号、看门狗与最终否决）；<b>③ 870 平板的千问实时语音</b>（采音、回声消除、播放、打断，工具调用只能查询、提案、请求停止）。')
    st += H3('申请书指出的两处问题，已确认并修正')
    st += table([['问题', '修正'],
                 ['纯追踪 ω = v·κ 只能沿轨迹转弯，不能保持朝向侧移', '改为全向跟踪：位置与朝向分开控制，输出 vx / vy / ω，再由 ESP32 解算四轮轮速'],
                 ['v4 写“100–140 Wh 可覆盖两小时”过于乐观', '按申请书：首期 30 分钟底线、60 分钟目标，不承诺两小时；软件侧记录实测平均功耗']], [2.6, 3.8])
    st += H3('已有代码怎么处理')
    st += table([['模块（现状）', '去留', '说明'],
                 ['NavAuthority：租约、配对、只读、助手提案、锁停、故障持久化（已测试）', '<b>保留</b>', '申请书要求整体采纳；JVM 程序可直接在树莓派 4B 上运行'],
                 ['手机控制页 / 大屏只读页（已浏览器实测）', '<b>保留并改造</b>', '加全向摇杆（前后、横移、原地转）；大屏页加形象与字幕'],
                 ['Hybrid A* 规划、纯追踪跟踪、车体模型（两驱）', '<b>改造</b>', '改为全向：增加横移/斜移运动基元，跟踪器输出 vx / vy / ω；车体改为大屏底座真实外廓'],
                 ['定位：AprilTag 位姿解算、多标签融合、门控', '<b>保留</b>', '编码器递推改为四轮全向里程计 + IMU'],
                 ['雷达/超声净空策略、路径前方障碍提前停车', '<b>改造</b>', '按运动方向（含横移、后移）检查；不可观测方向禁止自主运动'],
                 ['协议 v1.1（STATUS / CLEAR / START）', '<b>升级为 v2</b>', '速度帧改 vx / vy / ω，STATUS 改四编码器；黄金向量重做'],
                 ['固件安全核 v1.1（未编译验证）', '<b>升级</b>', '二维外廓限速、四轮 PID；需 C++ 编译器（建议便携 g++ 或在树莓派上编译）'],
                 ['仿真器（两驱 + 模拟下位机）', '<b>改造</b>', '改为麦轮运动学，用于全部闭环测试和 PC 联调'],
                 ['VTuber + DeepSeek 三级降级、MCP 桥', '<b>搁置</b>', '语音改由 870 平板 + 千问实时；MCP 契约保留作工具接口参考'],
                 ['Node 单机/双控仿真、Android 两驱仿真应用', '<b>归档</b>', '只作历史参照，不再维护']], [2.8, 0.9, 3])

    st += H1('1  架构')
    st += figure(architecture(), '图 1-1  按申请书第 5 页的分工（树莓派为唯一导航权威）')
    st += B(['<b>树莓派 4B</b>：运行导航权威服务（Kotlin/JVM，Java 17 ARM64）；直接连接 LD19 雷达、USB 摄像头（AprilTag）与 ESP32；HDMI 输出原大屏只读页。',
             '<b>870 平板</b>：千问实时语音客户端（采集、回声消除、播放、打断、保活）；本机操作页（浏览器/WebView 打开树莓派页面）。不运行导航计算，不承担 USB 外设。',
             '<b>手机</b>：配对后遥控，规则不变（单一控制者、短租约、断线锁停）。',
             '<b>三种通信分开</b>：外网只承载云端语音；本地控制网承载操作与状态（失联锁停）；树莓派到 ESP32 是有线串口（会话号、序号、时效、CRC）；无线停机走独立接收链。'])
    st += callout('AprilTag 摄像头放在哪里：建议在树莓派上接一个 USB 摄像头做定位与佩戴码跟随（Linux 可直接用 AprilTag C 库），平板摄像头留给实时语音的“看”。这需要你确认（申请书提到另购摄像头）。', 'warn', '待确认')

    st += H1('2  全向运动（四麦轮）')
    st += H2('2.1  运动学与限速')
    st += formula(['底盘速度 (vx, vy, ω)，旋转中心取车体几何中心；四轮轮速由 ESP32 按麦轮逆运动学解算',
                   '外廓速度约束（申请书第 9 页）：√(vx² + vy²) + |ω|·R ≤ 0.10 m/s，R 为含屏幕突出部分的扫掠半径（实测）',
                   '轮速上限：闭环限速，不依赖电机空载转速；任一轮速超限按比例整体缩放'])
    st += H2('2.2  规划与跟踪')
    st += B(['规划：保留 Hybrid A* 框架，运动基元增加横移、斜移和原地转；代价中横移略高于前进（传感器覆盖以前方为主）；输出带朝向的轨迹。',
             '跟踪：位置误差用全向纯追踪/比例控制得到 (vx, vy)，朝向误差单独控制 ω；三者合成后按外廓约束整体缩放。',
             '方向许可：每个运动方向都要有雷达/超声覆盖；某方向数据缺失或过期，禁止向该方向自主运动（申请书第 6 页）。',
             '首期只做 N0 遥控与 N1 定点；N2（雷达 SLAM、Nav2 重规划）不在本期。'])
    st += H2('2.3  手动遥控（N0，首期必交付）')
    st += B(['手机/平板全向摇杆：左手前后横移，右手原地转；按住才走，0.3 s 无指令归零。',
             '同样经过净空策略、前向推演、外廓限速和 ESP32 看门狗；断联、松手、锁停即停。'])

    st += H1('3  下位机协议 v2 与固件')
    st += table([['帧', '方向', '内容'],
                 ['VELOCITY_V2（新 type）', '树莓派 → ESP32', 'vx、vy（mm/s，i16）、ω（mrad/s，i16）；范围按外廓约束校验'],
                 ['STATUS_V2', 'ESP32 → 树莓派', '状态、标志、故障位、近距超声、4 个编码器、碰撞开关、MCU 时钟'],
                 ['STOP / ARM / CLEAR / START', '树莓派 → ESP32', '语义沿用 v1.1；CLEAR/START 仍须钥匙、无线接收链在线且释放'],
                 ['版本', '—', '帧头版本号升为 2；v1 两轮速度帧不再接受（申请书：旧二轮协议不直接用）']], [1.8, 1.3, 3.3], bold_first=True)
    st += B(['固件：四路编码器计数、四轮 PID、轮速与电流/温升保护接口；安全核按二维外廓限速；看门狗 250 ms 起调并实测停车距离。',
             '测试：Python、Kotlin、C++ 三方黄金向量一致；C++ 原生测试需要编译器（建议 w64devkit 便携 g++，或在树莓派上编译运行）。',
             '电机输出仍由编译开关强制禁止，直到 G1 台架关口通过。'])

    st += H1('4  语音：870 平板 + 千问实时')
    st += table([['部分', '方案'],
                 ['在线主路', 'Qwen-Omni-Realtime（北京地域）WebSocket；流式音频 + 低频图像帧（如 1 帧/秒）；服务端语音输出'],
                 ['平板客户端', 'Android 原生：录音（语音通话源 + 回声消除）、24 kHz PCM 播放、打断、断线重连、用量记录'],
                 ['工具调用', '只有三个：查询状态、提出目标（人工采纳）、请求停止；经助手令牌调用树莓派，契约沿用现有助手接口'],
                 ['弱网/断网', '先降图像频率；再降为本地识别 + 云端文本；完全断网只保留本地指令、预录提示和遥控（申请书第 7 页）'],
                 ['形象与字幕', '原大屏只读页显示 Live2D 形象与字幕；口型按平板实际播放音频的音量事件驱动（采样率参数化，不写死 32 kHz）'],
                 ['费用', '试运行 100 元硬上限；客户端记录每次会话的 Token 用量并显示累计费用估算'],
                 ['密钥', '由你在平板上自行填写，存于系统密钥库；不写入前端页面或仓库']], [1.3, 5.1], bold_first=True)

    st += H1('5  软件任务与关口')
    st += figure(roadmap(), '图 5-1  软件任务排期（参考：每周 10–15 小时；与申请书 G0/G1/G2 对齐）')
    st += table([['任务', '内容', '完成标准', '关口'],
                 ['V1', '协议 v2 编解码（Kotlin/Python/C++）', '三方黄金向量一致', 'G0'],
                 ['V2', '麦轮运动学、仿真器、全向手动遥控', '仿真中全向遥控、限速、锁停全部测试通过', 'G0'],
                 ['V3', '树莓派部署：Java 17、开机自启、只读大屏页', '树莓派上跑通仿真模式与手机配对', 'G0'],
                 ['V4', 'LD19 串口协议解析', '用录制数据回放通过；接上实物后实测', 'G0/G1'],
                 ['V5', '千问实时语音 PC 原型 + 费用计量', '电脑上对话、打断、工具调用通过（付费调用经你确认）', 'G0'],
                 ['V6', '固件四轮 PID + 安全核 v2', '车轮架空：正反转、编码器、限速、看门狗、各停机链', 'G1'],
                 ['V7', '平板应用：语音客户端 + 本机操作页', '平板上采音、回声消除、播放、打断实测', 'G1/G2'],
                 ['V8', '全向规划/跟踪 + 定点导航', '仿真闭环通过；实地低速定点', 'G2'],
                 ['V9', '原大屏只读页 + 形象口型', '真实音频驱动口型', 'G2'],
                 ['V10', '佩戴码跟随', '失标停车、不跟随无码者，至少 10 次丢失/再识别', 'G2'],
                 ['V11', '联调回归、操作卡、文档', '申请书验收清单 A3–A9 的软件部分有记录', 'G2']], [0.6, 2.6, 2.6, 0.6], bold_first=True)

    st += H1('6  需要你确认或提供')
    st += table([['事项', '影响'],
                 ['AprilTag 用树莓派 USB 摄像头（建议）还是平板摄像头', '定位与跟随的实现位置'],
                 ['原大屏型号与接口照片、底座尺寸与轮位测量（申请书 G0）', '车体外廓 R、扫掠检查、限速'],
                 ['千问实时语音账号与密钥（自行在平板填写）、试运行 100 元上限', 'V5、V7'],
                 ['平板已 root：本方案不依赖 root；如需屏幕固定等功能，按普通权限实现', '平板应用设计'],
                 ['树莓派重新联网，可安装 Java 17', 'V3'],
                 ['是否允许下载便携 g++（约 100 MB）编译固件测试', 'V1、V6']], [3.6, 2.8], bold_first=True)
    return st


def main():
    parser = argparse.ArgumentParser(description='Build plan v5 PDF.')
    parser.add_argument('--output', type=Path, default=ROOT / 'docs' / '凯伦一号-软件实施规划-v5.pdf')
    args = parser.parse_args()
    base.register_fonts(); base.build_styles()
    PlanDoc(str(args.output)).multiBuild(content())
    print(args.output)


if __name__ == '__main__':
    main()
