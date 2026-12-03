#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""为星空卫视 / Channel-V 搜索可用替代源（放宽名称匹配 + 多轮探测）。"""
import concurrent.futures, json, re, subprocess, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = 'okHttp/Mursor-1.4.0.0'
FFMPEG = r'C:\Users\1\AppData\Local\FluxDown\bin\ffmpeg.exe'
rows = json.loads((ROOT / 'scripts/_weekly_pool_rows.json').read_text('utf-8'))

KEYS = {
    '星空卫视': ['星空卫视', '星空', 'STAR SAT', 'STAR Chinese'],
    'Channel-V': ['Channel-V', 'Channel V', 'CHANNELV', 'CHV', '频道V'],
}


def http_ok(u):
    try:
        r = urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': UA, 'Range': 'bytes=0-4095'}), timeout=10)
        return bool(r.read(4096))
    except Exception:
        return False


def ff_ok(u):
    try:
        r = subprocess.run([FFMPEG, '-v', 'error', '-rw_timeout', '9000000', '-i', u,
                            '-frames:v', '1', '-f', 'null', '-'], capture_output=True, timeout=15)
        return r.returncode == 0
    except Exception:
        return False


def main():
    task = []
    for name, keys in KEYS.items():
        for r in rows:
            n = r['name']
            if not any(k.upper() in n.upper() for k in keys):
                continue
            u = r['url'].split('#', 1)[0]
            if u.startswith(('http://', 'https://')) and not u.startswith('http://['):
                task.append((name, u, n))
    uniq = list(dict.fromkeys(task))
    print('候选 %d 条' % len(uniq), flush=True)
    ok = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        for (name, u, n), a, b in zip(uniq, ex.map(lambda t: http_ok(t[1]), uniq),
                                     ex.map(lambda t: ff_ok(t[1]), uniq)):
            if a or b:
                ok.append({'name': name, 'src_name': n, 'url': u, 'http': a, 'ffmpeg': b})
    print('可播 %d' % len(ok), flush=True)
    for r in ok:
        print('  %-10s %-18s %s' % (r['name'], r['src_name'][:18], r['url'][:90]))
    (ROOT / 'scripts/_weekly_rescue.json').write_text(json.dumps(ok, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
