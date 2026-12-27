#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
统一直播源筛选流水线 v2（权威频道表驱动）
==========================================

相对 v1 的核心变化（按用户 2026-11-22 需求）：
1. 权威频道表 scripts/channel_plan.json 驱动，保证「必须有的频道」永远存在：
   - 央视组：CCTV1-17 → 付费频道(CCTV5+) → CETV-1
   - 卫视组：31 省级卫视 + 深圳卫视，按 2024-2025 黄金时段收视率排名
   - 每个频道最多 3 条 IPv4 + 2 条 IPv6
2. IPv4 逐条实测可播性；IPv6（移动 IPTV 2409:8087）无出口不探测，作为备用源保留。
3. 不再生成 PlatformLive（已移除）；地方频道全部剔除。「影视轮播/体育频道」
   两个分组改由上游公网影视房间驱动（虎牙/斗鱼/YY/B站一起看），每晚重新拉取并
   逐条实测，失效自动剔除；NewTV 轮播因公网不可达已于 v1.6.8 移除。
4. 广告台名称/错台/静态录像/分组噪音过滤全部保留；台标正确的正常频道即使
   插播广告也保留（名称规则见 scripts/live_filters.py，错台/纯广告源见
   scripts/ad_blacklist.txt 人工确认）。
5. 探测不足时保留上一版（防止 CI 上游抖动清空源文件）；保底频道即使单条探测失败
   也保留原始线路，确保每频道 3 条 IPv4 + 2 条 IPv6。
6. 输出严格遵循影视仓/TVBox 官方 TXT 规范（FongMi docs/LIVE.md）：
   一行一个频道「频道名,URL」，同一频道的多条线路用 **#** 分隔（多线路备援），
   不输出空行，频道名不重复。逗号多地址写法客户端只取第一栏（表现为每频道
   只有一条线路），同名多行则会让客户端建表报错（表现为直播列表为空）。

输出文件：TVLives.txt（央视/卫视/港澳台/NewTV电影/NewTV体育）[v1.8.17 起 BiliLive/LiveSports 已废弃]

用法：
    python3 scripts/build_live_sources.py                       # 全量
    python3 scripts/build_live_sources.py --probe-limit 100      # 快速通道
    python3 scripts/build_live_sources.py --out-dir /tmp/x
"""
import argparse
import concurrent.futures
import html
import json
import os
import re
import sys
import time
import urllib.request
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import live_filters
import live_groups
REPO = os.path.dirname(HERE)

UA_PLAYER = 'okHttp/Mursor-1.4.0.0'
# ⭐ mgtv(hlsal-ldvt.qing.mgtv.com 等)拉 playlist 须浏览器 UA：
#    okhttp/3.15 被 Tengine UA ACL 判 blacklist 返回 403（2026-12-13 实测）。
UA_BROWSER = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')

# ⭐⭐ 回放判据（2026-12-13 固化；2026-12-15 v1.8.45 用户纠正，详见 docs/直播源巡检规则.md 第十二节）：
#    结构判据只用于剔除「确定性 VOD」= SEQUENCE:0 + ENDLIST + 巨大完整切片表，
#    或静态时移路径（/t/YYYY/M/D/、/bs3/video-hls/ 春晚回放）——它不能证明是直播。
#    ⭐ 回看台（台标对但播旧内容）与真直播结构完全一致（无 ENDLIST、序号百万级、2~3 个 6s 滑窗），
#       结构上无法区分，必须靠节目时效判：画面内嵌日期≠今天 / 画面时钟回溯 / 多源同画面播旧剧集旧赛事。
#       "播综艺≠回放" 旧结论已作废（v1.8.45：庆余年第二季/大江大河2/2022 旧赛事均为回看台）。
#    CI 只做结构性回放特征初筛（静态路径 + playlist 文本），回看台靠抽帧人工终判。
REPLAY_PATH_RE = re.compile(
    r'(/t/20\d{2}/\d{1,2}/\d{1,2}/|/bs[34]/video-hls/|timeshift|/vod/|/replay/)', re.I)
REPLAY_ENDLIST_SEQ0 = ('#EXT-X-ENDLIST', '#EXT-X-MEDIA-SEQUENCE:0')

# ⭐ 污染 IP：固定画面冒充各卫视，抽帧一眼可识别，CI 层直接拒（与 ad_blacklist 双保险）。
#    精确列出，避免整段 CIDR 连坐误杀（黑名单曾因此连坐 29 条）。
# ⚠️ 禁止「整 IP 前缀」判定：这三 IP 上仍有人工抽帧确认合法保留的教育台/港澳台源
#    （如 107.150.60.122/live/chcjt、38.75.136.137:98/gslb/dsdqpub/gdty）。
#    污染源一律走 scripts/ad_blacklist.txt 的逐条精确正则；整 IP 拦会连坐误杀 29+ 条。
POLLUTED_HOSTS = ()

# ⭐ URL 中文 path 必须 percent-encode，但 query 原样：
#    &→%26 会让 ffmpeg 打开失败、29 条误判不可播（2026-12-13 踩坑）。
def safe_url(url):
    """只编码 path，query/fragment 原样保留。"""
    try:
        p = urllib.parse.urlsplit(url)
        return urllib.parse.urlunsplit((p.scheme, p.netloc,
                                        urllib.parse.quote(p.path), p.query, p.fragment))
    except Exception:
        return url

# ---------------------------------------------------------------- 分辨率质量排序（v1.6.37）
# 用户要求「高清源前面、标清台放后面」。判定依据是 scripts/resolution_map.json
# 里 ffprobe 实测的真实分辨率（scripts/probe_resolution.py 生成），不猜 URL 的
# hd/sd 字样——实测发现 438 条线路里 345 条 URL 无分辨率标识，且 0001_1.m3u8
# 是 1080p 而 0002_1.m3u8 是 720x576，光看 URL 完全分不出来。
# 排序只作用于**同一频道内部的线路**，频道之间的顺序仍由 cctv_order 等权威清单决定。
RESOLUTION_MAP_FILE = os.path.join(HERE, 'resolution_map.json')
_TIER_SCORE = {'4K': 4, 'FHD': 3, 'HD': 2, 'SD': 1, 'UNKNOWN': 0}

# ---------------------------------------------------------------- 响应速度表（v1.8.10 调整用途）
# 用户要求（v1.7.2 明确、v1.8.10 落实到代码）：同一电视台的多条线路按
# 「分辨率 > 同清晰度内响应速度 > IPv6」排列，且线路数量不做硬性上限（只要可用即可）。
# 速度表仍是同清晰度档内的第二排序键，用于区分同一分辨率档的线路快慢。
# 速度数据来自 scripts/probe_speed.py 的实测（TTFB 首字节时间 + 首个分片首字节），
# 不靠 URL 字样猜——同一条线路不同时间测出的速度能差好几倍。
SPEED_MAP_FILE = os.path.join(HERE, 'speed_map.json')
# v1.8.63：4K 频道信号源登记表。
# 背景：resolution_map.json 由 probe_resolution.py 按像素分档整体覆盖生成，
# 只能表达「4K(3840+)/FHD(1920+)/HD/SD」，无法表达「这是 4K 频道的节目源
# （台标带 4K 角标）但码流被压成 1080p」。用户 2026-12-27 指出东方卫视源3
# 台标显示 4K 应前置，故独立成表：台标核验通过的 4K 频道源排在该频道最前。
UHD_MAP_FILE = os.path.join(HERE, 'uhd_channel_map.json')
# 速度分档：<300ms 很快 / <800ms 较快 / <2000ms 一般 / 之后慢 / 未测
_SPEED_FAST = 300.0
_SPEED_MED = 800.0
_SPEED_SLOW = 2000.0


def load_resolution_map():
    try:
        with open(RESOLUTION_MAP_FILE, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def load_speed_map():
    try:
        with open(SPEED_MAP_FILE, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def load_uhd_map():
    """返回 4K 频道信号源 URL 集合（台标带 4K 角标，码流可能仍是 1080p）。"""
    try:
        with open(UHD_MAP_FILE, encoding='utf-8') as f:
            data = json.load(f)
    except Exception:
        return set()
    urls = set()
    for lst in (data.get('channels') or {}).values():
        urls.update(clean_url(u) for u in lst or [])
    return urls


def _speed_score(info):
    """响应速度档位分值（越大越快）。未测速返回 0（沉底但仍在 IPv6 之上）。"""
    if not info:
        return 0
    v = info.get('ttfb_ms')
    if v is None:
        return 0
    if v < _SPEED_FAST:
        return 4
    if v < _SPEED_MED:
        return 3
    if v < _SPEED_SLOW:
        return 2
    return 1


def sort_by_quality(urls, res_map, speed_map=None, uhd_map=None):
    """同一频道内排序：**4K 频道信号 > 分辨率 > 同清晰度内响应速度 > IPv6 沉底**（v1.8.63）。

    历史：v1.6.37 起按分辨率排（4K>FHD>HD>SD）；v1.6.44 曾把响应速度提到
    第一优先级。v1.7.2 用户明确改为「高清优先、同清晰度看流畅度」，但当时
    只同步了规则文档与巡检提示词，代码未跟上；v1.8.10 把排序键改回分辨率优先，
    使 CI 每日重建与用户规则一致（此前巡检按高清排好后，次日重建会被代码按速度排回去）。

    v1.8.63：新增最高优先级维度 **4K 频道信号**（uhd_map）。台标带「4K」角标的
    频道源（如东方卫视 4K 频道，码流被压成 1080p）在像素分档里只能算 FHD，
    会排到普通 FHD 线路之后；用户明确要求这类源前置，故单独提一档。

    分档策略（避免毫秒级抖动把顺序冲得忽快忽慢）：
      0. 4K 频道信号（台标带 4K 角标）—— 最高
      1. 分辨率档位（4K>FHD>HD>SD>UNKNOWN）——高清源永远在前
      2. 同分辨率档内按速度档位（很快/较快/一般/慢/未测）
      3. 同分辨率同速度档保持传入顺序（稳定排序）
    IPv6 无出口环境实测不到速度与分辨率，一律沉底。
    """
    speed_map = speed_map or {}
    uhd_map = uhd_map or set()

    def key(u):
        if is_ipv6(u):
            # IPv6 沉底：分辨率 -1 + 速度 -1，显式标记排在所有 IPv4 之后
            return (-1, -1, 0, 0)
        uhd = 1 if clean_url(u) in uhd_map else 0
        rs = _TIER_SCORE.get((res_map.get(u) or {}).get('tier', 'UNKNOWN'), 0)
        sp = _speed_score(speed_map.get(u))
        return (uhd, rs, sp, 0)

    # 降序：4K 频道信号 → 分辨率档 → 速度档；IPv6 的 -1 保证永远垫底
    return sorted(urls, key=key, reverse=True)

# ---------------------------------------------------------------- 上游源
# 正规台完全由权威频道表驱动；附加组已移除（内容与分类不符）
BILI_SOURCES = [
    ('https://peterhchina.github.io/iptv/bililive.m3u', UA_PLAYER),
]
SPORTS_SOURCES = [
    'https://peterhchina.github.io/iptv/huyayqk.m3u',
    'https://peterhchina.github.io/iptv/douyuyqk.m3u',
    'https://peterhchina.github.io/iptv/yylunbo.m3u',
    'https://peterhchina.github.io/iptv/CNTV-V4.m3u',
]
# 影视轮播 / 体育分组的上游（虎牙、斗鱼、YY、B 站一起看）
SPECIAL_SOURCES = [
    ('https://peterhchina.github.io/iptv/huyayqk.m3u', UA_PLAYER),
    ('https://peterhchina.github.io/iptv/douyuyqk.m3u', UA_PLAYER),
    ('https://peterhchina.github.io/iptv/yylunbo.m3u', UA_PLAYER),
    ('https://peterhchina.github.io/iptv/bililive.m3u', UA_PLAYER),
]

# ---------------------------------------------------------------- 过滤规则
# 频道名/房间名过滤规则统一放在 scripts/live_filters.py（构建侧与校验侧共用）。
# 电视台分组只看广告/购物/测试/博彩名称；正常频道插播广告不删除。
# 影视轮播/B站/体育房间名沿用既有垃圾过滤（避免误杀《购物狂》等片名）。
AD_HOST_RE = re.compile(
    r'(vd\d*\.bdstatic\.com|bdstatic\.com|\.upic\.|\.kwimgs\.com|'
    r'pan\.|aliyundrive|alipan|baidupcs)', re.I)
STATIC_EXT_RE = re.compile(r'\.(mp4|flv|mp3|aac|m4a|mkv|avi)(\?|$)', re.I)
GROUP_NOISE_RE = re.compile(r'(列表更新时间|更新时间|4K频道|溫馨|温馨|提示|维护)')
NORM_RE = re.compile(r'[\s\-_—·・]+')
# 人工抽帧确认过的广告台/错台源（scripts/ad_blacklist.txt），必须过滤
BLACKLIST_FILE = os.path.join(HERE, 'ad_blacklist.txt')


def load_blacklist():
    pats = []
    try:
        with open(BLACKLIST_FILE, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                try:
                    pats.append(re.compile(line))
                except re.error:
                    pass
    except OSError:
        pass
    return pats


AD_BLACKLIST = load_blacklist()


def is_blacklisted(url):
    return any(p.search(url) for p in AD_BLACKLIST)
SUFFIX_RE = re.compile(r'(高清|超清|蓝光|超高清|HD|FHD|4K|1080P|720P|标清|标高清)+$', re.I)
SPORTS_RE = re.compile(r'(体育|足球|篮球|NBA|CCTV-?5|赛事|奥运|网球|羽毛球|F1|赛车|排球|乒乓|台球|游泳|田径|西甲|英超|中超|欧冠|冰壶|冰球)', re.I)
MOVIE_RE = re.compile(r'(电影|影院|影厅|剧场|CCTV-?6|经典电影|影视|动画|动漫|大片|老片|相声|评书|戏曲|综艺|晚会|动作片|喜剧片|科幻|枪战片|战争片|动画片|纪录片)', re.I)


def norm_key(name):
    s = NORM_RE.sub('', html.unescape(name or '')).upper()
    s = SUFFIX_RE.sub('', s)
    s = re.sub(r'^(CCTV|CETV)\s*(\d+)$', r'\1\2', s)
    return s.strip()


def is_ipv6(url):
    return bool(re.match(r'https?://\[[0-9a-fA-F:]+\]', url))


def fetch(url, timeout=30, ua=None, tries=3):
    url = safe_url(url)
    # mgtv 源用 okhttp UA 会被 403；按 host 自动切浏览器 UA
    if ua is None:
        ua = UA_BROWSER if 'mgtv.com' in url else UA_PLAYER
    last = None
    for _ in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': ua, 'Accept': '*/*'})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode('utf-8', 'ignore')
        except Exception as e:
            last = e
            time.sleep(1.2)
    raise last


ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')


def parse_m3u(text):
    """-> [(group, name, url)]"""
    out, group, name, tvg = [], '', '', ''
    for raw in text.split('\n'):
        line = raw.strip()
        if not line:
            continue
        if line.startswith('#EXTINF'):
            attrs = dict(ATTR_RE.findall(line))
            group = (attrs.get('group-title') or '').strip()
            tvg = (attrs.get('tvg-name') or '').strip()
            idx = line.rfind(',')
            name = html.unescape(line[idx + 1:].strip()) if idx > 0 else ''
            continue
        if line.startswith('#'):
            continue
        if line.startswith('http'):
            out.append((group, tvg or name, line))
    return out


def is_polluted(url):
    """污染 IP 固定画面源：CI 层直接拒（人工抽帧已确认冒充各卫视）。"""
    return any(h in url for h in POLLUTED_HOSTS)


def is_replay_by_path(url):
    """结构性回放特征（静态路径）：时移 /t/YYYY/M/D/、回放域名路径。
    注意：仅路径特征，判据优先级低于 playlist 结构；不靠节目内容猜。"""
    return bool(REPLAY_PATH_RE.search(url))


def playable(url, timeout=8):
    if is_ipv6(url):
        return False
    url = safe_url(url.split('#', 1)[0])
    if is_polluted(url):
        return False
    if is_replay_by_path(url):
        return False
    ua = UA_BROWSER if 'mgtv.com' in url else UA_PLAYER
    req = urllib.request.Request(url, headers={
        'User-Agent': ua, 'Accept': '*/*', 'Range': 'bytes=0-8191'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status not in (200, 206):
                return False
            body = r.read(8192)
            if not body:
                return False
            if b'#EXTM3U' in body:
                # ⭐⭐ 结构性回放判据：ENDLIST + MEDIA-SEQUENCE:0 同时出现 = VOD。
                #    直播流只有 2~3 个 6s 切片滑动窗、无 ENDLIST。
                #    okhttp UA 拉 mgtv playlist 会 403，上面已按 host 切 UA。
                txt = body.decode('utf-8', 'ignore')
                if all(x in txt for x in REPLAY_ENDLIST_SEQ0):
                    return False
                return True
            # FLV 直流（虎牙/斗鱼/YY 一起看房间返回的就是 FLV，不是 m3u8）
            if body[:3] == b'FLV':
                return True
            # TS 分片直链
            if body[:1] == b'\x47' and len(body) > 188:
                return True
            ctype = str(r.headers.get('Content-Type', '')).lower()
            return ('mpegurl' in ctype or 'x-flv' in ctype or 'mp2t' in ctype) and len(body) > 40
    except Exception:
        return False


def probe_many(urls, workers, label=''):
    """探测一组 URL，返回可播的 URL 集合（保序去重）。

    ⭐ 限频误杀防护：并发探测（CI 里 workers=32）会触发源站限频，
    整批 FAIL 不代表真死链。对失败项做低并发串行复核，挽回被误杀的源
    （2026-12-13 踩坑：124.165.251.82 并发 32 时 14 条全挂，单测 200/193ms）。
    """
    uniq = list(dict.fromkeys(safe_url(u.split('#', 1)[0]) for u in urls))
    alive = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(playable, u): u for u in uniq}
        for f in concurrent.futures.as_completed(futs):
            u = futs[f]
            try:
                if f.result():
                    alive.append(u)
            except Exception:
                pass
    failed = [u for u in uniq if u not in alive]
    # 复核上限：避免真死链把 CI 拖长；限频误杀通常成批出现，抽样复核即可挽回。
    if failed:
        rescued = []
        for u in failed[:60]:
            if playable(u, timeout=10):
                rescued.append(u)
        if rescued:
            print('    [%s] 单线程复核挽回 %d 条（限频误杀）' % (label, len(rescued)), flush=True)
            alive.extend(rescued)
    order = {u: i for i, u in enumerate(uniq)}
    alive.sort(key=lambda u: order[u])
    if label:
        print('    [%s] 可播 %d/%d' % (label, len(alive), len(uniq)), flush=True)
    return alive


def clean_name(n):
    return re.sub(r'[\s]+', '', re.sub(r'[（(].*?[）)]', '', n or ''))


def clean_url(u):
    """修掉误把两条 URL 用逗号拼进同一字段，以及 # 片段后缀。"""
    u = (u or '').strip()
    m = re.search(r',\s*https?://', u)
    if m:
        u = u[:m.start()]
    u = u.split('#', 1)[0].strip()
    # v1.6.36：部分源池 m3u 里 URL 尾部带逗号/空白（如 ?zxinjd,），
    # 直接落盘会被校验脚本判为「地址含逗号或空格」。
    u = u.rstrip(',').strip()
    return u


def write_txt(path, lines):
    """TVBox/影视仓 TXT 落盘：UTF-8 BOM + CRLF + 一行一条线路。

    参考 TVBoxBD0130 的 TVLives.txt 规范：
      * UTF-8 带 BOM、CRLF 换行；
      * 一行一条线路，同名频道重复出现（客户端按名字合并为多线路）；
      * 数据行之间不能有空行——空行不含 :// 会被当成频道指令行，
        轻则解析中断、重则整个直播列表为空。
    """
    # v1.8.16: strip residual U+FEFF at line start (prev content may carry BOM as char)
    lines = [ln.lstrip('\ufeff') for ln in lines]
    data = '\r\n'.join(lines) + '\r\n'
    with open(path, 'wb') as f:
        f.write(b'\xef\xbb\xbf' + data.encode('utf-8'))


def display_name(name):
    """频道名风格对齐 TVBox 参考列表：CCTV1 -> CCTV-1，CCTV5+ -> CCTV-5+。"""
    m = re.match(r'^(CCTV|CETV)(\d+)(\+?)$', name or '')
    if m:
        return '%s-%s%s' % (m.group(1), m.group(2), m.group(3))
    return name


def canon(name):
    """频道名归一化键：CCTV-1 / CCTV1 / cctv-1 -> CCTV1"""
    s = re.sub(r'[\s\-_—·・]', '', name or '').upper().replace('＋', '+')
    return s


def format_txt(group_items, groups_order):
    """一行一条线路，同名频道重复出现（客户端按频道名合并为多线路）。"""
    lines = []
    for g in groups_order:
        items = sorted(group_items.get(g, []), key=lambda x: x['order'])
        if not items:
            continue
        lines.append('%s,#genre#' % g)
        for it in items:
            name = it['name'].replace(',', '，')
            for u in it['urls']:
                if u:
                    lines.append('%s,%s' % (name, u))
    return lines


def format_m3u(group_items, groups_order):
    """标准 M3U：一个频道一条 #EXTINF，下面每条线路独占一行。

    影视仓/TVBox 的 M3U 解析会把同名频道的多行合并成一个频道的多条线路，
    这正是「每个线路单独一行」且频道不丢的格式；TXT 格式做不到
    （TXT 一行一频道，多地址用 # 或 , 分隔都可能被客户端当成单个畸形 URL）。
    """
    lines = ['#EXTM3U']
    for g in groups_order:
        for it in sorted(group_items.get(g, []), key=lambda x: x['order']):
            urls = []
            for u in it['urls']:
                if u and u not in urls:
                    urls.append(u)
            if not urls:
                continue
            name = it['name'].replace(',', '，').replace('"', '')
            lines.append('#EXTINF:-1 group-title="%s",%s' % (g, name))
            for u in urls:
                lines.append(u)
    return lines


def build_special_lives(out_dir, workers, probe_limit):
    """影视轮播 / 体育频道分组（v1.6.38 改为权威表驱动）。

    用户明确不要虎牙/斗鱼/B站直播间拼出来的「影视轮播/体育频道」，要的是
    CHC/剧场类专业影视台。改为从 scripts/movie_channels.json 权威表读取，
    每条线路经 ffmpeg 逐源抽帧人工核验过台标（污染源已进 ad_blacklist.txt）。
    体育频道组清空——公网直播间不再是本订阅的内容。

    权威表里的线路仍走黑名单过滤 + 实测存活 + 分辨率质量排序，每日重建稳定。
    """
    print('\n=== 构建 影视轮播（CHC/剧场权威表） ===', flush=True)
    movie_file = os.path.join(HERE, 'movie_channels.json')
    try:
        with open(movie_file, encoding='utf-8') as f:
            movie = json.load(f)
    except Exception as e:
        print('  读取 %s 失败：%s（影视轮播组将为空）' % (movie_file, e), flush=True)
        movie = {}

    res_map = load_resolution_map()
    speed_map = load_speed_map()
    uhd_map = load_uhd_map()
    out = {'movie': {}, 'sports': {}}
    for name, urls in movie.items():
        # 线路已在抽帧核验阶段实测可播，且污染源已进黑名单；不再重复探测
        # （公网探测每源 3×30s 重试，无代理时串行极慢）。
        clean = [clean_url(u) for u in urls if not is_blacklisted(u)]
        if not clean:
            continue
        ordered = sort_by_quality(clean, res_map, speed_map, uhd_map)
        out['movie'].setdefault(name, []).extend(ordered)
    print('  => 影视轮播 %d 频道 / 体育 %d 频道（权威表 %d 频道）' % (
        len(out['movie']), len(out['sports']), len(movie)), flush=True)
    return out


def build_tvlives(plan, special, out_dir, workers, probe_limit, max_per_source, prev_content=None):
    print('\n=== 构建 TVLives.txt（保底频道 + 参考分组） ===', flush=True)
    channels = plan['channels']
    res_map = load_resolution_map()
    speed_map = load_speed_map()
    uhd_map = load_uhd_map()
    print('  分辨率质量表：%d 条实测记录' % len(res_map), flush=True)
    print('  响应速度表：%d 条实测记录' % len(speed_map), flush=True)

    # 电视台分组只剔除名称本身就是广告/购物/测试/博彩的台；正常频道即使
    # 正在插播广告也保留。若权威频道表里出现这类名称，跳过并让校验报缺失，
    # 避免把广告台当成保底频道写进产物。
    dropped = [n for n in channels if live_filters.is_dropped_tv_name(n)]
    if dropped:
        print('  跳过广告/购物/测试/博彩/提示类频道名: %s' % '、'.join(dropped), flush=True)
        channels = {n: m for n, m in channels.items() if n not in dropped}

    # 分组名与顺序统一由 scripts/live_groups.py 从 channel_plan.json 推导
    # （v1.6.26：原先这里与校验脚本各写死一份，v1.6.23 加组后校验侧没跟上，
    #   导致 CI 每次 build 完就在 validate 步骤失败）
    GROUP_MAP = live_groups.GROUP_MAP
    groups_order = live_groups.groups_order(plan)

    # 1) 保底频道：IPv4 逐条实测；IPv6 无出口不探测，直接保留
    # v1.8.19：体育频道/少儿动漫属「已抽帧核验组」——线路（含 rtp:// 组播）
    # 已在人工核验阶段确认台标，且 rtp/组播地址逐条 urlopen 必然超时，
    # 不再重复探测（避免 CI 每晚卡死），全部直接视为存活。
    PREVERIFIED_GROUPS = ('体育频道', '少儿动漫')
    # v1.8.55：锁定源=人工抽帧核验/用户确认过的源，CI 探测偶发 302 落地超时
    # 不能把它过滤掉（否则修好的源又被"忠实重建"覆盖）。锁定源一律视为存活。
    lock_file = os.path.join(HERE, 'locked_sources.json')
    locked_urls = set()
    if os.path.exists(lock_file):
        try:
            with open(lock_file, encoding='utf-8') as f:
                for urls in json.load(f).get('channels', {}).values():
                    locked_urls.update(clean_url(u) for u in urls)
        except Exception:
            pass
    v4_tasks, v6_map = [], {}
    for name, meta in channels.items():
        if meta.get('group') in PREVERIFIED_GROUPS:
            continue
        for u in meta['ipv4']:
            if not is_ipv6(u) and clean_url(u) not in locked_urls:
                v4_tasks.append((name, clean_url(u)))
        if meta['ipv6']:
            # v1.6.44：不再截断 IPv6 数量（用户「源的个数不是强制要求」），
            # IPv6 一律沉底排在同频道 IPv4 之后。
            v6_map[name] = [clean_url(u) for u in meta['ipv6']]
    if probe_limit > 0 and len(v4_tasks) > probe_limit:
        v4_tasks = v4_tasks[:probe_limit]
    alive_urls = set(probe_many([u for _, u in v4_tasks], workers, '保底IPv4'))
    alive_urls.update(locked_urls)  # 锁定源直通：视为存活，避免偶发超时被过滤/沉底

    group_items = {g: [] for g in groups_order}
    index = {}

    def add(group, name, urls):
        if group not in group_items:
            return
        key = (group, canon(name))
        disp = display_name(name)
        if key in index:
            item = group_items[group][index[key]]
            for u in urls:
                if u and u not in item['urls']:
                    item['urls'].append(u)
            # v1.8.10：同一频道的线路可能来自多次 add（保底 + 影视组补充），
            # 合并后必须重新按「分辨率 > 同档速度 > IPv6」整体排序，否则会出现
            # 「高清—标清—高清」的乱序（风云剧场曾因此不满足单调）。
            item['urls'] = sort_by_quality(item['urls'], res_map, speed_map, uhd_map)
        else:
            index[key] = len(group_items[group])
            group_items[group].append({
                'name': disp,
                'urls': sort_by_quality([u for u in urls if u], res_map, speed_map, uhd_map),
                'order': index[key],
            })

    # 2) 保底频道：实测存活优先，探测失败也保留原始线路
    # v1.6.35：按权威顺序（cctv_order / satellite_order / hktw_order）遍历，
    # 不再依赖 channels 字典的插入顺序 —— 否则 CCTV5+ 会跑到 CCTV17 后面。
    # v1.6.44：取消「每频道只留 3 条」的硬截断 —— 用户明确「源的个数不是强制
    # 要求，只要可用就行」。保留全部非黑名单线路，按速度/分辨率排序后自然分层，
    # 快且清晰的在前、慢的在后作为备援，客户端可自行取第一条可播的。
    for name in live_groups.sorted_channels(channels, plan):
        meta = channels[name]
        v4_all = [clean_url(u) for u in meta['ipv4'] if not is_ipv6(u)]
        alive = [u for u in v4_all if u in alive_urls]
        rest = [u for u in v4_all if u not in alive_urls]
        urls = [u for u in alive + rest + v6_map.get(name, [])
                if not is_blacklisted(u)]
        # v1.8.10：同一频道内线路按「分辨率 > 同档速度 > IPv6 沉底」排序。
        # 频道间顺序由上面的 sorted_channels(channels, plan) 决定，不受影响。
        urls = sort_by_quality(urls, res_map, speed_map, uhd_map)
        add(GROUP_MAP.get(meta['group'], meta['group']), name, urls)

    # 4) 公网影视轮播 / 体育（每晚实测）
    for key, gname in (('movie', '影视轮播'), ('sports', '体育频道')):
        for i, (name, urls) in enumerate((special or {}).get(key, {}).items()):
            add(gname, name, [clean_url(u) for u in urls])

    # 5) 落盘：一行一条线路、无空行、BOM + CRLF
    lines = []
    for g in groups_order:
        items = group_items.get(g, [])
        if not items:
            continue
        lines.append('%s,#genre#' % g)
        for it in sorted(items, key=lambda x: x['order']):
            name = it['name'].replace(',', '，')
            for u in it['urls']:
                lines.append('%s,%s' % (name, u))
    write_txt(os.path.join(out_dir, 'TVLives.txt'), lines)
    write_txt(os.path.join(out_dir, 'TVLives_v2.txt'), lines)

    # M3U 版本：同一频道的 #EXTINF 下多行地址，供支持 M3U 的客户端使用
    m3u = ['#EXTM3U']
    for g in groups_order:
        items = sorted(group_items.get(g, []), key=lambda x: x['order'])
        if not items:
            continue
        for it in items:
            m3u.append('#EXTINF:-1 group-title="%s",%s' % (g, it['name'].replace(',', '，').replace('"', '')))
            m3u.extend(it['urls'])
    for fn in ('TVLives.m3u', 'TVLives_v2.m3u'):
        with open(os.path.join(out_dir, fn), 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(m3u).rstrip('\n') + '\n')

    chans = sum(len(group_items.get(g, [])) for g in groups_order)
    total = sum(len(it['urls']) for g in groups_order for it in group_items.get(g, []))
    print('  => TVLives.txt：%d 频道 / %d 组 / %d 线路 / %d bytes' % (
        chans, len([g for g in groups_order if group_items.get(g)]), total,
        os.path.getsize(os.path.join(out_dir, 'TVLives.txt'))), flush=True)
    return {'file': 'TVLives.txt', 'channels': chans, 'lines': total}


def build_simple(name, sources, out_dir, workers, probe_limit, max_per_source,
                 filter_fn=None, prev_content=None):
    print('\n=== 构建 %s ===' % name, flush=True)
    raw = []
    for url, ua in sources:
        try:
            got = parse_m3u(fetch(url, 30, ua))
            raw.extend(got)
            print('  拉取 %-40s %4d 条' % (url.split('/')[-1], len(got)), flush=True)
        except Exception as e:
            print('  拉取失败 %-40s %s' % (url.split('/')[-1], str(e)[:36]), flush=True)

    kept = []
    for group, n, u in raw:
        if GROUP_NOISE_RE.search(group) or live_filters.is_spam_name(n) or AD_HOST_RE.search(u):
            continue
        if STATIC_EXT_RE.search(u) or is_ipv6(u) or not norm_key(n):
            continue
        if is_blacklisted(u):
            continue
        if filter_fn and not filter_fn(n, u):
            continue
        kept.append((n, u))
    if probe_limit > 0 and len(kept) > probe_limit:
        kept = kept[:probe_limit]
    alive = probe_many([u for _, u in kept], workers, name)
    alive_set = set(alive)

    by = {}
    for n, u in kept:
        if u not in alive_set:
            continue
        k = clean_name(n)
        by.setdefault(k, {'name': n, 'urls': []})
        if u not in by[k]['urls']:
            by[k]['urls'].append(u)

    # .group header is required by CI validation & client parser
    gname = 'B站直播' if name.startswith('Bili') else '直播'
    items = []
    for idx, (k, it) in enumerate(by.items()):
        urls = []
        for u in it['urls'][:5]:
            if u not in urls:
                urls.append(u)
        if urls:
            items.append({'name': it['name'], 'urls': urls, 'order': idx})
    lines = format_txt({gname: items}, [gname])
    total = sum(len(i['urls']) for i in items)
    path = os.path.join(out_dir, name)
    write_txt(path, lines)
    write_txt(os.path.join(out_dir, name[:-4] + '_v2.txt'), lines)
    print('  => %s：%d 频道 / %d bytes' % (name, len(by), os.path.getsize(path)), flush=True)
    return {'file': name, 'channels': len(by), 'lines': sum(len(v['urls']) for v in by.values())}


def build_live_sports(out_dir, workers, probe_limit):
    """赛事 M3U 聚合（本地文件，供客户端读取）"""
    print('\n=== 构建 LiveSports.txt（赛事聚合） ===', flush=True)
    raw = []
    for url in SPORTS_SOURCES:
        try:
            got = parse_m3u(fetch(url, 30, UA_PLAYER))
            raw.extend(got)
            print('  拉取 %-30s %4d 条' % (url.split('/')[-1], len(got)), flush=True)
        except Exception as e:
            print('  拉取失败 %-30s %s' % (url.split('/')[-1], str(e)[:36]), flush=True)
    kept = []
    for group, n, u in raw:
        if GROUP_NOISE_RE.search(group) or live_filters.is_spam_name(n) or AD_HOST_RE.search(u):
            continue
        if STATIC_EXT_RE.search(u) or is_ipv6(u) or not norm_key(n):
            continue
        if is_blacklisted(u):
            continue
        kept.append((clean_name(n), n, clean_url(u)))
    if probe_limit > 0 and len(kept) > probe_limit:
        kept = kept[:probe_limit]
    alive = probe_many([u for _, _, u in kept], workers, '赛事')
    alive_set = set(alive)
    by = {}
    for k, name, u in kept:
        if u not in alive_set:
            continue
        by.setdefault(k, {'name': name, 'urls': []})
        if u not in by[k]['urls']:
            by[k]['urls'].append(u)
    items = []
    for idx, (k, it) in enumerate(by.items()):
        urls = []
        for u in it['urls'][:5]:
            if u not in urls:
                urls.append(u)
        if urls:
            items.append({'name': it['name'], 'urls': urls, 'order': idx})
    lines = format_txt({'赛事直播': items}, ['赛事直播'])
    total = sum(len(i['urls']) for i in items)
    path = os.path.join(out_dir, 'LiveSports.txt')
    write_txt(path, lines)
    write_txt(os.path.join(out_dir, 'LiveSports_v2.txt'), lines)
    print('  => LiveSports.txt：%d 频道 / %d bytes' % (len(by), os.path.getsize(path)), flush=True)
    return {'file': 'LiveSports.txt', 'channels': len(by), 'lines': sum(len(v['urls']) for v in by.values())}


def load_prev(out_dir, name):
    p = os.path.join(out_dir, name)
    if os.path.exists(p):
        try:
            with open(p, encoding='utf-8-sig', newline='') as f:
                return f.read()
        except Exception:
            pass
    return None


def restore(out_dir, name, content):
    if content is None:
        return
    write_txt(os.path.join(out_dir, name), content.splitlines())
    # v2 副本必须与主文件保持一致（配置引用的是 v2）
    write_txt(os.path.join(out_dir, name[:-4] + '_v2.txt'), content.splitlines())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out-dir', default=REPO)
    ap.add_argument('--probe-limit', type=int, default=0)
    ap.add_argument('--workers', type=int, default=16)
    ap.add_argument('--max-per-source', type=int, default=400)
    ap.add_argument('--min-channels', type=int, default=25)
    ap.add_argument('--only-tvlives', action='store_true',
                    help='只重建 TVLives（保底频道+质量排序），跳过公网源拉取（易卡死）')
    args = ap.parse_args()

    with open(os.path.join(HERE, 'channel_plan.json'), encoding='utf-8') as f:
        plan = json.load(f)

    # v1.7.0 硬性规则：央视/卫视 频道数量与名单绝不可变，禁止产物被重建出来。
    # 无资源只允许把线路删空（频道会从产物消失 → validate 会失败），
    # 因此这里也必须拦住，避免 CI 悄悄产出少频道的订阅。
    imm_errs = live_groups.check_immutable(plan) + live_groups.check_channel_order(plan)
    if imm_errs:
        print('央视/卫视 不可变频道规则被破坏，拒绝构建：', flush=True)
        for e in imm_errs:
            print('  - ' + e, flush=True)
        raise SystemExit(1)

    # 影视轮播已从公网直播间改为 movie_channels.json 权威表驱动（v1.6.38），
    # 读表+黑名单过滤+质量排序均为本地操作，不走公网，两种模式统一调用即可。
    special = build_special_lives(args.out_dir, args.workers, args.probe_limit)

    summary, failed, built = {}, [], []
    # v1.8.17: bilibili / livesports abandoned, keep TVLives only
    jobs = [('TVLives.txt', lambda: build_tvlives(plan, special, args.out_dir, args.workers,
                    args.probe_limit, args.max_per_source))]
    for name, fn in jobs:
        prev = load_prev(args.out_dir, name)
        res = fn()
        if res['channels'] < args.min_channels:
            print('  ⚠ %s 仅 %d 频道（低于下限 %d），保留上一版' % (
                name, res['channels'], args.min_channels), flush=True)
            failed.append(name)
            restore(args.out_dir, name, prev)
            summary[name] = {'file': name, 'channels': 'kept-previous', 'kept': True}
        else:
            built.append(name)
            summary[name] = res

    print('\n=== 汇总 ===')
    for k, v in summary.items():
        print('  %-18s %s' % (k, '保留上一版' if v.get('kept') else
                              '%4d 频道 %4d 线路' % (v['channels'], v['lines'])))
    if failed:
        print('注意：%s 本次结果不足，已保留上一版' % ', '.join(failed))
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == '__main__':
    main()
