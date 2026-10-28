"""Build plan v4: concept chassis (700x600, rear 2WD, mast, 16-inch screen, LiDAR) merged into the full plan.

Usage: .docs-env\\Scripts\\python.exe tools\\build_full_plan_v4.py [--output PATH]
Reuses helpers from build_full_plan.py and diagrams from v2/v3.
"""
import argparse
from datetime import date
from math import atan, degrees, hypot
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_full_plan as base  # noqa: E402
from build_full_plan import (S, H2, H3, P, B, N, table, callout, formula, figure, Heading, Story,  # noqa: E402
                             text, box, arrow, INK, MUTED, ACCENT, ACCENT_LIGHT, AMBER, AMBER_LIGHT,
                             RED, RED_LIGHT, GREEN, GREEN_LIGHT, LINE, BODY_W, MARGIN, PAGE_W, PAGE_H)
from build_full_plan_v2 import H1, roles_diagram, PURPLE, PURPLE_LIGHT, GREY  # noqa: E402
from build_full_plan_v3 import start_sequence  # noqa: E402
from reportlab.graphics.shapes import Drawing, Rect, Line, Polygon, Circle, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, PageBreak, NextPageTemplate
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'v4.0'
TODAY = date(2026, 10, 17)

# Concept geometry (metres), rotation centre = rear-axle midpoint.
LENGTH, WIDTH, AXLE_FROM_REAR = 0.70, 0.60, 0.08
FRONT_REACH = LENGTH - AXLE_FROM_REAR
R_ENVELOPE = hypot(FRONT_REACH, WIDTH / 2)
OMEGA_MAX = 0.10 / R_ENVELOPE
TURN_90_S = (3.14159265 / 2) / OMEGA_MAX


def tip_force(mass, cog_h, push_h, margin):
    return mass * 9.81 * margin / push_h


def tip_rows():
    # Triangle edge rear wheel (0, 0.30) -> caster (0.60, 0); CoG 0.25 m ahead of axle on centreline.
    tri = abs(0.6 * (0 - 0.3) - (-0.3) * 0.25) / hypot(0.6, 0.3)
    rect = 0.30
    rows = [['假设（均待称量）', '只三点着地', '防倾轮着地后']]
    for mass, cog, push in ((12, 0.40, 1.40), (15, 0.35, 1.20), (18, 0.32, 1.10)):
        rows.append([f'{mass} kg，重心高 {cog} m，屏幕 {push} m',
                     f'约 {tip_force(mass, cog, push, tri) / 9.81:.1f} kgf · 倾角 {degrees(atan(tri / cog)):.0f}°',
                     f'约 {tip_force(mass, cog, push, rect) / 9.81:.1f} kgf · 倾角 {degrees(atan(rect / cog)):.0f}°'])
    return rows, tri


# ---------- diagrams ----------

def chassis_top():
    W = BODY_W
    d = Drawing(W, 345)
    s = 220  # px per metre; the whole swept circle must fit inside the drawing
    ax, cx = 175, 172  # rear-axle midpoint (rotation centre)
    pw, pl = WIDTH * s, LENGTH * s
    ox, oy = cx - pw / 2, ax - AXLE_FROM_REAR * s
    d.add(Circle(cx, ax, R_ENVELOPE * s, fillColor=None, strokeColor=RED, strokeWidth=0.9, strokeDashArray=[4, 3]))
    d.add(Rect(ox, oy, pw, pl, rx=5, ry=5, fillColor=colors.HexColor('#f4f8fa'), strokeColor=INK, strokeWidth=1.2))
    for x in (ox - 10, ox + pw - 4):
        d.add(Rect(x, ax - 17, 14, 34, rx=3, ry=3, fillColor=INK, strokeColor=None))
    d.add(Circle(cx, oy + pl + 6, 7, fillColor=MUTED, strokeColor=None))
    for x in (ox + 10, ox + pw - 10):
        d.add(Circle(x, oy + pl - 9, 4.5, fillColor=colors.white, strokeColor=AMBER, strokeWidth=1.4))
    d.add(Polygon([ox - 3, ax, ox + pw + 3, ax, cx, oy + pl + 6], fillColor=None, strokeColor=ACCENT, strokeWidth=1, strokeDashArray=[3, 2]))
    d.add(Rect(cx - 32, ax + 8, 64, 20, rx=3, ry=3, fillColor=colors.HexColor('#cfe0f5'), strokeColor=ACCENT))
    text(d, cx, ax + 15, '电池（低位）', 6.6, INK)
    d.add(Circle(cx, ax + 52, 11, fillColor=colors.HexColor('#33424e'), strokeColor=None))
    text(d, cx, ax + 50, '立柱', 6.2, colors.white)
    d.add(Rect(cx + 20, ax + 40, 40, 26, rx=3, ry=3, fillColor=GREY, strokeColor=MUTED))
    text(d, cx + 40, ax + 50, '电控盒', 6.2, INK)
    d.add(Circle(cx - 28, oy + pl - 32, 11, fillColor=colors.HexColor('#2e5d8a'), strokeColor=None))
    text(d, cx - 28, oy + pl - 35, '雷达', 6.2, colors.white)
    d.add(Circle(cx + 30, oy + pl - 28, 5, fillColor=RED, strokeColor=None))
    text(d, cx + 38, oy + pl - 31, '急停', 6.4, RED, anchor='start')
    d.add(Circle(cx, ax, 3, fillColor=RED, strokeColor=None))
    d.add(Line(ox, oy - 12, ox + pw, oy - 12, strokeColor=MUTED, strokeWidth=0.8))
    text(d, cx, oy - 22, f'{int(WIDTH * 1000)} mm', 7, MUTED)
    d.add(Line(ox - 22, oy, ox - 22, oy + pl, strokeColor=MUTED, strokeWidth=0.8))
    text(d, ox - 26, oy + pl / 2, f'{int(LENGTH * 1000)} mm', 7, MUTED, anchor='end')
    text(d, cx, oy + pl + 16, '车头', 7, INK, True)
    lx = cx + R_ENVELOPE * s + 18
    items = [(RED, f'旋转中心与扫掠圆 R≈{R_ENVELOPE:.2f} m'), (ACCENT, '三点支撑三角'), (AMBER, '前角防倾轮（离地 3–5 mm）'),
             (INK, '150 mm 驱动轮（后）'), (MUTED, '125 mm 万向轮（前中）')]
    for i, (col, label) in enumerate(items):
        y = 300 - i * 20
        d.add(Rect(lx, y, 9, 9, fillColor=col, strokeColor=None))
        text(d, lx + 14, y + 1, label, 7.2, INK, anchor='start')
    text(d, lx, 160, f'原地转向 ω ≤ {OMEGA_MAX:.2f} rad/s', 7.6, RED, True, 'start')
    text(d, lx, 144, f'转 90° 至少约 {TURN_90_S:.0f} s', 7.2, INK, anchor='start')
    text(d, lx, 130, f'原地转向需宽约 {2 * (R_ENVELOPE + 0.1):.1f} m', 7.2, INK, anchor='start')
    text(d, lx, 116, '直线通过需宽约 0.8 m（含余量）', 7.2, INK, anchor='start')
    return d


def side_view():
    W = BODY_W
    d = Drawing(W, 250)
    gy = 20
    d.add(Line(0, gy, W, gy, strokeColor=MUTED, strokeWidth=1))
    s = 150
    x0 = 70
    d.add(Rect(x0, gy + 30, LENGTH * s, 12, fillColor=colors.HexColor('#dfe8ee'), strokeColor=INK))
    d.add(Circle(x0 + 12, gy + 22, 22, fillColor=INK, strokeColor=None))
    d.add(Circle(x0 + LENGTH * s - 5, gy + 18, 18, fillColor=MUTED, strokeColor=None))
    mx = x0 + 40
    d.add(Rect(mx, gy + 42, 10, 175, fillColor=colors.HexColor('#33424e'), strokeColor=None))
    d.add(Rect(mx - 30, gy + 190, 70, 42, rx=3, ry=3, fillColor=colors.HexColor('#cfe0f5'), strokeColor=ACCENT))
    text(d, mx + 5, gy + 206, '16 寸屏', 7, INK)
    d.add(Rect(mx + 10, gy + 120, 46, 32, rx=3, ry=3, fillColor=ACCENT_LIGHT, strokeColor=ACCENT))
    text(d, mx + 33, gy + 133, '平板', 7, INK)
    d.add(Rect(mx + 10, gy + 160, 18, 14, rx=2, ry=2, fillColor=AMBER_LIGHT, strokeColor=AMBER))
    text(d, mx + 32, gy + 163, '摄像头', 6.8, AMBER, anchor='start')
    d.add(Rect(x0 + LENGTH * s - 40, gy + 42, 26, 16, rx=3, ry=3, fillColor=colors.HexColor('#2e5d8a'), strokeColor=None))
    text(d, x0 + LENGTH * s - 27, gy + 64, '雷达 25–30 cm', 6.8, INK)
    d.add(Rect(x0 + 15, gy + 42, 40, 14, fillColor=colors.HexColor('#cfe0f5'), strokeColor=ACCENT))
    text(d, x0 + 35, gy + 60, '电池', 6.8, INK)
    d.add(Circle(mx + 15, gy + 100, 5, fillColor=RED, strokeColor=None))
    text(d, mx + 24, gy + 97, '立柱急停 0.9–1.1 m', 6.8, RED, anchor='start')
    lx = 300
    notes = [('屏幕高度尽量 ≤1.2 m', INK), ('立柱加斜撑；夹环加防滑销', INK), ('雷达看不到 25 cm 以下：保留低位超声 + 前沿触边', RED),
             ('摄像头随立柱晃动 → 实测晃动幅度后定门控阈值', INK), ('运输：拆屏 → 放倒立柱 → 推车；禁止带屏爬坡', MUTED)]
    for i, (t, col) in enumerate(notes):
        text(d, lx, 200 - i * 22, '· ' + t, 7.6, col, anchor='start')
    return d


def architecture():
    W = BODY_W
    d = Drawing(W, 345)
    box(d, 0, 268, 150, 70, '遥控 · 安卓手机', ['配对 · 选点 · 滑动启动', '大锁停键 · 租约 0.5 s'], fill=AMBER_LIGHT, stroke=AMBER)
    box(d, W - 150, 268, 150, 70, '场边 · Switch', ['只读展示 / 仿真教学', '无控制权限'], fill=GREY, stroke=MUTED)
    box(d, 175, 268, W - 350, 70, '车载 Wi-Fi 路由器', ['独立 5 GHz · 不在停车链路上'], fill=colors.white, stroke=MUTED)
    box(d, 60, 150, 255, 90, '主控 · 小新Pad Pro 2021（立柱中部）', ['NavAuthority · 规划 · 跟踪 · 定位', '自带摄像头 + 外接摄像头 → AprilTag', '激光雷达 → 障碍/前向推演', '语音面板：麦克风 + 扬声器（连树莓派）'], fill=colors.HexColor('#dff0f2'))
    box(d, 335, 150, W - 335, 90, '树莓派 4B（电控盒）', ['语音助手 + 本地小模型兜底', 'HDMI → 16 寸屏（立柱顶）', '大屏：形象 + 状态（只读）'], fill=PURPLE_LIGHT, stroke=PURPLE)
    box(d, 60, 42, 255, 80, 'ESP32（电控盒）', ['STATUS · 250 ms 看门狗', '低位超声 ×5 + 触边闭锁', '遥控启动：钥匙 + 无线急停'], fill=GREEN_LIGHT, stroke=GREEN)
    box(d, 335, 42, W - 335, 80, '执行', ['后轮 150 mm × 2 · 减速编码电机', '前万向轮 + 前角防倾轮'], fill=GREY, stroke=MUTED)
    d.add(Rect(0, 0, W, 26, rx=4, ry=4, fillColor=RED_LIGHT, strokeColor=RED, strokeWidth=0.9))
    text(d, W / 2, 9, '急停 ×2（底板 + 立柱 1 m 高）+ 无线急停：直接切断驱动，不经过软件', 8, RED, True)
    arrow(d, 150, 300, 175, 300, AMBER, both=True)
    arrow(d, W - 150, 300, W - 175, 300, MUTED, both=True)
    arrow(d, 230, 268, 200, 240, ACCENT, 'Wi-Fi', both=True)
    arrow(d, 300, 268, 380, 240, PURPLE, both=True)
    arrow(d, 315, 195, 335, 195, PURPLE, 'HTTPS', both=True)
    arrow(d, 190, 150, 190, 122, GREEN, '供电 USB 集线器 → 串口', both=True)
    arrow(d, 315, 82, 335, 82, GREEN, both=True)
    return d


def nav_pipeline():
    W = BODY_W
    d = Drawing(W, 210)
    w = (W - 45 - 30) / 4
    rows = [[('AprilTag 检测', '平板/外接摄像头', ACCENT), ('位姿解算/融合', 'T_map_base · 多标签', ACCENT),
             ('定位门控', '新鲜度 · 跳变', ACCENT), ('编码器递推', '≤300 ms · ≤5 cm', ACCENT)],
            [('规划器', '真实外廓 · 距离场 · 圆角', GREEN), ('纯追踪跟踪', '曲率 · 外廓约束', GREEN),
             ('净空/限速', '雷达扇区 + 超声', GREEN), ('MotionGate', '状态 · 时效 · 越界', RED)]]
    for r, ys in ((0, 155), (1, 85)):
        for i, (t, s, c) in enumerate(rows[r]):
            x = i * (w + 15)
            fill = ACCENT_LIGHT if c == ACCENT else GREEN_LIGHT if c == GREEN else RED_LIGHT
            box(d, x, ys, w, 46, t, [s], fill=fill, stroke=c)
            if i:
                arrow(d, x - 15, ys + 23, x, ys + 23, MUTED)
    arrow(d, 3 * (w + 15) + w / 2, 155, 1 * (w + 15) + w / 2, 131, MUTED, '位姿')
    box(d, 0, 12, W * 0.3, 46, '激光雷达', ['360° 扫描 · 前向推演碰撞'], fill=colors.HexColor('#e3ecf6'), stroke=colors.HexColor('#2e5d8a'))
    arrow(d, W * 0.15, 58, 2 * (w + 15) + w / 2, 85, colors.HexColor('#2e5d8a'))
    box(d, W * 0.36, 12, W * 0.26, 46, 'Esp32Link', ['STATUS 会话 · 50 ms 发帧'], fill=GREY, stroke=MUTED)
    box(d, W * 0.68, 12, W * 0.32 - 30, 46, 'ESP32 安全核', ['最终否决 · 超声闭锁'], fill=GREEN_LIGHT, stroke=GREEN)
    arrow(d, 3 * (w + 15) + w / 2, 85, W * 0.49, 58, RED)
    arrow(d, W * 0.62, 35, W * 0.68, 35, GREEN, both=True)
    d.add(Line(W - 30, 35, W - 12, 35, strokeColor=MUTED, strokeWidth=1, strokeDashArray=[3, 2]))
    arrow(d, W - 12, 35, W - 12, 178, MUTED, dash=[3, 2])
    d.add(Line(W - 12, 178, W - 30, 178, strokeColor=MUTED, strokeWidth=1, strokeDashArray=[3, 2]))
    text(d, W - 16, 66, 'STATUS', 6.6, MUTED, anchor='end')
    return d


def voice_chain():
    W = BODY_W
    d = Drawing(W, 175)
    box(d, 0, 104, 130, 62, '平板语音面板', ['麦克风 + 扬声器', 'WebView → 树莓派', '（HTTPS，局域网证书）'], fill=ACCENT_LIGHT, stroke=ACCENT)
    box(d, 150, 104, 130, 62, '树莓派 VTuber', ['SenseVoice 离线识别', 'fallback_llm', '离线语音合成'], fill=PURPLE_LIGHT, stroke=PURPLE)
    tiers = [('① DeepSeek 云端', '付费 · 需联网', AMBER), ('② 电脑 Ollama', 'qwen2.5:7b', ACCENT), ('③ 树莓派 Ollama', 'qwen2.5:1.5b · 离线兜底', GREEN)]
    for i, (t, s, c) in enumerate(tiers):
        y = 132 - i * 46
        box(d, 310, y, W - 310, 38, t, [s], fill=colors.white, stroke=c)
        arrow(d, 280, 135, 310, y + 19, c)
    arrow(d, 130, 135, 150, 135, PURPLE, both=True)
    box(d, 0, 10, 280, 74, '输出', ['平板扬声器播放回复', '16 寸屏显示形象与字幕（树莓派 HDMI）', '工具：查询状态 / 提出目标（人工采纳）/ 请求锁停', '所有模型失败：只播报固定内容'], fill=PURPLE_LIGHT, stroke=PURPLE)
    arrow(d, 215, 104, 180, 84, PURPLE)
    return d


def power_tree():
    W = BODY_W
    d = Drawing(W, 240)
    box(d, 0, 115, 105, 52, '成品电池 + BMS', ['约 100–140 Wh（待测）'], fill=GREEN_LIGHT, stroke=GREEN)
    box(d, 130, 115, 100, 52, '主保险 / 总开关', ['靠近电池', '配电'], fill=GREY, stroke=MUTED)
    arrow(d, 105, 141, 130, 141, MUTED)
    branches = [('5 V 稳压 → 树莓派 4B', '官方规格 3 A'), ('USB-C PD → 16 寸便携屏', '按屏幕规格（常见 15–20 V）'),
                ('12/5 V → 路由器 · 供电 USB 集线器', '集线器给雷达、摄像头、ESP32'), ('控制电源 → ESP32 / 超声', '电平转换 · 避免与平板 OTG 反灌'),
                ('急停断动力 → 驱动 → 电机', '独立硬件链路 · 默认禁止')]
    for i, (a, b) in enumerate(branches):
        y = 205 - i * 40
        stroke = RED if i == 4 else ACCENT
        box(d, 270, y, W - 270, 30, a, [], fill=RED_LIGHT if i == 4 else ACCENT_LIGHT, stroke=stroke)
        text(d, 270 + (W - 270) / 2, y + 4, b, 6.8, MUTED)
        arrow(d, 230, 141, 270, y + 15, stroke)
    d.add(Rect(0, 5, 230, 52, rx=4, ry=4, fillColor=colors.white, strokeColor=MUTED, strokeWidth=0.8, strokeDashArray=[3, 2]))
    text(d, 115, 41, '自带电池、不接车载电池', 8, MUTED, True)
    text(d, 115, 28, '平板（须实测 ≥2.5 h）· 手机 · Switch', 7.2, INK)
    text(d, 115, 16, '平板不足时改为集线器 PD 给平板充电', 7, MUTED)
    return d


def endurance_chart():
    W = BODY_W
    d = Drawing(W, 190)
    x0, y0, w, h = 40, 28, W - 150, 145
    pmin, pmax, tmax = 30, 70, 4
    X = lambda p: x0 + (p - pmin) / (pmax - pmin) * w
    Y = lambda t: y0 + t / tmax * h
    for t in range(0, tmax + 1):
        d.add(Line(x0, Y(t), x0 + w, Y(t), strokeColor=LINE, strokeWidth=0.4))
        text(d, x0 - 5, Y(t) - 3, f'{t} h', 7, MUTED, anchor='end')
    for p in range(pmin, pmax + 1, 10):
        text(d, X(p), y0 - 12, f'{p} W', 7, MUTED)
    d.add(Rect(X(35), y0, X(50) - X(35), h, fillColor=colors.HexColor('#eef6f7'), strokeColor=None))
    text(d, (X(35) + X(50)) / 2, y0 + h - 10, '本方案假设负载区间', 6.8, ACCENT)
    d.add(Line(x0, Y(2), x0 + w, Y(2), strokeColor=RED, strokeWidth=1.1, strokeDashArray=[4, 2]))
    text(d, x0 + w - 4, Y(2) + 3, '2 h 目标', 7.2, RED, True, 'end')
    series = [(100, colors.HexColor('#9bb7c2')), (120, ACCENT), (140, GREEN), (180, AMBER)]
    for wh, col in series:
        pts = [(X(p), Y(min(tmax, wh * 0.9 * 0.8 / p))) for p in range(pmin, pmax + 1, 1)]
        for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
            d.add(Line(xa, ya, xb, yb, strokeColor=col, strokeWidth=1.6))
    for i, (wh, col) in enumerate(series):
        ly = Y(4) - 6 - i * 14
        d.add(Line(x0 + w + 6, ly + 3, x0 + w + 22, ly + 3, strokeColor=col, strokeWidth=2))
        text(d, x0 + w + 26, ly, f'{wh} Wh 电池', 7.2, col, True, 'start')
    text(d, x0 + w / 2, 2, '车载电池平均负载功率（假设效率 0.90、可用容量 0.80）', 7.4, MUTED)
    return d


BUDGET = [('底盘（框架+底板+轮+减速编码电机）', 250, 500), ('激光雷达（2D 360°）', 150, 500), ('电池（约 100–140 Wh）', 150, 350),
          ('无线急停（失效安全）', 150, 200), ('立柱 + 夹环 + 屏/平板支架', 60, 150), ('外接 USB 摄像头', 40, 120),
          ('电机驱动', 50, 130), ('急停×2 + 授权电路 + 钥匙开关', 60, 140), ('稳压/配电保护', 60, 150),
          ('超声×5 + 电平转换 + 触边', 60, 150), ('其余 6 项合计', 275, 680)]


def budget_chart():
    W = BODY_W
    left, scale = 160, (W - 205) / 700
    H = len(BUDGET) * 14 + 70
    d = Drawing(W, H)
    top = H - 14
    for v in range(0, 701, 100):
        x = left + v * scale
        d.add(Line(x, 52, x, top, strokeColor=LINE, strokeWidth=0.4))
        text(d, x, top + 3, f'{v}', 6.6, MUTED)
    for i, (name, lo, hi) in enumerate(BUDGET):
        y = top - (i + 1) * 14
        text(d, left - 6, y + 2, name, 7.2, INK, anchor='end')
        d.add(Rect(left + lo * scale, y, (hi - lo) * scale, 8, fillColor=ACCENT, strokeColor=None))
        text(d, left + hi * scale + 4, y + 1, f'{lo}–{hi}', 6.6, MUTED, anchor='start')
    lo, hi = sum(r[1] for r in BUDGET), sum(r[2] for r in BUDGET)
    tscale = (W - 205) / 3300
    y = 18
    text(d, left - 6, y + 4, '新增总计', 8, INK, True, 'end')
    d.add(Rect(left, y, 3300 * tscale, 14, fillColor=colors.HexColor('#eef1f3'), strokeColor=None))
    d.add(Rect(left + lo * tscale, y, (hi - lo) * tscale, 14, fillColor=AMBER, strokeColor=None))
    for cap, label, col in ((1000, '原上限 1000', MUTED), (2000, '建议新上限 2000', RED)):
        x = left + cap * tscale
        d.add(Line(x, y - 6, x, y + 22, strokeColor=col, strokeWidth=1.4))
        text(d, x, y + 25, label, 7, col, True)
    text(d, left + hi * tscale + 4, y + 4, f'{lo}–{hi} 元', 7.4, AMBER, True, 'start')
    text(d, left, 2, '单位：元；未核实的工程估算；“其余 6 项”= 充电器、路由器、供电集线器/OTG、线材开关、AprilTag、运费预留', 6.6, MUTED, anchor='start')
    return d, lo, hi


def roadmap():
    W = BODY_W
    weeks = 24
    left = 172
    scale = (W - left - 5) / weeks
    phases = [('D1 导航完善（含真实外廓/雷达输入）', 0, 3, ACCENT), ('D2 操作逻辑 + 手机/大屏页', 2, 5, AMBER),
              ('D3 固件协议 v1.1', 3, 5, GREEN), ('D4 语音（树莓派 + 平板面板）', 3, 6, PURPLE),
              ('D5 平板应用接入（无动力）', 5, 9, ACCENT), ('H1 询价 · 采购 · 雷达/摄像头借测', 1, 5, MUTED),
              ('H2 底盘与立柱搭建 · 推倒力测试', 5, 8, MUTED), ('H3 供电台架', 6, 8, MUTED),
              ('H4 定位标定（摄像头 + 雷达）', 8, 11, ACCENT), ('H5 ESP32 台架（架空轮）', 9, 13, GREEN),
              ('H6 直线 0.10 m/s', 13, 15, GREEN), ('H7 转弯 · 已知障碍', 15, 19, GREEN),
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


# ---------- document ----------

class PlanDoc(BaseDocTemplate):
    def __init__(self, filename):
        super().__init__(filename, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=22 * mm, bottomMargin=18 * mm,
                         title='智能小车 · 整体项目规划 v4', author='Robot Nav 项目', subject='整车与软件实施规划')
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
    c.drawString(MARGIN, PAGE_H - 38 * mm, 'ROBOT NAV  ·  整体项目规划  ·  第四版')
    c.setFillColor(colors.white); c.setFont('YaHeiBold', 30)
    c.drawString(MARGIN, PAGE_H - 60 * mm, '立柱式平板主控小车')
    c.setFont('YaHeiBold', 22); c.drawString(MARGIN, PAGE_H - 75 * mm, '整体项目规划')
    c.setFont('YaHei', 11.5); c.setFillColor(colors.HexColor('#d6e6ea'))
    c.drawString(MARGIN, PAGE_H - 92 * mm, '两驱底盘 · 立柱与 16 寸屏 · 激光雷达 · 导航完善 · 手机启动 · 语音降级 · 预算 · 路线')
    y = PAGE_H - 145 * mm
    meta = [('文档版本', f'{VERSION}（{TODAY.isoformat()}），取代 v3'),
            ('底盘', '700 × 600 mm · 后两驱 150 mm 轮 · 前万向轮 · 前角防倾轮（概念尺寸）'),
            ('主控与感知', '小新Pad Pro 2021 · 平板摄像头 + 外接摄像头 · 2D 激光雷达 · 低位超声'),
            ('显示与语音', '16 寸便携屏（已有，树莓派驱动）· 树莓派语音 · 平板当麦克风/扬声器'),
            ('预算', '新增硬件估算 1305–3070 元；按 G1 报价提高上限（建议 2000 元）'),
            ('当前阶段', '软件原型已验证；规划确认后进入 D1 导航完善')]
    for k, v in meta:
        c.setFillColor(MUTED); c.setFont('YaHei', 9.5); c.drawString(MARGIN, y, k)
        c.setFillColor(INK); c.setFont('YaHei', 10.5); c.drawString(MARGIN + 26 * mm, y, v)
        y -= 9 * mm
    c.setFillColor(RED_LIGHT); c.rect(MARGIN, 26 * mm, BODY_W, 24 * mm, stroke=0, fill=1)
    c.setFillColor(RED); c.rect(MARGIN, 26 * mm, 2.2 * mm, 24 * mm, stroke=0, fill=1)
    c.setFont('YaHeiBold', 9.5); c.drawString(MARGIN + 7 * mm, 43 * mm, '使用前须知')
    c.setFillColor(INK); c.setFont('YaHei', 8.6)
    c.drawString(MARGIN + 7 * mm, 36.5 * mm, '底盘尺寸来自概念示意图，不是加工图；侧翻、停车距离等数值为估算，必须实测。')
    c.drawString(MARGIN + 7 * mm, 31 * mm, '手机可直接启动但须钥匙开关与无线急停在线；未完成台架与满载停车实测前，不允许启用真实动力。')
    c.restoreState()


def body_page(c, doc):
    c.saveState()
    c.setStrokeColor(LINE); c.setLineWidth(0.5)
    c.line(MARGIN, PAGE_H - 14 * mm, PAGE_W - MARGIN, PAGE_H - 14 * mm)
    c.setFont('YaHei', 7.8); c.setFillColor(MUTED)
    c.drawString(MARGIN, PAGE_H - 12 * mm, '立柱式平板主控小车 · 整体项目规划')
    c.drawRightString(PAGE_W - MARGIN, PAGE_H - 12 * mm, f'{VERSION} · {TODAY.isoformat()}')
    c.line(MARGIN, 13 * mm, PAGE_W - MARGIN, 13 * mm)
    c.drawString(MARGIN, 9 * mm, '概念尺寸 ≠ 加工图；手机遥控 ≠ 急停')
    c.drawRightString(PAGE_W - MARGIN, 9 * mm, f'第 {doc.page - 1} 页')
    c.restoreState()


def content():
    tip, tri_margin = tip_rows()
    st = Story()
    st += [NextPageTemplate('body'), PageBreak()]
    toc = TableOfContents()
    toc.levelStyles = [S['toc1'], S['toc2']]
    st += [Paragraph('目录', S['h1']), toc]

    # summary
    st += H1('规划摘要')
    st += P('v4 把概念图中的“两驱立柱式”底盘并入整体规划：700 × 600 mm 底板，后两轮驱动、前万向轮、前角防倾轮，中央立柱上依次是外接摄像头、小新Pad Pro 2021 和 16 寸便携屏；前部加装 2D 激光雷达；树莓派与 ESP32 放在底板电控盒。手机只用于遥控；语音跑在树莓派上，平板只做麦克风和扬声器。')
    st += H3('相对 v3 的变化')
    st += table([['项目', 'v3', 'v4（本规划）'],
                 ['底盘', '未定型', '700 × 600 mm，后两驱 150 mm 轮，前 125 mm 万向轮，前角防倾轮，三点支撑'],
                 ['显示屏', '20 寸（约 30 W）', '<b>16 寸便携屏（已有，约 8–12 W）</b>，树莓派 HDMI 驱动，立柱顶部可拆'],
                 ['障碍感知', '5 路超声 + 触边', '<b>新增 2D 激光雷达</b>（25–30 cm 高）；低位超声与触边保留'],
                 ['视觉', '平板摄像头', '平板摄像头 + <b>外接 USB 摄像头</b>（立柱上部，原“视觉手机”位置）'],
                 ['语音', '树莓派麦克风', '<b>平板当麦克风/扬声器</b>，经 HTTPS 连树莓派；大屏显示形象'],
                 ['车体模型', '半径 0.35 m 的圆', f'<b>矩形外廓 + 后轴旋转中心</b>，扫掠半径约 {R_ENVELOPE:.2f} m'],
                 ['急停', '车上 1 处 + 无线', '底板 + 立柱 1 m 高各 1 处 + 无线急停'],
                 ['预算', '1120–2445 元', '1305–3070 元，建议上限 2000 元']], [0.9, 1.8, 3.8], bold_first=True)
    st += callout(f'这辆车绕后轴转，车头前角离转动中心约 {R_ENVELOPE:.2f} m：原地转 90° 至少约 {TURN_90_S:.0f} 秒，需要约 {2 * (R_ENVELOPE + 0.1):.1f} m 宽的空间；立柱上的屏幕让侧翻成为必须实测的安全项。这两点已写入导航与安全章节。', 'warn', '两个新的关键约束')

    # 1 goals
    st += H1('1  目标与约束')
    st += N(['人工测图与布置 AprilTag，摄像头定位；失效即停。',
             '平板或手机选点 → 规划 → 启动；外廓速度 ≤0.10 m/s 平滑绕开已知障碍；到达后停止。',
             '雷达、超声、触边任一发现危险即锁停；人工补图、重规划、再启动。',
             '手机断网、锁屏、切应用、路由器掉电时锁停，不自动恢复。',
             '语音在有网和断网时都能对话，并能查询状态、提出目标（人工采纳）。',
             '断开互联网完成导航任务；车载电池与平板自带电池均连续 ≥2 小时。'])
    st += table([['约束', '内容'],
                 ['预算', '按 G1 报价提高上限（建议 2000 元）'],
                 ['速度', '外廓速度 ≤0.10 m/s；不倒车；原地转向须配置开启并验证'],
                 ['稳定性', '屏幕高度侧推力达标（见 3.3）前不得移动；禁止带屏爬坡'],
                 ['安全', '急停 ×2 + 无线急停 + ESP32 看门狗不可删除；手机不是急停'],
                 ['场地', '平整、干燥、隔离、有人监督']], [0.9, 5.5], bold_first=True)

    # 2 architecture
    st += H1('2  总体架构')
    st += figure(architecture(), '图 2-1  v4 整车架构')
    st += table([['设备', '位置', '负责'],
                 ['小新Pad Pro 2021', '立柱中部', '唯一导航状态；规划、跟踪、定位；角色与租约；车上触屏；语音面板（麦克风/扬声器）'],
                 ['外接 USB 摄像头', '立柱上部', '前向视觉，AprilTag 主相机或备用（S1 实测后定）'],
                 ['16 寸便携屏（已有）', '立柱顶部，可拆', '观众大屏：形象、字幕、地图与状态（只读）'],
                 ['树莓派 4B', '电控盒', '语音助手、本地小模型兜底、驱动 16 寸屏、日志'],
                 ['ESP32', '电控盒', '最终否决；STATUS；超声与触边闭锁；遥控启动条件'],
                 ['2D 激光雷达', '前部托板 25–30 cm', '障碍检测与轨迹前向推演；后续辅助定位'],
                 ['供电 USB 集线器', '电控盒', '平板 OTG → ESP32、雷达、外接摄像头；必要时给平板 PD 充电'],
                 ['安卓手机', '操作者手中', '配对后远程控制与滑动启动'],
                 ['Switch', '场边', '只读展示 / 仿真教学']], [1.4, 1.2, 4], bold_first=True)
    st += figure(roles_diagram(), '图 2-2  四类身份：控制者唯一，观察者与助手没有运动授权', '2.1  权限模型')

    # 3 chassis
    st += H1('3  底盘与结构')
    st += figure(chassis_top(), '图 3-1  俯视示意（按概念图尺寸绘制，不是加工图）', '3.1  布局与转向')
    st += B([f'旋转中心在后轴中点，车头前角距离约 {R_ENVELOPE:.2f} m；外廓约束 v + |ω|·R ≤ 0.10 m/s，固件 envelope_radius_mm 取同一值。',
             '前万向轮在起步换向时会甩动，规划在起点给出“先直行一小段”的余量。',
             '后轮 150 mm 跑 0.10 m/s 只有约 13 rpm：选大减速比、带编码器的减速电机，保证低速力矩与控制精度。',
             '麦轮四驱作为后续升级，首版不做（横移需要重做传感器覆盖、协议与定位）。'])
    st += figure(side_view(), '图 3-2  侧视示意与结构要点', '3.2  立柱与安装')
    st += H2('3.3  侧翻估算（必须实测）')
    st += P(f'只有三点着地时，重心到“后轮–前万向轮”连线的水平距离约 {tri_margin:.2f} m；防倾轮着地后变为约 0.30 m。屏幕高度处的侧推力上限 F ≈ m·g·d ÷ h：')
    st += table(tip, [2.6, 2, 2])
    st += callout('按估算，在屏幕高度侧推约 1–3 公斤力就可能让车歪到防倾轮着地，约 3–5 公斤力就可能翻倒。要求：防倾轮必须结实并离地 3–5 mm；屏幕尽量 ≤1.2 m；电池低位居中；H2 阶段实测屏幕高度的推倒力，目标 ≥5 公斤力，不达标就降低屏幕、加配重或加宽支撑后再移动。', 'stop', '侧翻是新的首要安全项')
    st += H2('3.4  运输')
    st += B(['拆下屏幕 → 放倒立柱 → 大轮推车运输；夹环加防滑销，线缆用快插接头。', '禁止带屏爬坡，禁止自动爬坡；上下车用斜板人工推行。'])

    # 4 navigation
    st += H1('4  导航完善方案')
    st += figure(nav_pipeline(), '图 4-1  导航数据流：摄像头/雷达 → 规划跟踪 → 限速 → 门控 → ESP32')
    st += table([['缺口（审计结论）', '改进'],
                 ['安全门控、定位门控、串口协议只在测试里用', '全部接入 NavigationLoop 运行路径'],
                 ['车体按半径 0.35 m 的圆，旋转中心在圆心', f'700×600 矩形外廓 + 后轴旋转中心（R≈{R_ENVELOPE:.2f} m），规划与推演都按真实外廓'],
                 ['跟踪先停车再原地转；固件默认禁止转向', '调节型纯追踪 + 外廓约束；固件设置外廓半径'],
                 ['A* 折线有尖角、贴障碍、无终点朝向', '距离场代价 + 圆角平滑 + 可选终点朝向'],
                 ['没有位姿解算和里程计', 'AprilTag 3D 位姿 + 多标签/双摄像头融合 + 编码器有界递推'],
                 ['只有超声', '雷达扇区净空 + 前向推演碰撞检查；超声与触边负责低处和最后防线'],
                 ['运行中不能加障碍', '操作者加障碍 → 地图版本加一 → 自动重规划（不自动启动）'],
                 ['没有串口链路与回传', 'Esp32Link + 协议 v1.1 STATUS']], [2.6, 3.8])
    st += H2('4.1  规划与跟踪')
    st += B(['距离场 A* 让路线走通道中间；圆角半径不小于最小转弯半径；可选终点朝向；输出每 5 cm 一点、带曲率的轨迹。',
             '调节型纯追踪：ω = v·κ，按曲率、净空、接近终点降速，满足 v·(1+|κ|R) ≤ 0.10。',
             '每个周期按真实外廓前向推演 1.5 s，同时检查地图障碍和雷达点；会碰即锁停并提示“路径受阻”。',
             '原地转向默认关闭；开启时 ω ≤ 0.10/R，并要求雷达覆盖扫掠区域。'])
    st += H2('4.2  定位')
    st += B(['平板摄像头与外接摄像头都可做 AprilTag；锁定对焦和曝光；T_map_base = T_map_tag·inv(T_cam_tag)·inv(T_base_cam)。',
             '两个相机、多标签按像素尺寸与重投影误差加权融合；立柱晃动幅度实测后定跳变阈值。',
             '编码器有界递推 ≤300 ms 且 ≤5 cm；后续用雷达扫描匹配地图边界做辅助（不替代标签）。'])
    st += H2('4.3  障碍与限速')
    st += table([['传感器', '覆盖', '作用'],
                 ['2D 激光雷达（25–30 cm 高）', '360°，立柱方向有遮挡', '前向推演碰撞、分扇区限速与停车、记录未知障碍位置'],
                 ['低位超声 ×5', '前方与两侧低处', 'ESP32 独立闭锁（≤0.5 m），覆盖雷达看不到的低矮物'],
                 ['前沿触边', '前沿与前角', '接触即锁停，最后防线']], [2, 1.8, 2.6], bold_first=True)
    st += P('净空阈值读配置：停止 0.5 m、减速 0.8 m、危险 0.25 m（外廓净距）。未知障碍：锁停 → 在平板或手机上补画（可用雷达点辅助）→ 重规划 → 人工启动。')

    # 5 operation
    st += H1('5  操作逻辑')
    st += B(['Kotlin NavAuthority：移植 Node 版全部语义，HTTP 契约不变；NanoHTTPD 在电脑与平板共用；电脑仿真 nav-sim 端口 8766。',
             '角色：平板本机（租约 1.5 s）、手机远程（0.5 s，心跳 0.15 s）、观察者（16 寸屏、Switch，只读）、语音助手（查询/提案/锁停）。',
             '配对：平板显示 6 位码，60 s 有效，错 5 次冷却，平板点“允许”后生效；重启后会话作废。',
             '手动遥控：按住才走、0.3 s 无指令归零、只能前进加转向；H6 直线验收后才允许开启。'])
    st += figure(start_sequence(), '图 5-1  手机直接启动流程（ESP32 另需钥匙开关允许、无线急停在线且释放）', '5.1  手机直接启动')
    st += table([['页面', '设备', '功能'],
                 ['平板主界面', '小新Pad', '地图、选点、规划、启动、锁停、加障碍、配对允许、语音面板；运行中只保留锁停和暂停'],
                 ['手机控制页', '安卓手机', '竖屏；配对、选点、滑动启动、大锁停、加障碍、采纳助手提案'],
                 ['大屏页', '16 寸屏', '形象与字幕、地图、位姿、雷达/超声状态、故障与恢复步骤'],
                 ['Switch', '场边', '底座：只读展示；掌机：仿真教学']], [1.2, 1.2, 4.2], bold_first=True)

    # 6 voice
    st += H1('6  语音助手')
    st += figure(voice_chain(), '图 6-1  平板采音 → 树莓派处理 → 三级模型降级')
    st += B(['平板导航应用内嵌语音面板（WebView），通过 HTTPS 连接树莓派上的 VTuber；树莓派用局域网自签名证书，平板安装并信任该证书，浏览器才允许使用麦克风。',
             '运行中不切出导航应用：语音面板在同一应用里，不触发“离开前台即交还控制”。',
             'fallback_llm：DeepSeek → 电脑 Ollama qwen2.5:7b → 树莓派 Ollama qwen2.5:1.5b；首字超时/异常/错误文本即切换，失败熔断 60 s；大屏标识当前是哪一级。',
             '识别 SenseVoice、合成 sherpa-onnx/Piper，均离线；DeepSeek 密钥由你设在环境变量，付费实测经你确认。',
             '工具只有查询、提案（人工采纳）、锁停；修复上游 ToolManager.disable 崩溃与提示词模式参数解析。'])

    # 7 firmware
    st += H1('7  固件与协议 v1.1')
    st += table([['内容', '说明'],
                 ['STATUS（type 4，27 字节）', '状态、标志（钥匙、急停接收器在线/释放）、故障位、5 路超声净距与有效位、左右编码器、MCU 时钟；会话号由 ESP32 生成'],
                 ['CLEAR_REQUEST（type 5）', '原因已解除 + 钥匙允许 + 急停接收器在线且释放'],
                 ['START_REQUEST（type 6）', '已清锁、已布防、全零速度帧新鲜 + 上述硬件条件'],
                 ['外廓半径', f'envelope_radius_mm 作为参数，按本车约 {int(R_ENVELOPE * 1000)} mm（实测后定）'],
                 ['保留', '100 mm/s 外廓上限、超声 ≤0.5 m 闭锁、250 ms 看门狗、STOP 任何时候立即锁定'],
                 ['雷达', '接平板（经供电集线器），不进入 ESP32；ESP32 安全层仍以超声、触边、急停为准']], [1.8, 4.6], bold_first=True)

    # 8 hardware & power
    st += H1('8  硬件、供电与续航')
    st += table([['新增/变化', '要求'],
                 ['底盘', '铝型材框 + 底板；后轮 150 mm 橡胶轮 + 大减速比编码电机；前 125 mm 万向轮；前角防倾轮'],
                 ['2D 激光雷达', '360°、USB 串口、≥5 Hz；在平板 Android 上可读取（S1 验证驱动）'],
                 ['外接 USB 摄像头', '在平板上 UVC 可用；可锁焦；装立柱上部'],
                 ['供电 USB 集线器', '带 PD 输入，可同时给平板充电并保持 OTG（须实测）'],
                 ['16 寸便携屏（已有）', '按铭牌确认供电规格（多为 USB-C PD）与实际功耗'],
                 ['急停 ×2 + 无线急停 + 钥匙开关', '底板与立柱各一；无线急停信号丢失即停']], [1.8, 4.6], bold_first=True)
    st += figure(power_tree(), '图 8-1  供电分支（不再有 19 V 屏幕支路；无具体线径，不能直接施工）')
    st += table([['车载负载', '假设平均功率'],
                 ['16 寸便携屏', '8–12 W'], ['树莓派 4B（语音 + 偶尔本地推理）', '5–10 W'], ['雷达 + 外接摄像头 + 集线器', '2–4 W'],
                 ['路由器', '2–3 W'], ['ESP32 + 超声 + 急停接收器', '1–3 W'], ['电机', '15–25 W'], ['<b>合计</b>', '<b>约 35–50 W</b>']], [4, 2.4])
    st += figure(endurance_chart(), '图 8-2  估算续航：约 100–140 Wh 即可覆盖两小时（假设值，非实测）')

    # 9 safety
    st += H1('9  安全方案')
    st += table([['事件', '响应'],
                 ['屏幕高度侧推 / 碰撞导致倾斜', '防倾轮着地；H2 实测推倒力达标前不得移动'],
                 ['雷达扇区或前向推演发现障碍', '平板减速或锁停'],
                 ['超声 ≤0.5 m / 触边', 'ESP32 锁停'],
                 ['手机断网 / 锁屏 / 切应用', '0.5 s 租约到期 → 锁停'],
                 ['平板服务崩溃 / USB 或集线器断开', '停发速度帧 → ESP32 250 ms 锁停'],
                 ['钥匙拔出 / 急停接收器离线', 'ESP32 拒绝启动；运行中锁停'],
                 ['定位失效 / 跳变 / 递推超限', '锁停，清除路径'],
                 ['语音模型全部失败', '只播报固定内容；导航不受影响']], [2.6, 3.8], bold_first=True)
    st += formula(['停车距离：d_stop = max(0.50 m, v_envelope × τ + d_brake + Δ)，四种停车方式按满载实测最坏值',
                   '急停三处：底板、立柱 0.9–1.1 m、无线；释放不自启'])

    # 10 budget
    chart, lo, hi = budget_chart()
    st += H1('10  预算')
    st += figure(chart, '图 10-1  新增物料估算区间与上限')
    st += P(f'16 寸屏已有、电池变小，但新增了底盘结构、激光雷达和外接摄像头，估算合计 <b>{lo}–{hi} 元</b>。按你的决定提高上限，建议先按 2000 元准备，以 G1 完整报价为准。')
    st += N(['雷达与摄像头先借测或选可退换款，确认在平板上能读取后再定型号。',
             '底盘可评估成品两驱底盘改装（省加工），但须满足承载、轮径与编码器要求。',
             '电池、急停、保险、驱动不用来源不明的二手件。'])

    # 11 roadmap
    st += H1('11  实施路线')
    st += figure(roadmap(), '图 11-1  建议排期（参考：每周约 10–15 小时；关口不过不进入下一阶段）')
    st += table([['步骤', '内容', '完成标准'],
                 ['D1 导航完善', '真实外廓与后轴旋转、规划升级、纯追踪、位姿解算与双相机融合、雷达净空与前向推演、运行中加障碍、Esp32Link、仿真闭环（含雷达模拟）', 'Kotlin 新旧测试与闭环场景全部通过'],
                 ['D2 操作逻辑', 'NavAuthority、角色与配对、手机启动、手动遥控、NanoHTTPD、nav-sim、手机页与大屏页', '电脑浏览器走完配对→启动→锁停；MCP 联测通过'],
                 ['D3 固件 v1.1', 'STATUS、CLEAR/START、外廓半径参数、黄金向量', '三方向量一致'],
                 ['D4 语音', 'fallback_llm、上游修复、讲解员角色、HTTPS 证书、平板语音面板', '断开云端后本地模型能调用工具提出目标'],
                 ['D5 平板应用', '前台服务、屏幕固定、集线器下 ESP32/雷达/摄像头、Camera2 + AprilTag', '平板无动力验证全部通过'],
                 ['D6 文档', '验证记录、使用与运输说明、规划更新', '与实测一致']], [1.1, 3.8, 2])
    st += H2('11.1  需要下载或安装')
    st += table([['内容', '大小（约）'],
                 ['NanoHTTPD 2.3.1', '<1 MB'], ['Ollama + qwen2.5:1.5b / 7b', '1 GB / 4.7 GB'],
                 ['VTuber 依赖（含 CPU 版 torch）', '2–3 GB'], ['JDK 17、Android SDK/NDK、Gradle 8.7', '3–4 GB'],
                 ['usb-serial-for-android、apriltag、雷达厂商 SDK/协议文档', '<20 MB'], ['w64devkit（可选）', '约 100 MB']], [4.4, 2])

    # 12 testing
    st += H1('12  测试与验收')
    st += B(['软件：Kotlin 原有 325+155 项 + 新增测试；Node 74 项；MCP 联测；手机页与大屏页浏览器实测；语音降级与本地模型工具调用实测。',
             '结构：屏幕高度推倒力（目标 ≥5 公斤力）、立柱晃动幅度、夹环防滑、运输流程。',
             '平板（无动力）：前台服务、屏幕固定、集线器下 ESP32/雷达/摄像头同时工作且可充电、相机锁焦、语音面板采音。',
             '实车：四种停车方式满载最坏位移；雷达与超声对低矮物、细杆的漏检记录；车载与平板续航均 ≥2 小时。'])

    # 13 risks
    st += H1('13  风险与应对')
    st += table([['风险', '应对'],
                 ['高立柱侧翻', '防倾轮、屏幕降低、电池低位、实测推倒力；不达标不移动'],
                 ['转弯慢、需要宽通道', '规划优先大半径弧线；场地按 ≥1.6 m 通道布置'],
                 ['平板 OTG 下多设备 + 充电不可行', 'S1 实测；不行则雷达接树莓派并经有线以太网转发，或更换集线器'],
                 ['雷达在 Android 上无驱动', '选标准 USB 串口协议的型号；先借测'],
                 ['立柱晃动影响定位', '加斜撑；外接摄像头装低一点；阈值按实测定'],
                 ['平板麦克风经 HTTPS 的证书配置', '树莓派自签 CA，平板一次性安装信任'],
                 ['预算超出', '按 G1 报价提高上限（已同意）']], [2.4, 4], bold_first=True)

    # 14 you
    st += H1('14  你需要做的事')
    st += table([['事项', '时间'],
                 ['确认 16 寸便携屏型号与供电规格（铭牌照片即可）', 'H1'],
                 ['选定或借测激光雷达与外接摄像头（我可以先列候选型号与要求）', 'H1'],
                 ['设置环境变量 DEEPSEEK_API_KEY（我不经手密钥）', 'D4 前'],
                 ['平板开启开发者选项与 USB 调试', 'D5 前'],
                 ['让树莓派重新联网', 'D4/D5 期间'],
                 ['按 G1 报价确认预算上限', 'H1 结束']], [4.6, 1.8], bold_first=True)
    return st


def main():
    parser = argparse.ArgumentParser(description='Build plan v4 PDF.')
    parser.add_argument('--output', type=Path, default=ROOT / 'docs' / '智能小车-整体项目规划-v4.pdf')
    args = parser.parse_args()
    base.register_fonts()
    base.build_styles()
    doc = PlanDoc(str(args.output))
    doc.multiBuild(content())
    print(args.output)


if __name__ == '__main__':
    main()
