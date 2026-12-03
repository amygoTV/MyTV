#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把抽帧结果做成带编号标签的对照表，供逐格判定台标。"""
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FR = ROOT / '_weekly_frames'
OUT = ROOT / '_weekly_sheet'
OUT.mkdir(exist_ok=True)
index = json.loads((ROOT / 'scripts/_weekly_frame_index.json').read_text('utf-8'))
alive = json.loads((ROOT / 'scripts/_weekly_cand_alive.json').read_text('utf-8'))
urlmap = {(r['name'], r['url']): r['ttfb_ms'] for r in alive}

try:
    font = ImageFont.truetype(r'C:\Windows\Fonts\msyh.ttc', 16)
except Exception:
    font = ImageFont.load_default()

CW, CH = 480, 300
COLS = 4
for name, urls in index.items():
    cells = []
    for i, u in enumerate(urls, 1):
        p = FR / name.replace('/', '_') / ('%02d.jpg' % i)
        if not (p.exists() and p.stat().st_size > 1500):
            continue
        cells.append((i, u, p))
    if not cells:
        continue
    rows = (len(cells) + COLS - 1) // COLS
    sheet = Image.new('RGB', (COLS * CW, rows * CH), (20, 20, 20))
    d = ImageDraw.Draw(sheet)
    for k, (i, u, p) in enumerate(cells):
        x, y = (k % COLS) * CW, (k // COLS) * CH
        try:
            im = Image.open(p).convert('RGB').resize((CW, 270))
            sheet.paste(im, (x, y + 30))
        except Exception:
            pass
        d.text((x + 5, y + 5), '#%d  %s' % (i, u[:58]), fill=(255, 255, 0), font=font)
    out = OUT / (name.replace('/', '_') + '.jpg')
    sheet.save(out, quality=88)
    print('%-10s %d cells -> %s' % (name, len(cells), out.name))
