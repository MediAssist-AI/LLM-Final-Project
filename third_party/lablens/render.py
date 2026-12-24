"""LabLens evals/render.py, adapted for the MediAssist synthetic fixture.

Copyright (c) 2026 Runze Yang. MIT License; see accompanying LICENSE.
Fixed patient metadata, synthetic notice, aligned columns and shared table
renderer replace the original random header and space-padded text layout.
"""
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

_FONT_CANDIDATES = [
    r'C:\Windows\Fonts\msyh.ttc',
    r'C:\Windows\Fonts\simhei.ttf',
    r'C:\Windows\Fonts\simsun.ttc',
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc',
    '/System/Library/Fonts/PingFang.ttc',
]
NOTICE = '本报告为合成数据，非真实患者记录，仅供系统演示'


def available_font():
    for f in _FONT_CANDIDATES:
        if Path(f).is_file():
            return f
    raise RuntimeError('生成示例图片需要中文字体，请安装微软雅黑或 Noto Sans CJK。')


def sheet(width, height, background='white'):
    img = Image.new('RGB', (width, height), background)
    draw = ImageDraw.Draw(img)
    font_path = available_font()
    fonts = {}

    def text(x, y, value, size=26, fill='#16282F', anchor='lm', bold=False):
        if size not in fonts:
            fonts[size] = ImageFont.truetype(font_path, size)
        draw.text((x, y), str(value), fill=fill, font=fonts[size], anchor=anchor, stroke_width=int(bold))

    draw.rectangle((0, 0, width, 62), fill='#FFF2E9')
    text(width // 2, 31, NOTICE, 24, '#943C1E', 'mm')
    return img, draw, text


def _scan(img, seed):
    # 轻微添加扫描件质感（噪声），让视觉模型面对的不是完美排版
    width, height = img.size
    rng = random.Random(seed)
    pixels = img.load()
    for _ in range(int(width * height * 0.004)):
        x, yy = rng.randrange(width), rng.randrange(height)
        r, g, b = pixels[x, yy]
        delta = rng.randint(-22, 8)
        pixels[x, yy] = (max(0, min(255, r + delta)), max(0, min(255, g + delta)), max(0, min(255, b + delta)))


def render_image(case, patient, report_type, specimen, summary=(), seed=602):
    """Render the same item columns on reports and discharge documentation."""
    fields, items = case['fields'], case['observations']
    day = case['date']
    top = 370 + 64 * len(summary)
    bottom = top + 60 * (len(items) + 1)
    img, draw, text = sheet(1280, bottom + 127)
    text(640, 109, fields['institution'], 30, anchor='mm')
    text(640, 170, '出 院 小 结' if summary else '检 验 报 告 单', 42, anchor='mm', bold=True)
    draw.line((50, 214, 1230, 214), fill='#283B46', width=3)
    text(60, 252, patient)
    text(965, 252, '科室：' + fields['department'])
    text(60, 306, '检查项目：' + report_type)
    text(535, 306, '标本：' + specimen)
    text(865, 306, ('出院日期：' if summary else '采样日期：') + day)
    for i, (label, value) in enumerate(summary):
        y = 378 + 64 * i
        text(60, y, label, bold=True)
        text(236, y, value)

    draw.rectangle((50, top, 1230, top + 60), fill='#E9EEF1')
    for x, label in zip((65, 450, 610, 910, 1140), ('项目名称', '结果', '单位', '参考区间', '提示')):
        text(x, top + 30, label, bold=True)
    for i, item in enumerate(items):
        y = top + 90 + 60 * i
        text(65, y, item['name'])
        text(450, y, item['value'], bold=True)
        text(610, y, item['unit'])
        text(910, y, item['ref_text'])
        text(1155, y, item['flag'], bold=True)
        draw.line((50, y + 30, 1230, y + 30), fill='#BCC6CB')
    draw.line((50, bottom, 1230, bottom), fill='#283B46', width=3)
    text(60, bottom + 38, f'报告时间：{day}         检验者：***         审核者：***', 23)
    text(60, bottom + 86, 'H：偏高     L：偏低     N：区间内', 22)
    text(880, bottom + 86, '记录来源：' + fields['source'], 22)
    _scan(img, seed)
    return img
