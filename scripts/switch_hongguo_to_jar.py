#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把「红果短剧」站点从 py 采集站切换为上游原生 jar 实现 csp_HongGuo。

背景
----
影视仓 SiteApi.homeContent() 对 type==3 的站点依次调用
    spider.homeContent(true)  和  spider.homeVideoContent()
并且 result 的赋值在这两个调用之后。任一调用抛异常 -> 整个站点加载失败
-> 「推荐为空 + 无分类」同时出现（Result.objectFrom 捕获所有异常返回 empty()）。

而 py 站点还依赖影视仓的 Chaquopy(Python) 运行时模块，该模块在部分客户端上
缺失/版本不匹配，所有 py 站点会全线失效。

上游「小米」线路提供的 jar 内含原生实现 csp_HongGuo（379 个 csp 类，
含 HongGuoV5 / HongGuoCenc / HongguoDm 弹幕 / HongGuoSign），
走 jar 完全不依赖 Python 运行时，是更稳的实现。

本脚本做两件事（字符级替换，保留 BOM + CRLF）：
1. 主线路配置：红果短剧 -> api=csp_HongGuo + jar=小米 jar（含 md5）
2. 其余配置（含 xiaosa/api.json）保持 py 版不动，作为备胎
"""
import io
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 上游小米 jar：md5 97a855a3c8afa87b82a0fac5bdf26ba2（已在本地落盘为 spider/xiaomi_hg.txt）
JAR_LOCAL = os.path.join(REPO, "spider", "xiaomi_hg.txt")
JAR_MD5 = "97a855a3c8afa87b82a0fac5bdf26ba2"
JAR_URL = "https://cdn.jsdelivr.net/gh/amygoTV/MyTV@master/spider/xiaomi_hg.txt;md5;" + JAR_MD5

# 使用原生 csp_HongGuo 的主线路配置
MAIN_FILES = [
    "YSCv3/YSCSites_v2.json",
    "YSCv3/YSCSites.json",
    "YSCv2/YSCSites.json",
    "YSCSites.json",
    "TVBoxDesktop.json",
    "DesktopShell/config/YSCSites.json",
    "DesktopShell/config/TVBoxDesktop.json",
    "DesktopShell/seed/subscription.json",
]

OLD_API = "https://cdn.jsdelivr.net/gh/amygoTV/MyTV@master/xiaosa/api/hongguo.py"
NEW_API = "csp_HongGuo"

# 红果站点对象里要插入的 jar + ext 字段（紧跟 api 行之后，自带尾逗号）
EXT_BLOCK = (
    '\n      "jar": "%s",\n'
    '      "ext": {\n'
    '        "danmu": true,\n'
    '        "danmu_api": "https://dm.211.li/nonay"\n'
    '      },' % JAR_URL
)


def read_raw(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    has_bom = raw[:3] == b"\xef\xbb\xbf"
    crlf = b"\r\n" in raw
    text = raw.decode("utf-8-sig")
    return text, has_bom, crlf


def write_raw(path, text, has_bom, crlf):
    data = text.encode("utf-8")
    if has_bom:
        data = b"\xef\xbb\xbf" + data
    if crlf:
        data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    with open(path, "wb") as fh:
        fh.write(data)


def find_site_object(text, key_name):
    """返回红果站点对象在文本中的 (start, end) 区间（花括号包裹）。"""
    needle = '"key": "%s"' % key_name
    k = text.find(needle)
    if k < 0:
        return None
    # 花括号一定在 key 之前
    start = text.rfind("{", 0, k)
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return (start, i + 1)
    return None


def patch_file(rel):
    path = os.path.join(REPO, rel)
    if not os.path.exists(path):
        return "skip(not found)"
    text, has_bom, crlf = read_raw(path)
    span = find_site_object(text, "红果短剧")
    if span is None:
        return "skip(no site)"
    start, end = span
    obj = text[start:end]
    if NEW_API in obj:
        return "already"
    if OLD_API not in obj:
        return "skip(api differs)"
    # 替换 api 值
    new_obj = obj.replace('"api": "%s"' % OLD_API, '"api": "%s"' % NEW_API)
    # 在 api 行之后插入 jar + ext（api 行自带尾逗号的情况）
    api_line = '      "api": "%s",' % NEW_API
    if api_line in new_obj:
        new_obj = new_obj.replace(api_line, api_line + EXT_BLOCK, 1)
    else:
        # api 是最后一项（无尾逗号）→ 插入块需自带前导逗号、去掉尾逗号
        api_line2 = '      "api": "%s"' % NEW_API
        block = EXT_BLOCK.rstrip(",")
        new_obj = new_obj.replace(api_line2, api_line2 + "," + block, 1)
    text2 = text[:start] + new_obj + text[end:]
    # 校验 JSON
    import json
    json.loads(text2)
    write_raw(path, text2, has_bom, crlf)
    return "patched"


def main():
    if not os.path.exists(JAR_LOCAL):
        print("FATAL: local jar missing: %s" % JAR_LOCAL)
        return 1
    import hashlib
    with open(JAR_LOCAL, "rb") as fh:
        local_md5 = hashlib.md5(fh.read()).hexdigest()
    if local_md5 != JAR_MD5:
        print("FATAL: jar md5 mismatch: local=%s expected=%s" % (local_md5, JAR_MD5))
        return 1
    print("jar md5 ok: %s" % local_md5)
    changed = []
    for rel in MAIN_FILES:
        res = patch_file(rel)
        print("  %-42s %s" % (rel, res))
        if res == "patched":
            changed.append(rel)
    print("\nchanged: %d file(s)" % len(changed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
