#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""红果短剧「推荐为空 + 无分类页」一次性定位脚本。

用法
----
    python scripts/diagnose_hongguo.py            # 跑全部检查
    python scripts/diagnose_hongguo.py --online   # 额外核对线上产物

背景（影视仓 FongMi/TV 源码级结论）
-----------------------------------
SiteApi.homeContent() 对 type==3 站点：
    String home  = spider.homeContent(true);
    String video = spider.homeVideoContent();
    result = Result.fromJson(home);            // ← 赋值在两个调用之后
    List<Vod> list = Result.fromJson(video).getList();
    if (!list.isEmpty()) result.setList(list);

Result.objectFrom():
    try { return App.gson().fromJson(str, Result.class); }
    catch (Exception e) { return empty(); }     // ← 任何异常 → 空结果

所以「推荐为空 + 无分类」这一个组合症状，只有两种可能：
  A) 站点加载/脚本执行阶段就失败（连 home 都没产出）
  B) home 产出了但 Java 端 Gson 解析抛异常（被 empty() 吞掉）

本脚本分别验证这两层，并给出结论。
"""
import io
import json
import math
import os
import re
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))

OK = "PASS"
BAD = "FAIL"
WARN = "WARN"

results = []


def record(name, status, detail=""):
    results.append((name, status, detail))
    print("  [%s] %-46s %s" % (status, name, detail))


def check_jar_md5():
    """所有配置声明的 jar，md5 必须与本地实际文件一致，否则客户端会反复重下。"""
    print("\n=== 1. jar md5 一致性（客户端加载 jar 的前置条件）===")
    files = [f for f in subprocess.check_output(
        ["git", "ls-files"], cwd=REPO, text=True).split("\n") if f.endswith(".json") and "scripts/" not in f]
    seen = {}
    for f in files:
        p = os.path.join(REPO, f)
        try:
            d = json.load(io.open(p, encoding="utf-8-sig"))
        except Exception:
            continue
        if not isinstance(d, dict):
            continue
        jars = []
        if isinstance(d.get("spider"), str) and d.get("spider"):
            jars.append(d["spider"])
        for s in d.get("sites", []):
            if isinstance(s, dict) and isinstance(s.get("jar"), str) and s.get("jar"):
                jars.append(s["jar"])
        for j in jars:
            parts = j.split(";md5;")
            url = parts[0]
            declared = parts[1].strip() if len(parts) > 1 else ""
            m = re.search(r"/MyTV@[^/]+/(.+)$", url)
            if not m:
                continue
            rel = m.group(1)
            full = os.path.join(REPO, rel)
            if not os.path.exists(full):
                record("jar 存在: " + rel, BAD, "文件缺失")
                continue
            import hashlib
            actual = hashlib.md5(open(full, "rb").read()).hexdigest()
            if rel in seen:
                continue
            seen[rel] = actual == declared
            record("jar md5: " + rel, OK if actual == declared else BAD,
                   "" if actual == declared else "decl=%s actual=%s" % (declared[:10], actual[:10]))
    bad = [k for k, v in seen.items() if not v]
    if bad:
        print("  >>> 有 %d 个 jar md5 不符，客户端会反复重下并可能加载失败" % len(bad))
    return not bad


def check_script_python_layer():
    """Python 端：脚本能否导入、homeContent/homeVideoContent 能否产出可序列化结果。"""
    print("\n=== 2. Python 端脚本执行层 ===")
    path = os.path.join(REPO, "xiaosa", "api", "hongguo.py")
    if not os.path.exists(path):
        record("红果脚本存在", BAD, path)
        return False
    record("红果脚本存在", OK, "xiaosa/api/hongguo.py")

    import types
    import importlib.util
    mod = types.ModuleType("base")
    sub = types.ModuleType("base.spider")

    class Spider:
        def __init__(self):
            self.extend = ""

    sub.Spider = Spider
    mod.spider = sub
    sys.modules["base"] = mod
    sys.modules["base.spider"] = sub

    # 屏蔽第三方库，模拟影视仓（Chaquopy 不带 requests/cryptography）
    import importlib.abc
    BLOCK = {"requests", "cryptography", "Crypto"}

    class Blocker(importlib.abc.MetaPathFinder):
        def find_spec(self, n, p=None, t=None):
            if n.split(".")[0] in BLOCK:
                raise ModuleNotFoundError("No module named '%s'" % n.split(".")[0], name=n.split(".")[0])
            return None

    sys.meta_path.insert(0, Blocker())
    try:
        spec = importlib.util.spec_from_file_location("hg", path)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        record("脚本导入（无 requests/cryptography）", OK)
    except Exception as e:
        record("脚本导入（无 requests/cryptography）", BAD, "%s: %s" % (type(e).__name__, e))
        return False

    s = m.Spider()
    s.init("")
    try:
        home = s.homeContent(True)
        video = s.homeVideoContent()
    except Exception as e:
        record("homeContent/homeVideoContent 调用", BAD, "%s: %s" % (type(e).__name__, e))
        return False

    def enc(c):
        return json.dumps(c, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

    try:
        home_txt = enc(home)
        record("home JSON 可序列化(allow_nan=False)", OK, "len=%d" % len(home_txt))
    except Exception as e:
        record("home JSON 可序列化(allow_nan=False)", BAD, str(e))
        return False
    try:
        video_txt = enc(video)
        record("homeVideo JSON 可序列化", OK, "len=%d" % len(video_txt))
    except Exception as e:
        record("homeVideo JSON 可序列化", BAD, str(e))
        return False

    nclass = len(home.get("class", []))
    nlist = len(home.get("list", []))
    record("分类数", OK if nclass > 0 else BAD, str(nclass))
    record("推荐数", OK if nlist > 0 else BAD, str(nlist))

    # 极端场景：homeVideoContent 绝不能抛异常（否则整个站点加载失败）
    orig = m._hg_home_sections
    m._hg_home_sections = lambda: [{"vod_id": "1", "vod_content": float("nan")}]
    try:
        m.Spider().homeVideoContent()
        record("homeVideoContent 遇 NaN 不抛异常", OK)
    except Exception as e:
        record("homeVideoContent 遇 NaN 不抛异常", BAD, str(e))
    m._hg_home_sections = lambda: (_ for _ in ()).throw(RuntimeError("network down"))
    try:
        m.Spider().homeVideoContent()
        record("homeVideoContent 遇网络异常不抛异常", OK)
    except Exception as e:
        record("homeVideoContent 遇网络异常不抛异常", BAD, str(e))
    m._hg_home_sections = orig

    # 必须优先使用宿主注入的 self.net（走壳的 OkHttp，零第三方依赖）
    src = io.open(path, encoding="utf-8").read()
    record("脚本优先用宿主 self.net", OK if "_hg_host_session" in src else BAD,
           "已注入宿主网络适配层" if "_hg_host_session" in src else "未使用宿主网络")

    # Java 端解析
    print("\n=== 3. Java 端 Gson 解析层（复刻 Result.fromJson）===")
    try:
        import verify_gson_parse as V
        ok_h, res_h, err_h = V.parse_result(home_txt)
        record("home 被 Gson 解析", OK if ok_h else BAD, "" if ok_h else str(err_h))
        ok_v, res_v, err_v = V.parse_result(video_txt)
        record("homeVideo 被 Gson 解析", OK if ok_v else BAD, "" if ok_v else str(err_v))
        if ok_h:
            t = res_h.get("types") or []
            l = res_h.get("list") or []
            record("解析后分类数", OK if t else BAD, str(len(t)))
            record("解析后推荐数", OK if l else BAD, str(len(l)))
    except Exception as e:
        record("Gson 解析器可用", BAD, "%s: %s" % (type(e).__name__, e))
    return True


def check_config():
    """主线路配置里，红果必须走 py 路线（jar 版依赖 QuickJS 模块，已废弃）。

    为什么红果不能用 jar：
      下载的新版小米 jar（xiaomi_hg.txt）实测 141 个类引用 QuickJS 类型，
      其中包含 csp_HongGuo 本身 → 需要独立安装的 QuickJS 运行时模块
      （com.fongmi.runtime.quickjs），模块缺失则整个 jar 的站点一起空。
      py 路线只依赖 Chaquopy Python 模块，且脚本已改为优先用宿主 self.net。
    """
    print("\n=== 4. 主线路配置（红果必须走 py 路线，不依赖 QuickJS 模块）===")
    targets = ["YSCv3/YSCSites_v2.json", "YSCSites.json", "TVBoxDesktop.json",
               "DesktopShell/config/YSCSites.json", "DesktopShell/seed/subscription.json"]
    allok = True
    for rel in targets:
        p = os.path.join(REPO, rel)
        if not os.path.exists(p):
            record("配置存在 " + rel, WARN, "跳过")
            continue
        try:
            d = json.load(io.open(p, encoding="utf-8-sig"))
        except Exception as e:
            record("配置 JSON 合法 " + rel, BAD, str(e))
            allok = False
            continue
        hg = [s for s in d.get("sites", []) if isinstance(s, dict) and "红果" in str(s.get("key", ""))]
        if not hg:
            record("红果条目存在 " + rel, WARN, "无红果条目")
            continue
        e = hg[0]
        api = str(e.get("api", ""))
        if api.endswith(".py"):
            record("红果走 py " + rel, OK, api.split("/")[-1])
        else:
            record("红果走 py " + rel, BAD, "api=%s（jar 版依赖 QuickJS 模块）" % api)
            allok = False
    return allok


def check_py_sites():
    """统计还剩多少 py 站点（这些在没装 Python 模块的客户端上必然失败）。"""
    print("\n=== 5. 残留 py 站点统计（需 Python 运行时模块）===")
    files = [f for f in subprocess.check_output(
        ["git", "ls-files"], cwd=REPO, text=True).split("\n") if f.endswith(".json") and "scripts/" not in f]
    pys = set()
    for f in files:
        p = os.path.join(REPO, f)
        try:
            d = json.load(io.open(p, encoding="utf-8-sig"))
        except Exception:
            continue
        if not isinstance(d, dict):
            continue
        for s in d.get("sites", []):
            if isinstance(s, dict) and str(s.get("api", "")).endswith(".py"):
                pys.add((f, str(s.get("key"))))
    if pys:
        for f, k in sorted(pys):
            print("       %-32s %s" % (f, k))
        record("残留 py 站点数", WARN, "%d 个（仅在已装 Python 模块的客户端可用）" % len(pys))
    else:
        record("残留 py 站点数", OK, "0")
    return True


def check_online():
    print("\n=== 6. 线上产物核对 ===")
    try:
        import requests
    except ImportError:
        record("requests 可用", WARN, "跳过线上核对")
        return
    B = "https://cdn.jsdelivr.net/gh/amygoTV/MyTV@dist157/"
    checks = [
        ("aizheteng.json", "YSCv3/YSCSites_v2.json"),
        ("spider/xiaomi_hg.txt", "spider/xiaomi_hg.txt"),
    ]
    for remote, local in checks:
        try:
            r = requests.get(B + remote, timeout=45)
            ok = r.status_code == 200
            record("线上可取 " + remote, OK if ok else BAD, "HTTP %s" % r.status_code)
        except Exception as e:
            record("线上可取 " + remote, BAD, str(e)[:60])
    try:
        r = requests.get(B + "YSCv3/YSCSites_v2.json", timeout=45)
        d = r.json()
        hg = [s for s in d["sites"] if isinstance(s, dict) and "红果" in str(s.get("key", ""))]
        if hg:
            e = hg[0]
            good = str(e.get("api", "")).startswith("csp_") and bool(e.get("jar"))
            record("线上红果条目", OK if good else BAD, "api=%s jar=%s" % (e.get("api"), bool(e.get("jar"))))
    except Exception as e:
        record("线上红果条目", BAD, str(e)[:60])


def main():
    print("=" * 78)
    print("红果短剧「推荐为空 + 无分类页」一次性定位")
    print("=" * 78)
    check_jar_md5()
    check_script_python_layer()
    check_config()
    check_py_sites()
    if "--online" in sys.argv:
        check_online()

    print("\n" + "=" * 78)
    n_ok = sum(1 for _, s, _ in results if s == OK)
    n_bad = sum(1 for _, s, _ in results if s == BAD)
    n_warn = sum(1 for _, s, _ in results if s == WARN)
    print("汇总: PASS=%d  FAIL=%d  WARN=%d" % (n_ok, n_bad, n_warn))
    if n_bad == 0:
        print("\n>>> 仓库侧（jar md5 / 脚本执行 / Gson 解析 / 配置）全部通过。")
        print(">>> 若客户端仍显示「推荐为空 + 无分类」，故障点已不在仓库内容，")
        print(">>> 而在客户端运行环境 —— 最可能是【未安装 Python 运行时模块】")
        print(">>> （影视仓：设置 → 模块 → Python → 检测/安装），或客户端版本差异。")
        print(">>> 请提供客户端的「爬虫调试日志」以进一步定位。")
    else:
        print("\n>>> 存在 FAIL 项，见上方明细。")
    return 0 if n_bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
