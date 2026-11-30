# -*- coding: utf-8 -*-
"""撤销 v1.6.52 给「红果短剧」加的 categories 字段（对齐上游 xiaosa/api.json）。

影视仓（FongMi/TV）源码 app/src/main/java/com/fongmi/android/tv/api/SiteApi.java：

    private static void setTypes(Site site, Result result) {
        ...
        if (site.getCategories().isEmpty()) return;              // 未配 categories -> 保留爬虫分类
        Map<String, Class> typeByName = new HashMap<>();
        result.getTypes().forEach(t -> typeByName.put(t.getTypeName(), t));
        List<Class> types = site.getCategories().stream()
                .map(typeByName::get).filter(Objects::nonNull).toList();
        result.setTypes(types);                                  // 配了 categories -> 直接覆盖
    }

站点配置里写死 categories，一旦与脚本返回的 type_name 对不上（繁简转换差异、
旧版客户端缺少空列表保护等），types 会变成空列表并把爬虫自己的分类覆盖掉，
表现为「有推荐但无分类」。上游 xiaosa/api.json 的红果短剧条目本来就没有
categories 字段，这里直接对齐上游，让 setTypes 走 site.getCategories().isEmpty()
的早退分支，保留脚本返回的 3 个分类。

按行做字符级删除，保留 BOM/CRLF 与缩进风格，其余内容逐字节不变。
"""

import io
import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET_KEY = "红果短剧"
FIELD = '"categories"'


def find_object_span(lines, key_idx):
    """从 key 所在行向上找到所属对象的起始 '{' 行，向下按花括号配平找结束行。"""
    start = None
    for i in range(key_idx, -1, -1):
        if lines[i].strip() == "{":
            start = i
            break
    if start is None:
        return None
    depth = 0
    for j in range(start, len(lines)):
        depth += lines[j].count("{") - lines[j].count("}")
        if depth == 0:
            return start, j
    return None


def strip_categories(text):
    lines = text.split("\n")
    key_idx = -1
    for i, line in enumerate(lines):
        if ('"key"' in line) and (TARGET_KEY in line):
            key_idx = i
            break
    if key_idx < 0:
        return text, False

    span = find_object_span(lines, key_idx)
    if span is None:
        return text, False
    s, e = span

    # 在对象范围内定位 "categories" 字段
    field_idx = -1
    for i in range(s, e + 1):
        if FIELD in lines[i]:
            field_idx = i
            break
    if field_idx < 0:
        return text, False

    # 该字段可能是单行 "categories": [...] 或跨行的 "categories": [
    end = field_idx
    if "[" in lines[field_idx] and "]" not in lines[field_idx]:
        for j in range(field_idx, e + 1):
            if "]" in lines[j]:
                end = j
                break

    block = lines[field_idx:end + 1]
    # 字段值本身必须是数组
    if "[" not in block[0]:
        return text, False

    # 处理逗号：删掉字段后若前一行以逗号结尾且后一行是 '}' 或 ','，需调整
    prev = lines[field_idx - 1] if field_idx - 1 >= 0 else ""
    nxt = lines[end + 1] if end + 1 < len(lines) else ""

    new_lines = lines[:field_idx] + lines[end + 1:]

    # 情况 A：categories 是最后一个字段 -> 删掉上一行末尾的逗号
    if nxt.strip().startswith("}"):
        k = field_idx - 1
        while k >= 0 and new_lines[k].strip() == "":
            k -= 1
        if k >= 0 and new_lines[k].rstrip().endswith(","):
            new_lines[k] = new_lines[k].rstrip()[:-1]
    # 情况 B：categories 后面还有字段 -> 保留前置逗号，删掉下一行开头的逗号
    else:
        k = end + 1
        if k < len(new_lines) and new_lines[k].strip().startswith(","):
            new_lines[k] = new_lines[k].replace(",", "", 1)

    return "\n".join(new_lines), True


def main():
    os.chdir(REPO)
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
        new_text, hit = strip_categories(text)
        if not hit:
            continue
        try:
            data = json.loads(new_text)
        except Exception as e:
            print("SKIP %s (invalid json: %s)" % (f, e))
            continue
        entry = next((s for s in data.get("sites", []) if TARGET_KEY in str(s.get("key", ""))), None)
        if entry is None:
            continue
        if "categories" in entry:
            print("SKIP %s (still has categories)" % f)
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
