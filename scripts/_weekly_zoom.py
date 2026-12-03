#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""放大指定抽帧的左上角/右上角台标区域。"""
import sys
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
FR = ROOT / '_weekly_frames'
OUT = ROOT / '_weekly_zoom'
OUT.mkdir(exist_ok=True)

# 参数: 频道 #编号  频道 #编号 ...
args = sys.argv[1:]
cells = []
for i in range(0, len(args) - 1, 2):
    name, num = args[i], args[i + 1]
    p = FR / name.replace('/', '_') / ('%02d.jpg' % int(num))
    if not p.exists():
        print('MISSING', p)
        continue
    im = Image.open(p).convert('RGB')
    w, h = im.size
    # 左上 45% 宽 x 40% 高，放大 3 倍
    crop = im.crop((0, 0, int(w * .55), int(h * .45))).resize(
        (int(w * .55) * 3, int(h * .45) * 3))
    cells.append((name, num, crop))

if not cells:
    sys.exit(0)
W = max(c[2].width for c in cells)
H = sum(c[2].height + 26 for c in cells)
sheet = Image.new('RGB', (W, H), (18, 18, 18))
from PIL import ImageDraw, ImageFont
try:
    font = ImageFont.truetype(r'C:\Windows\Fonts\msyh.ttc', 20)
except Exception:
    font = ImageFont.load_default()
d = ImageDraw.Draw(sheet)
y = 0
for name, num, crop in cells:
    d.text((4, y + 2), '%s #%s' % (name, num), fill=(255, 255, 0), font=font)
    y += 26
    sheet.paste(crop, (0, y))
    y += crop.height
out = OUT / ('zoom_' + '_'.join(x.replace('/', '_') for x in args[::2][:4]) + '.jpg')
sheet.save(out, quality=92)
print(out)
