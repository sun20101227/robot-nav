"""Build the consolidated plan v8 for 移动版八千代 (one document replacing v6/v7 and the N5-N9 plan).

Usage: .docs-env\\Scripts\\python.exe tools\\build_plan_v8.py [--output PATH]
"""
import argparse
from datetime import date
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_full_plan as base  # noqa: E402
from build_full_plan import (S, H2, H3, P, B, table, callout, formula, figure, Heading, Story,  # noqa: E402
                             INK, MUTED, ACCENT, LINE, BODY_W, MARGIN, PAGE_W, PAGE_H)
from build_full_plan_v2 import H1  # noqa: E402
import build_plan_v7 as v7  # noqa: E402
import build_next_steps as ns  # noqa: E402
from build_full_plan import text, box, arrow, AMBER, AMBER_LIGHT, RED, RED_LIGHT, GREEN, GREEN_LIGHT  # noqa: E402
from build_full_plan_v2 import GREY  # noqa: E402
from reportlab.graphics.shapes import Drawing, Rect  # noqa: E402
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import BaseDocTemplate, Frame, PageTemplate, Paragraph, PageBreak, NextPageTemplate
from reportlab.platypus.tableofcontents import TableOfContents

ROOT = Path(__file__).resolve().parents[1]
VERSION = 'v8.1'
TODAY = date(2026, 10, 18)


class PlanDoc(BaseDocTemplate):
    def __init__(self, filename):
        super().__init__(filename, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=22 * mm, bottomMargin=18 * mm,
                         title='移动版八千代 · 整合规划 v8', author='Robot Nav 项目', subject='整合规划')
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


def architecture():
    """v7 diagram, updated for the front LD19 and eight ultrasonics."""
    W = BODY_W
    TEAL = colors.HexColor('#dff0f2')
    d = Drawing(W, 360)
    box(d, 0, 285, 170, 62, '手机 / 低位屏网页', ['操作网关（令牌、租约、配对）', '按住才走 · 锁停'], fill=AMBER_LIGHT, stroke=AMBER)
    box(d, 190, 285, W - 190, 62, '传感器', ['前置 LD19 激光雷达（USB → 树莓派，ld19 节点）', '8 路超声（后 4、左 2、右 2）→ ESP32；以后：RTK、AprilTag'], fill=GREY, stroke=MUTED)
    d.add(Rect(0, 92, W, 178, rx=6, ry=6, fillColor=colors.HexColor('#f4fafb'), strokeColor=ACCENT, strokeWidth=0.8))
    text(d, 8, 257, '树莓派 4B 8 GB · Ubuntu 24.04 · ROS 2 Jazzy', 8.6, ACCENT, True, 'start')
    box(d, 12, 185, 150, 62, 'operator_gateway', ['HTTP + 令牌 · 租约/配对', '→ /cmd_vel_teleop', '锁停 → /operator_lock'], fill=TEAL)
    box(d, 175, 185, 150, 62, 'Nav2 + slam_toolbox', ['规划 · RPP 控制器 · 行为树', '代价地图（雷达 + 超声）', '建图（slam_toolbox）'], fill=TEAL)
    box(d, 338, 185, W - 350, 62, 'robot_localization', ['EKF：轮式里程计', '+ IMU 角速度', '→ odom → base_link'], fill=TEAL)
    box(d, 12, 102, 150, 66, 'twist_mux', ['锁停 > 遥控 > 导航', '遥控 0.3 s 超时归零'], fill=TEAL)
    box(d, 175, 102, 150, 66, 'collision_monitor', ['雷达 + 超声 → 降速/停车', '+ velocity_smoother'], fill=TEAL)
    box(d, 338, 102, W - 350, 66, 'esp32_bridge', ['协议 v2 · 会话/序号/保活', '/odom · /imu · /range_*', '/base/status · 服务：清锁'], fill=TEAL)
    box(d, 60, 22, 300, 56, 'ESP32-S3：四轮闭环 + 最终否决', ['滑移转向逆解 · 4 编码器 PI · 看门狗 250 ms', 'IMU 倾斜锁停 · 8 路超声 · 碰撞开关 · 急停/启动按钮'], fill=GREEN_LIGHT, stroke=GREEN)
    box(d, 380, 22, W - 380, 56, '执行', ['4 × BTS7960', '4 × 编码器电机'], fill=GREY, stroke=MUTED)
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


def cover_page(c, doc):
    c.saveState()
    c.setFillColor(INK); c.rect(0, PAGE_H - 120 * mm, PAGE_W, 120 * mm, stroke=0, fill=1)
    c.setFillColor(ACCENT); c.rect(0, PAGE_H - 123 * mm, PAGE_W, 3 * mm, stroke=0, fill=1)
    c.setFillColor(colors.HexColor('#8fc3cb')); c.setFont('YaHei', 11)
    c.drawString(MARGIN, PAGE_H - 38 * mm, '移动版八千代')
    c.setFillColor(colors.white); c.setFont('YaHeiBold', 30)
    c.drawString(MARGIN, PAGE_H - 60 * mm, '整合规划')
    c.setFont('YaHeiBold', 18); c.drawString(MARGIN, PAGE_H - 74 * mm, '四驱底盘 · ESP32-S3 · 前置激光雷达 · ROS 2 Nav2')
    c.setFont('YaHei', 11.5); c.setFillColor(colors.HexColor('#d6e6ea'))
    c.drawString(MARGIN, PAGE_H - 92 * mm, '需求 · 硬件与预算 · 传感器 · 软件 · 安全 · 进度 · 下一步 · 验收，一本说清')
    y = PAGE_H - 145 * mm
    meta = [('文档版本', f'{VERSION}（{TODAY.isoformat()}），取代 v6、v7 与 N5–N9 计划'),
            ('依据', '验证方案 v3 + 2026-10-18 的全部决定（第 1 章）'),
            ('配套文件', 'docs/purchase-list-v6-雷达超声版.csv · ros2/README.md · docs/protocol-v2.md'),
            ('预算', '本阶段上限约 1570 元：新增采购 1429 元（含激光雷达），预留 137 元'),
            ('状态', '带激光雷达的仿真验收 7/7 通过；建图冒烟测试通过')]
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
    c.drawString(MARGIN, PAGE_H - 12 * mm, '移动版八千代 · 整合规划')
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

    # ------------------------------------------------------------------ 0
    st += H1('摘要')
    st += P('本阶段回答：<b>车能不能安全地动起来、停得下来、听得懂底层命令</b>，并打通 Nav2 的建图与导航链路。底盘为四驱滑移转向（四个普通轮），下位机 ESP32-S3 负责四轮闭环和最终否决，上位机树莓派 4B（8 GB）运行 ROS 2 Jazzy + Nav2；前方一台 LD19 激光雷达，后方 4 路、两侧各 2 路超声。本阶段不上大屏、不接语音；实际部署场地是露天操场，室内只是测试。')
    st += table([['', '现状'],
                 ['仿真', 'Gazebo 中四驱底盘 + 激光雷达 + 8 路超声 + Nav2 全套已跑通，验收 7/7；slam_toolbox 建图跑通（第 9 章）'],
                 ['固件', '四驱模式、安全核、协议 v2：32 组原生测试通过；硬件驱动待接线'],
                 ['采购', '清单 v6：新增 1429 元（含激光雷达 300 元）+ 预留 137 元 = 约 1570 元'],
                 ['下一步', '操作网关与手机网页（N5）、树莓派重装部署（N6）、固件硬件驱动（N7）、台架与实地测试（N8）'],
                 ['传感器', '已定：前置激光雷达 + 8 路超声（后 4、左 2、右 2）（第 4 章）']], [1.0, 5.4], bold_first=True)

    # ------------------------------------------------------------------ 1
    st += H1('1  决策记录')
    st += table([['日期', '决定', '影响'],
                 ['10-17', '室内只是测试，实际在露天操场；操场有网络', '室内用标签定位，操场以后用 RTK（另立预算）'],
                 ['10-18', '采纳“1000 元硬上限验证方案 v3”的范围：低位底盘、安全链、通信、超声停车、人工遥控', '四麦轮、雷达、高屏、语音推迟'],
                 ['10-18', '驱动改为四驱滑移转向 + IMU', '抓地与过坎优于两驱；转角靠 IMU'],
                 ['10-18', '本阶段上限提到约 1250 元', '四驱件与 IMU 进预算'],
                 ['10-18', '完全引入 ROS 2 Nav2（Jazzy）', 'Kotlin 导航退役，安全规则迁移'],
                 ['10-18', '树莓派 4B 为 8 GB，同意重装 Ubuntu 24.04', 'N6 由你先整卡备份'],
                 ['10-18', '下位机用 ESP32-S3', '经典 ESP32 引脚不够，留作备用'],
                 ['10-18（我定）', 'IMU 选 ICM-42688-P；驱动选 BTS7960 双 PWM；底盘轮距 0.40 m、轴距 0.30 m、轮径 150 mm', '见第 2、3 章'],
                 ['10-18', '前方一台激光雷达，其余用超声，后方至少 4 个', '8 路超声（后 4、左 2、右 2）；上限提到约 1570 元']], [0.9, 3.4, 2.1])

    # ------------------------------------------------------------------ 2
    st += H1('2  硬件与采购（清单 v6）')
    st += table([['类别', '内容', '金额（元）'],
                 ['底盘', '4 台同型号 12 V 编码器减速电机、4 个 150 mm 橡胶轮、2 套轴承短轴', '508'],
                 ['驱动', '4 个 BTS7960 双 PWM 模块（原地转向电流大，留余量）', '100'],
                 ['主控与传感', 'ESP32-S3 开发板、ICM-42688-P IMU、MCP23017 扩展板', '75'],
                 ['激光雷达与超声', 'LD19（含 USB 转接板）300；补 4 个 HC-SR04 凑满 8 路 16', '316'],
                 ['电源', '12 V 7 Ah 铅酸电池与充电器、5.1 V 稳压', '125'],
                 ['安全', '急停 + 直流继电器 + 主开关、车上启动按钮', '55'],
                 ['线束与结构', '保险、线束、电平保护、轴承座、防脱、打印件、碰撞开关、连接线', '225'],
                 ['标定', 'AprilTag 与标定材料（以后用）', '25'],
                 ['新增采购合计', '', '1429'],
                 ['预留', '返工、运费、差价（不得用于雷达、四麦轮、高屏、云端）', '137'],
                 ['本阶段上限', '加激光雷达后提高（按此前“超支时提高上限”的约定）', '约 1570']], [1.4, 4.0, 1.0], bold_first=True)
    st += B(['复用已有：树莓派 4B 8 GB、4–6 个超声波（补足到 8 个）、16 寸便携屏（低位）、亚克力与 P1S 打印机、经典 ESP32（备用）。',
             '电源设计按验证方案执行；本规划只提出电流要求：四台电机同时原地转向时的电流需实测，驱动与保险按此选。'])

    # ------------------------------------------------------------------ 3
    st += H1('3  底盘设计参数')
    st += table([['参数', '取值', '理由'],
                 ['轮距（左右轮中心）', '0.40 m', '车身宽 0.40 m，轮在两侧'],
                 ['轴距（前后轮中心）', '0.30 m', '轴距短于轮距：原地转向时轮胎侧滑阻力小'],
                 ['轮径', '150 mm', '采购清单的橡胶轮'],
                 ['外廓（含轮）', '约 0.52 × 0.46 m', '扫掠半径约 0.35 m（外廓限速用）'],
                 ['编码器分辨率', '每轮一转 ≥ 1000 计数（四倍频后）', '约 0.5 mm 分辨率，够里程计和 PI 用'],
                 ['有效轮距', '实测标定（初值 0.45 m）', '滑移转向的有效轮距大于几何轮距；原地转 10 圈对比 IMU 反推']], [1.6, 1.9, 2.9], bold_first=True)
    st += formula(['左侧两轮 = vx − ω·B/2，右侧两轮 = vx + ω·B/2（B 为有效轮距）；横移 vy 必须为 0，否则下位机锁停',
                   '外廓速度：|vx| + |ω|·R ≤ 0.10 m/s，R = 0.35 m；任一路净距 ≤ 0.8 m 时 ≤ 0.08 m/s'])

    # ------------------------------------------------------------------ 4
    st += H1('4  超声波与激光雷达')
    st += table([['', '超声波（HC-SR04 类）', '二维激光雷达（LD19 类）'],
                 ['看到什么', '一个锥形区域（约 15°）里最近物体的距离，没有方向', '一圈 360°，约 0.8° 一个点，物体的形状和位置'],
                 ['距离与精度', '约 0.02–4 m，厘米级；软物体、斜面会把声波反射走而漏检', '约 0.05–12 m，±1–3 cm'],
                 ['速度', '多路要错时触发防串扰，8 路成对触发一轮约 120 ms', '每秒约 4500 个点，一圈 0.1 s'],
                 ['难测的东西', '吸音材料、斜面、细杆', '玻璃、黑色或反光表面；扫描平面以外（低矮路沿、桌面）'],
                 ['室外', '风噪、雨可能干扰，但不怕阳光', '强阳光下点会变少、测距变短，需要实测'],
                 ['能否建图定位', '不能', '能：Nav2 建图（slam_toolbox）和定位（AMCL）的主要传感器'],
                 ['安全上的角色', '<b>接在 ESP32 上，树莓派死机也能停车</b>（最终否决）', '接在树莓派上，用于导航和提前减速'],
                 ['成本', '已有 4–6 个，补到 8 个约 16 元', '约 300 元（已列入本阶段采购）'],
                 ['安装', '简单，小；成对触发的两路朝向要错开', '装在前上方，避开车上高物遮挡']], [1.2, 2.6, 2.6], bold_first=True)
    st += callout('<b>前方一台 LD19 激光雷达，其余用超声，后方至少 4 个</b>（2026-10-18）。实施为 8 路超声：后 4、左 2、右 2，全部 8 个协议通道用满。', 'ok', '已定')
    st += table([['通道', '位置', '朝向', '同时触发的另一路'],
                 ['0 BLC', '后左角', '后左 45°', '4 RF（右前）'],
                 ['1 BL', '后部左侧', '正后', '5 RB（右后）'],
                 ['2 BR', '后部右侧', '正后', '6 LB（左后）'],
                 ['3 BRC', '后右角', '后右 45°', '7 LF（左前）'],
                 ['4 RF / 5 RB', '右侧前部 / 后部（两轮之间，高过轮顶）', '正右', '见上'],
                 ['6 LB / 7 LF', '左侧后部 / 前部（两轮之间，高过轮顶）', '正左', '见上']], [1.1, 2.6, 1.2, 1.5], bold_first=True)
    st += B(['同时触发的两路朝向相差 90°–135°，避免互相听到回波；一轮 4 组 × 30 ms = 120 ms，低于 200 ms 过期阈值。',
             '侧面超声装在两轮之间、离地约 0.175 m，高过轮顶，避免被轮子挡住。',
             '<b>前方安全</b>：下位机自己看不到前方。前方的保护是树莓派的激光雷达 + 碰撞监控、下位机 250 ms 看门狗，以及<b>前保险杠碰撞开关</b>（采购清单已有，务必装在前方）。'])

    # ------------------------------------------------------------------ 5
    st += H1('5  软件架构（ROS 2 Nav2）')
    st += figure(architecture(), '图 5-1  软件结构（ROS 2 节点与话题）')
    st += table([['节点', '作用'],
                 ['esp32_bridge', '协议 v2 的 ROS 节点：/cmd_vel → 速度帧（20 Hz 保活，无指令发全零）；STATUS → /odom、/imu/data、/range/*、/diagnostics；清锁、布防、停止服务'],
                 ['ld19', 'LD19 驱动（Python，与 Kotlin 版共用测试思路）：一圈不完整、转速异常、数据中断时整圈丢弃，Nav2 因数据过期而停车'],
                 ['robot_localization（EKF）', '平移取轮式里程计，转角取 IMU 陀螺仪'],
                 ['slam_toolbox', '在线建图（地图坐标由 SLAM 给出）；以后用 AMCL 在已存地图上定位'],
                 ['Nav2', '规划（NavFn A*）、控制（Regulated Pure Pursuit）、行为树、速度平滑、碰撞监控（超声）'],
                 ['twist_mux', '锁停（100）> 手机遥控（50）> 导航（10）；遥控 0.3 s 无新指令即失效'],
                 ['operator_gateway（N5）', '网页与手机：令牌、租约、配对、按住才走、锁停、点选目标'],
                 ['rosbag2', '运行记录（测试证据）']], [1.8, 4.6], bold_first=True)
    st += P('速度链：控制器 → 速度平滑 → twist_mux → 碰撞监控 → /cmd_vel → esp32_bridge → ESP32。全链路使用带时间戳的速度消息。代价地图由激光雷达与超声共同填充；不运行 SLAM 时 map 与 odom 重合。')

    # ------------------------------------------------------------------ 6
    st += H1('6  下位机协议与安全规则')
    st += table([['项目', '规则'],
                 ['帧格式', 'A5 5A · 版本 2 · 类型 · 长度 · 序号 · 会话号 · 载荷 · CRC16-CCITT；最大 64 字节'],
                 ['速度帧', 'vx、vy（mm/s，±150）、ω（mrad/s，±300）；四驱下 vy ≠ 0 → 锁停'],
                 ['状态帧（48 字节）', '状态、标志、故障位、8 路净距、有效/碰撞掩码、4 路编码器、MCU 时钟、俯仰/横滚/偏航角速度'],
                 ['会话', '由 ESP32 开机随机生成，只能从状态帧得知；换会话即保持锁定'],
                 ['看门狗', '250 ms 无新鲜速度帧 → 锁停；晚到的帧不能恢复'],
                 ['清锁与启动', '树莓派可请求清锁（急停已释放、一切正常、全零指令新鲜）；启动只能按车上按钮'],
                 ['超声', '8 路（后 4、左 2、右 2）；只检查已安装的路数；任一路 ≤ 0.5 m 或无效/过期 → 锁停；≤ 0.8 m 限速 80 mm/s'],
                 ['倾斜', '俯仰或横滚 > 10°、IMU 无效或过期 → 锁停；树莓派 4° 限速、7° 锁停'],
                 ['碰撞开关', '任一触发 → 锁停'],
                 ['急停', '硬件：失电释放的直流继电器直接切断四台电机动力；软件只读状态']], [1.4, 5.0], bold_first=True)
    st += P('所有恢复都需要人工：故障解除后仍锁定，须清锁 → 布防 → 按车上启动按钮。Python、C++、Kotlin 三份实现对同一组黄金向量逐字节一致。')

    # ------------------------------------------------------------------ 7
    st += H1('7  固件与 ESP32-S3 引脚')
    st += table([['用途', '引脚', '说明'],
                 ['电机 PWM（BTS7960 RPWM/LPWM）×8', 'GPIO 4–7、15–18', 'LEDC 20 kHz，8 路刚好用满'],
                 ['编码器 A/B ×4', 'GPIO 8–14、21', 'PCNT 硬件计数；5 V 编码器需分压到 3.3 V'],
                 ['超声回波 ×8', 'GPIO 38–42、47、48、44', '定时捕获；Echo 5 V 必须分压；部分开发板 GPIO38/48 接板载彩灯，作输入无害'],
                 ['I²C（IMU、扩展板）', 'GPIO 1 / 2', '4.7 kΩ 上拉'],
                 ['超声触发 ×4（成对）、急停状态、启动按钮、驱动故障、驱动使能', 'MCP23017', '低速信号；驱动使能接四个 BTS7960 的 EN'],
                 ['不要用', 'GPIO 0、3、45、46；19/20；26–37；43', '开机脚；USB；Flash/PSRAM；43 开机输出启动日志'],
                 ['激光雷达', '不接 ESP32', 'LD19 经 USB 转接板接树莓派（/dev/ld19）'],
                 ['连树莓派', '原生 USB（CDC）', '树莓派上为 /dev/ttyACM*，udev 固定为 /dev/esp32']], [2.6, 1.6, 2.2], bold_first=True)
    st += B(['已完成（无需硬件）：安全核、协议、滑移转向逆解、四轮 PI、超声成对调度（只触发已装的）、倾斜锁停、清锁/按钮启动；32 组原生测试。',
             '待接线（N7）：PCNT、PWM、超声定时捕获、ICM-42688-P 读取与姿态解算、MCP23017、按钮消抖。电机输出在台架测试开始前保持编译期禁用。'])

    # ------------------------------------------------------------------ 8
    st += H1('8  Nav2 配置要点')
    st += table([['组件', '设置'],
                 ['控制器', 'Regulated Pure Pursuit：0.08 m/s、原地转向 0.25 rad/s、不倒车；比 MPPI 轻，适合树莓派'],
                 ['速度平滑', '±0.10 m/s、±0.30 rad/s，加速度受限'],
                 ['碰撞监控', '激光雷达 + 8 路超声：外廓外 0.55 m 内停车、0.85 m 内降速到 70%（下位机 0.5 m 才锁停，树莓派先停）；任一数据源无效或过期即停车'],
                 ['代价地图', '激光雷达障碍层 + 超声层 + 膨胀 0.6 m；全局为滚动窗口，建图后可加静态层'],
                 ['建图', 'slam_toolbox 在线异步建图，5 cm 分辨率；由生命周期管理器自动激活'],
                 ['EKF', '里程计 vx、vy（=0）、ωz；IMU ωz'],
                 ['桥接与下位机', '再次按外廓限速缩放；0.3 s 无指令归零；250 ms 看门狗']], [1.4, 5.0], bold_first=True)

    # ------------------------------------------------------------------ 9
    st += H1('9  当前进度与验证证据')
    st += table([['项目', '结果'],
                 ['仿真环境', 'WSL2 发行版 robotnav-ros：Ubuntu 24.04.5、ROS 2 Jazzy、Nav2 1.3.13、Gazebo 8.15'],
                 ['仿真验收（7 项，带激光雷达）', '传感器（含 /scan）有数据；遥控 3 s 走 0.22 m；松手归零无滑行；锁停时纹丝不动；Nav2 到达 1.3 m 外目标误差 0.10 m（22 s）；前方无超声，靠激光雷达在方块前 0.57 m 停车；实际外廓速度 ≤ 0.100 m/s'],
                 ['建图冒烟测试', 'slam_toolbox：原地转一圈再前进 0.8 m，得到 256 × 244 格（5 cm）地图，墙与方块清晰；整体约 5° 偏转，实地测试时整定参数'],
                 ['ROS 2 单元测试', '15 项：协议与里程计 10 项 + LD19 5 项（CRC、跨 0° 回绕、断流重同步、扫描方向、丢包/转速/间隔/屏蔽）'],
                 ['固件原生测试', '32 组（g++ 16.2，C++11，-Werror）'],
                 ['调试中修正', 'Jazzy Nav2 默认非时间戳消息 → 全链路带时间戳；仿真驱动保持最后指令 → 适配节点模拟桥接超时；超声无回波发“无穷远”被判无效 → 改发最大量程；Gazebo 传感器默认坐标系名不在 TF 中 → 显式指定；slam_toolbox 是生命周期节点 → 自动激活；LD19 起始时间为 0 时被误判 → 修正'],
                 ['版本管理', 'robot-nav 已建本地 git 仓库，每项改动单独提交']], [1.4, 5.0], bold_first=True)

    # ------------------------------------------------------------------ 10
    st += H1('10  下一步')
    st += H2('10.1  N5 操作网关与手机网页')
    st += figure(ns.gateway_diagram(), '图 10-1  操作网关')
    st += B(['沿用现有网页规则：单一控制者、手机 0.5 s 租约、页面切后台即交还并锁停、锁停任何人都能按。',
             '手机通过 HTTP 访问网关，不直接接入 ROS；网页摇杆只有前后和原地转。',
             '清锁、准备启动在网页上做，最后一步必须按车上启动按钮；地图点选目标交给 Nav2。',
             '语音助手原有的三个 MCP 工具（查询、提案、请求停止）改连网关。'])
    st += H2('10.2  N6 树莓派重装与部署')
    st += table([['步骤', '内容', '谁'],
                 ['1', '整卡备份现有 SD 卡', '你'],
                 ['2', 'Raspberry Pi Imager 烧录 Ubuntu Server 24.04 64 位；在工具里填主机名、用户、SSH 公钥、Wi-Fi', '你'],
                 ['3', 'setup_jazzy.sh --no-sim；复制工作区并编译', '我'],
                 ['4', 'udev（/dev/esp32）、systemd 开机自启、rosbag2 滚动录包', '我'],
                 ['5', '验收：断电重启自起；拔插 USB 重连且保持锁定；手机能登录', '我 + 你']], [0.5, 4.8, 1.1], bold_first=True)
    st += H2('10.3  N7 固件硬件驱动 · N8 测试 · N9 文档')
    st += P('引脚按第 7 章；接线完成后逐项实现驱动并在台架上核对。测试分三段（第 11 章）。文档：接线表、操作卡、阶段验收报告。')
    st += figure(ns.roadmap(), '图 10-2  排期（N7、N8 取决于到货与接线）')

    # ------------------------------------------------------------------ 11
    st += H1('11  测试与验收')
    st += table([['#', '测试', '通过标准'],
                 ['B1', '车轮悬空：单轮方向、编码器正反转、四轮同步', '方向与界面一致；左右同侧轮速差 < 10%'],
                 ['B2', '急停切断动力', '电机立即失电，下位机锁定且软件不能恢复'],
                 ['B3', '拔 USB / ESP32 重启', '250 ms 内停止；重连后保持锁定，须人工清锁和按钮启动'],
                 ['B4', '超声停车', '0.8 m 降速、0.5 m 锁停；记录实测距离'],
                 ['B5', '倾斜', '人为倾斜 > 10° 锁停'],
                 ['C1', '平地直行 3 m', '偏差可接受；rosbag 记录'],
                 ['C2', '原地转 + 30 s 连续原地转', '温升可接受；有效轮距标定完成'],
                 ['C3', '带电池短时运行', '无过热、无异常锁停'],
                 ['C4', 'Nav2 短距离点到点（2–3 m）', '到达误差 < 0.15 m'],
                 ['C5', '碰撞监控实测（前方靠激光雷达）', '在障碍前 ≥ 0.5 m 停车'],
                 ['C6', '激光雷达方向核对、室内建图一次', '左侧物体出现在地图左侧；地图无明显偏转与重影'],
                 ['B6', '前保险杠碰撞开关', '触发即锁停']], [0.4, 3.3, 2.7], bold_first=True)
    st += P('任何一项失败：不装高位屏、不接云端自动移动（验证方案原则）。每项保留 rosbag 和结论。')

    # ------------------------------------------------------------------ 12
    st += H1('12  风险与待定事项')
    st += table([['事项', '状态 / 处理'],
                 ['前方只靠激光雷达', '下位机看不到前方：必须装前保险杠碰撞开关；树莓派失效时靠 250 ms 看门狗停车'],
                 ['激光雷达在室外', '强光下点会变少、测距变短；操场实测'],
                 ['建图偏转约 5°（仿真）', '实地测试时整定 slam_toolbox 参数、降低原地转速'],
                 ['操场地面（草地、塑胶、砖）', '影响打滑与转向电流；实地测试 C2 时记录'],
                 ['四驱原地转向电流', '实测后定保险与驱动散热'],
                 ['超声在室外（风、雨）', '实地测试时记录误报率'],
                 ['预算上限约 1570 元，预留 137 元', '按验证方案原则使用；超支前先确认'],
                 ['树莓派重装', '你先整卡备份；密钥与 Wi-Fi 密码由你填写'],
                 ['以后的项目（另立预算）', 'RTK（操场定位）、后置激光雷达（如需要）、高屏、语音、跟随']], [2.0, 4.4], bold_first=True)

    # ------------------------------------------------------------------ 13
    st += H1('附录  已有代码去留')
    st += table([['模块', '去留'],
                 ['ESP32 固件（协议 v2、安全核、四驱、超声调度、倾斜）', '使用'],
                 ['ROS 2 包：yachiyo_base / description / bringup', '使用（新）'],
                 ['Kotlin 规划、跟踪、定位、仿真', '退役（Nav2 与 Gazebo 取代），代码与测试保留作对照'],
                 ['Kotlin NavAuthority（租约、配对、锁停）', '规则迁到 operator_gateway（Python）'],
                 ['手机网页、只读状态页', '复用，改连网关'],
                 ['LD19 解析', 'Python 版用于 ROS 驱动；Kotlin 版保留作对照'],
                 ['麦轮、全向规划、RTK、胸牌跟随', '保留，关闭；以后另立预算再启用'],
                 ['语音（VTuber/DeepSeek/千问规划）', '搁置'],
                 ['Node 旧版仿真服务', '归档']], [3.6, 2.8], bold_first=True)
    return st


def main():
    parser = argparse.ArgumentParser(description='Build the consolidated plan v8 PDF.')
    parser.add_argument('--output', type=Path, default=ROOT / 'docs' / '移动版八千代-整合规划-v8.pdf')
    args = parser.parse_args()
    base.register_fonts(); base.build_styles()
    PlanDoc(str(args.output)).multiBuild(content())
    print(str(args.output).encode('ascii', 'backslashreplace').decode())


if __name__ == '__main__':
    main()
