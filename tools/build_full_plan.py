"""Build the complete robot-car plan PDF (Chinese).

Usage: .docs-env\\Scripts\\python.exe tools\\build_full_plan.py [--output PATH]
Content mirrors README.md and docs/*.md as of 2026-10-17; regenerate after major changes.
"""
import argparse
from datetime import date
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Rect, String, Line, Polygon, Circle
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (BaseDocTemplate, Frame, PageTemplate, Paragraph, Spacer, Table,
                                TableStyle, PageBreak, KeepTogether, NextPageTemplate, CondPageBreak)
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parents[1]
FONTS = Path('C:/Windows/Fonts')
VERSION = 'v1.0'
TODAY = date(2026, 10, 17)

INK = colors.HexColor('#1d2b36')
MUTED = colors.HexColor('#5a6b77')
ACCENT = colors.HexColor('#0f6e7a')
ACCENT_LIGHT = colors.HexColor('#e3f1f3')
AMBER = colors.HexColor('#b8740a')
AMBER_LIGHT = colors.HexColor('#fbf1df')
RED = colors.HexColor('#b23a3a')
RED_LIGHT = colors.HexColor('#f8e6e6')
GREEN = colors.HexColor('#2f7d4f')
GREEN_LIGHT = colors.HexColor('#e4f2e9')
LINE = colors.HexColor('#c9d6dd')
ZEBRA = colors.HexColor('#f5f8fa')
HEAD = colors.HexColor('#dbe9ee')

PAGE_W, PAGE_H = A4
MARGIN = 20 * mm
BODY_W = PAGE_W - 2 * MARGIN


def register_fonts():
    pdfmetrics.registerFont(TTFont('YaHei', str(FONTS / 'msyh.ttc'), subfontIndex=0))
    pdfmetrics.registerFont(TTFont('YaHeiBold', str(FONTS / 'msyhbd.ttc'), subfontIndex=0))
    pdfmetrics.registerFontFamily('YaHei', normal='YaHei', bold='YaHeiBold', italic='YaHei', boldItalic='YaHeiBold')


def style(name, **kw):
    base = dict(fontName='YaHei', fontSize=9.6, leading=16.5, textColor=INK, wordWrap='CJK')
    base.update(kw)
    return ParagraphStyle(name, **base)


S = {}


def build_styles():
    S['body'] = style('body', spaceAfter=5)
    S['small'] = style('small', fontSize=8, leading=12.5, textColor=MUTED)
    S['cell'] = style('cell', fontSize=8.2, leading=12.6)
    S['cellb'] = style('cellb', fontName='YaHeiBold', fontSize=8.2, leading=12.6)
    S['h1'] = style('h1', fontName='YaHeiBold', fontSize=19, leading=26, textColor=ACCENT, spaceBefore=4, spaceAfter=10)
    S['h2'] = style('h2', fontName='YaHeiBold', fontSize=13, leading=19, spaceBefore=11, spaceAfter=5)
    S['h3'] = style('h3', fontName='YaHeiBold', fontSize=10.5, leading=16, spaceBefore=7, spaceAfter=3)
    S['bullet'] = style('bullet', leftIndent=13, bulletIndent=3, spaceAfter=2.5)
    S['formula'] = style('formula', fontSize=9, leading=15, textColor=INK, leftIndent=8)
    S['caption'] = style('caption', fontSize=8, leading=12, textColor=MUTED, alignment=TA_CENTER, spaceBefore=3, spaceAfter=9)
    S['toc1'] = style('toc1', fontName='YaHeiBold', fontSize=10.5, leading=19, leftIndent=0)
    S['toc2'] = style('toc2', fontSize=9, leading=15, leftIndent=16, textColor=MUTED)


# ---------- flowable helpers ----------

class Heading(Paragraph):
    def __init__(self, text, level):
        super().__init__(text, S['h1'] if level == 0 else S['h2'] if level == 1 else S['h3'])
        self.toc_level = level
        self.plain = text


def H1(text):
    return [PageBreak(), Heading(text, 0)]


def H2(text):
    return [CondPageBreak(30 * mm), Heading(text, 1)]


def H3(text):
    return [Heading(text, 2)]


def P(text):
    return Paragraph(text, S['body'])


def B(items):
    return [Paragraph(t, S['bullet'], bulletText='•') for t in items]


def N(items):
    return [Paragraph(t, S['bullet'], bulletText=f'{i}.') for i, t in enumerate(items, 1)]


def table(rows, widths, head=True, bold_first=False, font=None):
    data = []
    for r, row in enumerate(rows):
        cells = []
        for c, value in enumerate(row):
            st = S['cellb'] if (head and r == 0) or (bold_first and c == 0) else S['cell']
            cells.append(value if not isinstance(value, str) else Paragraph(value, st))
        data.append(cells)
    total = sum(widths)
    t = Table(data, colWidths=[w / total * BODY_W for w in widths], repeatRows=1 if head else 0, hAlign='LEFT')
    cmds = [('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 5), ('RIGHTPADDING', (0, 0), (-1, -1), 5),
            ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LINEBELOW', (0, 0), (-1, -1), 0.4, LINE)]
    if head:
        cmds += [('BACKGROUND', (0, 0), (-1, 0), HEAD), ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, ZEBRA])]
    t.setStyle(TableStyle(cmds))
    return [t, Spacer(1, 7)]


def callout(text, kind='info', title=None):
    color, bg = {'info': (ACCENT, ACCENT_LIGHT), 'warn': (AMBER, AMBER_LIGHT), 'stop': (RED, RED_LIGHT), 'ok': (GREEN, GREEN_LIGHT)}[kind]
    body = (f'<font name="YaHeiBold" color="{color.hexval().replace("0x", "#")}">{title}</font><br/>' if title else '') + text
    t = Table([[Paragraph(body, style('co', fontSize=9.2, leading=15.5))]], colWidths=[BODY_W])
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), bg), ('LINEBEFORE', (0, 0), (0, -1), 3, color),
                           ('LEFTPADDING', (0, 0), (-1, -1), 10), ('RIGHTPADDING', (0, 0), (-1, -1), 10),
                           ('TOPPADDING', (0, 0), (-1, -1), 7), ('BOTTOMPADDING', (0, 0), (-1, -1), 7)]))
    return [t, Spacer(1, 8)]


def formula(lines):
    t = Table([[Paragraph(l, S['formula'])] for l in lines], colWidths=[BODY_W])
    t.setStyle(TableStyle([('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#f1f5f7')),
                           ('TOPPADDING', (0, 0), (-1, -1), 1.5), ('BOTTOMPADDING', (0, 0), (-1, -1), 1.5),
                           ('TOPPADDING', (0, 0), (-1, 0), 6), ('BOTTOMPADDING', (0, -1), (-1, -1), 6)]))
    return [t, Spacer(1, 8)]


def figure(drawing, caption, heading=None):
    head = [Heading(heading, 1)] if heading else []
    return [CondPageBreak(drawing.height + 25 * mm), KeepTogether(head + [drawing, Paragraph(caption, S['caption'])])]


# ---------- diagrams ----------

def text(d, x, y, s, size=8, color=INK, bold=False, anchor='middle'):
    d.add(String(x, y, s, fontName='YaHeiBold' if bold else 'YaHei', fontSize=size, fillColor=color, textAnchor=anchor))


def box(d, x, y, w, h, title, lines=(), fill=ACCENT_LIGHT, stroke=ACCENT, title_color=None, size=7.4):
    d.add(Rect(x, y, w, h, rx=4, ry=4, fillColor=fill, strokeColor=stroke, strokeWidth=0.9))
    text(d, x + w / 2, y + h - 12, title, 8.4, title_color or stroke, True)
    for i, line in enumerate(lines):
        text(d, x + w / 2, y + h - 24 - i * 10, line, size, INK)


def arrow(d, x1, y1, x2, y2, color=MUTED, label=None, both=False, dash=None):
    d.add(Line(x1, y1, x2, y2, strokeColor=color, strokeWidth=1, strokeDashArray=dash))
    import math
    def head(xa, ya, xb, yb):
        ang = math.atan2(yb - ya, xb - xa)
        p = [xb, yb, xb - 6 * math.cos(ang - 0.4), yb - 6 * math.sin(ang - 0.4), xb - 6 * math.cos(ang + 0.4), yb - 6 * math.sin(ang + 0.4)]
        d.add(Polygon(p, fillColor=color, strokeColor=color, strokeWidth=0.5))
    head(x1, y1, x2, y2)
    if both:
        head(x2, y2, x1, y1)
    if label:
        text(d, (x1 + x2) / 2 + 4, (y1 + y2) / 2 + 3, label, 6.8, MUTED, anchor='start')


def architecture():
    W = BODY_W
    d = Drawing(W, 330)
    # interaction layer
    box(d, 0, 250, 150, 72, '交互层 · 香橙派 5 Plus', ['官方 Android 12', '20 寸屏 HDMI · 鼠标/键盘', '导航控制台 · 语音助手页面'])
    box(d, 175, 250, 140, 72, '语音助手（可选）', ['Open-LLM-VTuber', 'MCP：查询/提案/锁停', '不参与运动授权'], fill=colors.HexColor('#f1ecf7'), stroke=colors.HexColor('#6b4f9a'))
    box(d, 340, 250, W - 340, 72, '车外维护站 · 树莓派 3B+', ['日志归档 · 版本管理', '仅停车时显式连接', '不能解除急停'], fill=colors.HexColor('#f2f2f2'), stroke=MUTED)
    # navigation layer
    box(d, 95, 140, 230, 78, '导航层 · 树莓派 4B（唯一权威状态）', ['相机采集 · AprilTag 定位 · 地图', 'A* 规划 · 外廓净空 · 轨迹跟踪', '控制租约 · 失联锁停 · 故障持久化'], fill=colors.HexColor('#dff0f2'))
    box(d, 345, 140, W - 345, 78, '辅助节点 · 行空板 M10 ×8', ['只读视图 / 上报自身状态', '状态·任务·定位·近距·电源', '数据质量·教学·日志'], fill=AMBER_LIGHT, stroke=AMBER)
    # motion layer
    box(d, 95, 40, 230, 72, '运动保护层 · ESP32', ['协议/会话/序号/新鲜度校验', '编码器闭环 · 5 路超声 · 触边', '独立锁停 · 上电默认禁止'], fill=GREEN_LIGHT, stroke=GREEN)
    box(d, 345, 40, W - 345, 72, '执行与感知', ['电机驱动 → 双电机', '5× 超声波 · 前沿触边', 'USB 摄像头（装在屏幕上）'], fill=colors.HexColor('#f2f2f2'), stroke=MUTED)
    # estop
    d.add(Rect(0, 0, W, 26, rx=4, ry=4, fillColor=RED_LIGHT, strokeColor=RED, strokeWidth=0.9))
    text(d, W / 2, 9, '实体急停：独立硬件电路直接切断电机动力 / 驱动使能，不依赖任何软件、网络或 ESP32', 8, RED, True)
    arrow(d, 75, 250, 150, 218, ACCENT, '以太网直连 · 受限请求', both=True)
    arrow(d, 245, 250, 230, 218, colors.HexColor('#6b4f9a'), 'HTTP · 助手令牌')
    arrow(d, 210, 140, 210, 112, GREEN, 'USB 串口 · 速度请求', both=True)
    arrow(d, 325, 179, 345, 179, AMBER, both=True)
    arrow(d, 325, 76, 345, 76, GREEN, both=True)
    arrow(d, 420, 250, 300, 218, MUTED, dash=[3, 2])
    return d


def state_machine():
    W = BODY_W
    d = Drawing(W, 200)
    nodes = {'IDLE': (30, 120), 'READY': (150, 120), 'RUNNING': (275, 120), 'ARRIVED': (400, 160), 'PAUSED': (400, 80), 'LOCKED': (215, 15)}
    for name, (x, y) in nodes.items():
        fill, stroke = (RED_LIGHT, RED) if name == 'LOCKED' else (GREEN_LIGHT, GREEN) if name == 'RUNNING' else (ACCENT_LIGHT, ACCENT)
        d.add(Rect(x, y, 80, 30, rx=6, ry=6, fillColor=fill, strokeColor=stroke, strokeWidth=1))
        text(d, x + 40, y + 11, name, 9, stroke, True)
    arrow(d, 110, 135, 150, 135, ACCENT); text(d, 130, 142, '选点+规划', 6.8, MUTED)
    arrow(d, 230, 135, 275, 135, GREEN); text(d, 252, 142, '人工启动', 6.8, MUTED)
    arrow(d, 355, 142, 400, 170, ACCENT); text(d, 378, 165, '到达', 6.8, MUTED, anchor='end')
    arrow(d, 355, 128, 400, 98, ACCENT); text(d, 370, 104, '暂停', 6.8, MUTED, anchor='end')
    arrow(d, 400, 92, 355, 122, ACCENT, dash=[3, 2]); text(d, 395, 70, '人工继续', 6.8, MUTED)
    arrow(d, 300, 120, 270, 45, RED); text(d, 302, 32, '任一故障 / 停车 / 失联 / 卡顿 / 助手锁停', 6.8, RED, anchor='start')
    arrow(d, 175, 120, 230, 45, RED, dash=[2, 2])
    arrow(d, 215, 30, 70, 120, ACCENT); text(d, 138, 72, '原因解除 + 人工清锁', 6.8, ACCENT, anchor='end')
    text(d, 145, 61, '（仍不启动，需重选目标并规划）', 6.6, MUTED, anchor='end')
    text(d, 302, 20, '服务启动 / 新租约 / 配置变更：一律进入 LOCKED', 6.8, MUTED, anchor='start')
    return d


def safety_layers():
    W = BODY_W
    d = Drawing(W, 175)
    layers = [('第 1 层  实体急停（硬件断动力）', '任何软件失效时仍有效；释放不自启', RED, RED_LIGHT),
              ('第 2 层  ESP32 安全核', '250 ms 指令新鲜度 · 200 ms 测距新鲜度 · ≤0.5 m 锁停 · 限速', GREEN, GREEN_LIGHT),
              ('第 3 层  树莓派导航门控', '定位/净空/路径连续检查 · 1.5 s 控制租约 · 200 ms 卡顿锁停', ACCENT, ACCENT_LIGHT),
              ('第 4 层  操作者', '唯一控制者 · 人工清锁 · 人工启动 · 页面后台即撤租', INK, colors.HexColor('#eef1f3')),
              ('第 5 层  辅助与助手（无运动权限）', 'M10 只读 · 语音助手只能提案或请求锁停', MUTED, colors.HexColor('#f6f6f6'))]
    for i, (title, desc, stroke, fill) in enumerate(layers):
        inset = i * 18
        y = 140 - i * 33
        d.add(Rect(inset, y, W - 2 * inset, 28, rx=4, ry=4, fillColor=fill, strokeColor=stroke, strokeWidth=0.9))
        text(d, inset + 10, y + 16, title, 8.4, stroke, True, 'start')
        text(d, inset + 10, y + 5, desc, 7.2, INK, anchor='start')
    return d


def power_tree():
    W = BODY_W
    d = Drawing(W, 200)
    box(d, 0, 80, 105, 52, '成品电池 + BMS', ['约 200–280 Wh（待测）'], fill=GREEN_LIGHT, stroke=GREEN)
    box(d, 130, 80, 100, 52, '主保险 / 总开关', ['靠近电池', '配电'], fill=colors.HexColor('#f2f2f2'), stroke=MUTED)
    arrow(d, 105, 106, 130, 106, MUTED)
    branches = [('19 V 稳压 → 显示器', '分路保险 · 极性核对'), ('主控稳压 → 香橙派 / 树莓派', '按官方规格 · 禁接 19 V'),
                ('控制电源 → ESP32 / 超声', '电平转换 · 共地审查'), ('辅助电源 → M10×8 / 网络', '实测后计入续航'),
                ('急停断动力 → 驱动 → 电机', '独立硬件链路 · 默认禁止')]
    for i, (a, b) in enumerate(branches):
        y = 168 - i * 38
        stroke = RED if i == 4 else ACCENT
        box(d, 270, y, W - 270, 30, a, [], fill=RED_LIGHT if i == 4 else ACCENT_LIGHT, stroke=stroke)
        text(d, 270 + (W - 270) / 2, y + 4, b, 6.8, MUTED)
        arrow(d, 230, 106, 270, y + 15, stroke)
    return d


def roadmap():
    W = BODY_W
    weeks = 22
    left = 150
    scale = (W - left - 5) / weeks
    phases = [('S1 双板部署 · 网络仿真上车', 0, 2, ACCENT), ('S2 功耗/相机借测 · 询价', 1, 4, ACCENT),
              ('S3 机械结构与供电台架', 4, 7, ACCENT), ('S4 相机标定 · 静态定位', 5, 9, ACCENT),
              ('S5 ESP32 台架安全（架空轮）', 7, 11, GREEN), ('S6 隔离场地直线 0.10 m/s', 11, 13, GREEN),
              ('S7 受限转弯 · 已知障碍', 13, 17, GREEN), ('S8 未知障碍人工恢复流程', 17, 19, GREEN),
              ('S9 M10 逐块接入（并行）', 2, 8, AMBER), ('S10 语音助手接入（并行）', 3, 9, colors.HexColor('#6b4f9a')),
              ('S11 离线 + 两小时续航验收', 19, 21, RED)]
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
    for wk, label in ((4, 'G1 预算闭合'), (11, 'G2 台架安全'), (21, 'G3 首版验收')):
        x = left + wk * scale
        d.add(Line(x, 8, x, top + 4, strokeColor=RED, strokeWidth=0.9, strokeDashArray=[3, 2]))
        d.add(Polygon([x, 10, x - 4, 3, x + 4, 3], fillColor=RED, strokeColor=RED))
        text(d, x - 3 if wk == 21 else x + 3, 12, label, 6.8, RED, True, 'end' if wk == 21 else 'start')
    return d


def endurance_chart():
    W = BODY_W
    d = Drawing(W, 190)
    x0, y0, w, h = 40, 28, W - 150, 145
    pmin, pmax, tmax = 50, 110, 4
    X = lambda p: x0 + (p - pmin) / (pmax - pmin) * w
    Y = lambda t: y0 + t / tmax * h
    for t in range(0, tmax + 1):
        d.add(Line(x0, Y(t), x0 + w, Y(t), strokeColor=LINE, strokeWidth=0.4))
        text(d, x0 - 5, Y(t) - 3, f'{t} h', 7, MUTED, anchor='end')
    for p in range(pmin, pmax + 1, 10):
        text(d, X(p), y0 - 12, f'{p} W', 7, MUTED)
    d.add(Line(x0, Y(2), x0 + w, Y(2), strokeColor=RED, strokeWidth=1.1, strokeDashArray=[4, 2]))
    text(d, x0 + 4, Y(2) + 3, '2 h 目标', 7.2, RED, True, 'start')
    series = [(180, colors.HexColor('#9bb7c2')), (205, ACCENT), (220, GREEN), (280, AMBER)]
    for wh, col in series:
        pts = [(X(p), Y(wh * 0.9 * 0.8 / p)) for p in range(pmin, pmax + 1, 2)]
        for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
            d.add(Line(xa, ya, xb, yb, strokeColor=col, strokeWidth=1.6))

    for i, (wh, col) in enumerate(series):
        ly = Y(4) - 6 - i * 14
        d.add(Line(x0 + w + 6, ly + 3, x0 + w + 22, ly + 3, strokeColor=col, strokeWidth=2))
        text(d, x0 + w + 26, ly, f'{wh} Wh 电池', 7.2, col, True, 'start')
    text(d, x0 + w / 2, 2, '车载平均负载功率（假设效率 0.90、可用容量 0.80）', 7.4, MUTED)
    return d


def budget_chart():
    W = BODY_W
    rows = [('底盘（带编码器）', 180, 350), ('电池（约 200 Wh 级）', 250, 550), ('稳压/配电保护', 90, 200),
            ('电机驱动', 50, 130), ('充电器', 50, 120), ('线材/开关/绝缘', 50, 120), ('USB 摄像头', 40, 120),
            ('机械加固', 40, 120), ('急停与授权电路', 35, 100), ('其余 8 项合计', 205, 515)]
    left, scale = 115, (W - 160) / 600
    H = len(rows) * 14 + 70
    d = Drawing(W, H)
    top = H - 14
    for v in range(0, 601, 100):
        x = left + v * scale
        d.add(Line(x, 52, x, top, strokeColor=LINE, strokeWidth=0.4))
        text(d, x, top + 3, f'{v}', 6.6, MUTED)
    for i, (name, lo, hi) in enumerate(rows):
        y = top - (i + 1) * 14
        text(d, left - 6, y + 2, name, 7.2, INK, anchor='end')
        d.add(Rect(left + lo * scale, y, (hi - lo) * scale, 8, fillColor=ACCENT, strokeColor=None))
        text(d, left + hi * scale + 4, y + 1, f'{lo}–{hi}', 6.6, MUTED, anchor='start')
    # total bar vs 1000 cap
    tscale = (W - 160) / 2400
    y = 18
    text(d, left - 6, y + 4, '新增总计', 8, INK, True, 'end')
    d.add(Rect(left, y, 2400 * tscale, 14, fillColor=colors.HexColor('#eef1f3'), strokeColor=None))
    d.add(Rect(left + 970 * tscale, y, (2325 - 970) * tscale, 14, fillColor=AMBER, strokeColor=None))
    x = left + 1000 * tscale
    d.add(Line(x, y - 6, x, y + 22, strokeColor=RED, strokeWidth=1.4))
    text(d, x, y + 25, '预算上限 1000 元', 7, RED, True)
    text(d, left + 2325 * tscale + 4, y + 4, '970–2325 元', 7.4, AMBER, True, 'start')
    text(d, left, 2, '单位：元；均为未核实的工程估算区间（docs/hardware.md）', 6.8, MUTED, anchor='start')
    return d


# ---------- document ----------

class PlanDoc(BaseDocTemplate):
    def __init__(self, filename, **kw):
        super().__init__(filename, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=22 * mm, bottomMargin=18 * mm,
                         title='带屏双主控智能小车 · 完整方案', author='Robot Nav 项目', subject='整车方案', **kw)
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
    c.drawString(MARGIN, PAGE_H - 38 * mm, 'ROBOT NAV  ·  整车方案')
    c.setFillColor(colors.white); c.setFont('YaHeiBold', 30)
    c.drawString(MARGIN, PAGE_H - 60 * mm, '带屏双主控智能小车')
    c.setFont('YaHeiBold', 22); c.drawString(MARGIN, PAGE_H - 75 * mm, '完整方案')
    c.setFont('YaHei', 11.5); c.setFillColor(colors.HexColor('#d6e6ea'))
    c.drawString(MARGIN, PAGE_H - 92 * mm, '导航定位 · 安全停车 · 人机交互 · 语音助手 · 辅助节点 · 供电续航 · 预算 · 实施路线')
    c.setFillColor(INK); c.setFont('YaHeiBold', 10)
    y = PAGE_H - 145 * mm
    meta = [('文档版本', f'{VERSION}（{TODAY.isoformat()}）'), ('适用范围', '首版：受控小范围测试区的低速离线导航验证车'),
            ('主控组合', '香橙派 5 Plus（Android 12）＋ 树莓派 4B ＋ ESP32 ＋ 行空板 M10 ×8'),
            ('硬约束', '新增硬件 ≤1000 元 · 整机续航 ≥2 小时 · 保留 Android 12 · 无触屏操作'),
            ('当前阶段', '软件原型与网络仿真已验证；硬件尚未采购、未接线、未实车测试')]
    for k, v in meta:
        c.setFillColor(MUTED); c.setFont('YaHei', 9.5); c.drawString(MARGIN, y, k)
        c.setFillColor(INK); c.setFont('YaHei', 10.5); c.drawString(MARGIN + 26 * mm, y, v)
        y -= 9 * mm
    c.setFillColor(RED_LIGHT); c.rect(MARGIN, 26 * mm, BODY_W, 24 * mm, stroke=0, fill=1)
    c.setFillColor(RED); c.rect(MARGIN, 26 * mm, 2.2 * mm, 24 * mm, stroke=0, fill=1)
    c.setFont('YaHeiBold', 9.5); c.drawString(MARGIN + 7 * mm, 43 * mm, '使用前须知')
    c.setFillColor(INK); c.setFont('YaHei', 8.6)
    c.drawString(MARGIN + 7 * mm, 36.5 * mm, '本文是整车实施方案，不是安全认证。仿真、编译、界面测试通过均不等于实体车安全；')
    c.drawString(MARGIN + 7 * mm, 31 * mm, '未完成急停、供电、标定与满载停车实测前，不允许启用真实电机动力。')
    c.restoreState()


def body_page(c, doc):
    c.saveState()
    c.setStrokeColor(LINE); c.setLineWidth(0.5)
    c.line(MARGIN, PAGE_H - 14 * mm, PAGE_W - MARGIN, PAGE_H - 14 * mm)
    c.setFont('YaHei', 7.8); c.setFillColor(MUTED)
    c.drawString(MARGIN, PAGE_H - 12 * mm, '带屏双主控智能小车 · 完整方案')
    c.drawRightString(PAGE_W - MARGIN, PAGE_H - 12 * mm, f'{VERSION} · {TODAY.isoformat()}')
    c.line(MARGIN, 13 * mm, PAGE_W - MARGIN, 13 * mm)
    c.drawString(MARGIN, 9 * mm, '软件已验证 ≠ 实体安全；硬件阶段须逐关验收')
    c.drawRightString(PAGE_W - MARGIN, 9 * mm, f'第 {doc.page - 1} 页')
    c.restoreState()


class Story(list):
    """Accepts single flowables or (nested) lists with +=."""
    def __iadd__(self, other):
        if isinstance(other, list):
            for item in other:
                self.__iadd__(item)
        else:
            self.append(other)
        return self


def content():
    st = Story()
    st += [NextPageTemplate('body'), PageBreak()]
    toc = TableOfContents()
    toc.levelStyles = [S['toc1'], S['toc2']]
    toc.dotsMinLevel = 0
    st += [Paragraph('目录', S['h1']), toc]

    # 0 summary
    st += H1('方案摘要')
    st += [P('本方案把项目定义为一辆<b>带 20 寸屏、离线、低速、可对话的校园演示与教学小车</b>：在测量过并布置了定位标记的隔离测试区内，操作者用鼠标在地图上选点，小车规划路线，经人工授权后以 ≤0.10 m/s 行驶；遇到异常先停车并锁定。屏幕同时承担状态展示、设置、语音讲解与教学内容；8 块行空板 M10 作为只读辅助显示与诊断节点；Open-LLM-VTuber 语音助手可以回答问题、帮操作者提出目标，但<b>永远没有驾驶权</b>。')]
    st += H3('核心设计决定')
    st += B(['<b>三层主控，权责单一：</b>香橙派只做交互；树莓派 4B 是唯一导航状态来源；ESP32 是电机输出的最终软件仲裁者；实体急停独立于全部软件。',
             '<b>定位走人工地图＋AprilTag：</b>不做自动 SLAM；定位失效即停，不盲走找标签。',
             '<b>任何恢复都要人：</b>故障解除 → 人工清锁（仍不动）→ 重新规划 → 人工启动。上电、重连、页面切后台都不会自动恢复运动。',
             '<b>助手与辅助节点零运动权限：</b>语音助手只有“查询 / 提案 / 请求锁停”三个工具；M10 只能读自己的视图、报自己的状态。',
             '<b>先证明会停，再证明会走：</b>按 11 个阶段、3 个关口推进；预算、续航、承载、安全任一不满足就停在台架阶段。'])
    st += H3('现状与关键风险（2026-10-17）')
    st += table([['方面', '现状'],
                 ['软件', '网络权威仿真、双控页面、8 节点客户端、助手 MCP 接入、ESP32 安全核骨架均已完成并通过自动测试；浏览器端到端已实操通过。'],
                 ['硬件', '主控、M10、显示器已有；底盘、电池、摄像头、驱动、传感器、急停均未选型采购。'],
                 ['预算', '<font color="#b23a3a"><b>未闭合</b></font>：完整安全物料估算 970–2325 元，大概率超过 1000 元上限。'],
                 ['续航', '<font color="#b23a3a"><b>未证明</b></font>：按 70–80 W 假设需约 195–225 Wh 标称电量，整车重量与预算互相牵制。'],
                 ['环境', '树莓派 4B 现为 Node 12 / Python 3.9，需升级到 Node ≥20、Python ≥3.10 才能运行导航服务与语音助手。']], [1, 5], bold_first=True)
    st += callout('首要动作是 S1（把网络仿真部署到真实两块板）与 S2（借测功耗与摄像头、取得完整报价，闭合预算）。G1 预算关口通过之前不采购动力相关物料。', 'info', '建议')

    # 1 goals
    st += H1('1  项目定位与目标')
    st += H2('1.1  使用场景')
    st += table([['场景', '说明', '首版是否覆盖'],
                 ['导航演示', '在测试区地图上选点、规划、人工授权后低速行驶，展示绕开已知障碍和异常停车。', '是（受控场地）'],
                 ['讲解与问答', '语音助手回答项目原理与状态，可帮操作者提出目标位置，由人确认。', '是（可选模块，断网可降级）'],
                 ['教学展示', 'M10-07 与主屏展示导航步骤、安全原理；日志可回放。', '是'],
                 ['状态可视化', '8 块 M10 分别展示整车、任务、定位、近距、电源、数据质量、教学、日志。', '是（逐块接入）'],
                 ['400 m 操场', '全操场连续定位与长距离运行。', '否（后续阶段）'],
                 ['无人监督/人群中运行', '复杂人群避让、无人值守自动驾驶。', '否（不承诺）']], [1.2, 4, 1.3])
    st += H2('1.2  首版必须做到')
    st += N(['人工测量测试区、固定障碍与标签位置，建立本地地图并版本化（mapId / calibrationId）。',
             '车载摄像头识别 AprilTag，输出可信的车体位置与朝向，失效即停。',
             '鼠标选点 → 规划 → 检查 → 人工授权启动；到达后停止，不自动接下一个任务。',
             '以 ≤0.10 m/s 外廓速度行驶并绕开地图中登记的障碍。',
             '未知障碍、定位/测距/通信失效时停车锁定；人工确认、补图、重规划、再授权后才能继续。',
             '断开 Wi-Fi 与电脑后仍能完成以上过程；语音助手不可用时导航不受影响。',
             '代表工况下（屏幕常亮、定位与传感器工作、按路线执行任务）连续运行 ≥2 小时。'])
    st += H2('1.3  不可放宽的约束')
    st += table([['约束', '内容', '不满足时'],
                 ['系统', '保留香橙派官方 Android 12，不改刷 Linux', '调整软件架构，不换系统'],
                 ['预算', '新增硬件总支出 ≤1000 元（已有设备不重复计价，运费/线材/工具计入）', '停在台架阶段，报告缺口'],
                 ['续航', '整车代表工况 ≥2 小时，含停车余量', '不缩短目标，不降亮度凑时长'],
                 ['速度', '首版外廓速度上界 ≤0.10 m/s，0.15 m/s 需另行验证开放', '不提速'],
                 ['操作', '无触屏：鼠标、键盘为主，物理按键为选配', '—'],
                 ['安全', '独立实体急停、ESP32 失联停车、默认禁止驱动不可删除', '不放行运动'],
                 ['网络', '正式运行不依赖 Wi-Fi、互联网或电脑', '联网功能只能降级，不能阻塞导航']], [0.9, 3.6, 1.7], bold_first=True)

    # 2 architecture
    st += H1('2  总体架构')
    st += figure(architecture(), '图 2-1  整车分层架构（箭头为数据/请求方向；虚线为仅维护时连接）')
    st += H2('2.1  分层职责')
    st += table([['层', '设备', '负责', '明确不做'],
                 ['交互层', '香橙派 5 Plus · Android 12', '主屏显示、鼠标键盘、导航控制台、设置与地图编辑、语音页面、本地 TTS', '不直接驱动 GPIO；不把聊天回复解析为电机命令；切后台不保留运行许可'],
                 ['导航层', '树莓派 4B（8 GB，Debian 11）', '相机、AprilTag 定位、权威地图与配置、A*、外廓净空、轨迹跟踪、控制租约、故障持久化', '不绕过 ESP32；不以假传感器数据冒充真实输入'],
                 ['运动保护层', 'ESP32', '协议/会话/序号/新鲜度检查、编码器闭环、5 路超声调度、触边、独立锁停', '不接受串口自建会话；不让迟到帧恢复运动'],
                 ['硬件安全', '急停与驱动禁用电路', '直接切断动力或驱动能力', '不依赖任何程序'],
                 ['辅助节点', '行空板 M10 ×8', '只读展示与诊断上报', '不发速度、不申请控制、不清故障'],
                 ['语音助手', 'Open-LLM-VTuber（MCP）', '对话讲解；查询状态、提出目标、请求软件锁停', '不能清锁、启动、续租或直控电机'],
                 ['车外维护', '树莓派 3B+', '日志归档、版本管理、动力隔离时的测试控制台', '不是第三个主控；不能解除急停']], [0.9, 1.4, 2.6, 2.2], bold_first=True)
    st += H2('2.2  唯一权威原则')
    st += P('双主控的风险在于两块板各算一套状态。本方案规定：<b>树莓派 4B 上的导航服务是车辆状态、地图与控制权的唯一来源</b>，所有页面（香橙派主屏、电脑浏览器）读取同一份服务端快照，而不是在浏览器里各自推动一辆“小车”。<b>ESP32 对电机输出拥有最终否决权</b>：即使树莓派发出合法请求，只要测距、会话、新鲜度或急停条件不满足，输出依然为零。')
    st += H2('2.3  通信链路')
    st += table([['链路', '介质', '内容', '失效行为'],
                 ['香橙派与树莓派', '一根网线直连，静态 IP（示例 192.168.50.1/.2）', 'HTTPS（隔离联调可显式明文）；配对令牌；1.5 s 控制租约心跳', '租约过期 → 锁停；重连须重新申请控制'],
                 ['树莓派与 ESP32', 'USB 串口，帧 A5 5A + CRC16', 'STOP / ARM_REQUEST / VELOCITY', '250 ms 无新鲜速度帧 → 锁停'],
                 ['树莓派与 M10×8', '辅助数据网（隔离交换机或无线 AP，待核验）', '每节点独立令牌；只读 view / 自身 report', '节点离线只提示，不影响导航'],
                 ['语音助手 → 树莓派', '本机回环或隔离网络 HTTP', '助手独立令牌；三个受限接口', '助手离线不影响导航；停车请求不受限流'],
                 ['维护站 → 树莓派', '停车时显式连接', '日志导出、版本更新', '断开不影响运行']], [1.3, 1.9, 2.3, 1.7], bold_first=True)

    # 3 functions
    st += H1('3  功能方案')
    st += H2('3.1  定位与地图')
    st += B(['<b>人工地图：</b>统一坐标系，测量边界、固定障碍和标签三维位置；地图默认分辨率 0.05 m，最多 4 万栅格、512 顶点、64 个障碍。',
             '<b>AprilTag：</b>采用 AprilRobotics/apriltag C 库（树莓派 Linux 直接编译），固定标签族与唯一 ID，按实测黑白边界尺寸录入。',
             '<b>标定：</b>相机内参与畸变、相机到车体外参（相机装在屏幕上，屏幕倾角变化后须复核）；用独立测点核验误差。',
             '<b>可信度门控：</b>帧时间戳、重投影误差、标签像素尺寸、多标签一致性、运动连续性；新鲜度原型阈值 150 ms，须按实测时延重定。',
             '<b>失效处理：</b>丢定位即停；重新看到标签<b>不</b>自动恢复；地图或标定版本不匹配禁止启动。'])
    st += H2('3.2  路径规划与跟踪')
    st += B(['8 邻域 A*，禁止穿角；起终点与每段路径做连续整车外廓净空复查，规划时安全余量至少等于停车距离。',
             '路径平滑后仍逐段复查；规划成功只代表得到候选路线，<b>不代表启动</b>。',
             '实测：默认 6×5 m 地图规划约 50 ms；配置上限地图最坏约 300 ms（期间车辆不在运行态，不会移动）。',
             '仿真模型允许“先停后原地转向”，<b>不能直接用于实车</b>；实车须实现受限曲率路径并验证转弯扫掠（S7）。'])
    st += H2('3.3  避障与停车')
    st += table([['外廓净距', '策略'],
                 ['>0.80 m', '满足全部运行条件时允许正常低速请求'],
                 ['0.50–0.80 m', '线速度 ≤0.08 m/s，转向须满足外廓约束'],
                 ['≤0.50 m', '停车并锁定'],
                 ['≤0.25 m 或触边触发', '最快的已验证停车方式；0.25 m 不是等到此处才刹车的许可']], [1.4, 5])
    st += P('5 路超声波（前、左前、右前、左、右）+ 前沿常闭触边。无回波、超时、过期一律视为失效而非畅通；5 路全部视为必需输入。HC-SR04 的 5 V Echo 必须经电平转换后接入 ESP32。')
    st += H2('3.4  人机交互（无触屏）')
    st += table([['页面 / 入口', '功能'],
                 ['导航控制台 dual.html', '配对、申请/释放控制、地图与路径、选点、规划、启动、暂停、软件锁停、人工清锁、故障注入演练、助手提案“采纳并规划”'],
                 ['设置与地图', '车辆外廓、速度、时序、相机与标签元数据、矩形障碍编辑；保存即撤销控制并锁停，版本冲突提示'],
                 ['辅助节点管理', '8 块 M10 的名称、启用、在线状态、最近上报时间与数据来源'],
                 ['日志', '服务端有界日志（200 条），不含令牌'],
                 ['语音助手页面', 'VTuber 网页前端（Live2D 形象、对话、字幕）']], [1.6, 5])
    st += callout('导航控制台在页面进入后台时会立即停止续租并锁停（安全设计）。因此<b>运行中不能把控制台切到后台去打开语音页面</b>。建议：Android 分屏同时显示控制台与语音页面，或仅在非运行状态切换页面。', 'warn', '交互约束')
    st += H2('3.5  语音助手（Open-LLM-VTuber）')
    st += B(['<b>能力：</b>语音对话、讲解项目、读出状态；通过 MCP 调用三个工具 get_navigation_state / propose_navigation_goal(x,y) / stop_navigation。',
             '<b>人在回路：</b>提案只生成一个 30 秒有效的“待采纳目标”，操作者在控制台点击“采纳并规划”后才规划，且仍需手动启动。',
             '<b>停车优先：</b>助手的停车请求豁免限流，确认 LOCKED 才报告成功；它是软件锁停，不是实体急停。',
             '<b>凭据隔离：</b>助手令牌独立文件，必须与控制端/节点令牌不同；令牌不进入提示词、日志或 LLM 配置。',
             '<b>部署位置（建议）：</b>开发期运行在电脑上、经隔离网络访问；上车前评估树莓派 4B 8 GB 在导航负载下的余量（需 Python ≥3.10），导航进程优先。语音所需的大模型可选本地（Ollama/LM Studio）或云端 API；断网时语音降级，导航照常。',
             '<b>已验证：</b>真实 MCP SDK（1.30.0）stdio 调用链、上游 ToolExecutor 调用三工具、浏览器“采纳→启动→助手停车”全流程。导航专用配置 conf.robot-nav.yaml 已生成并通过上游校验。'])
    st += H2('3.6  8 块 M10 辅助节点')
    st += table([['编号', '任务', '数据来源', '掉线影响'],
                 ['M10-01', '整车状态：模式、锁停、故障摘要', '导航服务只读视图', '显示离线，不改变主控'],
                 ['M10-02', '任务进度：目标、阶段、恢复步骤', '同上', '任务仍由树莓派管理'],
                 ['M10-03', '定位质量：观测、新鲜度、标定版本', '真实定位接入后；否则标“未接入”', '不提供替代位姿'],
                 ['M10-04', '近距状态：5 路测距有效性、触边', 'ESP32 回传（待实现）', '不参与停车决策'],
                 ['M10-05', '电源与温度观察', '需外接采集模块，未接入时标“未接入”', '不替代 BMS/保险'],
                 ['M10-06', '数据质量：序号、缺包、时效', '各遥测流', '只告警'],
                 ['M10-07', '教学内容展示', '主屏下发内容', '不接收驾驶权'],
                 ['M10-08', '日志与维护', '有界事件记录、节点在线状态', '日志失败可见，不阻塞停车']], [0.8, 2.3, 2.2, 1.7], bold_first=True)
    st += P('每块板独立令牌、独立会话；同一编号同时只允许一个进程；旧会话不能重放。接入顺序：一次一块，验收后再加下一块（S9）。')
    st += H2('3.7  运维、日志与维护')
    st += B(['故障原因持久化（重启后仍锁停）；配置损坏时明确警告并禁止清锁/启动。',
             '启动前自检 tools/preflight.mjs；启动 tools/start-dual.mjs；配对材料由本地向导 tools/dual-setup.mjs 查看。',
             '树莓派 3B+ 车外维护站：仅停车时连接，用于日志归档、源码包分发（tools/package_dual.py + verify_bundle.py）。'])

    # 4 hardware
    st += H1('4  硬件方案')
    st += H2('4.1  已有设备')
    st += table([['设备', '已知信息', '待核验'],
                 ['香橙派 5 Plus', 'RK3588，官方 Android 12', '官方供电规格（未取得原文）、USB Host、相机/串口兼容性'],
                 ['树莓派 4B', 'Rev 1.4，8 GB，4 核 A72；Debian 11 64 位；Python 3.9.2、Node 12.22；16 GB SD 余约 7.7 GB', '需升级 Node ≥20（独立目录便携版）、Python ≥3.10；5 V/3 A 电源下持续负载温升'],
                 ['行空板 M10 ×8', '全部分配任务', '系统、Python、联网方式、供电、功耗、安装'],
                 ['树莓派 3B+', '车外维护站', '—'],
                 ['20 寸显示器', '非触摸，约 1 kg，19 V / 1.58 A（额定约 30 W）', '实际功耗、外形尺寸、插头极性、支架强度']], [1.2, 3, 2.8], bold_first=True)
    st += H2('4.2  新增物料与选型条件')
    st += table([['类别', '数量与要求', '采购前必须确认'],
                 ['带编码器差速底盘', '1 套，承载覆盖整车（示例总质量约 6.3 kg）', '满载、轮径轮距、堵转电流、编码器、重心'],
                 ['电机驱动', '匹配堵转电流与制动方式', '峰值电流、热保护、使能默认值、回生处理'],
                 ['USB 摄像头', '1 个，固定于屏幕', '树莓派上的取流、格式、延迟、重连、两小时稳定性；先借测'],
                 ['ESP32 开发板', '1 块', 'GPIO、计数/捕获、USB 转串口芯片、启动脚'],
                 ['超声波', 'HC-SR04 ×5 或预算内替代件', '盲区、串扰、无回波行为、电平转换'],
                 ['触边', '前沿与前角，常闭', '触发时屏幕是否已先撞到、断线检测'],
                 ['急停与本地授权', '锁定式急停、独立复位/启动输入', '直流额定、断动力方式、释放不自启'],
                 ['电池与充电器', '成品电池 + 适配 BMS + 匹配充电器', 'Wh、可用容量、峰值电流、重量；拒绝来源不明电芯'],
                 ['稳压/配电保护', '19 V 屏幕支路、主控支路、控制支路、M10 支路、主/分路保险', '全电压范围、持续/峰值、温升、线损'],
                 ['机械与附件', '屏幕支架加固、电池低位固定、线缆应力释放、AprilTag 实物', '防松、晃动、受风、反光']], [1.3, 2.6, 3], bold_first=True)
    st += H2('4.3  机械结构与传感器布局')
    st += B(['电池低位固定，降低重心；不得挤占离地间隙、遮挡探头或成为突出物。',
             '屏幕支架加固并限制加速度，防止制动俯仰与晃动；摄像头随屏幕安装，振动和倾角变化纳入外参复核。',
             '整车外廓包含屏幕、支架、车轮、线缆和电池；外廓速度上界 v_envelope = |v| + |ω|·R，R 为旋转中心到最远突出点距离。',
             '超声布置：正前 1、左右前（约外偏 30° 起试）2、左右侧 2；触边覆盖前沿与两侧前角。'])
    st += figure(power_tree(), '图 4-1  目标供电分支（无具体 GPIO 与线径，不能直接据此施工）', '4.4  供电拓扑')
    st += B(['电池满充到欠压的全范围决定升/降/升降压；按连续与峰值电流选择转换器、线径、连接器与保险。',
             '<b>禁止把显示器 19 V 接到任何主控</b>；不从主控 USB 口给 8 块 M10 供电。',
             'BMS 不替代分路保险；低电量先提前锁停并让 Android 受控关机，BMS 硬切断只是最后保护。',
             '驱动使能硬件默认禁止；GPIO 浮空、主控重启、通信中断都不得引起窜动。'])

    # 5 software
    st += H1('5  软件方案')
    st += H2('5.1  模块与状态')
    st += table([['模块', '位置 / 语言', '状态'],
                 ['导航权威服务', 'web/dual-server.mjs、navigation-service.mjs（Node ≥20，无 npm 依赖）', '已实现，自动测试通过'],
                 ['仿真核心（规划/状态机/几何）', 'web/public/core/*.js', '已实现'],
                 ['双控网页', 'web/public/dual.html / dual.js / dual.css', '已实现，浏览器实操通过'],
                 ['单机工作台', 'web/server.mjs + app.js（端口 8765）', '已实现（上一阶段）'],
                 ['Kotlin 导航核心', 'nav-core（地图、A*、门控、协议编解码）', '325+155 项检查通过'],
                 ['Android 应用', 'android-app（仿真界面、离线网页入口）', '源码已有；APK 未构建'],
                 ['ESP32 固件', 'firmware/esp32（协议、安全核、测距调度）', '骨架；电机/本地复位强制禁用'],
                 ['M10 客户端', 'nodes/m10_client.py（Python 标准库）', '已实现，41 项测试通过'],
                 ['助手 MCP 桥', 'tools/nav_mcp.py + nav_client.py', '已实现，真实 SDK 验证通过'],
                 ['相机与 AprilTag', '树莓派（规划中）', '未开始'],
                 ['串口 HAL / 电机闭环', '树莓派与 ESP32', '未开始']], [1.8, 3.2, 1.8], bold_first=True)
    st += H2('5.2  控制与授权模型')
    st += table([['身份', '可用接口', '约束'],
                 ['控制端（1 个）', '状态、配置、申请租约、控制命令、节点管理、日志', '同时仅 1 个控制者；租约 1.5 s 须心跳续期；命令序号严格递增；bootId 防跨重启重放；每秒 40 次'],
                 ['M10 节点（8 个）', '自身 view、自身 report', '每节点独立令牌；会话防重放；每秒 6 次'],
                 ['语音助手（1 个）', '状态、目标提案、软件锁停', '提案 30 s 失效；停车不限流；其他每秒 6 次']], [1.3, 2.4, 3.4], bold_first=True)
    st += P('所有写请求需 JSON 与 X-Robot-Request: 1 标头；校验 Host / Origin，拒绝跨站；服务只允许绑定回环或私网 IPv4，禁止 0.0.0.0；非回环明文必须显式确认隔离风险，正式部署使用 TLS。')
    st += figure(state_machine(), '图 5-1  导航状态机（服务端权威）', '5.3  运行状态机')
    st += H2('5.4  时间预算')
    st += table([['检查', '当前值', '实车前要求'],
                 ['网络控制租约', '1.5 s，心跳约 400 ms', '属人机监督，不替代 ESP32 新鲜度'],
                 ['服务调度卡顿', 'tick 间隔 >200 ms 锁停并撤租', '保持'],
                 ['ESP32 指令新鲜度', '≥250 ms 无有效速度帧锁停', '实测最坏链路时延'],
                 ['测距新鲜度', '任一路 ≥200 ms 或无效锁停', '按真实扫描周期核定'],
                 ['5 路调度', '25 ms 回波等待 + 5 ms 间隔（约 150 ms/轮）', '若单路需 60 ms，整轮 300 ms，须同步重评'],
                 ['定位新鲜度', '150 ms（原型）', '按采集+识别实测时延确定']], [1.5, 2.5, 2.6], bold_first=True)
    st += H2('5.5  运行环境')
    st += table([['组件', '需要', '现状 / 动作'],
                 ['导航服务', 'Node.js ≥20', '树莓派为 Node 12 → 独立目录部署官方 Node 24 ARM64 便携版，不替换系统 Node'],
                 ['M10 客户端', 'Python 3（标准库）', '逐板核验'],
                 ['MCP 桥', 'Python ≥3.10，mcp 1.30.0、loguru 0.7.3', '开发机已建 venv 并锁定 requirements-nav-mcp.lock.txt'],
                 ['语音助手', 'Python 3.10–3.12，uv', '树莓派 Python 3.9 不满足；先在电脑运行'],
                 ['Android APK', 'JDK 17、Android SDK 34、Gradle 8.7', '开发机尚未安装'],
                 ['ESP32', 'PlatformIO espressif32@6.9.0', '未构建；C++ 主机测试需编译器（树莓派 g++ 可用）']], [1.2, 2.2, 3.5], bold_first=True)

    # 6 safety
    st += H1('6  安全方案')
    st += figure(safety_layers(), '图 6-1  五层保护：越靠外越不依赖软件；助手与辅助节点没有运动权限')
    st += H2('6.1  故障与响应矩阵')
    st += table([['事件', '检测位置', '响应', '恢复'],
                 ['定位失效 / 过期 / 跳变', '树莓派门控', '锁停，清除路径', '复核定位 → 人工清锁 → 重规划 → 人工启动'],
                 ['测距无效 / 过期 / 无回波', 'ESP32 + 树莓派', '锁停', '同上'],
                 ['净距 ≤0.5 m / 触边', 'ESP32', '锁停（最快已验证停车）', '确认现场、补图后同上'],
                 ['速度帧 ≥250 ms 未到', 'ESP32', '锁停；迟到帧不能恢复', '重建会话 + 清锁 + 物理启动'],
                 ['控制租约过期 / 页面切后台', '树莓派 / 网页', '锁停并撤租', '重新申请控制'],
                 ['服务卡顿 >200 ms / 时钟异常', '树莓派', '锁停、撤租、记日志', '人工清锁'],
                 ['故障记录写入失败 / 配置损坏', '树莓派', '锁停，禁止清锁和启动', '维护存储后重启'],
                 ['助手请求停车', '树莓派', '锁停、撤租、清提案', '人工流程'],
                 ['M10 或语音助手离线', '树莓派', '仅提示', '自动重连，不影响导航'],
                 ['欠压 / 电源异常', 'BMS + 监测', '提前锁停、受控关机', '充电后重新自检'],
                 ['急停按下', '硬件', '切断动力（可能滑行）', '释放后仍禁止，需人工流程']], [1.8, 1.2, 1.9, 2.2], bold_first=True)
    st += H2('6.2  停车距离')
    st += formula(['d_stop = max(0.50 m, v_envelope × τ + d_brake + Δ)',
                   'τ：对应故障路径的最坏检测/采样/处理/执行延迟；d_brake：满载实测制动位移；Δ：测距、安装、环境误差与余量'])
    st += P('分别测量正常减速、驱动禁用、急停断动力、主控掉电四种停止方式的最大满载位移，取最坏值；实测要求更大距离时扩大停车区或降低速度，不放宽检测。')

    # 7 power
    st += H1('7  供电与两小时续航')
    st += formula(['P_load = 显示器 + 香橙派 + 树莓派 4B + 车载 M10 合计 + 电机 + 相机/传感器 + 网络及附件',
                   'E_nominal (Wh) ≥ P_load (W) × 2 h ÷ (综合转换效率 η × 可用容量比例 f)'])
    st += figure(endurance_chart(), '图 7-1  不同电池容量下的估算续航（假设值，非实测）')
    st += table([['假设负载', '两小时最低标称电量', '说明'],
                 ['60 W', '166.7 Wh', '—'],
                 ['70 W', '194.4 Wh', '网页默认估算（屏 30 + 计算 15 + 电机 20 + 其它 5）'],
                 ['78 W', '216.7 Wh', '再加树莓派约 8 W（假设），未含 M10'],
                 ['80 W', '222.2 Wh', '—'],
                 ['100 W', '277.8 Wh', '若 8 块 M10 与网络设备上车，负载可能接近此区间']], [1, 1.5, 3.8])
    st += callout('全部数值都是假设。电池加大 → 重量增加 → 电机耗能上升 → 底盘承载要求提高 → 预算上升，必须迭代计算。8 块 M10 若装车，其实测功耗必须计入；若放车外独立供电，则不能让导航依赖它们。', 'warn', '注意')
    st += H3('示例质量构成（均待称量）')
    st += table([['显示器', '支架加固', '主控/相机/附件', '电池', '底盘/电机/车轮', '驱动/传感器/配电', '合计'],
                 ['1.0 kg', '0.6 kg', '0.4 kg', '2.0 kg', '1.8 kg', '0.5 kg', '<b>6.3 kg</b>']], [1, 1, 1.2, 0.8, 1.3, 1.4, 0.8])

    # 8 budget
    st += H1('8  预算方案')
    st += figure(budget_chart(), '图 8-1  新增物料估算区间与 1000 元上限')
    st += callout('即使所有类别都取估算下限，总额约 970 元，仅剩 30 元余量，而下限价格尚无报价支撑。<b>按现有方案，千元内同时满足完整安全物料与两小时续航的可能性很低。</b>', 'stop', '结论：预算尚未闭合')
    st += H2('8.1  闭合预算的路径')
    st += N(['<b>先借测再买：</b>借用或选可退换的摄像头、功率计，测出屏幕与主控实际功耗，再确定电池容量。',
             '<b>二手非安全件：</b>底盘、机械件可评估二手；电池、急停、保险、驱动等安全件不用来源不明的二手件。',
             '<b>分期而不越线：</b>G1 关口前只采购台架必需件（摄像头、ESP32、超声、电平转换），动力相关物料在 G1 通过后整体采购。',
             '<b>8 块 M10 先台架：</b>若装车使电池和预算无法闭合，M10 先在车外台架供电演示，车载数量按实测余量决定。',
             '<b>需要您决定：</b>若完整报价仍超出，是提高预算上限，还是长期停在台架验证阶段（方案不接受删减急停或降低电池安全要求）。'])
    st += formula(['放行条件：已支出 + 全部剩余必需物料报价 + 新增工具/运费 + 必要预留 ≤ 1000 元'])

    # 9 roadmap
    st += H1('9  实施路线与里程碑')
    st += figure(roadmap(), '图 9-1  建议排期（参考：每周约 10–15 小时投入；关口不过不进入下一阶段）')
    st += table([['阶段', '主要工作', '通过条件'],
                 ['S1 双板部署', '树莓派装 Node 24 便携版；网线直连；8766 服务上车；香橙派浏览器配对', '拔线、进程退出、页面后台、重启、争夺控制权均锁停'],
                 ['S2 可行性与预算', '测屏幕/主控功耗；借测摄像头在树莓派取流；底盘/电池/安全件完整询价', '<b>G1：</b>完整 BOM ≤1000 元且存在两小时方案'],
                 ['S3 机械与供电', '支架加固、电池低位、分路保险、稳压、急停、默认禁止电路', '结构/接线审查；空载与满载电源测试；动力隔离'],
                 ['S4 静态定位', '布置标签、测地图、相机标定、AprilTag 接入导航服务', '独立测点误差记录；遮挡/逆光/冻结均拒绝运动'],
                 ['S5 台架安全', '真实 HAL、编码器闭环、串口会话、触边、急停、看门狗；车轮架空', '<b>G2：</b>断线/卡死/复位/迟到帧注入全部不自启'],
                 ['S6 直线低速', '隔离场地 0.10 m/s，满载重复停车与障碍测试', '四种停车方式最坏位移在设计边界内'],
                 ['S7 转弯与已知障碍', '受限曲率路径、屏幕与车尾扫掠、标签连续可见', '跟踪误差与外廓不越界'],
                 ['S8 未知障碍', '检测锁停、人工补图、定位复核、重规划、再授权', '无法证明可通行时保持停止'],
                 ['S9 M10 接入', '逐块核验系统与网络，一次一块，最后 8 块同时重连', '主控不被阻塞；离线显示正确'],
                 ['S10 语音助手', '选定 LLM 与 ASR/TTS；开发机运行；评估上车', '断网降级；助手无法启动车辆'],
                 ['S11 首版验收', '断网断电脑、代表工况连续运行', '<b>G3：</b>≥2 小时，温升/电压/结构正常，日志可追溯']], [1.2, 3.3, 2.6], bold_first=True)

    # 10 testing
    st += H1('10  测试与验收')
    st += H2('10.1  已有自动化测试（2026-10-16 实测）')
    st += table([['测试', '结果'],
                 ['Node 全量（导航服务、权限、租约、锁存、HTTP 安全、跨语言 8 节点）', '74 / 74 通过'],
                 ['MCP 桥单元 / 真实 SDK stdio / 能力协商', '21 / 5 / 7 通过'],
                 ['真实 MCP → HTTP → 提案 → 人工规划启动 → 助手停车；上游 VTuber 调用链', '均通过'],
                 ['浏览器端到端（配对 → 采纳 → 启动 → 助手锁停）', '实操通过，控制台无错误'],
                 ['Kotlin 核心 / 配置检查', '325 / 155 通过'],
                 ['M10 客户端', '41 通过，1 项 POSIX 权限在 Windows 跳过'],
                 ['ESP32 协议黄金向量', '3 / 3 通过'],
                 ['ESP32 C++ 原生测试', '开发机未运行（无编译器）；10-14 在树莓派 g++ 上 18 组通过并经 ASan/UBSan'],
                 ['Android APK、实车、相机、电机', '未进行']], [4.5, 2])
    st += H2('10.2  实体放行检查表（全部待实测）')
    st += B(['新增支出及剩余必需采购 ≤1000 元。', '屏幕、支架、电池牢固；外廓与满载重心已测量。',
             '上电、ESP32 复位、Android 重启时电机均不自启。', '急停在软件不正常时仍能切断驱动，释放后不自启。',
             'Android 崩溃、USB 拔出、速度帧超时触发锁停；迟到帧不能恢复运动。', '单路断线、无回波、过期、冻结不被当作可通行。',
             '相机冻结、标记遮挡、错误地图/标定、定位跳变触发停车。', 'MCU 卡死、驱动故障、欠压、主控掉电路径已验证。',
             '四种停车方式最大满载位移在设计边界内。', '转弯覆盖显示器与车尾；轨迹上标记持续可见。',
             'Wi-Fi 关闭、电脑断开后可完成任务。', '代表工况连续 ≥2 小时并保留停车余量。'])
    st += P('关键测试在不同起始速度、不同电量、真实满载下重复，记录最坏结果；不以单次成功放行。每阶段保存 BOM、接线图、尺寸、标定、地图版本、测试条件、原始日志与未关闭问题。')

    st += H2('10.3  测试场地规则')
    st += B(['平整、干燥、隔离、有人监督的小范围场地；公共跑道“暂时没人”不等于隔离场地。',
             '不让真人充当障碍物；先排除地面电线、细杆、软布、悬空横杆等超声可能漏检的物体。',
             '指定一名操作者负责启动与急停，其他人离开运动区域；先验证停车，再选目标。'])

    # 11 risks
    st += H1('11  风险与应对')
    st += table([['风险', '影响', '应对'],
                 ['预算无法闭合', '无法采购完整安全物料', 'G1 关口；借测、二手非安全件、M10 先台架；超出则由您决定是否提高上限'],
                 ['两小时续航与重量冲突', '电池过重或续航不足', '先测功耗再定电池；迭代重量/能耗/承载'],
                 ['摄像头在树莓派上取流或时延不达标', '定位无法放行', '借测可退换型号；优化流水线，不放宽门控'],
                 ['显示器高重心与受风', '侧倾、晃动', '加固、低位电池、限制加速度；不合格不移动'],
                 ['单摄像头转弯丢标签', '盲行风险', '设计连续可见路线与标签布局；丢失即停'],
                 ['超声漏检 / 无回波', '撞上未感知物体', '受控场地、失效锁停、触边补充；不把超时当畅通'],
                 ['树莓派环境老旧（Node 12、Python 3.9）', '服务与语音无法运行', '独立目录部署新运行时，不改系统包'],
                 ['语音助手与导航争抢树莓派资源', '调度卡顿触发锁停', '开发期放电脑；上车前压测，导航进程优先'],
                 ['M10 联网方式未知', '辅助节点无法上线', '逐板核验；不行则保持离线显示，不影响导航'],
                 ['香橙派官方供电规格未核实', '供电错误损坏主板', '接电前取得官方手册与实物核对'],
                 ['急停断电后滑行', '停止距离超出预期', '按实测最坏停止距离设计，不把急停当瞬停']], [2.1, 1.7, 3.2], bold_first=True)

    # 12 next
    st += H1('12  近期行动与待决事项')
    st += H2('12.1  未来两周行动清单')
    st += N(['树莓派 4B：在独立目录部署 Node 24 ARM64 便携版，运行 tools/preflight.mjs 自检（需要您批准下载）。',
             '两板网线直连，按 192.168.50.1/.2 配置静态地址；先回环、再 TLS 启动 8766；香橙派浏览器配对，完成拔线/后台/重启锁停验证（S1）。',
             '测量显示器在目标亮度下的实际功耗、香橙派与树莓派负载功耗（借功率计）。',
             '借或购买可退换摄像头，在树莓派上测取流、分辨率、延迟与稳定性。',
             '整理完整 BOM 询价表（型号、含运费价格、链接、报价日期、额定参数、质量），进行 G1 预算评审。',
             '在开发机上选定语音助手的 LLM 方案并跑通一次对话（不涉及车辆运动）。'])
    st += H2('12.2  需要您提供或决定')
    st += table([['事项', '为什么需要'],
                 ['是否批准在树莓派上下载并部署 Node 24 便携版', 'S1 的前提；不替换系统 Node'],
                 ['摄像头：已有型号或借测渠道', 'S2/S4 的关键兼容性验证'],
                 ['底盘、电池倾向（新/二手、预算范围）', '决定承载、续航与 G1 能否通过'],
                 ['预算超出时的处理：提高上限 / 停在台架阶段', '方案不接受删减安全件'],
                 ['语音助手的大模型：本地（Ollama/LM Studio）或云端付费 API', 'S10；付费调用需您确认'],
                 ['8 块 M10 的系统、联网能力与是否全部装车', 'S9 与续航计算'],
                 ['树莓派当前 IP 与在线状态', '最近一次检查为离线']], [3.2, 3.2], bold_first=True)

    st += H2('12.3  后续可选扩展（未立项）')
    st += B(['讲解路线：预设若干展示点位，每到一点由语音讲解；每段仍需人工启动。',
             '与“拾味餐台”点餐叫号系统只读联动：在 M10 或主屏显示叫号信息。两系统保持数据隔离，小车不承担送餐。',
             '操场扩展：增加标签覆盖与更远距离感知，需重新评估传感器与续航。'])

    # appendix
    st += H1('附录 A  接口速查')
    st += table([['角色', '方法与路径', '说明'],
                 ['控制端', 'GET /api/state · /api/config · /api/nodes · /api/logs', '读取不续租'],
                 ['控制端', 'POST /api/lease {owner}', '取得 1.5 s 租约，仍锁停'],
                 ['控制端', 'POST /api/control {bootId,leaseId,sequence,action,args}', 'heartbeat / release / stop / clearFaults / selectTarget / plan / start / pause / injectFault / resolveFault / acceptGoal'],
                 ['控制端', 'PUT /api/config · PUT /api/nodes', '保存配置前先锁停撤租；版本 CAS'],
                 ['M10', 'GET /api/node/view · POST /api/node/report', '仅限自身；bootId 与会话防重放'],
                 ['助手', 'GET /api/assistant/state', '状态与待采纳提案'],
                 ['助手', 'POST /api/assistant/goal {bootId,configRevision,target}', '30 s 提案，不改变运动'],
                 ['助手', 'POST /api/assistant/stop {}', '软件锁停，豁免限流'],
                 ['全部', 'GET /api/capabilities', '角色能力声明']], [0.8, 3.2, 3], bold_first=True)
    st += H1('附录 B  串口协议 v1')
    st += table([['偏移', '字段', '长度', '约束'],
                 ['0', 'magic', '2', 'A5 5A'], ['2', 'version', 'u8', '1'],
                 ['3', 'type', 'u8', 'STOP=1，ARM_REQUEST=2，VELOCITY=3，STATUS=4（保留）'],
                 ['4', 'payload length', 'u16 LE', '≤32'], ['6', 'sequence', 'u32 LE', '会话内严格递增'],
                 ['10', 'session', 'u32 LE', '非零，由可信带外流程建立'],
                 ['14', 'payload', '0–32', 'VELOCITY：linear i16 mm/s [0,150]；angular i16 mrad/s [−300,300]'],
                 ['14+n', 'CRC', 'u16 LE', 'CRC16-CCITT-FALSE，覆盖 version 至 payload']], [0.7, 1.4, 0.9, 4])
    st += P('STOP 可以撤销运动但不能授权；ARM_REQUEST 只是申请；只有新鲜合法的 VELOCITY 刷新指令计时。CRC 只检测传输损坏，不提供身份认证。')
    st += H1('附录 C  文档索引')
    st += table([['文档', '内容'],
                 ['README.md', '项目总览、约束与设计原则'], ['docs/project-overview.md', '双主控与 8 节点分工'],
                 ['docs/hardware.md', '硬件、预算、续航与标定清单'], ['docs/dual-deployment.md / dual-quickstart.md', '部署与快速开始'],
                 ['docs/dual-api.md', '网络接口契约'], ['docs/assistant-mcp.md', '语音助手接入'],
                 ['docs/firmware.md', 'ESP32 安全核与协议'], ['docs/android.md', 'Android 原型'],
                 ['docs/open-source.md', '开源组件与许可'], ['nodes/README.md', 'M10 客户端'],
                 ['docs/verification.md', '历次实测记录']], [2.6, 4])
    return st


def main():
    parser = argparse.ArgumentParser(description='Build the complete robot-car plan PDF.')
    parser.add_argument('--output', type=Path, default=ROOT / 'docs' / '双主控智能小车-完整方案.pdf')
    args = parser.parse_args()
    register_fonts()
    build_styles()
    doc = PlanDoc(str(args.output))
    doc.multiBuild(content())
    print(args.output)


if __name__ == '__main__':
    main()
