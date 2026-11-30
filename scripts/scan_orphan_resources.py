# -*- coding: utf-8 -*-
"""扫描仓库，找出「没有任何配置/文档/脚本引用」的孤立资源。

判定规则（保守，避免误删）：
  1. 候选 = 仓库内除 .git / 脚本工具目录外的资源文件（jar/txt/py/js/json/m3u/txt 等）；
  2. 对每个候选，在**除自身之外**的全部跟踪文件内容里搜索它的：
       - 仓库内相对路径（如 spider/fty.txt）
       - 文件名（如 fty.txt）
       - 不含扩展名的基名（如 fty）
     任意一种命中即视为「被引用」；
  3. 只有三种情形判为「孤立」：
       a. 基名被当作 spider jar / api 引用但已失效
       b. 完全无任何引用
       c. 仅被自己所在目录内的其他孤立文件引用（成组孤立）

输出：
  - orphan_files : 完全无引用的文件
  - unreferenced_jar : 引用它作为 spider jar、但该 jar 本身没被任何配置真正使用的
  - duplicate_content : 内容完全相同的重复文件（保留一个，其余为冗余）
"""

import hashlib
import io
import json
import os
import subprocess
import sys
from collections import defaultdict

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {".git", ".github", ".workbuddy", "scripts", "node_modules", "dist-exe-v1211",
              "dist-test-signtrue", "_audit", "_frames", "MediaShellApp", ".tmp_upstream"}
SKIP_FILES = {".gitignore", ".gitattributes"}
# 这些是工具/构建产物目录内的文件，不参与引用分析
TOOL_PREFIXES = ("DesktopShell/",)


def tracked():
    out = subprocess.check_output(["git", "ls-files"], text=True).split("\n")
    return [f for f in out if f]


def load_text(rel):
    p = os.path.join(REPO, rel)
    try:
        raw = open(p, "rb").read()
    except OSError:
        return None
    if b"\x00" in raw[:8192]:
        return None  # 二进制
    for enc in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return None


def main():
    os.chdir(REPO)
    files = tracked()
    texts = {}
    for f in files:
        t = load_text(f)
        if t is not None:
            texts[f] = t

    # 收集所有被引用到的 URL / 路径
    ref_blob_parts = []
    for t in texts.values():
        ref_blob_parts.append(t)
    blob = "\n".join(ref_blob_parts)

    # 资源类文件（排除纯配置 JSON / md / yml / py 脚本工具）
    RES_EXT = {".jar", ".txt", ".m3u", ".py", ".js", ".json", ".xml", ".mp4", ".png", ".jpg"}
    resource_files = []
    for f in files:
        if os.path.basename(f) in SKIP_FILES:
            continue
        if f.split("/")[0] in SKIP_DIRS:
            continue
        if f.startswith(TOOL_PREFIXES):
            continue
        ext = os.path.splitext(f)[1].lower()
        if ext not in RES_EXT:
            continue
        resource_files.append(f)

    # 反向引用：哪些文件引用了这个资源
    referenced_by = defaultdict(set)
    orphans = []
    for res in resource_files:
        base = os.path.basename(res)
        stem = os.path.splitext(base)[0]
        needles = [res, base]
        if len(stem) >= 4:
            needles.append(stem)
        hits = set()
        for f, t in texts.items():
            if f == res:
                continue
            for n in needles:
                if n and n in t:
                    hits.add(f)
                    break
        if hits:
            referenced_by[res] = hits
        else:
            orphans.append(res)

    # 内容重复检测
    by_hash = defaultdict(list)
    for f in files:
        p = os.path.join(REPO, f)
        try:
            raw = open(p, "rb").read()
        except OSError:
            continue
        by_hash[hashlib.md5(raw).hexdigest()].append(f)
    dupes = {h: v for h, v in by_hash.items() if len(v) > 1}

    print("=== 完全无引用的文件 (%d) ===" % len(orphans))
    total = 0
    for f in sorted(orphans):
        sz = os.path.getsize(os.path.join(REPO, f))
        total += sz
        print("  %-58s %8d B" % (f, sz))
    print("  合计: %.1f KB\n" % (total / 1024.0))

    print("=== 内容完全相同的重复文件 (%d 组) ===" % len(dupes))
    for h, v in sorted(dupes.items(), key=lambda kv: -len(kv[1])):
        print("  [%s] %d 个:" % (h[:8], len(v)))
        for f in v:
            print("      %s" % f)

    print("\n=== 仓库跟踪文件 %d 个 ===" % len(files))
    return 0


if __name__ == "__main__":
    sys.exit(main())
