import argparse
from datetime import datetime
from html import escape
from pathlib import Path
import re

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether


ROOT = Path(__file__).resolve().parents[1]


def inline(text):
    text = re.sub(r"\[([^\]]+)\]\((?:<)?[^)]+\)", r"\1", text)
    text = escape(text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"`([^`]+)`", r'<font color="#245873">\1</font>', text)
    return text


def make_styles(font):
    styles = getSampleStyleSheet()
    for name in ('Normal', 'BodyText', 'Heading1', 'Heading2', 'Heading3', 'Title'):
        styles[name].fontName = font
        styles[name].wordWrap = 'CJK'
        styles[name].textColor = colors.HexColor('#203746')
    styles['Title'].fontSize = 25
    styles['Title'].leading = 36
    styles['Heading1'].fontSize = 18
    styles['Heading1'].leading = 27
    styles['Heading1'].spaceBefore = 16
    styles['Heading1'].spaceAfter = 10
    styles['Heading2'].fontSize = 14
    styles['Heading2'].leading = 22
    styles['Heading2'].spaceBefore = 12
    styles['Heading2'].spaceAfter = 6
    styles['Heading3'].fontSize = 11
    styles['Heading3'].leading = 18
    styles['Normal'].fontSize = 9.5
    styles['Normal'].leading = 16
    styles['Normal'].spaceAfter = 6
    styles.add(ParagraphStyle('Cell', fontName=font, fontSize=8, leading=12, wordWrap='CJK', textColor=colors.HexColor('#203746')))
    styles.add(ParagraphStyle('CodeBlock', fontName=font, fontSize=8, leading=12, wordWrap='CJK', backColor=colors.HexColor('#eef3f7'), borderPadding=7, spaceBefore=4, spaceAfter=7))
    styles.add(ParagraphStyle('Callout', parent=styles['Normal'], backColor=colors.HexColor('#eef3f7'), borderPadding=8, leftIndent=9, rightIndent=9, spaceBefore=5, spaceAfter=10))
    styles.add(ParagraphStyle('SmallNote', parent=styles['Normal'], fontSize=8, leading=13, textColor=colors.HexColor('#526a78')))
    return styles


def markdown_blocks(text, styles):
    lines = text.splitlines()
    blocks = []
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        if not line:
            index += 1
            continue
        if line.startswith('```'):
            index += 1
            code = []
            while index < len(lines) and not lines[index].strip().startswith('```'):
                code.append(lines[index])
                index += 1
            # Separate paragraphs allow long shell examples to wrap across pages.
            for value in code:
                blocks.append(Paragraph(escape(value).replace(' ', '&#160;') or '&#160;', styles['CodeBlock']))
            index += 1
            continue
        if line.startswith('|'):
            rows = []
            while index < len(lines) and lines[index].strip().startswith('|'):
                cells = [cell.strip() for cell in lines[index].strip().strip('|').split('|')]
                if not all(re.fullmatch(r':?-+:?', cell.replace(' ', '')) for cell in cells):
                    rows.append(cells)
                index += 1
            count = max(map(len, rows), default=0)
            if count:
                table_rows = [[Paragraph(inline(cell), styles['Cell']) for cell in row + [''] * (count - len(row))] for row in rows]
                table = Table(table_rows, colWidths=[170 * mm / count] * count, repeatRows=1, hAlign='LEFT')
                table.setStyle(TableStyle([
                    ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#dce8ef')),
                    ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f4f7f9')]),
                    ('VALIGN', (0, 0), (-1, -1), 'TOP'),
                    ('LEFTPADDING', (0, 0), (-1, -1), 6),
                    ('RIGHTPADDING', (0, 0), (-1, -1), 6),
                    ('TOPPADDING', (0, 0), (-1, -1), 6),
                    ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
                    ('LINEBELOW', (0, 0), (-1, 0), 0.5, colors.HexColor('#91adbe')),
                ]))
                blocks.extend([table, Spacer(1, 9)])
            continue
        heading = re.match(r'^(#{1,4})\s+(.*)', line)
        if heading:
            level = min(len(heading.group(1)), 3)
            blocks.append(Paragraph(inline(heading.group(2)), styles[f'Heading{level}']))
        elif line.startswith('>'):
            blocks.append(Paragraph(inline(line.lstrip('> ')), styles['Callout']))
        elif line == '---':
            blocks.append(Spacer(1, 8))
        else:
            line = re.sub(r'^- \[ \] ', '待验证：', line)
            line = re.sub(r'^- \[x\] ', '已记录：', line, flags=re.IGNORECASE)
            line = re.sub(r'^- ', '- ', line)
            blocks.append(Paragraph(inline(line), styles['Normal']))
        index += 1
    return blocks


def main():
    parser = argparse.ArgumentParser(description='Build Chinese project PDF from reviewed Markdown guides.')
    parser.add_argument('--font', type=Path, default=Path('C:/Windows/Fonts/simhei.ttf'))
    parser.add_argument('--output', type=Path, default=ROOT / 'docs' / 'Robot-Nav-说明与使用指南.pdf')
    parser.add_argument('--sources', nargs='+', default=['docs/user-guide.md', 'docs/verification.md', 'docs/hardware.md', 'docs/open-source.md'])
    parser.add_argument('--title', default='软件原型说明与使用指南')
    parser.add_argument('--hardware', default='香橙派 5 Plus / 官方 Android 12 / ESP32')
    args = parser.parse_args()
    if not args.font.is_file():
        parser.error('Provide an existing licensed Chinese TrueType font with --font.')
    pdfmetrics.registerFont(TTFont('RobotChinese', str(args.font)))
    pdfmetrics.registerFontFamily('RobotChinese', normal='RobotChinese', bold='RobotChinese', italic='RobotChinese', boldItalic='RobotChinese')
    styles = make_styles('RobotChinese')
    story = [Spacer(1, 24 * mm), Paragraph('Robot Nav', styles['Title']), Paragraph('带屏导航验证车', styles['Title']), Paragraph(escape(args.title), styles['Heading1']), Spacer(1, 12 * mm), Paragraph(escape(args.hardware), styles['Normal']), Paragraph('网页可配置 · 离线寻路仿真 · 异常锁停', styles['Normal']), Spacer(1, 10 * mm), Paragraph('本交付为软件验证原型。仿真通过、编译通过、界面可操作均不等于实体车安全验收。未完成标定、供电、急停与满载停车测试前，不允许启用真实动力。', styles['Callout']), Paragraph(f'生成时间：{datetime.now().astimezone().isoformat(timespec="minutes")}', styles['SmallNote']), PageBreak()]
    for position, source in enumerate(args.sources):
        location = ROOT / source
        if not location.is_file():
            parser.error(f'Missing reviewed source: {source}')
        if position:
            story.append(PageBreak())
        story.extend(markdown_blocks(location.read_text(encoding='utf-8-sig'), styles))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    document = SimpleDocTemplate(str(args.output), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=20 * mm, bottomMargin=19 * mm, title=f'Robot Nav {args.title}', author='Robot Nav 项目', pageCompression=1)

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont('RobotChinese', 8)
        canvas.setFillColor(colors.HexColor('#526a78'))
        canvas.drawString(20 * mm, 11 * mm, 'Robot Nav | 仅软件原型，实体安全待独立验收')
        canvas.drawRightString(190 * mm, 11 * mm, str(doc.page))
        canvas.restoreState()

    document.build(story, onFirstPage=footer, onLaterPages=footer)
    print(args.output)


if __name__ == '__main__':
    main()
