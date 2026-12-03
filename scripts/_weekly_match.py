#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把源池候选按频道名归一化匹配到存活不足的保底频道。"""
import collections, json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
rows = json.loads((ROOT / 'scripts/_weekly_pool_rows.json').read_text('utf-8'))
plan = json.loads((ROOT / 'scripts/channel_plan.json').read_text('utf-8-sig'))
sp = json.loads((ROOT / 'scripts/speed_map.json').read_text('utf-8'))


def norm(s):
    s = re.sub(r'[\s\-_—·・（）()]+', '', s or '').upper()
    s = re.sub(r'(高清|超清|蓝光|超高清|HD|FHD|4K|1080P|720P|标清)+$', '', s)
    return s


need = []
for n, m in plan['channels'].items():
    v4 = [u for u in m.get('ipv4', []) if not u.startswith('http://[')]
    ok = [u for u in v4 if u in sp]
    if len(ok) < 3:
        need.append((n, m['group'], len(ok)))
print('待补频道:', len(need))

ALIAS = {
    '凤凰香港': ['凤凰香港', '凤凰卫视香港', '香港凤凰', 'PHOENIX HK'],
    '凤凰卫视': ['凤凰卫视', '凤凰中文', 'PHOENIX', '凤凰卫视中文'],
    '凤凰资讯': ['凤凰资讯', '凤凰卫视资讯', 'PHOENIX INFO'],
    '星空卫视': ['星空卫视', '星空', 'STAR TV', 'STAR'],
    '东森新闻': ['东森新闻', '东森', 'ETTODAY'],
    'TVBS欢乐台': ['TVBS欢乐台', 'TVBS欢乐', 'TVBS', 'TVBS HAPPY'],
    'Channel-V': ['Channel-V', 'CHANNELV', 'CHANNEL V', 'CHV'],
    '华视': ['华视', 'CTS', '中华电视'],
    '三立都会台': ['三立都会台', '三立都会', '三立', 'SETTV'],
    '中天综合台': ['中天综合台', '中天综合', '中天', 'CTITV'],
    '中天娱乐台': ['中天娱乐台', '中天娱乐', '中天欢乐'],
    '东森超视': ['东森超视', '超视', 'ETV'],
    '凤凰中文': ['凤凰中文', '凤凰卫视中文', 'PHOENIX CN'],
}

byname = collections.defaultdict(list)
for r in rows:
    if r['url'].startswith(('http://', 'https://')):
        byname[r['key']].append(r)

result = {}
for n, grp, ok in need:
    keys = ALIAS.get(n, [n])
    hits = []
    for k in keys:
        hits += byname.get(norm(k), [])
    seen = set()
    uniq = []
    for h in hits:
        if h['url'] in seen:
            continue
        seen.add(h['url'])
        uniq.append(h)
    result[n] = uniq
    print('\n%-10s [%s] 存活%d 候选%d' % (n, grp, ok, len(uniq)))
    for h in uniq[:8]:
        print('   %-18s %s' % (h['name'][:18], h['url'][:88]))

(ROOT / 'scripts/_weekly_candidates.json').write_text(
    json.dumps(result, ensure_ascii=False, indent=1), encoding='utf-8')
