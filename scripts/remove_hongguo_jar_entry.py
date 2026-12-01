#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""移除红果短剧的 jar 版条目（csp_HongGuo），只保留 py 版。

原因（源码级实证）
------------------
下载的 spider/xiaomi_hg.txt 是**新版小米 jar**，实测其 dex 里 **141 个类引用了
QuickJS 类型**（com.whl.quickjs.wrapper.*），其中就包含 csp_HongGuo 本身
（扫描其 39 个方法的 code_item，4 处引用 quickjs 的 type_idx）。

影视仓的 QuickJS 与 Python 一样是**独立安装的运行时模块**
（RuntimeModule.QUICKJS → com.fongmi.runtime.quickjs，
 compatibilityId = fongmi-quickjs-ng-0.17-v13）。
模块缺失时：
    RuntimeModule.require() → throw new MissingException("QuickJS module is not installed")
→ JarLoader.newSpider() 抛异常 → SpiderLoadException
→ **该 jar 下的所有站点一起空**，客户端提示「爬虫加载失败」。

即：jar 版红果对客户端的要求（装 QuickJS 模块）**比 py 版（装 Chaquopy 模块）更苛刻**，
属于倒退。对照：仓库原有的 spider/xiaomi.txt（旧版小米 jar）实测 0 个类用 QuickJS。

结论：红果回归 py 路线（脚本已改为优先用宿主 self.net，零第三方依赖）。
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

JAR_KEY = "红果短剧"          # jar 版条目（要删）
PY_KEY = "红果短剧·py"        # py 版条目（改名为主条目）


def find_obj(text, key_name):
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


def patch(rel):
    path = os.path.join(REPO, rel)
    if not os.path.exists(path):
        return "skip(missing)"
    with open(path, "rb") as fh:
        raw = fh.read()
    bom = raw[:3] == b"\xef\xbb\xbf"
    crlf = b"\r\n" in raw
    text = raw.decode("utf-8-sig")

    sp_jar = find_obj(text, JAR_KEY)
    sp_py = find_obj(text, PY_KEY)
    if sp_jar is None:
        return "skip(no jar entry)"
    if sp_py is None:
        return "skip(no py entry)"

    # 先把 py 版改名为主条目（文本级替换，保持格式）
    text2 = text.replace('"key": "%s"' % PY_KEY, '"key": "%s"' % JAR_KEY, 1)
    text2 = text2.replace('"name": "🍎红果┃短剧(PY)"', '"name": "🍎红果┃短剧"', 1)

    # 再删除 jar 版条目（连同它前面的分隔逗号）
    sp_jar = find_obj(text2, JAR_KEY)
    # 注意：改名后第一个匹配是 py 版（已改名）。需要找第二个——即带 csp_HongGuo api 的那个
    idx = text2.find('"api": "csp_HongGuo"')
    if idx < 0:
        return "skip(no csp_HongGuo)"
    st = text2.rfind("{", 0, idx)
    depth, in_str, esc = 0, False, False
    en = None
    for i in range(st, len(text2)):
        ch = text2[i]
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
                en = i + 1
                break
    if en is None:
        return "FAIL(parse)"
    # 删除该对象及其前置逗号/换行
    head = text2[:st]
    tail = text2[en:]
    if head.rstrip().endswith(","):
        head = head.rstrip()[:-1] + "\n"
        # 保留缩进：从对象起始行的行首取
        ls = text2.rfind("\n", 0, st) + 1
        indent = text2[ls:st]
        head = text2[:ls].rstrip().rstrip(",") + "\n" + indent
    text3 = head + tail.lstrip("\n").lstrip(",") if False else head + tail
    try:
        json.loads(text3)
    except Exception as e:
        return "FAIL(json: %s)" % e

    data = text3.encode("utf-8")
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
