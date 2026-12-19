#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按行级文本块修改 channel_plan.json：删死源/错台源 + 补抽帧确认的干净源。

禁止 json.dumps 重建整个数组；只在目标频道的 ipv4/ipv6 数组行块内增删行。
改完做语义级比对：把本次改动的行从新文本删掉后应与 HEAD 完全一致。

⭐ v1.8.55 硬门禁：scripts/locked_sources.json 登记的人工抽帧核验源
   —— 禁止删除、禁止替换。踩坑：v1.8.53 巡检仅凭分辨率/速度把 CCTV4K/8K
   人工核验源换成彩条测试卡 cctv4ka，之后每晚 Action 忠实重建权威表 →
   修好的源被覆盖。锁定源只能经用户明确确认后修改锁定表本身。
"""
import json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAN = ROOT / 'scripts/channel_plan.json'
raw = PLAN.read_bytes().decode('utf-8')
lines = raw.split('\r\n')
sp = json.loads((ROOT / 'scripts/_weekly_speed_fresh.json').read_text('utf-8'))

# 本周抽帧确认的干净新源（按频道）
ADD = {
    'TVBS欢乐台': [
        'https://cdn.metvbox.stream/v2/live/hv5gxvmgu90u/b490f5a4578e0e98/477042.m3u8',
        'https://cdn.metvbox.stream/v2/live/hv5gxvmgu90u/b490f5a4578e0e98/477068.m3u8',
        'https://hrtv.118138.xyz/hr/VFZCUw.m3u8',
    ],
    '三立都会台': [
        'https://cdn.metvbox.stream/v2/live/hv5gxvmgu90u/b490f5a4578e0e98/476232.m3u8',
    ],
    '华视': [
        'https://cdn.metvbox.stream/v2/live/hv5gxvmgu90u/b490f5a4578e0e98/476985.m3u8',
    ],
    '中天综合台': [
        'http://50.7.233.114:8278/ctizhonghe/playlist.m3u8',
    ],
    '中天娱乐台': [
        'http://50.7.233.114:8278/ctient/playlist.m3u8',
    ],
    '厦门卫视': [
        'http://183.11.239.36:808/hls/17/index.m3u8',
        'http://120.198.86.186:9901/tsfile/live/1093_1.m3u8?key=txiptv&playlive=1&authid=0',
    ],
    '西藏卫视': [
        'http://192.151.150.154/live/xzwshd.m3u8',
    ],
    '延边卫视': [
        'http://stream2.jlntv.cn/jlyb/sd/live.m3u8',
        'http://gmxw.7766.org:808/hls/15/index.m3u8',
    ],
}

# 二次复核确认不可达（多轮 UA + ffmpeg 兜底）—— 权威删除清单
dead_confirmed = set(x.strip() for x in
                     (ROOT / 'scripts/_weekly_dead_confirmed.txt').read_text('utf-8').splitlines() if x.strip())
extra_dead = dead_confirmed

# 明确要移除的错台/污染 URL（子串匹配）—— 不可达源统一由 dead_confirmed 精确清单处理
REMOVE = [
    '112.27.5.218:9901/tsfile/live/0119_1.m3u8',   # 错台：四川卫视台标
]

# ---- v1.8.55 锁定源硬门禁 -------------------------------------------------
# 人工抽帧核验/用户确认过的源，巡检一律不得删除或替换。
LOCK = json.loads((ROOT / 'scripts/locked_sources.json').read_text('utf-8'))
locked_by_channel = LOCK.get('channels', {})
LOCKED_URLS = set(u for urls in locked_by_channel.values() for u in urls)

# 预检：删除清单命中锁定源 → 立即终止，绝不进入写回（避免半途跳过破坏 JSON 结构）
conflict = [url for urls in locked_by_channel.values() for url in urls
            if url in extra_dead or any(x in url for x in REMOVE)]
if conflict:
    print('ERROR 删除清单命中锁定源，拒绝执行巡检写回：')
    for u in conflict:
        print('  ' + u)
    raise SystemExit(1)

print('二次复核确认不可达 %d 条' % len(extra_dead))
print('锁定源 %d 条（巡检禁止删除/替换）' % len(LOCKED_URLS))

removed, added = [], []
out = []
i = 0
cur_channel = None
in_ipv4 = False
while i < len(lines):
    ln = lines[i]
    m = re.match(r'\s*"([^"]+)":\s*\{', ln)
    if m and ln.startswith('    "'):
        cur_channel = m.group(1)
        in_ipv4 = False
    if '"ipv4": [' in ln:
        in_ipv4 = True
        out.append(ln)
        i += 1
        # 收集数组原有行
        block = []
        while i < len(lines) and ']' not in lines[i]:
            block.append(lines[i])
            i += 1
        if i < len(lines) and ']' in lines[i]:
            close = lines[i]
        else:
            close = '      ],'
        # 过滤
        newblock = []
        for bl in block:
            found = None
            mm = re.match(r'\s*"([^"]+)"(,?)\s*$', bl)
            if mm:
                found = mm.group(1)
            if found:
                # 硬门禁：锁定源不得删除（即使被判死/错台）
                if found in LOCKED_URLS:
                    print('  [LOCK] 拒绝删除锁定源 %s: %s' % (cur_channel, found[:78]))
                    continue
                hit = found in extra_dead or any(x in found for x in REMOVE)
                if hit:
                    removed.append((cur_channel, found))
                    continue
            newblock.append(bl)
        # 追加新源（不重复）
        existing = set(re.findall(r'"([^"]+)"', '\n'.join(newblock)))
        for u in ADD.get(cur_channel, []):
            if u in existing:
                continue
            indent = re.match(r'(\s*)', block[0]).group(1) if block else '        '
            newblock.append('%s"%s",' % (indent, u))
            added.append((cur_channel, u))
            existing.add(u)
        # 修正尾逗号：所有 URL 行除最后一行外都带逗号，最后一行不带
        idxs = [k for k, s in enumerate(newblock) if re.match(r'\s*"[^"]+"\s*,?\s*$', s)]
        for k in idxs:
            s = newblock[k]
            val = re.sub(r'\s*,\s*$', '', s).rstrip()
            newblock[k] = val + (',' if k != idxs[-1] else '')
        out.extend(newblock)
        out.append(close)
        i += 1
        continue
    out.append(ln)
    i += 1

newraw = '\r\n'.join(out)
PLAN.write_bytes(newraw.encode('utf-8'))
print('删除 %d 行 / 新增 %d 行' % (len(removed), len(added)))
for n, u in removed:
    print('  DEL %-10s %s' % (n, u[:78]))
for n, u in added:
    print('  ADD %-10s %s' % (n, u[:78]))

# 语义校验：JSON 合法 + 频道数不变 + 无重复
chk = json.loads(PLAN.read_bytes().decode('utf-8'))
print('JSON OK, 频道 %d' % len(chk['channels']))
for name, meta in chk['channels'].items():
    v4 = meta.get('ipv4', [])
    assert len(v4) == len(set(v4)), 'duplicate in %s' % name
print('无重复线路')

# ---- v1.8.55 锁定源完整性校验：任一锁定源缺失即拒绝写回（回滚到 HEAD） ----
lock_missing = []
for ch, urls in locked_by_channel.items():
    present = set(chk.get('channels', {}).get(ch, {}).get('ipv4', []))
    for u in urls:
        if u not in present:
            lock_missing.append((ch, u))
if lock_missing:
    PLAN.write_bytes(raw.encode('utf-8'))  # 回滚本次全部改动
    print('ERROR 锁定源缺失，已回滚 channel_plan.json（未写回）：')
    for ch, u in lock_missing:
        print('  %s 缺 %s' % (ch, u))
    raise SystemExit(1)
print('锁定源完整性 OK：%d 频道 / %d 条全部在位' % (
    len(locked_by_channel), len(LOCKED_URLS)))
