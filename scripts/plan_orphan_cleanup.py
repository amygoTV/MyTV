# -*- coding: utf-8 -*-
"""按 md5 精确判定仓库内哪些 jar/资源文件真正被引用，然后安全删除孤立资源。

判定依据（不靠文件名猜测，避免误删）：
  A. spider jar：配置里声明的 jar URL 带 `;md5;<md5>`，用 md5 精确匹配仓库内文件。
     同 md5 的多个副本（如 spider/fty.txt 与 fty/spider.jar）算「同一个 jar」，
     只在**所有副本都未被引用**时才可删；被引用则保留全部副本。
  B. 其它资源（api 的 .py/.js/.json、live 的 .txt/.m3u 等）：按仓库内相对路径
     在全部跟踪文件内容里做子串匹配，命中即「被引用」。
     对 URL 形式（.../master/<path>）额外做路径与文件名两种匹配。

只输出「可安全删除」的清单，不直接删；删除动作交给单独脚本执行，便于先审阅。
"""

import hashlib
import io
import json
import os
import re
import subprocess
import sys
from collections import defaultdict

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_TOP = {".git", ".github", ".workbuddy", "scripts", "node_modules",
             "MediaShellApp", "_audit", "_frames", ".tmp_upstream"}
SKIP_FILE = {".gitignore", ".gitattributes", ".keep"}


def tracked():
    return [f for f in subprocess.check_output(["git", "ls-files"], text=True).split("\n") if f]


def read_bytes(rel):
    try:
        return open(os.path.join(REPO, rel), "rb").read()
    except OSError:
        return None


def md5_of(rel):
    raw = read_bytes(rel)
    return hashlib.md5(raw).hexdigest() if raw is not None else None


def main():
    os.chdir(REPO)
    files = tracked()

    # ---- 1. 收集所有文本内容（用于子串匹配）----
    texts = {}
    for f in files:
        raw = read_bytes(f)
        if raw is None or b"\x00" in raw[:8192]:
            continue
        for enc in ("utf-8", "utf-8-sig", "gb18030"):
            try:
                texts[f] = raw.decode(enc)
                break
            except Exception:
                continue

    # ---- 2. 收集配置里声明的 jar md5（真正被使用的 jar 集合）----
    used_md5 = set()
    for f, t in texts.items():
        if not f.endswith(".json"):
            continue
        for m in re.finditer(r";md5;([0-9a-fA-F]{32})", t):
            used_md5.add(m.group(1).lower())
        # 也支持 "md5": "xxxx" 形式
        for m in re.finditer(r'"md5"\s*:\s*"([0-9a-fA-F]{32})"', t):
            used_md5.add(m.group(1).lower())
    print("配置中声明的 jar md5 数量: %d" % len(used_md5))

    # ---- 3. jar 类文件：按 md5 判定 ----
    JAR_EXT = (".jar", ".txt")
    jar_candidates = []
    for f in files:
        if f.split("/")[0] in SKIP_TOP or f.startswith("DesktopShell/"):
            continue
        if os.path.basename(f) in SKIP_FILE:
            continue
        if not f.endswith(JAR_EXT):
            continue
        # 排除直播源 txt（TVLives*.txt / BiliLive*.txt / LiveSports*.txt）
        base = os.path.basename(f)
        if re.match(r"^(TVLives|BiliLive|LiveSports)", base):
            continue
        jar_candidates.append(f)

    # 先算 md5 分组
    md5_groups = defaultdict(list)
    for f in jar_candidates:
        h = md5_of(f)
        if h:
            md5_groups[h].append(f)

    # ---- 4. 非 jar 资源：按路径/文件名子串匹配 ----
    other_candidates = []
    for f in files:
        if f.split("/")[0] in SKIP_TOP or f.startswith("DesktopShell/"):
            continue
        if os.path.basename(f) in SKIP_FILE:
            continue
        if f.endswith(JAR_EXT):
            continue
        if os.path.splitext(f)[1].lower() not in (".py", ".js", ".json", ".m3u", ".xml"):
            continue
        other_candidates.append(f)

    def referenced_by_path(res):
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
        return hits

    deletable = []
    kept = []

    # jar：md5 未被任何配置声明 -> 该 md5 的所有副本均可删
    for h, group in sorted(md5_groups.items()):
        if h in used_md5:
            kept.append((h, group, "md5 被配置引用"))
        else:
            deletable.append((h, group, "md5 未被任何配置引用"))

    # 其它资源：按路径引用判定
    for res in sorted(other_candidates):
        hits = referenced_by_path(res)
        if hits:
            kept.append(("", [res], "被引用: %s" % ", ".join(sorted(hits)[:2])))
        else:
            deletable.append(("", [res], "无任何引用"))

    print("\n=== 可安全删除 (%d 组 / %d 文件) ===" % (len(deletable), sum(len(g) for _, g, _ in deletable)))
    total = 0
    for h, group, why in deletable:
        for f in group:
            sz = os.path.getsize(os.path.join(REPO, f))
            total += sz
            print("  %-56s %8d B   [%s]" % (f, sz, why))
    print("  合计: %.1f KB" % (total / 1024.0))

    print("\n=== 保留 (%d 组) ===" % len(kept))
    for h, group, why in kept:
        print("  %-56s %s" % (", ".join(group)[:56], why[:60]))

    out = {"delete": [{"files": g, "reason": w} for _, g, w in deletable]}
    with open("scripts/_orphan_delete_plan.json", "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print("\n删除计划已写入 scripts/_orphan_delete_plan.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
