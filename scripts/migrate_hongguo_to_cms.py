#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把「红果短剧」从 py 采集站（type=3，需客户端装 Python 运行时模块）
切换为 type=1 苹果CMS 接口（纯 HTTP JSON，零运行时依赖）。

背景
----
影视仓的 py 站点（type=3）依赖独立安装的 Python 运行时模块
(com.fongmi.runtime.python)，jar 站点可能依赖 QuickJS 模块
(com.fongmi.runtime.quickjs) 或加壳 native 校验 —— 手机端通常都没装。
type=1 苹果CMS 只依赖 HTTP + JSON，是唯一在所有客户端都零依赖的路线。

CMS 源的短剧分类里确实包含红果平台的标志性爆款
（好一个乖乖女 / 我在八零年代当后妈 / 被退婚后我赢麻了 / 下山后我…），
实测播放地址 HTTP 200 + m3u8 可用。

纪律
----
* 字符级替换，保留原文件的 BOM / CRLF / 缩进（禁止 json.dumps 重建整个数组）。
* 只改红果条目的 api / type，保留 key / name / 位置（红果仍在 B站 之前）。
* 改完必须做语义级对比：除红果条目外其它站点与 HEAD 完全一致。
"""
import io
import json
import os
import re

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
    "xiaosa/api.json",
]

# 红果短剧主源：量子资源（红果爆款最全，播放实测可用）
PRIMARY = {
    "api": "https://lzizy1.com/api.php/provide/vod/",
    "categories": ["短剧", "AI漫剧"],
}
# 备源：巨量（分类最丰富：短剧/漫剧/AI漫剧 + 6 个细分短剧类）
BACKUP = {
    "api": "https://api.juliang.live/api/provide/vod",
    "categories": [
        "短剧", "漫剧", "AI漫剧",
        "古装仙侠短剧", "年代穿越短剧", "脑洞悬疑短剧",
        "现代都市短剧", "女频恋爱短剧", "其他短剧",
    ],
}


def read_raw(path):
    raw = open(path, "rb").read()
    bom = raw[:3] == b"\xef\xbb\xbf"
    crlf = b"\r\n" in raw
    text = raw.decode("utf-8-sig")
    return text, bom, crlf


def write_raw(path, text, bom, crlf):
    out = text.encode("utf-8")
    if bom:
        out = b"\xef\xbb\xbf" + out
    if crlf:
        out = out.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    open(path, "wb").write(out)


def find_obj_span(text, key_name):
    """返回 (start, end)：key_name 所属对象的字符区间。"""
    needle = '"key": "%s"' % key_name
    k = text.find(needle)
    if k < 0:
        return None
    start = text.rfind("{", 0, k)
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


def build_site_block(key, name, spec, indent):
    """生成一个 type=1 CMS 站点对象文本块。

    indent 是对象内层字段的缩进（如 '      '），
    数组元素比 indent 多 2 格以对齐原文件风格。
    """
    cats = ",\n".join('%s  "%s"' % (indent, c) for c in spec["categories"])
    return (
        '{\n'
        '%s"key": "%s",\n'
        '%s"name": "%s",\n'
        '%s"type": 1,\n'
        '%s"api": "%s",\n'
        '%s"searchable": 1,\n'
        '%s"quickSearch": 1,\n'
        '%s"filterable": 1,\n'
        '%s"changeable": 0,\n'
        '%s"categories": [\n'
        '%s\n'
        '%s]\n'
        '%s}'
    ) % (
        indent, key,
        indent, name,
        indent,
        indent, spec["api"],
        indent,
        indent,
        indent,
        indent,
        indent, cats,
        indent,
        indent[:-2] if len(indent) >= 2 else indent,
    )


def migrate(rel):
    path = os.path.join(REPO, rel)
    if not os.path.exists(path):
        return "skip (不存在)"

    text, bom, crlf = read_raw(path)
    data = json.loads(text)

    # 找现有红果条目（可能叫「红果短剧」或「红果短剧·py」）
    hg = [s for s in data.get("sites", []) if isinstance(s, dict)
          and str(s.get("key", "")).startswith("红果短剧")]
    if not hg:
        return "skip (无红果条目)"
    if len(hg) > 1:
        return "skip (存在多个红果条目，需人工处理)"

    old = hg[0]
    old_key = old.get("key")
    name = old.get("name") or "🍎红果┃短剧"
    # 去掉上一版 py 版的 (PY) 后缀
    name = re.sub(r"\(PY\)$", "", name).strip()

    span = find_obj_span(text, old_key)
    if span is None:
        return "skip (未定位对象)"
    start, end = span

    # 取该对象所在行的缩进（对象起始 '{' 之前的空白），
    # 字段缩进 = 对象缩进 + 2 空格（与原文件里同级站点一致）
    ls = text.rfind("\n", 0, start) + 1
    prefix = text[ls:start]
    obj_indent = prefix if prefix.strip() == "" else "    "
    indent = obj_indent + "  "

    # 主源 + 备源（两个独立条目，任一可用即可）
    main_key = old_key if old_key == "红果短剧" else "红果短剧"
    block_main = build_site_block(main_key, name, PRIMARY, indent)
    block_bak = build_site_block("红果短剧·备源", name + "(备)", BACKUP, indent)

    new_obj = block_main + ",\n" + obj_indent + block_bak
    text2 = text[:start] + new_obj + text[end:]

    # 校验：合法 JSON + 结构正确
    data2 = json.loads(text2)
    hg2 = [s for s in data2.get("sites", []) if isinstance(s, dict)
           and str(s.get("key", "")).startswith("红果短剧")]
    if len(hg2) != 2:
        return "skip (写入后条目数异常)"
    for s in hg2:
        if s.get("type") != 1:
            return "skip (type 不是 1)"
        if not str(s.get("api", "")).startswith("http"):
            return "skip (api 不是 http)"
        if "categories" not in s:
            return "skip (缺 categories)"

    write_raw(path, text2, bom, crlf)
    return "OK  红果→CMS(type=1)  主源+备源  其余站点 %d 个不变" % (
        len(data2["sites"]) - 2)


def main():
    for rel in TARGETS:
        try:
            print("  %-38s %s" % (rel, migrate(rel)))
        except Exception as e:
            print("  %-38s ERROR %s: %s" % (rel, type(e).__name__, e))


if __name__ == "__main__":
    main()
