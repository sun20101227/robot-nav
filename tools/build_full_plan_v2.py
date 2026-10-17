"""Build plan v2 (tablet main controller + phone remote + Raspberry Pi + Switch) as a Chinese PDF.

Usage: .docs-env\\Scripts\\python.exe tools\\build_full_plan_v2.py [--output PATH]
Reuses the layout helpers of build_full_plan.py; v1 stays reproducible.
"""
import argparse
from datetime import date
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_full_plan as base  # noqa: E402
from build_full_plan import (S, H2, H3, P, B, N, table, callout, formula, figure, Heading, Story,  # noqa: E402
                             text, box, arrow, state_machine, INK, MUTED, ACCENT, ACCENT_LIGHT, AMBER, AMBER_LIGHT,
                             RED, RED_LIGHT, GREEN, GREEN_LIGHT, LINE, BODY_W, MARGIN, PAGE_W, PAGE_H)
from reportlab.graphics.shapes import Drawing, Rect, Line, Polygon
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, PageBreak, NextPageTemplate, CondPageBreak
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'v2.0'
TODAY = date(2026, 10, 17)
PURPLE = colors.HexColor('#6b4f9a')
PURPLE_LIGHT = colors.HexColor('#f1ecf7')
GREY = colors.HexColor('#f2f2f2')


def H1(text):
    """Chapter start: new page unless the frame is already (nearly) empty, so no blank pages."""
    return [CondPageBreak(240 * mm), Heading(text, 0)]


# ---------- diagrams ----------

def architecture():
    W = BODY_W
    d = Drawing(W, 345)
    box(d, 0, 268, 150, 70, '遥控操作端 · 手机', ['浏览器控制页（iPhone/安卓）', '导航模式 · 可选手动遥控', '6 位配对码 · 短租约'], fill=AMBER_LIGHT, stroke=AMBER)
    box(d, W - 150, 268, 150, 70, '场边终端 · Switch', ['底座接电视/投影：只读展示', '掌机：仿真教学机', '无任何控制权限'], fill=GREY, stroke=MUTED)
    box(d, 175, 268, W - 350, 70, '车载 Wi-Fi 路由器', ['独立 WPA2/WPA3 网络，5 GHz 优先', '不接校园网；不在停车链路上'], fill=colors.white, stroke=MUTED)
    box(d, 95, 150, 240, 88, '主控 · 联想小新Pad（Android）', ['唯一权威：地图 · 规划 · 状态 · 控制权', '自带摄像头识别 AprilTag', '车上触屏操作 · 屏幕固定 · 自带电池', 'USB OTG → ESP32（有线）'], fill=colors.HexColor('#dff0f2'))
    box(d, 355, 150, W - 355, 88, '车载展示 · 树莓派 4B', ['HDMI → 20 寸屏（只读大屏）', '语音助手 Open-LLM-VTuber', '日志记录 · 无运动权限'], fill=PURPLE_LIGHT, stroke=PURPLE)
    box(d, 95, 42, 240, 80, '运动保护层 · ESP32', ['会话/序号/新鲜度校验 · 250 ms 超时锁停', '编码器闭环 · 5 路超声 · 触边', '上电默认禁止 · 最终否决权'], fill=GREEN_LIGHT, stroke=GREEN)
    box(d, 355, 42, W - 355, 80, '执行与感知', ['电机驱动 → 双电机', '5× 超声波 · 前沿触边', '编码器'], fill=GREY, stroke=MUTED)
    d.add(Rect(0, 0, W, 26, rx=4, ry=4, fillColor=RED_LIGHT, strokeColor=RED, strokeWidth=0.9))
    text(d, W / 2, 9, '实体急停（车上）：独立硬件电路切断电机动力；可选加装“信号丢失即停”的独立无线急停', 8, RED, True)
    arrow(d, 150, 300, 175, 300, AMBER, both=True)
    arrow(d, W - 150, 300, W - 175, 300, MUTED, both=True)
    arrow(d, 240, 268, 215, 238, ACCENT, 'Wi-Fi · 控制租约', both=True)
    arrow(d, 290, 268, 400, 238, PURPLE, both=True)
    arrow(d, 335, 194, 355, 194, MUTED, both=True)
    arrow(d, 215, 150, 215, 122, GREEN, 'USB 串口 · 速度请求', both=True)
    arrow(d, 335, 82, 355, 82, GREEN, both=True)
    return d


def roles_diagram():
    W = BODY_W
    d = Drawing(W, 150)
    cols = [('本机控制者', '平板触屏', '全部操作', ACCENT, ACCENT_LIGHT),
            ('远程控制者', '手机（配对后）', '全部操作；短租约', AMBER, AMBER_LIGHT),
            ('只读观察者', '20 寸大屏 / Switch', '只看，不能操作', MUTED, GREY),
            ('语音助手', 'VTuber（MCP）', '查询 · 提案 · 请求锁停', PURPLE, PURPLE_LIGHT)]
    w = (W - 30) / 4
    for i, (title, who, can, stroke, fill) in enumerate(cols):
        x = i * (w + 10)
        box(d, x, 62, w, 80, title, [who, can], fill=fill, stroke=stroke)
    d.add(Rect(0, 8, 2 * w + 10, 40, rx=4, ry=4, fillColor=colors.white, strokeColor=ACCENT, strokeWidth=0.9, strokeDashArray=[3, 2]))
    text(d, w + 5, 30, '同一时刻只有一个控制者持有租约', 8, ACCENT, True)
    text(d, w + 5, 17, '另一方只读；“锁停”在任何控制端都随时可按', 7.2, INK)
    d.add(Rect(2 * w + 20, 8, 2 * w + 10, 40, rx=4, ry=4, fillColor=colors.white, strokeColor=MUTED, strokeWidth=0.9, strokeDashArray=[3, 2]))
    text(d, 3 * w + 25, 30, '没有运动授权', 8, MUTED, True)
    text(d, 3 * w + 25, 17, '掉线只降级展示/语音，不影响导航', 7.2, INK)
    for i in range(4):
        x = i * (w + 10) + w / 2
        arrow(d, x, 62, x, 48, MUTED)
    return d


def safety_layers():
    W = BODY_W
    d = Drawing(W, 175)
    layers = [('第 1 层  实体急停（车上，硬件断动力）', '任何软件、Wi-Fi、手机失效时仍有效；释放不自启；可选独立无线急停', RED, RED_LIGHT),
              ('第 2 层  ESP32 安全核', '250 ms 指令新鲜度 · 200 ms 测距新鲜度 · ≤0.5 m 锁停 · 限速 · 平板停发即停', GREEN, GREEN_LIGHT),
              ('第 3 层  平板主控门控', '定位/净空/路径检查 · 控制租约 · 应用离开前台即停发速度帧', ACCENT, ACCENT_LIGHT),
              ('第 4 层  操作者（平板或手机）', '唯一控制者 · 人工清锁 · 人工启动 · 手机断网/锁屏即撤租', AMBER, AMBER_LIGHT),
              ('第 5 层  展示与助手（无运动权限）', '树莓派大屏 · Switch 只读 · 语音助手只能提案或请求锁停', MUTED, colors.HexColor('#f6f6f6'))]
    for i, (title, desc, stroke, fill) in enumerate(layers):
        inset = i * 18
        y = 140 - i * 33
        d.add(Rect(inset, y, W - 2 * inset, 28, rx=4, ry=4, fillColor=fill, strokeColor=stroke, strokeWidth=0.9))
        text(d, inset + 10, y + 16, title, 8.4, stroke, True, 'start')
        text(d, inset + 10, y + 5, desc, 7.2, INK, anchor='start')
    return d


def power_tree():
    W = BODY_W
    d = Drawing(W, 236)
    box(d, 0, 110, 105, 52, '成品电池 + BMS', ['约 170–200 Wh（待测）'], fill=GREEN_LIGHT, stroke=GREEN)
    box(d, 130, 110, 100, 52, '主保险 / 总开关', ['靠近电池', '配电'], fill=GREY, stroke=MUTED)
    arrow(d, 105, 136, 130, 136, MUTED)
    branches = [('19 V 稳压 → 20 寸显示器', '分路保险 · 极性核对'), ('5 V 稳压 → 树莓派 4B', '按官方规格 3 A'),
                ('5/12 V → 车载路由器', '约 2–3 W'), ('控制电源 → ESP32 / 超声', '电平转换 · 与平板 USB 供电角色审查'),
                ('急停断动力 → 驱动 → 电机', '独立硬件链路 · 默认禁止')]
    for i, (a, b) in enumerate(branches):
        y = 200 - i * 40
        stroke = RED if i == 4 else ACCENT
        box(d, 270, y, W - 270, 30, a, [], fill=RED_LIGHT if i == 4 else ACCENT_LIGHT, stroke=stroke)
        text(d, 270 + (W - 270) / 2, y + 4, b, 6.8, MUTED)
        arrow(d, 230, 136, 270, y + 15, stroke)
    d.add(Rect(0, 0, 230, 52, rx=4, ry=4, fillColor=colors.white, strokeColor=MUTED, strokeWidth=0.8, strokeDashArray=[3, 2]))
    text(d, 115, 36, '自带电池、不接车载电池', 8, MUTED, True)
    text(d, 115, 23, '小新Pad（须实测 ≥2.5 h）· 手机 · Switch', 7.2, INK)
    text(d, 115, 11, '平板续航不足时才考虑“充电+OTG”方案', 7, MUTED)
    return d


def roadmap():
    W = BODY_W
    weeks = 22
    left = 158
    scale = (W - left - 5) / weeks
    phases = [('S1 平板/手机摸底', 0, 2, ACCENT), ('S2 平板主控软件（仿真）', 1, 5, ACCENT),
              ('S3 手机遥控（仿真）', 4, 6, AMBER), ('S4 树莓派大屏 + 语音', 3, 7, PURPLE),
              ('S5 Switch 展示 + 教学', 5, 7, MUTED), ('S6 功耗测量 · 询价', 2, 5, ACCENT),
              ('S7 机械与供电台架', 5, 8, ACCENT), ('S8 平板相机静态定位', 6, 10, ACCENT),
              ('S9 ESP32 台架安全（架空轮）', 8, 12, GREEN), ('S10 直线 0.10 m/s（平板+手机）', 12, 14, GREEN),
              ('S11 手动遥控（可选）', 14, 16, AMBER), ('S12 转弯 · 已知障碍', 14, 18, GREEN),
              ('S13 未知障碍人工恢复', 18, 20, GREEN), ('S14 断网 + 两小时验收', 20, 22, RED)]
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
    for wk, label in ((5, 'G1 预算闭合'), (12, 'G2 台架安全'), (22, 'G3 首版验收')):
        x = left + wk * scale
        d.add(Line(x, 8, x, top + 4, strokeColor=RED, strokeWidth=0.9, strokeDashArray=[3, 2]))
        d.add(Polygon([x, 10, x - 4, 3, x + 4, 3], fillColor=RED, strokeColor=RED))
        end = wk == 22
        text(d, x - 3 if end else x + 3, 12, label, 6.8, RED, True, 'end' if end else 'start')
    return d


def endurance_chart():
    W = BODY_W
    d = Drawing(W, 190)
    x0, y0, w, h = 40, 28, W - 150, 145
    pmin, pmax, tmax = 40, 100, 4
    X = lambda p: x0 + (p - pmin) / (pmax - pmin) * w
    Y = lambda t: y0 + t / tmax * h
    for t in range(0, tmax + 1):
        d.add(Line(x0, Y(t), x0 + w, Y(t), strokeColor=LINE, strokeWidth=0.4))
        text(d, x0 - 5, Y(t) - 3, f'{t} h', 7, MUTED, anchor='end')
    for p in range(pmin, pmax + 1, 10):
        text(d, X(p), y0 - 12, f'{p} W', 7, MUTED)
    d.add(Line(x0, Y(2), x0 + w, Y(2), strokeColor=RED, strokeWidth=1.1, strokeDashArray=[4, 2]))
    text(d, x0 + w - 4, Y(2) + 3, '2 h 目标', 7.2, RED, True, 'end')
    d.add(Rect(X(55), y0, X(70) - X(55), h, fillColor=colors.HexColor('#eef6f7'), strokeColor=None))
    text(d, (X(55) + X(70)) / 2, y0 + h - 10, '本方案假设负载区间', 6.8, ACCENT)
    series = [(150, colors.HexColor('#9bb7c2')), (170, ACCENT), (200, GREEN), (250, AMBER)]
    for wh, col in series:
        pts = [(X(p), Y(min(tmax, wh * 0.9 * 0.8 / p))) for p in range(pmin, pmax + 1, 2)]
        for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
            d.add(Line(xa, ya, xb, yb, strokeColor=col, strokeWidth=1.6))
    for i, (wh, col) in enumerate(series):
        ly = Y(4) - 6 - i * 14
        d.add(Line(x0 + w + 6, ly + 3, x0 + w + 22, ly + 3, strokeColor=col, strokeWidth=2))
        text(d, x0 + w + 26, ly, f'{wh} Wh 电池', 7.2, col, True, 'start')
    text(d, x0 + w / 2, 2, '车载电池平均负载功率（假设效率 0.90、可用容量 0.80）', 7.4, MUTED)
    return d


BUDGET = [('底盘（带编码器）', 180, 350), ('电池（约 170–200 Wh）', 220, 480), ('稳压/配电保护', 80, 180),
          ('机械加固（屏+平板+电池）', 60, 160), ('电机驱动', 50, 130), ('充电器', 50, 120), ('线材/开关/绝缘', 50, 120),
          ('车载路由器', 60, 120), ('急停与授权电路', 35, 100), ('其余 8 项合计', 175, 475)]


def budget_chart():
    W = BODY_W
    left, scale = 125, (W - 170) / 600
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
    tscale = (W - 170) / 2400
    y = 18
    text(d, left - 6, y + 4, '新增总计', 8, INK, True, 'end')
    d.add(Rect(left, y, 2400 * tscale, 14, fillColor=colors.HexColor('#eef1f3'), strokeColor=None))
    d.add(Rect(left + lo * tscale, y, (hi - lo) * tscale, 14, fillColor=AMBER, strokeColor=None))
    x = left + 1000 * tscale
    d.add(Line(x, y - 6, x, y + 22, strokeColor=RED, strokeWidth=1.4))
    text(d, x, y + 25, '预算上限 1000 元', 7, RED, True)
    text(d, left + hi * tscale + 4, y + 4, f'{lo}–{hi} 元', 7.4, AMBER, True, 'start')
    text(d, left, 2, '单位：元；均为未核实的工程估算区间；不含可选无线急停（80–200）与备用 USB 摄像头（40–120）', 6.8, MUTED, anchor='start')
    return d, lo, hi


# ---------- document ----------

class PlanDoc(BaseDocTemplate):
    def __init__(self, filename):
        super().__init__(filename, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=22 * mm, bottomMargin=18 * mm,
                         title='智能小车 · 完整方案 v2（平板主控）', author='Robot Nav 项目', subject='整车方案')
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
    c.drawString(MARGIN, PAGE_H - 38 * mm, 'ROBOT NAV  ·  整车方案  ·  第二版')
    c.setFillColor(colors.white); c.setFont('YaHeiBold', 30)
    c.drawString(MARGIN, PAGE_H - 60 * mm, '平板主控智能小车')
    c.setFont('YaHeiBold', 22); c.drawString(MARGIN, PAGE_H - 75 * mm, '完整方案')
    c.setFont('YaHei', 11.5); c.setFillColor(colors.HexColor('#d6e6ea'))
    c.drawString(MARGIN, PAGE_H - 92 * mm, '平板主控 · 手机遥控 · 树莓派大屏与语音 · Switch 场边展示 · ESP32 安全保护')
    y = PAGE_H - 145 * mm
    meta = [('文档版本', f'{VERSION}（{TODAY.isoformat()}），取代 v1 的设备分工'),
            ('适用范围', '首版：受控小范围测试区的低速离线导航验证车'),
            ('设备组合', '联想小新Pad（主控）＋ ESP32 ＋ 树莓派 4B ＋ 20 寸屏 ＋ 手机 ＋ Switch'),
            ('不再使用', '香橙派 5 Plus · 行空板 M10 ×8 · 树莓派 3B+'),
            ('硬约束', '新增硬件 ≤1000 元 · 车载续航 ≥2 小时 · 外廓速度 ≤0.10 m/s'),
            ('当前阶段', '软件原型与网络仿真已验证；硬件尚未采购、未接线、未实车测试')]
    for k, v in meta:
        c.setFillColor(MUTED); c.setFont('YaHei', 9.5); c.drawString(MARGIN, y, k)
        c.setFillColor(INK); c.setFont('YaHei', 10.5); c.drawString(MARGIN + 26 * mm, y, v)
        y -= 9 * mm
    c.setFillColor(RED_LIGHT); c.rect(MARGIN, 26 * mm, BODY_W, 24 * mm, stroke=0, fill=1)
    c.setFillColor(RED); c.rect(MARGIN, 26 * mm, 2.2 * mm, 24 * mm, stroke=0, fill=1)
    c.setFont('YaHeiBold', 9.5); c.drawString(MARGIN + 7 * mm, 43 * mm, '使用前须知')
    c.setFillColor(INK); c.setFont('YaHei', 8.6)
    c.drawString(MARGIN + 7 * mm, 36.5 * mm, '本文是实施方案，不是安全认证。手机遥控不能替代实体急停；仿真与界面测试通过不等于实体车安全；')
    c.drawString(MARGIN + 7 * mm, 31 * mm, '未完成急停、供电、标定与满载停车实测前，不允许启用真实电机动力。')
    c.restoreState()


def body_page(c, doc):
    c.saveState()
    c.setStrokeColor(LINE); c.setLineWidth(0.5)
    c.line(MARGIN, PAGE_H - 14 * mm, PAGE_W - MARGIN, PAGE_H - 14 * mm)
    c.setFont('YaHei', 7.8); c.setFillColor(MUTED)
    c.drawString(MARGIN, PAGE_H - 12 * mm, '平板主控智能小车 · 完整方案')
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
    st += H1('方案摘要')
    st += P('第二版把小车改为<b>联想小新Pad 单主控</b>：平板是车上唯一的“大脑”，负责地图、定位、规划和控制权，通过 USB 有线连接 ESP32；ESP32 仍是电机输出的最终仲裁者，实体急停仍独立于全部软件。<b>手机</b>作为遥控操作端，通过车载 Wi-Fi 打开平板提供的控制页面；<b>树莓派 4B</b> 驱动 20 寸屏做观众大屏并运行语音助手；<b>Switch</b> 改为场边展示与教学终端，没有任何控制权限。')
    st += H3('与第一版相比')
    st += table([['项目', 'v1', 'v2（本方案）'],
                 ['主控', '香橙派 5 Plus（交互）＋ 树莓派 4B（导航权威）', '小新Pad 单主控（交互＋导航权威）'],
                 ['操作方式', '20 寸屏＋鼠标键盘，无触屏', '平板触屏（车上）＋ 手机遥控（车旁）'],
                 ['摄像头', '新购 USB 摄像头，装在显示器上', '平板自带摄像头（USB 摄像头为备用）'],
                 ['20 寸屏', '主操作屏，由香橙派驱动', '只读观众大屏，由树莓派驱动'],
                 ['辅助显示', '8 块行空板 M10', '20 寸大屏分区 ＋ Switch 场边展示'],
                 ['车内网络', '两板网线直连＋辅助数据网', '一台车载 Wi-Fi 路由器（不在停车链路上）'],
                 ['语音助手', '未定部署位置', '运行在树莓派，联网用云端模型，断网降级'],
                 ['复用代码', '以 Node 服务为权威', '以已有 Kotlin nav-core 与 Android 应用为主体，接口契约不变']], [1, 2.6, 2.8], bold_first=True)
    st += H3('本方案已替你做的决定（可推翻）')
    st += table([['事项', '决定', '理由'],
                 ['手机控制方式', '浏览器页面，iPhone/安卓通用；首版不做原生 App', '复用已实操通过的控制页面逻辑，省开发量'],
                 ['控制模式', '首版做导航模式；手动遥控放在直线验收之后，默认关闭', '先证明会停，再开放更自由的操作'],
                 ['急停', '首版拿手机的人须在车旁 2–3 m、够得到实体急停（或专人守急停）；无线急停为 G1 后可选', '手机和 Wi-Fi 都不能当急停'],
                 ['Switch', '场边展示屏 ＋ 仿真教学机（两用）', '不上车、不占车载电池、零控制风险'],
                 ['车内网络', '独立小路由器，不用树莓派当热点', '树莓派死机不应拖垮手机控制'],
                 ['语音模型', '树莓派本地做语音识别/合成；对话模型有网用云端（付费需你确认），无网只播报固定讲解', '树莓派 8 GB 跑不动流畅的本地大模型'],
                 ['平板系统', '保持原厂系统，不 root、不刷机', '便于恢复，也便于与点餐项目协调使用']], [1.1, 3, 2.3], bold_first=True)
    st += callout('预算下限约 960 元（含车载路由器），仍未闭合；平板能否撑满 2 小时、能否同时 OTG 连接 ESP32 是最大的技术未知数，放在第一阶段（S1）先验证。', 'warn', '关键风险')

    # 1 goals
    st += H1('1  目标与约束')
    st += H2('1.1  首版必须做到')
    st += N(['人工测量测试区、障碍和标签位置，建立版本化本地地图。',
             '平板摄像头识别 AprilTag，输出可信车体位姿；失效即停，不盲走找标签。',
             '在平板或手机上选点 → 规划 → 人工启动；到达后停止。',
             '以 ≤0.10 m/s 外廓速度绕开已登记障碍；未知障碍、定位/测距/通信失效时锁停，人工恢复。',
             '手机断网、锁屏、切应用或路由器掉电时，车辆在设计时间内锁停，不自动恢复。',
             '断开互联网后仍可完成任务；语音和大屏失效不影响导航。',
             '代表工况下车载电池连续运行 ≥2 小时；平板自带电池同样撑满全程。'])
    st += H2('1.2  约束')
    st += table([['约束', '内容'],
                 ['预算', '新增硬件 ≤1000 元（已有平板、手机、Switch、树莓派、显示器、ESP32 不计价；运费/线材/工具计入）'],
                 ['续航', '车载电池代表工况 ≥2 小时；平板、手机自带电池也须覆盖全程'],
                 ['速度', '首版外廓速度 ≤0.10 m/s；不倒车；未经验证不原地掉头'],
                 ['安全', '实体急停、ESP32 失联停车、驱动默认禁止不可删除；手机不是急停'],
                 ['网络', '车载 Wi-Fi 只承载操作与展示；平板与 ESP32 之间始终是有线连接'],
                 ['场地', '平整、干燥、隔离、有人监督；不让真人充当障碍物']], [0.9, 5.5], bold_first=True)

    # 2 architecture
    st += H1('2  总体架构')
    st += figure(architecture(), '图 2-1  第二版整车架构')
    st += H2('2.1  设备分工')
    st += table([['设备', '位置', '负责', '明确不做'],
                 ['小新Pad', '车上，刚性安装', '唯一导航状态；地图、定位（自带摄像头）、A*、轨迹跟踪；控制权管理；触屏界面；USB 串口发速度请求；本地语音播报', '不 root；离开前台即停发速度帧'],
                 ['ESP32', '车上', '协议/会话/序号/新鲜度校验；编码器闭环；5 路超声；触边；独立锁停', '不接受平板以外的运动请求'],
                 ['手机', '操作者手中', '配对后作为远程控制者：选点、规划、启动、暂停、锁停、清锁；可选手动遥控', '不能直连 ESP32；不是急停'],
                 ['树莓派 4B', '车上', 'HDMI 驱动 20 寸屏只读大屏；语音助手；日志与录像（可选）', '无运动权限'],
                 ['20 寸屏', '车上', '观众大屏：地图、状态、讲解、助手形象', '不用于操作'],
                 ['Switch', '场边', '底座模式接电视/投影做只读展示；掌机模式做仿真教学机', '无任何控制权限'],
                 ['车载路由器', '车上', '独立 Wi-Fi，连接平板、手机、树莓派、Switch', '不接校园网'],
                 ['实体急停', '车上', '切断电机动力', '不依赖任何软件']], [0.9, 1, 3.2, 1.7], bold_first=True)
    st += H2('2.2  权限模型')
    st += figure(roles_diagram(), '图 2-2  四类身份：控制者唯一，观察者与助手没有运动授权')
    st += P('权威状态只存在于平板。手机、大屏、Switch 读取的都是同一份快照；任何一端都不在本地“推着车走”。<b>锁停</b>对所有控制端开放；助手的锁停请求豁免限流。')

    # 3 functions
    st += H1('3  功能方案')
    st += H2('3.1  定位：平板自带摄像头 ＋ AprilTag')
    st += B(['平板刚性固定在车上，后置摄像头朝向标签布置区；安装位置一经标定不再随意调整，拆装后必须重做外参。',
             '使用 Camera2 读取帧与时间戳，<b>锁定对焦与曝光</b>（自动对焦和防抖会使标定漂移）；AprilTag 采用 AprilRobotics C 库经 NDK 接入。',
             '可信度门控：帧新鲜度、重投影误差、标签像素尺寸、多标签一致性、运动连续性；阈值按实测时延确定。',
             '若平板摄像头无法锁焦、帧率或时延不达标，启用备用方案：USB/UVC 摄像头（与 ESP32 共用 OTG 时需带供电的转接器）。'])
    st += H2('3.2  规划与避障')
    st += B(['复用已验证的 Kotlin nav-core：8 邻域 A*、整车外廓净空、连续路径复查、定位与运动门控。',
             '外廓净距 >0.8 m 正常低速；0.5–0.8 m 限速 0.08 m/s；≤0.5 m 锁停；≤0.25 m 或触边为最紧急停车。',
             '5 路超声＋前沿常闭触边由 ESP32 处理；无回波、超时、过期一律视为失效，不当畅通。',
             '仿真的“原地转向”不用于实车；转弯须在 S12 验证扫掠与标签可见性。'])
    st += H2('3.3  车上操作：平板触屏')
    st += B(['运行中界面只保留大号“锁停”和“暂停”，其他操作须先停车；防止触屏误触和操作时推动平板。',
             '启用屏幕固定（Lock Task）与屏幕常亮；来电、通知、切后台时应用立即停发速度帧，ESP32 在 250 ms 内锁停。',
             '平板电量低于阈值时提前锁停并提示，不等到关机。'])
    st += H2('3.4  手机遥控')
    st += table([['项目', '设计'],
                 ['接入', '手机连车载 Wi-Fi，浏览器打开平板提供的控制页（竖屏适配）；不需要安装 App'],
                 ['配对', '平板显示 6 位一次性配对码 → 手机输入 → 平板上有人点“允许” → 手机获得会话；会话随平板重启失效'],
                 ['控制权', '与平板本机二选一，同一时刻只有一个控制者；不能抢占运行中的控制者'],
                 ['租约', '手机租约目标约 0.5 s、心跳约 0.15 s（实测调整）；断网、锁屏、切应用、关页面即撤租锁停'],
                 ['导航模式（首版）', '选点、规划、人工启动、暂停、锁停、清锁、采纳语音助手提案'],
                 ['手动遥控（可选，S11）', '虚拟摇杆，<b>按住才走、松手即停</b>；指令 0.3 s 不更新即归零；≤0.10 m/s；不能倒车；超声近距锁停照常生效'],
                 ['距离规则', '只在视线内的隔离场地使用；首版操作者须能在 2–3 m 内够到实体急停，或另有专人守急停']], [1.3, 5], bold_first=True)
    st += callout('浏览器的“屏幕常亮”接口只在 HTTPS 下可用；局域网明文 HTTP 时手机可能自动锁屏而触发锁停（安全但影响体验）。建议 S3 中为平板服务配置自签名证书并在手机上信任；在此之前把手机自动锁屏时间调长。', 'info', '实现提示')
    st += H2('3.5  树莓派：20 寸大屏与语音助手')
    st += B(['大屏只读页面分区显示：地图与车辆位姿、任务进度、定位质量、5 路测距与触边、电源、故障与恢复步骤、讲解内容（原 8 块 M10 的职责全部并入）。',
             '语音助手 Open-LLM-VTuber 运行在树莓派（需安装 Python ≥3.10 独立环境）：本地语音识别与合成；对话模型有网时用云端，无网时只播报固定讲解与状态。',
             '助手经 MCP 只有三个工具：查询状态、提出目标（30 秒内须人工在平板或手机上采纳）、请求软件锁停；不能清锁、启动或续租。',
             '树莓派死机或掉线：大屏和语音停止，导航与停车不受影响。'])
    st += H2('3.6  Switch：场边展示与教学')
    st += table([['模式', '用途', '要求'],
                 ['底座模式', '接电视/投影，给观众看实时地图、状态与助手画面（只读）', 'Linux 下浏览器可用；只读令牌'],
                 ['掌机模式', '运行单机仿真工作台：学生在模拟地图上选点、规划、注入故障、练习恢复流程', '可在 Switch 上运行 Node ≥20，或从树莓派加载仿真页面；与真车完全隔离']], [1, 3.2, 2.2], bold_first=True)
    st += P('Switch 不上车、不接车载电池；不提供锁停按钮，避免让人误以为它是安全设备。')
    st += H2('3.7  运维')
    st += B(['平板保存故障记录与配置版本，重启后保持锁停；配置损坏时禁止清锁与启动。',
             '树莓派保存有界日志并可导出；日志失败可见，但不阻塞停车。',
             '平板仍可作为点餐系统客户端，但测试期间专车专用，不同时运行两个项目。'])

    # 4 hardware
    st += H1('4  硬件方案')
    st += H2('4.1  已有设备')
    st += table([['设备', '已知', '待核验（S1）'],
                 ['联想小新Pad', 'Android；点餐项目已有客户端工程', '具体型号与 Android 版本；OTG 能否给 ESP32 供电/通信；OTG 时能否同时充电；摄像头能否手动对焦曝光、帧率与时延；开屏＋摄像头＋计算 2.5 h 耗电；厂商省电策略是否杀后台'],
                 ['树莓派 4B', '8 GB；Debian 11；Python 3.9、Node 12', '安装独立 Python ≥3.10（语音）与 Node ≥20（如需）；HDMI 驱动 20 寸屏'],
                 ['20 寸显示器', '19 V / 1.58 A（额定约 30 W），非触摸', '目标亮度实际功耗、尺寸、支架强度'],
                 ['ESP32', '固件骨架已有，电机强制禁用', '板型、USB 转串口芯片在平板上的驱动兼容（CH340/CP210x 等）'],
                 ['手机', '—', '型号与浏览器；Wi-Fi 5 GHz'],
                 ['Switch（已破解）', '可运行 Linux/自制软件', '所装系统、浏览器、Node 可用性、底座 HDMI 输出']], [1.1, 2, 3.6], bold_first=True)
    st += H2('4.2  新增物料')
    st += table([['类别', '要求', '采购前确认'],
                 ['带编码器差速底盘', '承载整车（示例约 5.5 kg）', '满载、轮径轮距、堵转电流、编码器'],
                 ['电机驱动', '匹配堵转电流与制动', '使能默认禁止、热保护、回生'],
                 ['超声 ×5 ＋ 电平转换', 'HC-SR04 或替代件', '盲区、串扰、无回波行为；5 V Echo 不直连 ESP32'],
                 ['触边', '前沿与前角，常闭', '断线检测、触发前是否已撞到屏幕'],
                 ['实体急停与本地授权', '锁定式急停、独立复位/启动', '直流额定、释放不自启'],
                 ['电池＋充电器', '成品电池约 170–200 Wh ＋ BMS ＋ 匹配充电器', 'Wh、峰值电流、重量；拒绝来源不明电芯'],
                 ['稳压/配电', '19 V 屏、5 V 树莓派、路由器、控制电源、主/分路保险', '全电压范围、持续/峰值、温升'],
                 ['平板支架', '刚性、防松、可锁定角度、留出摄像头视野', '振动、触屏时不晃动'],
                 ['OTG 转接/USB 隔离', '平板 ↔ ESP32 数据连接；处理供电方向', '避免反灌；必要时用带供电的转接器'],
                 ['车载路由器', '小型、5 GHz、12 V 或 5 V 供电', '启动时间、功耗、并发连接稳定性'],
                 ['可选：独立无线急停', '信号丢失即停、直接切断驱动', '必须失效安全；G1 后决定'],
                 ['备用：USB 摄像头', '仅在平板摄像头不达标时', '在平板上的 UVC 兼容性']], [1.4, 2.6, 2.6], bold_first=True)
    st += H2('4.3  机械布局')
    st += B(['20 寸屏面向观众，加固并限制加速度；电池低位固定，降低重心。',
             '平板装在操作者易触及且摄像头能看到标签的位置；与屏幕支架分开，避免屏幕晃动带动平板。',
             '超声：正前 1、左右前 2、左右侧 2；触边覆盖前沿与两侧前角；整车外廓含屏幕、平板、支架、线缆。'])
    st += figure(power_tree(), '图 4-1  供电分支（平板、手机、Switch 自带电池；无具体线径，不能直接施工）', '4.4  供电拓扑')
    st += B(['禁止把 19 V 接到树莓派或其他设备；平板 OTG 供电与车载 5 V 不得直接并接。',
             'BMS 不替代分路保险；低电量先锁停、再让树莓派受控关机。'])

    # 5 software
    st += H1('5  软件方案')
    st += H2('5.1  代码复用与改造（后续实施，本版不写代码）')
    st += table([['现有代码', '新方案中的用途', '改造量'],
                 ['nav-core（Kotlin：地图、A*、门控、串口协议）', '主控核心，原样使用', '小'],
                 ['android-app（仿真界面、离线网页、后台停止）', '主控应用底座', '中：加摄像头/AprilTag、USB 串口、内置 HTTP 服务、屏幕固定'],
                 ['navigation-service.mjs（租约、角色、助手接口）', '移植为 Kotlin，HTTP 接口保持不变', '中'],
                 ['dual.html / dual.js（控制页）', '改为手机竖屏控制页＋大屏只读页；加配对码', '中'],
                 ['nav_client.py / nav_mcp.py（语音助手桥）', '只改地址指向平板', '很小'],
                 ['dual-server.mjs（电脑端仿真服务）', '保留为电脑仿真与接口参照，开发时不需要平板', '无'],
                 ['web/public/core 与单机工作台', 'Switch 教学机与大屏复用', '小'],
                 ['ESP32 固件', '不变', '无'],
                 ['nodes/m10_client.py', '停用归档', '—']], [2.2, 2.6, 1.8])
    st += H2('5.2  接口与身份')
    st += table([['身份', '接入', '约束'],
                 ['本机控制者（平板）', '应用内直接调用', '持有控制权时其他端只读'],
                 ['远程控制者（手机）', '配对码＋会话令牌；HTTP（建议 HTTPS）', '短租约；序号递增；平板重启后会话作废'],
                 ['只读观察者（大屏、Switch）', '只读令牌', '只能 GET 状态与地图'],
                 ['语音助手', '独立助手令牌', '查询、提案（30 s）、锁停（不限流）']], [1.6, 2.2, 2.6], bold_first=True)
    st += figure(state_machine(), '图 5-1  导航状态机（不变，权威在平板）', '5.3  运行状态机')
    st += H2('5.4  时间预算')
    st += table([['检查', '值', '说明'],
                 ['ESP32 指令新鲜度', '≥250 ms 无有效速度帧锁停', '平板停发（切后台、崩溃、拔线）都走这条路径'],
                 ['测距新鲜度', '任一路 ≥200 ms 或无效锁停', '按真实扫描周期核定'],
                 ['平板主循环卡顿', '>200 ms 锁停', '沿用'],
                 ['手机控制租约', '目标约 0.5 s（心跳约 0.15 s）', 'Wi-Fi 抖动与误停之间折中，S3 实测'],
                 ['手动遥控指令', '0.3 s 不更新即归零', '仅 S11 之后'],
                 ['定位新鲜度', '原型 150 ms', '按平板摄像头实测时延确定']], [1.5, 2.2, 2.8], bold_first=True)

    # 6 safety
    st += H1('6  安全方案')
    st += figure(safety_layers(), '图 6-1  五层保护：越靠外越不依赖软件')
    st += callout('手机只是遥控器。拿手机的人走远、Wi-Fi 被干扰、手机没电都可能发生，所以首版要求操作者在车旁 2–3 m 内能够到实体急停，或另设专人守急停。独立无线急停只有在“信号丢失即停”并经实测验证后才能替代这一要求。', 'stop', '急停规则')
    st += H2('6.1  故障与响应')
    st += table([['事件', '响应', '恢复'],
                 ['平板切后台 / 来电 / 应用崩溃 / USB 拔出', '停发速度帧 → ESP32 250 ms 锁停', '回到前台后人工清锁、重规划、人工启动'],
                 ['手机断网 / 锁屏 / 切应用 / 关页面', '租约到期 → 平板锁停并撤租', '重新配对或申请控制'],
                 ['路由器掉电', '手机控制失效 → 锁停；平板与 ESP32 不受影响', '恢复网络后重新申请控制'],
                 ['第二台手机争夺控制 / 配对码多次错误', '拒绝；错误多次后冷却并在平板提示', '平板上重新生成配对码'],
                 ['定位失效 / 跳变', '锁停，清除路径', '复核定位后人工流程'],
                 ['测距失效 / ≤0.5 m / 触边', 'ESP32 锁停', '确认现场、补图后人工流程'],
                 ['平板电量低', '提前锁停并提示', '充电后重新自检'],
                 ['树莓派 / 大屏 / 语音离线', '仅提示', '不影响导航'],
                 ['语音助手请求锁停', '锁停、撤租、清提案', '人工流程'],
                 ['实体急停', '切断动力（可能滑行）', '释放后仍禁止，需人工流程']], [2.2, 2.3, 2], bold_first=True)
    st += H2('6.2  停车距离（新增 Wi-Fi 故障路径）')
    st += formula(['d_stop = max(0.50 m, v_envelope × τ + d_brake + Δ)',
                   '手机断网路径：τ ≈ 手机租约（约 0.5 s）＋ 平板处理 ＋ ESP32 执行；0.10 m/s 下仅反应段约 0.05 m',
                   '平板失效路径：τ ≈ ESP32 250 ms 超时 ＋ 执行',
                   '实测正常减速、驱动禁用、急停断动力、平板失联四种方式的满载最坏位移；超出时扩大停车区或降速，不放宽检测'])

    # 7 power
    st += H1('7  供电与续航')
    st += table([['车载电池负载', '假设平均功率', '说明'],
                 ['20 寸显示器', '约 25–30 W', '额定 30 W，按目标亮度实测'],
                 ['树莓派 4B', '约 5–8 W', '含语音识别/合成负载'],
                 ['车载路由器', '约 2–3 W', '—'],
                 ['ESP32 ＋ 传感器', '约 1–2 W', '—'],
                 ['电机', '约 15–25 W', '低速平均值，满载实测'],
                 ['<b>合计</b>', '<b>约 55–70 W</b>', '平板、手机、Switch 自带电池，不计入']], [1.6, 1.4, 3.4])
    st += formula(['E_nominal ≥ P_load × 2 h ÷ (η × f)；η = 0.90、f = 0.80 时：55 W → 153 Wh，62 W → 172 Wh，70 W → 194 Wh'])
    st += figure(endurance_chart(), '图 7-1  不同电池容量下的估算续航（假设值，非实测）')
    st += callout('平板的续航是新的关键点：主控、摄像头和 AprilTag 计算都压在平板自带电池上，S1 必须实测“屏幕常亮＋摄像头＋识别”≥2.5 小时。如果不够，就需要车载电池给平板供电，而这要求平板支持“充电同时 OTG”，会增加约 10–15 W 负载与一个带供电的 USB 转接器。', 'warn', '平板续航')

    # 8 budget
    chart, lo, hi = budget_chart()
    st += H1('8  预算')
    st += figure(chart, '图 8-1  新增物料估算区间与 1000 元上限')
    st += P(f'与 v1 相比，去掉了 USB 摄像头、香橙派与 8 块 M10 的供电和网络附件，电池需求下降；新增平板支架、OTG/隔离转接和车载路由器。估算合计 <b>{lo}–{hi} 元</b>。')
    st += callout(f'下限 {lo} 元已贴近上限，且没有报价支撑。若用树莓派当热点省掉路由器，下限约 {lo - 60} 元，但会让手机控制依赖树莓派。', 'stop', '结论：预算仍未闭合')
    st += H2('8.1  闭合路径')
    st += N(['<b>先测后买：</b>S1 先实测平板、显示器、树莓派功耗，再定电池容量。',
             '<b>二手非安全件：</b>底盘、机械件可评估二手；电池、急停、保险、驱动不用来源不明的二手件。',
             '<b>分期不越线：</b>G1 之前只买台架必需件（ESP32 附件、超声、电平转换、OTG 转接）；动力相关物料 G1 通过后一次采购。',
             '<b>可选项后置：</b>无线急停、备用 USB 摄像头只在验证确有需要时购买。',
             '<b>需要你决定：</b>完整报价仍超出时，是提高预算上限，还是停在台架阶段（方案不接受删减安全件）。'])

    # 9 roadmap
    st += H1('9  实施路线')
    st += figure(roadmap(), '图 9-1  建议排期（参考：每周约 10–15 小时；关口不过不进入下一阶段）')
    st += table([['阶段', '主要工作', '通过条件'],
                 ['S1 平板/手机摸底', '型号与系统；OTG 连 ESP32；充电＋OTG；摄像头锁焦/帧率/时延；2.5 h 耗电；屏幕固定；省电策略', '平板可以胜任主控（否则启用备用方案）'],
                 ['S2 平板主控软件', '移植权威服务到 Kotlin；内置 HTTP；触屏界面；仍为仿真', '电脑仿真的全部自动测试在平板上等价通过'],
                 ['S3 手机遥控', '竖屏控制页、配对码、短租约、HTTPS', '断网/锁屏/切应用/路由器断电/双机争夺均锁停'],
                 ['S4 树莓派大屏＋语音', '只读大屏；独立 Python 环境；语音助手接平板接口', '断网降级；助手无法启动车辆'],
                 ['S5 Switch', '底座只读展示；掌机仿真教学', '与真车隔离'],
                 ['S6 测量与询价', '功耗实测；完整 BOM 报价', '<b>G1：</b>BOM ≤1000 元且两小时方案成立'],
                 ['S7 机械与供电', '屏幕/平板支架、电池、配电、急停、默认禁止电路', '结构与接线审查；电源满载测试'],
                 ['S8 静态定位', '标签布置、地图测量、平板相机标定、AprilTag 接入', '独立测点误差；遮挡/逆光/冻结拒绝运动'],
                 ['S9 ESP32 台架', '真实 HAL、编码器、串口会话、触边、急停；车轮架空', '<b>G2：</b>断线/卡死/复位/迟到帧/平板切后台均不自启'],
                 ['S10 直线低速', '0.10 m/s，平板与手机各自操作，满载重复停车', '四种停车方式最坏位移在边界内'],
                 ['S11 手动遥控（可选）', '按住才走、松手即停', '松手、断网、锁屏均及时停车'],
                 ['S12 转弯与已知障碍', '受限曲率路径、扫掠、标签连续可见', '外廓与跟踪误差不越界'],
                 ['S13 未知障碍', '锁停、补图、复核定位、重规划、再授权', '无法证明可通行时保持停止'],
                 ['S14 首版验收', '断网、代表工况连续运行', '<b>G3：</b>车载与平板均 ≥2 h；日志可追溯']], [1.3, 3.2, 2.4], bold_first=True)

    # 10 testing
    st += H1('10  测试与验收')
    st += H2('10.1  已有软件基线（2026-10-16 实测，迁移后须在平板上复现）')
    st += table([['测试', '结果'],
                 ['Node 全量（权威服务、租约、权限、HTTP 安全）', '74 / 74 通过'],
                 ['语音助手 MCP：单元 / 真实 SDK / 能力协商 / 端到端', '21 / 5 / 7 / 通过'],
                 ['浏览器端到端（配对→采纳→启动→助手锁停）', '实操通过'],
                 ['Kotlin nav-core 核心 / 配置检查', '325 / 155 通过'],
                 ['ESP32 协议黄金向量；C++ 原生测试', '3 / 3 通过；原生测试在树莓派 g++ 上 18 组通过'],
                 ['Android APK、平板、手机遥控、实车', '未进行']], [4.4, 2.1])
    st += H2('10.2  新增测试项')
    st += B(['手机：断 Wi-Fi、锁屏、来电、切应用、关页面、电量耗尽、两台手机争夺、配对码错误、路由器断电。',
             '平板：切后台、通知弹出、来电、应用崩溃、USB 拔出、低电量、屏幕固定被退出、厂商省电杀进程。',
             '定位：平板摄像头锁焦失效、触屏操作时平板晃动、反光与逆光。',
             'ESP32：平板停发速度帧后 250 ms 内锁停；迟到帧不能恢复运动。'])
    st += H2('10.3  实体放行检查表（全部待实测）')
    st += B(['新增支出及剩余必需采购 ≤1000 元。', '屏幕、平板、电池牢固；外廓与满载重心已测量。',
             '上电、复位、平板重启、手机重连时电机均不自启。', '急停在任何软件不正常时仍能切断驱动，释放后不自启。',
             '四种停车方式最大满载位移在设计边界内。', '车载电池与平板自带电池均连续 ≥2 小时并留余量。'])
    st += H2('10.4  测试场地规则')
    st += B(['平整、干燥、隔离、有人监督；公共跑道“暂时没人”不等于隔离场地。',
             '不让真人充当障碍物；先排除超声可能漏检的细杆、软布、悬空横杆。',
             '拿手机的操作者在车旁 2–3 m 内并能够到急停，或另设专人守急停；先验证停车，再选目标。'])

    # 11 risks
    st += H1('11  风险与应对')
    st += table([['风险', '应对'],
                 ['平板续航不足 2.5 h', '先实测；不足则改为车载供电＋充电 OTG 方案，重新计算预算与续航'],
                 ['平板不支持 OTG 同时充电', '靠平板自带电池；若续航也不够，评估更换主控平板'],
                 ['平板摄像头无法锁焦或时延大', '启用备用 USB 摄像头；不放宽门控阈值'],
                 ['厂商省电策略杀后台/限速', '屏幕固定、加入电池白名单；被杀时 ESP32 超时锁停兜底'],
                 ['手机 Wi-Fi 抖动导致频繁误停', '5 GHz、减少干扰、调租约；不以延长租约掩盖问题'],
                 ['操作者远离急停', '规程限定 2–3 m 或专人守急停；无线急停须失效安全'],
                 ['预算无法闭合', 'G1 关口；超出由你决定提高上限或停在台架阶段'],
                 ['平板与点餐项目共用冲突', '测试期专车专用；点餐用 iPad 或另一台设备'],
                 ['Switch Linux 稳定性', '只做展示与教学，失败不影响任何功能'],
                 ['树莓派语音负载过高', '只做识别/合成，大模型放云端；不影响导航']], [2.3, 4.2], bold_first=True)

    # 12 next
    st += H1('12  下一步与待确认')
    st += H2('12.1  近期行动（S1，约两周）')
    st += N(['查看小新Pad 设置 → 关于平板，记录型号与 Android 版本。',
             '用 OTG 转接把 ESP32 接到平板，确认能否识别串口芯片；同时插充电器看是否还能通信。',
             '平板开屏、开摄像头运行 2.5 小时，记录耗电；测试摄像头能否锁定对焦与曝光。',
             '确认 Switch 当前安装的系统，以及能否运行浏览器。',
             '借功率计测 20 寸显示器在目标亮度下的功耗。',
             '整理完整 BOM 询价表，准备 G1 评审。'])
    st += H2('12.2  需要你确认')
    st += table([['事项', '影响'],
                 ['小新Pad 型号与 Android 版本', 'OTG、摄像头、续航，决定 S1 结论'],
                 ['手机是 iPhone 还是安卓', '网页通用；影响 HTTPS 证书信任步骤'],
                 ['语音对话是否使用云端付费模型', '不用则语音只做固定讲解与状态播报'],
                 ['是否预留无线急停预算（80–200 元）', '决定首版之后能否远离车辆操作'],
                 ['预算超出时：提高上限还是停在台架', 'G1 关口的处理方式']], [3, 3.4], bold_first=True)
    st += H2('12.3  后续可选扩展（未立项）')
    st += B(['讲解路线：预设展示点，每点由语音讲解，每段仍需人工启动。',
             '与点餐叫号系统只读联动：在大屏显示叫号信息；小车不承担送餐。'])

    # appendix
    st += H1('附录  接口速查（契约与现有实现一致）')
    st += table([['身份', '方法与路径', '说明'],
                 ['控制者', 'GET /api/state · /api/config · /api/logs', '读取不续租'],
                 ['控制者', 'POST /api/lease · POST /api/control', '租约与控制命令（序号递增）'],
                 ['控制者', 'PUT /api/config', '保存前先锁停撤租；版本 CAS'],
                 ['手机（新增）', 'POST /api/pair', '配对码换取会话；须平板人工允许'],
                 ['观察者（新增）', 'GET /api/state（只读令牌）', '大屏、Switch'],
                 ['助手', 'GET /api/assistant/state · POST /api/assistant/goal · POST /api/assistant/stop', '查询、30 s 提案、锁停'],
                 ['全部', 'GET /api/capabilities', '角色能力声明']], [1.1, 3.4, 2], bold_first=True)
    st += P('串口协议 v1 不变：A5 5A 帧头、CRC16-CCITT-FALSE；STOP / ARM_REQUEST / VELOCITY；线速度 0–150 mm/s、角速度 ±300 mrad/s。详见 docs/firmware.md。')
    return st


def main():
    parser = argparse.ArgumentParser(description='Build plan v2 PDF.')
    parser.add_argument('--output', type=Path, default=ROOT / 'docs' / '智能小车-完整方案-v2-平板主控.pdf')
    args = parser.parse_args()
    base.register_fonts()
    base.build_styles()
    doc = PlanDoc(str(args.output))
    doc.multiBuild(content())
    print(args.output)


if __name__ == '__main__':
    main()
