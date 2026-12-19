#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把本周抽帧结论写入 audited_clean.json + ad_blacklist.txt（字节级、保格式）。"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AC = ROOT / 'scripts/audited_clean.json'
BL = ROOT / 'scripts/ad_blacklist.txt'

# 抽帧台标确认为本频道的干净源（本周新增/复核）
CLEAN = {
    'TVBS欢乐台': [
        'https://cdn.metvbox.stream/v2/live/hv5gxvmgu90u/b490f5a4578e0e98/477042.m3u8',
        'https://cdn.metvbox.stream/v2/live/hv5gxvmgu90u/b490f5a4578e0e98/477068.m3u8',
        'https://hrtv.118138.xyz/hr/VFZCUw.m3u8',
    ],
    '三立都会台': [
        'https://cdn.metvbox.stream/v2/live/hv5gxvmgu90u/b490f5a4578e0e98/476232.m3u8',
    ],
    '华视': [
        'http://38.64.72.148/hls/modn/list/4013/chunklist1.m3u8',
        'https://cdn.metvbox.stream/v2/live/hv5gxvmgu90u/b490f5a4578e0e98/476985.m3u8',
    ],
    '中天综合台': [
        'http://50.7.233.114:8278/ctizhonghe/playlist.m3u8',
        'https://cdn.metvbox.stream/v2/live/hv5gxvmgu90u/b490f5a4578e0e98/477084.m3u8',
    ],
    '中天娱乐台': [
        'http://50.7.233.114:8278/ctient/playlist.m3u8',
        'https://cdn.metvbox.stream/v2/live/hv5gxvmgu90u/b490f5a4578e0e98/476996.m3u8',
    ],
    '厦门卫视': [
        'http://183.11.239.36:808/hls/17/index.m3u8',
        'http://120.198.86.186:9901/tsfile/live/1093_1.m3u8?key=txiptv&playlive=1&authid=0',
    ],
    '凤凰资讯': [
        'http://43.152.224.209/qctv.fengshows.cn/live/0701pin72.flv',
    ],
    '西藏卫视': [
        'http://192.151.150.154/live/xzwshd.m3u8',
        'http://107.150.60.122/live/xzws.m3u8',
        'http://63.141.230.178:82/gslb/zbdq5.m3u8?id=xzws',
    ],
    '延边卫视': [
        'https://srs.iyb983.cn/video/CYS/index.m3u8',
        'http://stream2.jlntv.cn/jlyb/sd/live.m3u8',
        'http://gmxw.7766.org:808/hls/15/index.m3u8',
    ],
}

# 抽帧确认错台/污染的源（精确 URL 正则，逐条列出，无整池规则）
BLACK_ADD = [
    ('三立都会台标注 epg.pw 流 = NO SIGNAL 信号中断 APP 下载页',
     r'epg\.pw/stream/88146d531cab5a517d5e756a2bb39e9b362c87716cc0adf1debc1cb97b3996e9\.m3u8'),
    ('华视标注 epg.pw 流 = NO SIGNAL APP 下载页',
     r'epg\.pw/stream/2ef08642072574008f65939021951a59fe9fc71369c751393f40a1b2234e18c9\.m3u8'),
    ('凤凰香港标注 epg.pw 流 = NO SIGNAL APP 下载页',
     r'epg\.pw/stream/8770e89223a086eb1b8a0c931e42296d772a8069ad3eb72540e0c434e7cb3e93\.m3u8'),
    ('中天综合台标注 app.kds666 id=127 = APP 下载二维码页',
     r'app\.kds666\.top:5566/api\.php\?id=127'),
    ('中天娱乐台标注 app.kds666 id=128 = APP 下载二维码页',
     r'app\.kds666\.top:5566/api\.php\?id=128'),
    ('东森超视标注 bhzz WMHS = 首尔520 舞蹈节目，非东森超视',
     r'jy\.bhzz\.today:2026/YY1/WMHS\.php'),
    ('东森超视标注 38.64.72.148 list/2013 = 民视台标',
     r'38\.64\.72\.148:80/hls/modn/list/2013/chunklist[01]\.m3u8'),
    ('厦门卫视标注 221.226.51.220 hls/28 = 重庆卫视台标',
     r'221\.226\.51\.220:50081/newlive/live/hls/28/live\.m3u8'),
    ('厦门卫视标注 118.122.144.115 hls/28 = 湖北卫视台标',
     r'118\.122\.144\.115:8888/newlive/live/hls/28/live\.m3u8'),
    ('厦门卫视标注 204.12.221.218 xmws = 订购热线 400-689-3979 购物广告',
     r'204\.12\.221\.218:8181/3m1080p/xmws\.m3u8'),
    ('西藏卫视标注 112.27.5.218 0119_1 = 四川卫视台标',
     r'112\.27\.5\.218:9901/tsfile/live/0119_1\.m3u8'),
    ('延边卫视标注 cztvcloud SXxinchang2 = 直行冰道节目，无台标',
     r'l\.cztvcloud\.com/channels/lantian/SXxinchang2/720p\.m3u8'),
    ('安多卫视标注 110.72.84.64 hls/4 = 青海台标/中国海监',
     r'110\.72\.84\.64:808/hls/4/index\.m3u8'),
    ('安多卫视标注 39.164.143.66 1004_1 = CCTV1/青海卫视台标',
     r'39\.164\.143\.66:13994/tsfile/live/1004_1\.m3u8'),
    ('凤凰香港标注 fengshows 0701phk72 = 凤凰卫视资讯台标，非凤凰香港',
     r'43\.152\.224\.209/qctv\.fengshows\.cn/live/0701phk72\.flv'),
]


def main():
    # 1) audited_clean.json —— 原文本语义合并，保持 indent=1 / CRLF
    old = json.loads(AC.read_bytes().decode('utf-8'))
    added = 0
    for name, urls in CLEAN.items():
        cur = old.setdefault(name, [])
        for u in urls:
            if u not in cur:
                cur.append(u)
                added += 1
    text = json.dumps(old, ensure_ascii=False, indent=1).replace('\n', '\r\n') + '\r\n'
    AC.write_bytes(text.encode('utf-8'))
    print('audited_clean.json: %d 频道 / 新增 %d 条结论' % (len(old), added))

    # 2) ad_blacklist.txt —— 追加精确规则（CRLF）
    # v1.8.56 锁定源保护：任何命中锁定源的黑名单规则一律跳过，
    # 防止人工核验源被误拉黑后 build 过滤→产物缺源→validate 失败。
    lock_file = ROOT / 'scripts/locked_sources.json'
    locked_urls = set()
    if lock_file.exists():
        for _urls in json.loads(lock_file.read_text('utf-8')).get('channels', {}).values():
            locked_urls.update(_urls)
    b = BL.read_bytes().decode('utf-8')
    lines = ['', '# 2026-12-04 每周巡检抽帧终判（ffmpeg -ss 10 + 台标放大读字，逐条精确列出）']
    n_add = 0
    for comment, pat in BLACK_ADD:
        if any(__import__('re').search(pat, u) for u in locked_urls):
            print('  [LOCK] 跳过命中锁定源的黑名单规则: %s' % comment)
            continue
        lines.append('# ' + comment)
        lines.append(pat)
        n_add += 1
    block = '\r\n'.join(lines) + '\r\n'
    if '2026-12-04 每周巡检抽帧终判' not in b:
        BL.write_bytes((b.rstrip('\r\n') + '\r\n' + block).encode('utf-8'))
    print('ad_blacklist.txt: 新增 %d 条精确规则' % n_add)


if __name__ == '__main__':
    main()
