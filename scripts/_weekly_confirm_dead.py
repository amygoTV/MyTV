#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""二次复核不可达源：多轮不同 UA + ffmpeg 兜底，避免瞬时抖动误删。"""
import concurrent.futures, json, subprocess, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = ['okHttp/Mursor-1.4.0.0', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)', 'Lavf/58.12.100']
FFMPEG = r'C:\Users\1\AppData\Local\FluxDown\bin\ffmpeg.exe'


def http_ok(url):
    for ua in UA:
        try:
            req = urllib.request.Request(url, headers={
                'User-Agent': ua, 'Accept': '*/*', 'Range': 'bytes=0-4095'})
            with urllib.request.urlopen(req, timeout=10) as r:
                if r.read(4096):
                    return True
        except Exception:
            pass
    return False


def ff_ok(url):
    try:
        r = subprocess.run([FFMPEG, '-v', 'error', '-rw_timeout', '9000000',
                            '-i', url, '-frames:v', '1', '-f', 'null', '-'],
                           capture_output=True, timeout=15)
        return r.returncode == 0
    except Exception:
        return False


def check(url):
    if http_ok(url):
        return url, True, 'http'
    if ff_ok(url):
        return url, True, 'ffmpeg'
    return url, False, ''


def main():
    urls = [l.strip() for l in (ROOT / 'scripts/_weekly_urls.txt').read_text('utf-8').splitlines() if l.strip()]
    alive = json.loads((ROOT / 'scripts/_weekly_speed_fresh.json').read_text('utf-8'))
    # v1.8.56 锁定源保护：人工抽帧核验源永不进判死清单。
    # 踩坑：v1.8.55 门禁加在 patch_plan，但若判死清单源头就把锁定源写进去，
    # patch_plan 预检会命中锁定源→直接终止整个巡检。保护必须前移到源头。
    lock_file = ROOT / 'scripts/locked_sources.json'
    locked_urls = set()
    if lock_file.exists():
        for _urls in json.loads(lock_file.read_text('utf-8')).get('channels', {}).values():
            locked_urls.update(_urls)
    dead = [u for u in urls if u not in alive and u not in locked_urls]
    print('首轮不可达 %d 条（锁定源 %d 条已豁免判死），二次复核...' % (len(dead), len(locked_urls)), flush=True)
    final_dead, rescued = [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        for u, ok, how in ex.map(check, dead):
            (rescued if ok else final_dead).append((u, how) if ok else u)
    print('复核后仍不可达 %d / 救回 %d' % (len(final_dead), len(rescued)), flush=True)
    for u, how in rescued:
        print('  RESCUE [%s] %s' % (how, u[:90]))
    (ROOT / 'scripts/_weekly_dead_confirmed.txt').write_text(
        '\n'.join(final_dead), encoding='utf-8')
    # 把救回的并入 alive
    if rescued:
        for u, _ in rescued:
            alive[u] = {'ttfb_ms': 3000}
        (ROOT / 'scripts/_weekly_speed_fresh.json').write_text(
            json.dumps(alive, ensure_ascii=False, indent=1, sort_keys=True), encoding='utf-8')


if __name__ == '__main__':
    main()
