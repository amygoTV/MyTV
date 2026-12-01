#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在王炸资源等主线路配置里并列放置两个红果条目：jar 版 + py 版。

背景
----
诊断显示：吃瓜看球 / 比赛回放 / 一直播 / 少儿动漫 / 红果短剧 这一整批 jar 站点
在用户客户端上同时为空，说明故障点不在 py / jar 的形态差异，而在所有 jar 站点的
共同前置环节（jar 下载 / 加壳 native 校验 / 架构 / 客户端版本）。

而 jar 版红果用的是**另一个 jar**（xiaomi_hg.txt，不加壳），
py 版红果走的是**完全不同的技术栈**（Python 运行时）。
两者任一可用，红果就能显示；两者都空，则可确定是客户端环境问题。

做法：jar 版保留为主条目（key=红果短剧），py 版作为并列条目（key=红果短剧·py）。
采用「原文本块复制 + 逐行删 jar/ext」的方式，完整保留原文件缩进与格式，
diff 仅为 +10 行/文件，不产生任何无关改动。
"""
import io
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TARGETS = [
    "YSCv3/YSCSites_v2.json",
    "YSCv3/YSCSites.json",
    "YSCv2/YSCSites.json",
    "YSCSites.json",
    "TVBoxDesktop.json",
    "DesktopShell/config/YSCSites.json",
    "DesktopShell/config/TVBoxDesktop.json",
    "DesktopShell/seed/subscription.json",
]

PY_KEY = "红果短剧·py"
PY_NAME = "🍎红果┃短剧(PY)"
PY_API = "https://cdn.jsdelivr.net/gh/amygoTV/MyTV@master/xiaosa/api/hongguo.py"


def find_obj(text, key_name):
    """返回 key_name 所属对象的 (start, end) 区间（花括号包裹）。"""
    needle = '"key": "%s"' % key_name
    k = text.find(needle)
    if k < 0:
        return None
    start = text.rfind("{", 0, k)
    if start < 0:
        return None
    depth, in_str, esc = 0, False, False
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


def strip_jar_ext(obj):
    """逐行删除 jar 行与 ext 块，保持其余行原样不动。"""
    out, skip = [], False
    for ln in obj.split("\n"):
        if '"jar":' in ln:
            skip = True
            continue
        if skip:
            if '"ext": {' in ln:
                continue
            if ln.strip() == "},":
                skip = False
                continue
            continue
        out.append(ln)
    return "\n".join(out)


def patch(rel):
    path = os.path.join(REPO, rel)
    if not os.path.exists(path):
        return "skip(missing)"
    with open(path, "rb") as fh:
        raw = fh.read()
    bom = raw[:3] == b"\xef\xbb\xbf"
    crlf = b"\r\n" in raw
    text = raw.decode("utf-8-sig")

    if PY_KEY in text:
        return "already"
    span = find_obj(text, "红果短剧")
    if span is None:
        return "skip(no site)"
    start, end = span
    obj = text[start:end]

    py = obj.replace('"key": "红果短剧"', '"key": "%s"' % PY_KEY, 1)
    py = py.replace('"name": "🍎红果┃短剧"', '"name": "%s"' % PY_NAME, 1)
    py = py.replace('"api": "csp_HongGuo"', '"api": "%s"' % PY_API, 1)
    py = strip_jar_ext(py)

    new_text = text[:end] + ",\n" + py + text[end:]
    # 对齐缩进：新块首行 { 与同级站点一致
    line_start = new_text.rfind("\n", 0, new_text.find('"key": "%s"' % PY_KEY)) + 1
    brace = new_text.rfind("{", 0, new_text.find('"key": "%s"' % PY_KEY))
    if new_text[line_start:brace] == "":
        new_text = new_text[:line_start] + "    " + new_text[line_start:]

    try:
        json.loads(new_text)
    except Exception as e:
        return "FAIL(json: %s)" % e

    data = new_text.encode("utf-8")
    if bom:
        data = b"\xef\xbb\xbf" + data
    if crlf:
        data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    with open(path, "wb") as fh:
        fh.write(data)
    return "patched"


def main():
    changed = 0
    for rel in TARGETS:
        res = patch(rel)
        print("  %-42s %s" % (rel, res))
        if res == "patched":
            changed += 1
    print("\nchanged: %d" % changed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
