#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""按影视仓（FongMi/TV）的真实逻辑，端到端验证「红果短剧」CMS 站点。

复刻影视仓 type=1（苹果CMS）的调用序列：
  1. GET {api}                     → 分类列表 class[]（type_id / type_name）
  2. GET {api}?ac=videolist&t=..   → 分类内容 list[]
  3. GET {api}?ac=detail&ids=..     → 详情 + 播放地址
并按 SiteApi.setTypes() 的规则校验 categories 过滤：
  - 站点配了 categories → 用配置名去 map 爬虫的 type_name，匹配不上的会被丢掉
  - 若全部匹配不上 → 分类被覆盖成空（这正是历史上「无分类」的成因）

同时校验 Result.fromJson 的解析要求（class/list/filters 结构）。
"""
import io
import json
import os
import re
import sys
import urllib3

urllib3.disable_warnings()
import requests

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = {"User-Agent": "Mozilla/5.0"}


def get_json(url, params=None):
    r = requests.get(url, params=params, timeout=25, headers=UA, verify=False)
    r.raise_for_status()
    return r.json()


def check_site(site):
    api = site["api"]
    name = site.get("name")
    cats_cfg = site.get("categories") or []
    out = {"name": name, "api": api, "ok": True, "msg": []}

    # 1. 分类列表
    try:
        d = get_json(api)
    except Exception as e:
        out["ok"] = False
        out["msg"].append("分类请求失败: %s" % type(e).__name__)
        return out
    cls = [c for c in (d.get("class") or []) if isinstance(c, dict)]
    if not cls:
        out["ok"] = False
        out["msg"].append("源未返回 class")
        return out
    out["msg"].append("源分类数=%d" % len(cls))

    # 2. setTypes 过滤：配置名 → type_name 精确匹配
    by_name = {str(c.get("type_name")): c for c in cls}
    if cats_cfg:
        matched = [(n, by_name[n]) for n in cats_cfg if n in by_name]
        missing = [n for n in cats_cfg if n not in by_name]
        out["msg"].append("categories 匹配 %d/%d%s" % (
            len(matched), len(cats_cfg),
            ("  未匹配=%s" % missing) if missing else ""))
        if not matched:
            out["ok"] = False
            out["msg"].append("★ categories 全部匹配不上 → 分类会被覆盖成空")
            return out
    else:
        matched = [(str(c.get("type_name")), c) for c in cls]

    # 3. 逐分类取内容
    total_items = 0
    for cname, c in matched[:4]:
        tid = c.get("type_id")
        try:
            lst = get_json(api, {"ac": "videolist", "t": tid, "pg": 1})
        except Exception as e:
            out["msg"].append("  %s: 列表失败 %s" % (cname, type(e).__name__))
            continue
        items = lst.get("list") or []
        total_items += len(items)
        first = items[0].get("vod_name", "")[:26] if items else "-"
        out["msg"].append("  %-12s 条=%-3d 总数=%-7s 首条=%s" % (
            cname, len(items), lst.get("total"), first))

        # 4. 详情 + 播放地址
        if items:
            vid = items[0].get("vod_id")
            try:
                det = get_json(api, {"ac": "detail", "ids": vid})
                v = (det.get("list") or [{}])[0]
                pu = v.get("vod_play_url") or ""
                urls = []
                for line in pu.split("$$$"):
                    parts = line.split("$")
                    if len(parts) >= 2 and parts[1].startswith("http"):
                        urls.append(parts[1])
                if not urls:
                    out["msg"].append("    详情无播放地址")
                    out["ok"] = False
                else:
                    for u in urls[:2]:
                        try:
                            rr = requests.get(u, timeout=20, headers=UA,
                                             stream=True, allow_redirects=True,
                                             verify=False)
                            ct = rr.headers.get("content-type", "")
                            good = rr.status_code == 200 and (
                                "mpegurl" in ct or "mp4" in ct)
                            out["msg"].append("    播放 HTTP%s %s %s" % (
                                rr.status_code, ct[:24], "✓" if good else "✗"))
                            if good:
                                break
                            rr.close()
                        except Exception as e:
                            out["msg"].append("    播放失败 %s" % type(e).__name__)
            except Exception as e:
                out["msg"].append("    详情失败 %s" % type(e).__name__)
                out["ok"] = False
        if total_items:
            break

    if total_items == 0:
        out["ok"] = False
        out["msg"].append("★ 分类下无任何内容")
    return out


def main():
    target = sys.argv[1] if len(sys.argv) > 1 else "YSCv3/YSCSites_v2.json"
    p = os.path.join(REPO, target)
    d = json.load(io.open(p, encoding="utf-8-sig"))
    hg = [s for s in d.get("sites", []) if isinstance(s, dict)
          and str(s.get("key", "")).startswith("红果短剧")]
    if not hg:
        print("未找到红果条目")
        return 1
    allok = True
    for s in hg:
        print("=" * 62)
        r = check_site(s)
        print("【%s】type=%s" % (r["name"], s.get("type")))
        for m in r["msg"]:
            print("   " + m)
        print("   → %s" % ("PASS" if r["ok"] else "FAIL"))
        if not r["ok"]:
            allok = False
    print("=" * 62)
    print("总体：%s" % ("ALL PASS" if allok else "HAS FAIL"))
    return 0 if allok else 1


if __name__ == "__main__":
    sys.exit(main())
