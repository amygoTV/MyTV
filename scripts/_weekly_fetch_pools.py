#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每周巡检：拉取可达公开源池，解析候选行。"""
import concurrent.futures, html, json, re, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = 'okHttp/Mursor-1.4.0.0'
POOLS = [
 'https://raw.githubusercontent.com/Guovin/iptv-api/gd/output/result.m3u',
 'https://peterhchina.github.io/iptv/CNTV-V4.m3u',
 'https://peterhchina.github.io/iptv/IPTV-V4.m3u',
 'https://ghfast.top/https://raw.githubusercontent.com/Kimentanm/aptv/master/m3u/iptv.m3u',
 'https://raw.githubusercontent.com/CCSH/IPTV/main/live.txt',
 'https://cdn.jsdelivr.net/gh/YueChan/Live@main/IPTV.m3u',
 'https://live.zbds.top/tv/iptv4.m3u',
 'https://peterhchina.github.io/iptv/bililive.m3u',
 'https://peterhchina.github.io/iptv/huyayqk.m3u',
 'https://peterhchina.github.io/iptv/douyuyqk.m3u',
 'https://peterhchina.github.io/iptv/yylunbo.m3u',
 'https://iptv.acgomo.top/interface.m3u',
 'https://nos.netease.com/ysf/3d75a78a0fc7ede372c03598d6d10367.m3u',
 'https://ghfast.top/https://raw.githubusercontent.com/CCSH/IPTV@main/live_platforms.m3u',
 # 用户 2026-12-14 新增途径（live.zbds.top/tv/iptv4.m3u 已在上方，不重复加）
 'https://guovin.github.io/iptv-api/result.m3u',
 'https://raw.githubusercontent.com/fanmingming/live/main/tv/m3u/ipv6.m3u',
 'https://raw.githubusercontent.com/yy-niuma/live-tv/main/output/all_merged.m3u',
 # 2026-12-16 扩充：GitHub 搜索新发现的中文字段成品源池（活跃聚合仓）
 'https://raw.githubusercontent.com/vbskycn/iptv/master/tv/iptv4.m3u',
 'https://raw.githubusercontent.com/YanG-1989/m3u/main/Gather.m3u',
 'https://raw.githubusercontent.com/YanG-1989/m3u/main/Migu.m3u',
 'https://raw.githubusercontent.com/imDazui/Tvlist-awesome-m3u-m3u8/master/m3u/CCTV.m3u',
 'https://raw.githubusercontent.com/imDazui/Tvlist-awesome-m3u-m3u8/master/m3u/CCTV+%E5%8D%AB%E8%A7%86-%E4%B8%8A%E6%B5%B7%E8%81%94%E9%80%9A.m3u',
 'https://raw.githubusercontent.com/akiralereal/iptv/main/IPTV.m3u',
]

# raw.githubusercontent.com 在本机直连会被 reset；登记保留用户原 URL，
# 实际抓取自动切 jsDelivr（ghfast 对 fanmingming 返回 403，故统一用 jsDelivr）
_RAW_RE = re.compile(
    r'^https://raw\.githubusercontent\.com/([^/]+)/([^/]+)/(?:refs/heads/)?([^/]+)/(.+)$')


def mirror(u):
    m = _RAW_RE.match(u)
    if not m:
        return u  # 已带 ghfast 代理的 URL 不重复处理
    owner, repo, branch, path = m.groups()
    return 'https://cdn.jsdelivr.net/gh/%s/%s@%s/%s' % (owner, repo, branch, path)


def fetch(u):
    try:
        r = urllib.request.urlopen(
            urllib.request.Request(mirror(u), headers={'User-Agent': UA}), timeout=35)
        return u, r.read().decode('utf-8', 'ignore'), None
    except Exception as e:
        return u, '', str(e)[:60]


def parse(text):
    out, name = [], ''
    for raw in text.splitlines():
        s = raw.strip()
        if s.startswith('#EXTINF'):
            i = s.rfind(',')
            name = html.unescape(s[i + 1:].strip()) if i > 0 else ''
        elif s.startswith('http') and name:
            out.append((name, s.split('#', 1)[0].strip()))
            name = ''
    if out:
        return out
    # TXT 格式（CCSH）：频道名,URL 一行一条；跳过 #genre# 与组播
    for raw in text.splitlines():
        s = raw.strip()
        if ',' not in s or s.endswith('#genre#'):
            continue
        n, u = s.split(',', 1)
        u = u.strip().split('#', 1)[0]
        if u.startswith('http'):
            out.append((n.strip(), u))
    return out


def norm(s):
    s = re.sub(r'[\s\-_—·・（）()]+', '', s or '').upper()
    s = re.sub(r'(高清|超清|蓝光|超高清|HD|FHD|4K|1080P|720P|标清)+$', '', s)
    return s


def main():
    allrows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as ex:
        for u, txt, err in ex.map(fetch, POOLS):
            rows = parse(txt)
            print('%-62s %5d %s' % (u[:62], len(rows), err or ''), flush=True)
            for n, url in rows:
                allrows.append({'pool': u, 'name': n, 'url': url, 'key': norm(n)})
    out = ROOT / 'scripts/_weekly_pool_rows.json'
    out.write_text(json.dumps(allrows, ensure_ascii=False, indent=1), encoding='utf-8')
    print('TOTAL rows', len(allrows), '->', out, flush=True)


if __name__ == '__main__':
    main()
