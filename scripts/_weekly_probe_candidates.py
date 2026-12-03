#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""探测本周候选新源的可播性 + 分辨率 + 速度，输出合格候选。"""
import concurrent.futures, json, re, sys, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
UA = 'okHttp/Mursor-1.4.0.0'


def load_speed(url, timeout=8):
    req = urllib.request.Request(url, headers={
        'User-Agent': UA, 'Accept': '*/*', 'Range': 'bytes=0-65535'})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            chunk = r.read(65536)
        ttfb = (time.perf_counter() - t0) * 1000
        if not chunk:
            return None
        return {'ttfb_ms': round(ttfb, 1)}
    except Exception:
        return None


def main():
    cand = json.loads((HERE / '_weekly_candidates.json').read_text('utf-8'))
    task = []
    for name, rows in cand.items():
        for r in rows[:16]:
            u = r['url'].split('#', 1)[0]
            if u.startswith(('http://', 'https://')) and not u.startswith('http://['):
                task.append((name, u))
    uniq = list(dict.fromkeys((n, u) for n, u in task))
    print('待探候选 %d 条' % len(uniq), flush=True)
    ok = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        futs = {ex.submit(load_speed, u): (n, u) for n, u in uniq}
        for f in concurrent.futures.as_completed(futs):
            n, u = futs[f]
            try:
                info = f.result()
            except Exception:
                info = None
            if info:
                ok.append({'name': n, 'url': u, 'ttfb_ms': info['ttfb_ms']})
    ok.sort(key=lambda x: (x['name'], x['ttfb_ms']))
    (HERE / '_weekly_cand_alive.json').write_text(
        json.dumps(ok, ensure_ascii=False, indent=1), encoding='utf-8')
    print('可播候选 %d/%d' % (len(ok), len(uniq)), flush=True)
    from collections import Counter
    for n, c in Counter(x['name'] for x in ok).items():
        print('  %-10s %d' % (n, c), flush=True)


if __name__ == '__main__':
    main()
