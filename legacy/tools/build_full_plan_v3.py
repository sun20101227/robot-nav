"""Build plan v3: full project plan with navigation completion, operation logic, voice fallback (Chinese PDF).

Usage: .docs-env\\Scripts\\python.exe tools\\build_full_plan_v3.py [--output PATH]
Reuses layout helpers from build_full_plan.py and diagrams from build_full_plan_v2.py.
"""
import argparse
from datetime import date
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_full_plan as base  # noqa: E402
import build_full_plan_v2 as v2  # noqa: E402
from build_full_plan import (S, H2, H3, P, B, N, table, callout, formula, figure, Heading, Story,  # noqa: E402
                             text, box, arrow, state_machine, INK, MUTED, ACCENT, ACCENT_LIGHT, AMBER, AMBER_LIGHT,
                             RED, RED_LIGHT, GREEN, GREEN_LIGHT, LINE, BODY_W, MARGIN, PAGE_W, PAGE_H)
from build_full_plan_v2 import H1, roles_diagram, power_tree, endurance_chart, PURPLE, PURPLE_LIGHT, GREY  # noqa: E402
from reportlab.graphics.shapes import Drawing, Rect, Line, Polygon
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, PageBreak, NextPageTemplate
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'v3.0'
TODAY = date(2026, 10, 17)


# ---------- diagrams ----------

def architecture():
    W = BODY_W
    d = Drawing(W, 345)
    box(d, 0, 268, 150, 70, '遥控操作端 · 安卓手机', ['浏览器页：配对 · 选点 · 启动', '滑动确认启动 · 大锁停键', '租约 0.5 s，断线即停'], fill=AMBER_LIGHT, stroke=AMBER)
    box(d, W - 150, 268, 150, 70, '场边终端 · Switch', ['底座：只读展示屏', '掌机：仿真教学机', '无控制权限'], fill=GREY, stroke=MUTED)
    box(d, 175, 268, W - 350, 70, '车载 Wi-Fi 路由器', ['独立 WPA2/3 · 5 GHz', '不在停车链路上'], fill=colors.white, stroke=MUTED)
    box(d, 95, 150, 240, 88, '主控 · 小新Pad Pro 2021（Android 13）', ['NavAuthority：唯一状态 · 角色 · 租约', '规划 · 纯追踪跟踪 · AprilTag 定位', '前台服务 + 屏幕固定 · 自带电池', 'USB OTG → ESP32（协议 v1.1）'], fill=colors.HexColor('#dff0f2'))
    box(d, 355, 150, W - 355, 88, '车载展示 · 树莓派 4B', ['HDMI → 20 寸只读大屏', '语音助手 VTuber + MCP', 'Ollama 本地小模型（兜底）'], fill=PURPLE_LIGHT, stroke=PURPLE)
    box(d, 95, 42, 240, 80, '运动保护层 · ESP32', ['STATUS 回传 · 250 ms 看门狗', '遥控启动须：钥匙开关 + 急停接收器', '超声 ≤0.5 m 锁停 · 外廓 ≤0.10 m/s'], fill=GREEN_LIGHT, stroke=GREEN)
    box(d, 355, 42, W - 355, 80, '执行与安全输入', ['驱动 → 双电机 · 编码器', '5× 超声 · 前沿触边', '遥控启动钥匙开关'], fill=GREY, stroke=MUTED)
    d.add(Rect(0, 0, W, 26, rx=4, ry=4, fillColor=RED_LIGHT, strokeColor=RED, strokeWidth=0.9))
    text(d, W / 2, 9, '车上实体急停 + 独立无线急停（信号丢失即停，200 元预算）：直接切断驱动，不经过任何软件', 8, RED, True)
    arrow(d, 150, 300, 175, 300, AMBER, both=True)
    arrow(d, W - 150, 300, W - 175, 300, MUTED, both=True)
    arrow(d, 240, 268, 215, 238, ACCENT, 'Wi-Fi · HTTP', both=True)
    arrow(d, 290, 268, 400, 238, PURPLE, both=True)
    arrow(d, 335, 194, 355, 194, MUTED, both=True)
    arrow(d, 215, 150, 215, 122, GREEN, 'USB 串口 · 速度/启动请求 · STATUS', both=True)
    arrow(d, 335, 82, 355, 82, GREEN, both=True)
    return d


def nav_pipeline():
    W = BODY_W
    d = Drawing(W, 205)
    stages = [('AprilTag 检测', 'Camera2 + JNI', ACCENT), ('位姿解算/融合', 'T_map_base · 多标签', ACCENT),
              ('定位门控', '新鲜度 · 跳变', ACCENT), ('编码器递推', '≤300 ms · ≤5 cm', ACCENT)]
    w = (W - 45 - 30) / 4
    for i, (t, s, c) in enumerate(stages):
        x = i * (w + 15)
        box(d, x, 150, w, 46, t, [s], fill=ACCENT_LIGHT, stroke=c)
        if i:
            arrow(d, x - 15, 173, x, 173, MUTED)
    stages2 = [('规划器', '距离场 A* · 圆角 · 朝向', GREEN), ('纯追踪跟踪', '曲率 · 外廓约束', GREEN),
               ('净空/限速策略', '分路超声 · 方向', GREEN), ('MotionGate', '状态 · 时效 · 越界', RED)]
    for i, (t, s, c) in enumerate(stages2):
        x = i * (w + 15)
        box(d, x, 80, w, 46, t, [s], fill=GREEN_LIGHT if c == GREEN else RED_LIGHT, stroke=c)
        if i:
            arrow(d, x - 15, 103, x, 103, MUTED)
    arrow(d, 3 * (w + 15) + w / 2, 150, 1 * (w + 15) + w / 2, 126, MUTED, '位姿')
    box(d, 0, 8, W * 0.45, 46, 'Esp32Link', ['会话来自 STATUS · 50 ms 发帧 · 量化'], fill=GREY, stroke=MUTED)
    box(d, W * 0.55, 8, W * 0.45 - 30, 46, 'ESP32 安全核', ['最终否决 · 250 ms 超时 · 超声闭锁'], fill=GREEN_LIGHT, stroke=GREEN)
    arrow(d, 3 * (w + 15) + w / 2, 80, W * 0.3, 54, RED, '速度请求')
    arrow(d, W * 0.45, 31, W * 0.55, 31, GREEN, both=True)
    d.add(Line(W - 30, 31, W - 12, 31, strokeColor=MUTED, strokeWidth=1, strokeDashArray=[3, 2]))
    arrow(d, W - 12, 31, W - 12, 173, MUTED, dash=[3, 2])
    d.add(Line(W - 12, 173, W - 30, 173, strokeColor=MUTED, strokeWidth=1, strokeDashArray=[3, 2]))
    text(d, W - 34, 60, 'STATUS：编码器 · 超声', 6.8, MUTED, anchor='end')
    return d


def start_sequence():
    W = BODY_W
    lanes = [('手机', AMBER), ('平板 NavAuthority', ACCENT), ('ESP32', GREEN), ('车上硬件', RED)]
    d = Drawing(W, 300)
    lw = W / 4
    for i, (name, col) in enumerate(lanes):
        x = i * lw + lw / 2
        d.add(Rect(i * lw + 8, 272, lw - 16, 22, rx=4, ry=4, fillColor=colors.white, strokeColor=col, strokeWidth=1))
        text(d, x, 279, name, 8.4, col, True)
        d.add(Line(x, 10, x, 272, strokeColor=LINE, strokeWidth=0.8, strokeDashArray=[2, 2]))
    steps = [(0, 1, '① 滑动确认“启动”（持有 0.5 s 租约）'),
             (1, 1, '② 检查：路径 READY · 定位可信 · 净空 · 配置/存储正常'),
             (1, 2, '③ ARM_REQUEST + 持续全零速度帧'),
             (2, 3, '④ 读：钥匙开关=允许 · 急停接收器在线且释放'),
             (1, 2, '⑤ START_REQUEST'),
             (2, 1, '⑥ STATUS：已运行（否则保持锁定并给出原因）'),
             (1, 2, '⑦ 每 50 ms 速度帧；手机断线 → 停发 → 250 ms 锁停'),
             (1, 0, '⑧ 状态推送到手机、大屏、Switch')]
    y = 250
    for a, b, label in steps:
        xa, xb = a * lw + lw / 2, b * lw + lw / 2
        if a == b:
            d.add(Rect(xa - 6, y - 6, 12, 12, fillColor=ACCENT_LIGHT, strokeColor=ACCENT))
            text(d, xa + 10, y - 3, label, 7.4, INK, anchor='start')
        else:
            arrow(d, xa, y, xb, y, ACCENT if b != 3 and a != 3 else RED)
            text(d, min(xa, xb) + 6, y + 4, label, 7.2, INK, anchor='start')
        y -= 30
    return d


def voice_chain():
    W = BODY_W
    d = Drawing(W, 170)
    box(d, 0, 100, 120, 60, '树莓派麦克风', ['SenseVoice 离线识别', '（sherpa-onnx）'], fill=PURPLE_LIGHT, stroke=PURPLE)
    box(d, 140, 100, 130, 60, 'fallback_llm', ['按顺序尝试', '首字超时/报错即切换', '失败熔断 60 s'], fill=colors.white, stroke=PURPLE)
    tiers = [('① DeepSeek 云端', '付费 · 需联网 · 首字 8 s', AMBER), ('② 电脑 Ollama', 'qwen2.5:7b · 首字 6 s', ACCENT),
             ('③ 树莓派 Ollama', 'qwen2.5:1.5b · 车上离线兜底', GREEN)]
    for i, (t, s, c) in enumerate(tiers):
        y = 128 - i * 46
        box(d, 300, y, W - 300, 38, t, [s], fill=colors.white, stroke=c)
        arrow(d, 270, 130, 300, y + 19, c)
    arrow(d, 120, 130, 140, 130, PURPLE)
    box(d, 0, 10, 270, 70, '回复 → 离线语音合成 → 20 寸屏形象 + 扬声器', ['工具调用（MCP）：查询状态 / 提出目标 / 请求锁停', '提出的目标必须由人在平板或手机上采纳', '所有模型失败：只播报固定讲解与状态'], fill=PURPLE_LIGHT, stroke=PURPLE)
    arrow(d, 205, 100, 160, 80, PURPLE)
    return d


def roadmap():
    W = BODY_W
    weeks = 24
    left = 166
    scale = (W - left - 5) / weeks
    phases = [('D1 导航完善（Kotlin）', 0, 3, ACCENT), ('D2 操作逻辑 + 手机/大屏页', 2, 5, AMBER),
              ('D3 固件协议 v1.1', 3, 5, GREEN), ('D4 语音三级降级', 3, 6, PURPLE),
              ('D5 平板应用接入（无动力）', 5, 9, ACCENT), ('H1 功耗测量 · 询价 · 采购', 1, 5, MUTED),
              ('H2 机械与供电台架', 5, 8, MUTED), ('H3 平板相机静态定位', 8, 11, ACCENT),
              ('H4 ESP32 台架（架空轮）', 9, 13, GREEN), ('H5 直线 0.10 m/s', 13, 15, GREEN),
              ('H6 手动遥控（可选）', 15, 17, AMBER), ('H7 转弯 · 已知障碍', 15, 19, GREEN),
              ('H8 未知障碍人工恢复', 19, 21, GREEN), ('H9 断网 + 两小时验收', 21, 23, RED)]
    row = 15
    H = len(phases) * row + 40
    d = Drawing(W, H)
    top = H - 22
    for wk in range(0, weeks + 1, 2):
        x = left + wk * scale
        d.add(Line(x, 8, x, top + 4, strokeColor=LINE, strokeWidth=0.4))
        text(d, x, top + 8, f'W{wk}', 6.8, MUTED)
    for i, (name, a, b, col) in enumerate(phases):
        y = top - (i + 1) * row
        text(d, 0, y + 3, name, 7.4, INK, anchor='start')
        d.add(Rect(left + a * scale, y, (b - a) * scale, 10, rx=2, ry=2, fillColor=col, strokeColor=None))
    for wk, label in ((5, 'G1 预算/采购'), (13, 'G2 台架安全'), (23, 'G3 首版验收')):
        x = left + wk * scale
        d.add(Line(x, 8, x, top + 4, strokeColor=RED, strokeWidth=0.9, strokeDashArray=[3, 2]))
        d.add(Polygon([x, 10, x - 4, 3, x + 4, 3], fillColor=RED, strokeColor=RED))
        end = wk == 23
        text(d, x - 3 if end else x + 3, 12, label, 6.8, RED, True, 'end' if end else 'start')
    return d


BUDGET = [('底盘（带编码器）', 180, 350), ('电池（约 170–200 Wh）', 220, 480), ('无线急停（失效安全）', 150, 200),
          ('稳压/配电保护', 80, 180), ('机械加固（屏+平板+电池）', 60, 160), ('电机驱动', 50, 130), ('充电器', 50, 120),
          ('线材/开关/绝缘', 50, 120), ('车载路由器', 60, 120), ('急停/授权电路+钥匙开关', 45, 110), ('其余 8 项合计', 175, 475)]


def budget_chart():
    W = BODY_W
    left, scale = 135, (W - 180) / 600
    H = len(BUDGET) * 14 + 70
    d = Drawing(W, H)
    top = H - 14
    for v in range(0, 601, 100):
        x = left + v * scale
        d.add(Line(x, 52, x, top, strokeColor=LINE, strokeWidth=0.4))
        text(d, x, top + 3, f'{v}', 6.6, MUTED)
    for i, (name, lo, hi) in enumerate(BUDGET):
        y = top - (i + 1) * 14
        text(d, left - 6, y + 2, name, 7.2, INK, anchor='end')
        d.add(Rect(left + lo * scale, y, (hi - lo) * scale, 8, fillColor=ACCENT, strokeColor=None))
        text(d, left + hi * scale + 4, y + 1, f'{lo}–{hi}', 6.6, MUTED, anchor='start')
    lo, hi = sum(r[1] for r in BUDGET), sum(r[2] for r in BUDGET)
    tscale = (W - 180) / 2700
    y = 18
    text(d, left - 6, y + 4, '新增总计', 8, INK, True, 'end')
    d.add(Rect(left, y, 2700 * tscale, 14, fillColor=colors.HexColor('#eef1f3'), strokeColor=None))
    d.add(Rect(left + lo * tscale, y, (hi - lo) * tscale, 14, fillColor=AMBER, strokeColor=None))
    for cap, label, col in ((1000, '原上限 1000', MUTED), (1600, '建议新上限 1600', RED)):
        x = left + cap * tscale
        d.add(Line(x, y - 6, x, y + 22, strokeColor=col, strokeWidth=1.4))
        text(d, x, y + 25, label, 7, col, True)
    text(d, left + hi * tscale + 4, y + 4, f'{lo}–{hi} 元', 7.4, AMBER, True, 'start')
    text(d, left, 2, '单位：元；均为未核实的工程估算区间，以 G1 完整报价为准', 6.8, MUTED, anchor='start')
    return d, lo, hi


# ---------- document ----------

class PlanDoc(BaseDocTemplate):
    def __init__(self, filename):
        super().__init__(filename, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=22 * mm, bottomMargin=18 * mm,
                         title='智能小车 · 整体项目规划 v3', author='Robot Nav 项目', subject='整车与软件实施规划')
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
    c.drawString(MARGIN, PAGE_H - 38 * mm, 'ROBOT NAV  ·  整体项目规划  ·  第三版')
    c.setFillColor(colors.white); c.setFont('YaHeiBold', 30)
    c.drawString(MARGIN, PAGE_H - 60 * mm, '平板主控智能小车')
    c.setFont('YaHeiBold', 22); c.drawString(MARGIN, PAGE_H - 75 * mm, '整体项目规划')
    c.setFont('YaHei', 11.5); c.setFillColor(colors.HexColor('#d6e6ea'))
    c.drawString(MARGIN, PAGE_H - 92 * mm, '导航完善 · 操作逻辑 · 手机启动 · 语音云端/本地降级 · 固件协议 · 硬件 · 预算 · 路线')
    y = PAGE_H - 145 * mm
    meta = [('文档版本', f'{VERSION}（{TODAY.isoformat()}），取代 v2'),
            ('主控', '联想小新Pad Pro 2021 · Android 13（型号以机身为准）'),
            ('其他设备', 'ESP32 · 树莓派 4B + 20 寸屏 · 安卓手机 · Switch · 无线急停'),
            ('语音模型', 'DeepSeek 云端 → 电脑 Ollama → 树莓派 Ollama，自动降级'),
            ('预算', '新增硬件估算 1120–2445 元；超出原 1000 元上限，按 G1 报价提高'),
            ('当前阶段', '软件原型已验证；本规划批准后进入 D1 导航完善')]
    for k, v in meta:
        c.setFillColor(MUTED); c.setFont('YaHei', 9.5); c.drawString(MARGIN, y, k)
        c.setFillColor(INK); c.setFont('YaHei', 10.5); c.drawString(MARGIN + 26 * mm, y, v)
        y -= 9 * mm
    c.setFillColor(RED_LIGHT); c.rect(MARGIN, 26 * mm, BODY_W, 24 * mm, stroke=0, fill=1)
    c.setFillColor(RED); c.rect(MARGIN, 26 * mm, 2.2 * mm, 24 * mm, stroke=0, fill=1)
    c.setFont('YaHeiBold', 9.5); c.drawString(MARGIN + 7 * mm, 43 * mm, '使用前须知')
    c.setFillColor(INK); c.setFont('YaHei', 8.6)
    c.drawString(MARGIN + 7 * mm, 36.5 * mm, '手机可直接启动，但必须同时满足车上钥匙开关、无线急停在线等硬件条件；手机不是急停。')
    c.drawString(MARGIN + 7 * mm, 31 * mm, '仿真与界面测试通过不等于实体车安全；未完成台架与满载停车实测前，不允许启用真实电机动力。')
    c.restoreState()


def body_page(c, doc):
    c.saveState()
    c.setStrokeColor(LINE); c.setLineWidth(0.5)
    c.line(MARGIN, PAGE_H - 14 * mm, PAGE_W - MARGIN, PAGE_H - 14 * mm)
    c.setFont('YaHei', 7.8); c.setFillColor(MUTED)
    c.drawString(MARGIN, PAGE_H - 12 * mm, '平板主控智能小车 · 整体项目规划')
    c.drawRightString(PAGE_W - MARGIN, PAGE_H - 12 * mm, f'{VERSION} · {TODAY.isoformat()}')
    c.line(MARGIN, 13 * mm, PAGE_W - MARGIN, 13 * mm)
    c.drawString(MARGIN, 9 * mm, '手机遥控 ≠ 急停；硬件阶段须逐关验收')
    c.drawRightString(PAGE_W - MARGIN, 9 * mm, f'第 {doc.page - 1} 页')
    c.restoreState()


def content():
    st = Story()
    st += [NextPageTemplate('body'), PageBreak()]
    toc = TableOfContents()
    toc.levelStyles = [S['toc1'], S['toc2']]
    st += [Paragraph('目录', S['h1']), toc]

    # summary
    st += H1('规划摘要')
    st += P('本规划把小车项目从“软件原型”推进到“可上台架、可实车验收”的完整实施方案。主控为<b>小新Pad Pro 2021</b>，ESP32 负责运动保护；<b>安卓手机</b>遥控并可直接启动（配套硬件补偿措施）；<b>树莓派 4B</b> 驱动 20 寸大屏并运行语音助手，对话模型按 <b>DeepSeek 云端 → 电脑本地 → 树莓派本地</b>自动降级；Switch 做场边展示与教学。')
    st += H3('相对 v2 的变化')
    st += table([['项目', 'v2', 'v3（本规划）'],
                 ['主控型号', '小新Pad（待确认）', '小新Pad Pro 2021 · Android 13'],
                 ['启动方式', '人工启动（未定手机能否启动）', '<b>手机可直接启动</b>：钥匙开关 + 无线急停在线 + 滑动确认 + 0.5 s 租约'],
                 ['导航', '沿用原型（先停后转、折线路径）', '距离场 A*、圆角平滑、终点朝向、调节型纯追踪、AprilTag 位姿解算、编码器有界递推、运行中加障碍'],
                 ['操作逻辑', '仅 Node 仿真服务', 'Kotlin NavAuthority，电脑与平板同一份代码，HTTP 契约不变'],
                 ['固件协议', 'v1（无回传）', 'v1.1：STATUS 回传、CLEAR/START 请求'],
                 ['语音', '云端或固定播报', '三级自动降级，本地模型必须能用（含工具调用）'],
                 ['无线急停', 'G1 后可选', '<b>预留 200 元，必选</b>（遥控启动的前提）'],
                 ['预算', '≤1000 元', '估算 1120–2445 元，<b>按 G1 报价提高上限</b>（建议先按 1600 元）']], [0.9, 2, 3.6], bold_first=True)
    st += H3('交付分两条线')
    st += table([['线', '内容', '是否需要硬件'],
                 ['软件开发 D1–D5', '导航完善、操作逻辑、手机/大屏页、固件协议、语音降级、平板应用', 'D1–D4 只要电脑；D5 需要平板与 ESP32 开发板'],
                 ['硬件验证 H1–H9', '采购、台架、定位、ESP32 安全、直线、转弯、未知障碍、两小时验收', '需要全部硬件，逐关放行']], [1.2, 3.8, 2], bold_first=True)
    st += callout('本规划批准后，立即开始 D1（导航完善）。每一步先写测试再实现；所有需要下载的工具与模型已在第 11 章列出。', 'info', '下一步')

    # 1 goals
    st += H1('1  目标与约束')
    st += H2('1.1  首版验收目标')
    st += N(['人工测图与布置 AprilTag，平板摄像头定位；失效即停。',
             '平板或手机选点 → 规划 → 启动；外廓速度 ≤0.10 m/s 平滑绕开已知障碍，到达后停止。',
             '未知障碍、定位/测距/通信失效即锁停；人工补图、重规划、再启动。',
             '手机断网、锁屏、切应用、路由器掉电时在设计时间内锁停，不自动恢复。',
             '语音助手在有网和断网时都能对话（断网用本地模型），并能通过工具查询状态和提出目标。',
             '断开互联网后完成全部导航任务；车载电池和平板自带电池都连续 ≥2 小时。'])
    st += H2('1.2  约束')
    st += table([['约束', '内容'],
                 ['预算', '超出 1000 元时提高上限；以 G1 完整报价为准，建议先按 1600 元准备'],
                 ['速度', '外廓速度 ≤0.10 m/s；不倒车；原地转向须配置开启并验证'],
                 ['安全', '实体急停 + 无线急停 + ESP32 看门狗不可删除；手机不是急停'],
                 ['系统', '平板保持原厂系统，不 root'],
                 ['网络', 'Wi-Fi 只承载操作、展示和语音；平板与 ESP32 始终有线'],
                 ['场地', '平整、干燥、隔离、有人监督']], [0.9, 5.5], bold_first=True)

    # 2 architecture
    st += H1('2  总体架构')
    st += figure(architecture(), '图 2-1  v3 整车架构')
    st += H2('2.1  设备分工')
    st += table([['设备', '负责', '明确不做'],
                 ['小新Pad Pro 2021', '唯一导航状态；规划、跟踪、定位；角色与租约；本机触屏控制；USB 连 ESP32', '不 root；服务退出即停发速度帧'],
                 ['ESP32', '最终否决；STATUS 回传；遥控启动条件检查；超声与触边闭锁', '不接受不满足硬件条件的启动'],
                 ['安卓手机', '配对后远程控制：选点、规划、滑动启动、锁停、加障碍；可选手动遥控', '不直连 ESP32；不是急停'],
                 ['树莓派 4B', '20 寸只读大屏；语音助手；本地小模型兜底；日志', '无运动权限'],
                 ['电脑（可选在场）', '本地大模型（Ollama qwen2.5:7b）；开发与仿真', '不在停车链路上'],
                 ['Switch', '场边只读展示；仿真教学机', '无任何控制权限'],
                 ['无线急停 + 钥匙开关', '切断驱动；钥匙决定是否允许遥控启动', '不依赖软件']], [1.3, 3.6, 2], bold_first=True)
    st += figure(roles_diagram(), '图 2-2  四类身份：控制者唯一，观察者与助手没有运动授权', '2.2  权限模型')

    # 3 navigation
    st += H1('3  导航完善方案')
    st += P('导航只保留一份实现：<b>Kotlin nav-core</b>。电脑上用它做仿真和测试，平板上用它做主控；原 Node/JS 仿真保留作参照，不再扩展。')
    st += figure(nav_pipeline(), '图 3-1  导航数据流：定位 → 规划/跟踪 → 限速 → 门控 → ESP32')
    st += H2('3.1  现状缺口与对应改进')
    st += table([['缺口（审计结论）', '改进'],
                 ['安全门控、定位门控、串口协议只在测试里用', '全部接入新的 NavigationLoop，成为运行路径的一部分'],
                 ['跟踪器先停车再原地转；固件默认禁止转向', '调节型纯追踪 + 外廓约束；固件设置外廓半径'],
                 ['A* 折线有尖角、贴障碍、无终点朝向', '距离场代价 + 圆角平滑 + 可选终点朝向'],
                 ['没有位姿解算和里程计', 'AprilTag 3D 位姿反算 + 多标签融合 + 编码器有界递推'],
                 ['超声限速常量写死', '按配置、分路、分方向的净空策略'],
                 ['运行中不能加障碍', '操作者加障碍 → 地图版本加一 → 自动重规划（不自动启动）'],
                 ['没有串口链路、会话和回传', 'Esp32Link + 协议 v1.1 STATUS']], [2.8, 3.6])
    st += H2('3.2  车体模型')
    st += B(['矩形外廓（包含 20 寸屏、平板、支架、线缆），旋转中心偏移，自动算外廓半径 R。',
             '外廓速度约束：v + |ω|·R ≤ 0.10 m/s；固件同一参数 envelope_radius_mm 必须一致。',
             '相机外参 T_base_cam（3D）随平板支架标定；配置 schema v2 自动从 v1 迁移。'])
    st += H2('3.3  规划')
    st += B(['先计算到障碍的距离场，A* 代价中加入“离障碍越近越贵”，路线自然走通道中间。',
             '视线捷径后做圆角：圆角半径不小于最小转弯半径，逐段复查整车外廓净空。',
             '可选终点朝向；输出每 5 cm 一个点、带曲率的轨迹。',
             '规划在后台执行、可取消、有耗时上限；规划期间车辆保持停止。'])
    st += H2('3.4  跟踪：调节型纯追踪')
    st += B(['前视距离随速度自适应；ω = v·κ，并满足外廓约束。',
             '按曲率、净空、接近终点三项降速；加速度、减速度都受限。',
             '每个周期前向推演 1.5 s，检查外廓是否会碰到地图障碍；会碰就锁停并提示“路径受阻”。',
             '原地转向仅在配置开启、固件外廓半径已设时允许，ω ≤ 0.10/R；默认关闭。'])
    st += H2('3.5  定位与里程计')
    st += B(['平板 Camera2 固定分辨率，锁定对焦与曝光；AprilTag C 库（BSD-2）经 JNI 检测并给出 T_cam_tag。',
             'T_map_base = T_map_tag · inv(T_cam_tag) · inv(T_base_cam)，投影到平面，检查横滚、俯仰是否合理。',
             '多个标签按像素尺寸与重投影误差加权融合；结果经定位门控（新鲜度读配置、跳变检测）。',
             '两帧之间用 ESP32 回传的编码器递推，距上次有效标签 ≤300 ms 且 ≤5 cm；超出即判定定位失效并停车。'])
    st += H2('3.6  净空、限速与障碍处理')
    st += B(['5 路超声分路判断，按运动方向选择相关探头；阈值读 config.safety（停止 0.5 m、减速 0.8 m、危险 0.25 m）。',
             '已知障碍：规划绕行。未知障碍：锁停 → 操作者在平板或手机上画出障碍 → 自动重规划到 READY → 人工启动。'])
    st += H2('3.7  仿真闭环测试')
    st += B(['RobotPlant 仿真车：差速运动学、执行延迟、噪声、编码器、标签检测、5 路超声射线。',
             '测试场景：绕障到达、狭窄通道、终点朝向、丢标签停车、超声停车、链路超时、重连后保持锁停、运行中加障碍。'])

    # 4 operation
    st += H1('4  操作逻辑')
    st += H2('4.1  NavAuthority（Kotlin）')
    st += B(['把 Node 版 navigation-service 的全部语义移植过来：bootId、配置版本、单槽提案（30 s）、命令序号、限流、故障持久化、事件日志、时钟回拨或卡顿 >200 ms 锁停。',
             'HTTP 契约不变，语音助手的 MCP 桥（nav_mcp.py / nav_client.py）原样可用。',
             'HTTP 使用 NanoHTTPD（BSD-3），电脑和平板共用；保留 Host/Origin 校验、操作标识头、256 KiB 上限、常量时间令牌比较。',
             '电脑仿真启动器 nav-sim：NavAuthority + 仿真车，端口 8766，供开发、手机页调试和语音联测。'])
    st += H2('4.2  角色、租约与配对')
    st += table([['角色', '接入', '租约/约束'],
                 ['本机控制者（平板）', '应用内', '1.5 s；界面退到后台即交还'],
                 ['远程控制者（手机）', '配对码 → 会话令牌', '0.5 s，心跳 0.15 s；断线、锁屏、切应用即锁停'],
                 ['观察者（大屏、Switch）', '只读令牌', '只能读状态和地图'],
                 ['语音助手', '独立令牌', '查询、提案（30 s 内须人工采纳）、锁停（不限流）']], [1.6, 1.8, 3], bold_first=True)
    st += B(['配对：平板显示 6 位码，60 s 有效，连错 5 次冷却；平板上点“允许”后才生效；平板重启后所有会话作废。',
             '同一时刻只有一个控制者；“锁停”在所有控制端都可以按。'])
    st += figure(start_sequence(), '图 4-1  手机直接启动的完整流程', '4.3  手机直接启动')
    st += callout('你选择了允许手机直接启动。为了在手机或 Wi-Fi 出问题时仍有独立的物理保障，ESP32 只有在以下条件全部满足时才接受启动：车上“允许遥控启动”钥匙开关打开；无线急停接收器在线且处于释放状态；已收到布防请求和全零速度帧。手机端用滑动确认防误触。任何一条不满足，车保持锁定，手机上显示具体原因。', 'warn', '补偿措施')
    st += H2('4.4  手动遥控（代码齐全，默认关闭）')
    st += B(['按住摇杆才走，0.3 s 收不到指令即归零；只能前进加转向；外廓速度 ≤0.10 m/s。',
             '在 H5 直线验收通过后才允许在配置中打开。'])
    st += H2('4.5  各端页面')
    st += table([['页面', '用户', '功能'],
                 ['平板主界面', '车上操作者', '地图、选点、规划、启动、锁停、加障碍、配对允许；运行中只保留锁停和暂停'],
                 ['手机控制页', '遥控操作者', '竖屏；配对、选点、滑动启动、大锁停、加障碍、采纳助手提案；手动遥控（受开关控制）'],
                 ['大屏只读页', '观众', '地图、位姿、任务进度、定位质量、5 路测距、电源、故障与恢复步骤、讲解内容'],
                 ['Switch', '场边/课堂', '底座：同大屏只读页；掌机：单机仿真教学']], [1.2, 1.2, 4.2], bold_first=True)

    # 5 voice
    st += H1('5  语音助手')
    st += figure(voice_chain(), '图 5-1  语音链路与三级模型降级')
    st += H2('5.1  模型降级（fallback_llm）')
    st += B(['在 Open-LLM-VTuber 仓库的 robot-nav 分支新增 fallback_llm 提供方，继承上游 AsyncLLM，保留工具调用能力。',
             '切换条件：首个字超时、连接异常、或上游返回的错误文本（“Error calling the chat endpoint”）。失败的一级熔断 60 s 后再试。',
             '日志记录每一轮由哪一级回答；大屏上显示“云端 / 电脑 / 车载”标识。',
             'DeepSeek 密钥由你写入环境变量 DEEPSEEK_API_KEY；付费调用的实测须你确认后进行。',
             '本地模型选 qwen2.5（Ollama 原生支持工具调用）；电脑用 7b，树莓派用 1.5b（每句回复需数秒，速度待实测）。'])
    st += H2('5.2  其他组成')
    st += table([['部分', '方案'],
                 ['语音识别', 'sherpa-onnx SenseVoice（离线，树莓派可用）'],
                 ['语音合成', 'sherpa-onnx 或 Piper 中文音色（离线）；云端音色可选'],
                 ['麦克风', '树莓派 USB 麦克风；Chromium 全屏打开本机地址（本机地址可用麦克风）'],
                 ['工具', '只启用 robot-navigation：查询状态、提出目标、请求锁停'],
                 ['角色设定', '新增导航讲解员角色：说明“提案需人工确认”，不得声称车已经移动'],
                 ['上游修复', 'ToolManager.disable() 不存在导致崩溃；提示词模式参数解析错误']], [1.2, 5.2], bold_first=True)

    # 6 firmware
    st += H1('6  固件与协议 v1.1')
    st += H2('6.1  STATUS 回传（ESP32 → 平板，type 4，27 字节）')
    st += table([['字段', '长度', '说明'],
                 ['state', 'u8', '锁定 / 已布防 / 运行'],
                 ['flags', 'u8', '遥控启动钥匙、急停接收器在线、急停释放、驱动故障等'],
                 ['faults', 'u16', '故障位（超时、障碍、测距、越界、HAL 未就绪等）'],
                 ['ranges', '5 × u16', '5 路外廓净距（mm）'],
                 ['validMask', 'u8', '各路测距有效位'],
                 ['encoderLeft / Right', 'i32 × 2', '编码器累计计数'],
                 ['mcuMs', 'u32', 'MCU 毫秒时钟']], [1.6, 1, 3.8])
    st += P('会话号由 ESP32 开机时随机生成并随 STATUS 广播，平板只能采用、不能自建；USB 重连后视为新会话并保持锁定。')
    st += H2('6.2  新增请求帧')
    st += table([['帧', 'type', '接受条件'],
                 ['CLEAR_REQUEST', '5', '故障原因已解除；钥匙开关允许；急停接收器在线且释放'],
                 ['START_REQUEST', '6', '已清锁、已布防、全零速度帧新鲜；钥匙开关允许；急停接收器在线且释放'],
                 ['STOP / ARM / VELOCITY', '1–3', '不变；STOP 任何时候都立即锁定']], [1.6, 0.6, 4.2])
    st += B(['envelope_radius_mm 改为构造参数，必须与平板配置一致；保留 100 mm/s 外廓上限、超声 ≤0.5 m 闭锁、250 ms 看门狗。',
             'Python、Kotlin、C++ 三方黄金向量同步更新；C++ 原生测试在电脑便携编译器或树莓派上运行。',
             'PWM、编码器、超声的真实硬件驱动在底盘选型后实现。'])

    # 7 hardware
    st += H1('7  硬件方案')
    st += H2('7.1  设备与待核验项')
    st += table([['设备', '待核验'],
                 ['小新Pad Pro 2021（Android 13）', '机身型号；OTG 连 ESP32 的串口芯片识别；充电与 OTG 能否同时；摄像头锁焦/帧率/时延；屏幕常亮+相机+计算 2.5 h 耗电；厂商后台策略'],
                 ['安卓手机', '浏览器版本；5 GHz Wi-Fi；锁屏时间'],
                 ['树莓派 4B（8 GB）', '安装 Python ≥3.10 独立环境与 Ollama；qwen2.5:1.5b 实际速度；HDMI 驱动 20 寸屏'],
                 ['ESP32', '板型、USB 转串口芯片；输入引脚接钥匙开关与急停接收器状态'],
                 ['Switch', '系统、浏览器、底座 HDMI']], [1.8, 4.6], bold_first=True)
    st += H2('7.2  新增物料')
    st += table([['类别', '要求'],
                 ['无线急停（必选，约 150–200 元）', '信号丢失即停；直接切断驱动使能；带状态输出给 ESP32'],
                 ['遥控启动钥匙开关', '车上安装，拔钥匙即禁止手机启动'],
                 ['底盘、驱动、电池、充电器', '同 v2：带编码器差速底盘；约 170–200 Wh 成品电池'],
                 ['超声 ×5、电平转换、触边、车上急停', '同 v2'],
                 ['平板支架、OTG/隔离转接、车载路由器', '同 v2'],
                 ['备用 USB 摄像头', '仅在平板摄像头不达标时购买']], [2.2, 4.2], bold_first=True)
    st += figure(power_tree(), '图 7-1  供电分支（平板、手机、Switch 自带电池；无具体线径，不能直接施工）', '7.3  供电拓扑')

    # 8 safety
    st += H1('8  安全方案')
    st += H2('8.1  保护层')
    st += table([['层', '内容'],
                 ['1 硬件急停', '车上急停 + 无线急停（失效安全）；释放不自启'],
                 ['2 ESP32', '250 ms 看门狗；超声与触边闭锁；外廓限速；遥控启动须钥匙与急停接收器'],
                 ['3 平板主控', '定位/净空/轨迹前向推演；控制租约；服务退出即停发'],
                 ['4 操作者', '唯一控制者；人工清锁、启动；手机断线即撤租'],
                 ['5 展示与助手', '无运动权限']], [1.2, 5.2], bold_first=True)
    st += H2('8.2  故障与响应')
    st += table([['事件', '响应'],
                 ['手机断网 / 锁屏 / 切应用', '0.5 s 租约到期 → 平板锁停'],
                 ['平板服务崩溃 / USB 拔出', '停发速度帧 → ESP32 250 ms 锁停'],
                 ['路由器掉电', '手机控制失效 → 锁停；平板与 ESP32 不受影响'],
                 ['钥匙拔出 / 急停接收器离线', 'ESP32 拒绝启动；运行中则锁停'],
                 ['定位失效 / 跳变 / 递推超限', '锁停，清除路径'],
                 ['前向推演受阻 / 超声 ≤0.5 m / 触边', '锁停'],
                 ['语音模型全部失败', '只播报固定内容；导航不受影响'],
                 ['平板电量低', '提前锁停并提示']], [2.6, 3.8], bold_first=True)
    st += formula(['停车距离：d_stop = max(0.50 m, v_envelope × τ + d_brake + Δ)',
                   '手机断网路径 τ ≈ 0.5 s + 处理；平板失效路径 τ ≈ 250 ms + 执行；全部按满载实测最坏值'])

    # 9 power
    st += H1('9  供电与续航')
    st += table([['车载电池负载', '假设平均功率'],
                 ['20 寸显示器', '25–30 W'], ['树莓派 4B（语音 + 本地模型推理时更高）', '5–10 W'],
                 ['车载路由器', '2–3 W'], ['ESP32 + 传感器 + 无线急停接收器', '1–3 W'], ['电机', '15–25 W'],
                 ['<b>合计</b>', '<b>约 55–70 W</b>']], [4, 2.4])
    st += figure(endurance_chart(), '图 9-1  估算续航（假设值，非实测）')
    st += callout('树莓派跑本地模型时功耗上升；只有在云端和电脑都不可用时才会用到。平板需实测 2.5 小时续航，不足则改车载供电并重算。', 'warn', '注意')

    # 10 budget
    chart, lo, hi = budget_chart()
    st += H1('10  预算')
    st += figure(chart, '图 10-1  新增物料估算区间与上限')
    st += P(f'在 v2 基础上加入必选的无线急停（150–200 元）和遥控启动钥匙开关，估算合计 <b>{lo}–{hi} 元</b>。按你的决定，超出 1000 元时提高上限。')
    st += N(['G1 前只买台架必需件（ESP32 附件、超声、电平转换、OTG 转接、钥匙开关）。',
             '取得完整报价后确定新上限；建议先按 1600 元准备，覆盖估算中间水平。',
             '电池、急停、保险、驱动不用来源不明的二手件；底盘与机械件可评估二手。'])

    # 11 roadmap
    st += H1('11  实施路线')
    st += figure(roadmap(), '图 11-1  建议排期（参考：每周约 10–15 小时；关口不过不进入下一阶段）')
    st += H2('11.1  软件开发（本规划批准后依次执行）')
    st += table([['步骤', '内容', '完成标准'],
                 ['D1 导航完善', '车体模型、规划升级、纯追踪、位姿解算与递推、净空策略、运行中加障碍、Esp32Link、仿真闭环', 'Kotlin 新旧测试全部通过；闭环场景全部通过'],
                 ['D2 操作逻辑', 'NavAuthority、角色与配对、手机启动、手动遥控、NanoHTTPD、nav-sim、手机页与大屏页', '电脑上用浏览器走完配对→启动→锁停；MCP 联测改连 nav-sim 通过'],
                 ['D3 固件 v1.1', 'STATUS、CLEAR/START、外廓半径参数、黄金向量', 'Python/Kotlin/C++ 三方向量一致'],
                 ['D4 语音降级', 'fallback_llm、上游修复、导航讲解员角色、离线语音配置', '断开云端后本地模型能调用工具提出目标'],
                 ['D5 平板应用', '前台服务、屏幕固定、USB 串口、Camera2 + AprilTag', '平板上无动力验证全部通过'],
                 ['D6 文档', '验证记录、使用说明、规划更新', '与实测结果一致']], [1.1, 3.6, 2.2], bold_first=True)
    st += H2('11.2  需要下载或安装')
    st += table([['内容', '大小（约）', '用途'],
                 ['NanoHTTPD 2.3.1', '<1 MB', '平板与电脑的 HTTP 服务'],
                 ['Ollama + qwen2.5:1.5b / 7b', '1 GB / 4.7 GB', '本地模型（电脑实测；树莓派之后部署）'],
                 ['VTuber 依赖（含 CPU 版 torch）', '2–3 GB', '语音助手运行与测试'],
                 ['JDK 17、Android SDK/NDK、Gradle 8.7', '3–4 GB', '构建平板应用（D5）'],
                 ['usb-serial-for-android、apriltag', '<10 MB', '串口与标签检测'],
                 ['w64devkit（可选）', '约 100 MB', '本机跑固件 C++ 测试']], [2.4, 1.2, 2.8])

    # 12 testing
    st += H1('12  测试与验收')
    st += H2('12.1  软件验证')
    st += B(['Kotlin：原有 325+155 项 + 新增规划、跟踪、定位、链路、权限、配对、闭环仿真测试。',
             'Node：74 项旧测试保持通过。',
             'MCP：真实 stdio → Kotlin HTTP → 提案 → 人工启动 → 助手锁停。',
             '浏览器：手机竖屏页走完配对、选点、滑动启动、锁停、加障碍重规划；断网与切后台锁停；大屏页只读。',
             '语音：fallback_llm 单元测试；本机 Ollama 断云实测工具调用；DeepSeek 实测经你确认后进行。',
             '平板（无动力）：前台服务、屏幕固定、USB 识别 ESP32、相机锁焦；手机配对与锁停。'])
    st += H2('12.2  实体放行（全部待实测）')
    st += B(['上电、复位、平板重启、手机重连均不自启；钥匙拔出时手机无法启动。',
             '无线急停在信号丢失、按下时都切断驱动；释放不自启。',
             '四种停车方式（正常减速、驱动禁用、急停断动力、平板/手机失联）满载最坏位移在边界内。',
             '车载电池与平板自带电池均连续 ≥2 小时。'])

    # 13 risks
    st += H1('13  风险与应对')
    st += table([['风险', '应对'],
                 ['手机直接启动带来的误启动风险', '钥匙开关 + 无线急停在线 + 滑动确认 + 短租约；ESP32 独立判断'],
                 ['平板续航或 OTG 不满足', 'D5 前实测；不足则车载供电或更换主控平板'],
                 ['平板摄像头锁焦/时延不达标', '备用 USB 摄像头；不放宽门控'],
                 ['树莓派本地模型太慢', '只作兜底；优先云端与电脑；回复限短'],
                 ['小模型工具调用不稳定', '只给 3 个工具；严格参数校验；提案必须人工采纳'],
                 ['预算超出', '按 G1 报价提高上限（已同意）'],
                 ['Wi-Fi 抖动导致误停', '5 GHz、减少干扰、调租约；不以延长租约掩盖问题']], [2.4, 4], bold_first=True)

    # 14 next
    st += H1('14  你需要做的事')
    st += table([['事项', '时间'],
                 ['在环境变量中设置 DEEPSEEK_API_KEY（我不经手密钥）', 'D4 前'],
                 ['平板开启开发者选项与 USB 调试，连接电脑', 'D5 前'],
                 ['准备 ESP32 开发板与 OTG 转接线（无动力测试用）', 'D5 前'],
                 ['让树莓派重新联网（之前离线）', 'D4/D5 期间'],
                 ['按 G1 报价确认新的预算上限', 'H1 结束时']], [4.6, 1.8], bold_first=True)
    return st


def main():
    parser = argparse.ArgumentParser(description='Build plan v3 PDF.')
    parser.add_argument('--output', type=Path, default=ROOT / 'docs' / '智能小车-整体项目规划-v3.pdf')
    args = parser.parse_args()
    base.register_fonts()
    base.build_styles()
    doc = PlanDoc(str(args.output))
    doc.multiBuild(content())
    print(args.output)


if __name__ == '__main__':
    main()
