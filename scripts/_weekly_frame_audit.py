#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每周巡检抽帧核验：对候选新源 ffmpeg -ss 10 抓帧，hstack 拼图放大台标。

用法：python scripts/_weekly_frame_audit.py
产出：_weekly_frames/<频道>/NN.jpg + _weekly_grids/<频道>.jpg + index.json
"""
import concurrent.futures, json, subprocess, sys
from pathlib import Path

FFMPEG = r'C:\Users\1\AppData\Local\FluxDown\bin\ffmpeg.exe'
ROOT = Path(__file__).resolve().parent.parent
FR = ROOT / '_weekly_frames'
GR = ROOT / '_weekly_grids'
FR.mkdir(exist_ok=True)
GR.mkdir(exist_ok=True)


def grab(task):
    name, idx, url = task
    d = FR / name.replace('/', '_')
    d.mkdir(exist_ok=True, parents=True)
    out = d / ('%02d.jpg' % idx)
    cmd = [FFMPEG, '-y', '-ss', '10', '-i', url, '-frames:v', '1',
           '-vf', 'scale=480:270', '-q:v', '3', str(out)]
    try:
        subprocess.run(cmd, capture_output=True, timeout=35)
    except Exception:
        pass
    ok = out.exists() and out.stat().st_size > 1500
    return name, idx, url, ok


def main():
    alive = json.loads((ROOT / 'scripts/_weekly_cand_alive.json').read_text('utf-8'))
    by = {}
    for r in alive:
        by.setdefault(r['name'], []).append(r['url'])
    # 去重 + 每个频道最多 8 条（抽帧耗时）
    tasks = []
    index = {}
    for name, urls in by.items():
        seen = set()
        uniq = []
        for u in urls:
            if u in seen:
                continue
            seen.add(u)
            uniq.append(u)
        uniq = uniq[:8]
        index[name] = uniq
        for i, u in enumerate(uniq, 1):
            tasks.append((name, i, u))
    print('待抽帧 %d 条 / %d 频道' % (len(tasks), len(index)), flush=True)
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for r in ex.map(grab, tasks):
            results.append(r)
    good = [(n, i, u) for n, i, u, ok in results if ok]
    print('抽帧成功 %d/%d' % (len(good), len(tasks)), flush=True)
    (ROOT / 'scripts/_weekly_frame_index.json').write_text(
        json.dumps(index, ensure_ascii=False, indent=1), encoding='utf-8')

    # 每个频道拼成 4 列网格（放大台标区域）
    for name, urls in index.items():
        imgs = []
        for i, u in enumerate(urls, 1):
            p = FR / name.replace('/', '_') / ('%02d.jpg' % i)
            if p.exists() and p.stat().st_size > 1500:
                imgs.append(p)
        if not imgs:
            continue
        # 用 ffmpeg hstack 拼图：每 4 张一行
        streams = []
        filters = []
        for i, p in enumerate(imgs):
            streams += ['-i', str(p)]
            filters.append('[%d:v]scale=480:270,drawtext=text=%d:fontcolor=yellow:fontsize=28:x=6:y=6[v%d]' % (i, i + 1, i))
        n = len(imgs)
        if n == 1:
            fc = '[0:v]null[v]'
        else:
            fc = ';'.join(filters) + ';' + ''.join('[v%d]' % i for i in range(n)) + 'hstack=inputs=%d[v]' % n
        out = GR / (name.replace('/', '_') + '.jpg')
        cmd = [FFMPEG, '-y'] + streams + ['-filter_complex', fc, '-map', '[v]',
               '-frames:v', '1', '-q:v', '2', str(out)]
        try:
            subprocess.run(cmd, capture_output=True, timeout=60)
        except Exception as e:
            print('grid fail', name, str(e)[:50], flush=True)
    print('拼图输出:', GR, flush=True)


if __name__ == '__main__':
    main()
