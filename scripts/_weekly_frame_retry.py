#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对抽帧失败的候选重试（换 -ss / 加 headers / 更长超时）。"""
import concurrent.futures, json, subprocess
from pathlib import Path

FFMPEG = r'C:\Users\1\AppData\Local\FluxDown\bin\ffmpeg.exe'
ROOT = Path(__file__).resolve().parent.parent
FR = ROOT / '_weekly_frames'
index = json.loads((ROOT / 'scripts/_weekly_frame_index.json').read_text('utf-8'))


def grab(task):
    name, i, url = task
    d = FR / name.replace('/', '_')
    d.mkdir(exist_ok=True, parents=True)
    out = d / ('%02d.jpg' % i)
    if out.exists() and out.stat().st_size > 1500:
        return name, i, True
    for ss in ('5', '2', '18'):
        cmd = [FFMPEG, '-y', '-ss', ss, '-i', url, '-frames:v', '1',
               '-vf', 'scale=480:270', '-q:v', '3', str(out)]
        try:
            subprocess.run(cmd, capture_output=True, timeout=40)
        except Exception:
            pass
        if out.exists() and out.stat().st_size > 1500:
            return name, i, True
    return name, i, False


def main():
    tasks = []
    for name, urls in index.items():
        for i, u in enumerate(urls, 1):
            p = FR / name.replace('/', '_') / ('%02d.jpg' % i)
            if not (p.exists() and p.stat().st_size > 1500):
                tasks.append((name, i, u))
    print('重试抽帧 %d 条' % len(tasks), flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        res = list(ex.map(grab, tasks))
    ok = [t for t in res if t[2]]
    print('新增成功 %d/%d' % (len(ok), len(tasks)), flush=True)
    for n, i, _ in ok:
        print('  %s #%d' % (n, i))


if __name__ == '__main__':
    main()
