# -*- coding: utf-8 -*-
"""把「红果短剧」脚本改为 ASCII 文件名，并同步所有配置引用。

背景：jsDelivr 对**中文路径**的缓存键处理有缺陷 —— 即使 purge 成功，
`https://cdn.jsdelivr.net/gh/amygoTV/MyTV@master/xiaosa/api/红果短剧.py`
仍长期返回旧版本（实测连续 4 次 purge + 15 次重试均不刷新，Age 持续增长），
而同一仓库下的纯 ASCII 路径 purge 后立即生效（已用探针文件验证）。

由于影视仓拉取的是 .py 脚本内容，文件名用 ASCII 不影响任何功能，
只是让 CDN 缓存可控、后续更新能立刻生效。

做法：
  1. 复制 xiaosa/api/红果短剧.py -> xiaosa/api/hongguo.py（内容逐字节相同）
  2. 8 份站点汇总里把 api URL 换成 .../xiaosa/api/hongguo.py
  3. 原中文文件保留（xiaosa/api.json 里已有引用它，不动）
"""

import io
import json
import os
import shutil
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = "xiaosa/api/红果短剧.py"
DST = "xiaosa/api/hongguo.py"
OLD_URLS = [
    "https://cdn.jsdelivr.net/gh/amygoTV/MyTV@master/xiaosa/api/%E7%BA%A2%E6%9E%9C%E7%9F%AD%E5%89%A7.py",
    "https://cdn.jsdelivr.net/gh/amygoTV/MyTV@master/xiaosa/api/红果短剧.py",
]
NEW_URL = "https://cdn.jsdelivr.net/gh/amygoTV/MyTV@master/xiaosa/api/hongguo.py"


def main():
    os.chdir(REPO)

    # 1) 复制脚本
    shutil.copy2(SRC, DST)
    print("copied %s -> %s" % (SRC, DST))

    # 2) 替换配置里的 api URL（字符级，保 BOM/CRLF）
    files = [f for f in subprocess.check_output(["git", "ls-files"], text=True).split("\n")
             if f.endswith(".json") and "scripts/" not in f]
    changed = []
    for f in files:
        path = os.path.join(REPO, f)
        try:
            raw = open(path, "rb").read()
        except OSError:
            continue
        has_bom = raw[:3] == b"\xef\xbb\xbf"
        crlf = raw.count(b"\r\n")
        try:
            text = raw.decode("utf-8-sig")
            json.loads(text)
        except Exception:
            continue
        new_text = text
        for old in OLD_URLS:
            new_text = new_text.replace(old, NEW_URL)
        if new_text == text:
            continue
        try:
            json.loads(new_text)
        except Exception as e:
            print("SKIP %s (invalid json: %s)" % (f, e))
            continue
        out = new_text.encode("utf-8")
        if has_bom:
            out = b"\xef\xbb\xbf" + out
        if crlf:
            out = out.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        open(path, "wb").write(out)
        changed.append(f)
        print("patched", f)
    print("\nconfigs patched:", len(changed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
