#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""红果短剧客户端侧一键诊断（利用影视仓内置的 SpiderTest HTTP 服务）。

原理
----
影视仓（及基于 FongMi/TV 的各类影视仓）内置一个 HTTP 服务（默认端口 9978），
暴露 /spider-api 端点，可以**独立加载并运行任意 csp 爬虫类**，
与「首页是否为空」完全解耦。这让我们能在不依赖界面操作的情况下，
拿到客户端真实的加载结果与异常栈。

用法
----
    # 1) 先在影视仓里打开「设置 → 网络 → 允许连接」/ 启动服务（不同版本入口不同）
    # 2) 在手机上或用 adb forward 后执行：
    python scripts/probe_client.py
    python scripts/probe_client.py --host 127.0.0.1 --port 9978
    python scripts/probe_client.py --jar <jarurl> --api csp_HongGuo

输出
----
    [1] /spiders  列出 jar 内所有可用 csp 类  → 判断 jar 能否加载
    [2] /load     加载 csp_HongGuo            → 返回真实异常栈
    [3] /run homeContent → 返回真实 JSON       → 判断是否真的有数据
"""
import argparse
import json
import sys
import urllib.error
import urllib.request

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9978

MYTV_JAR = "https://cdn.jsdelivr.net/gh/amygoTV/MyTV@dist158/spider/xiaomi_hg.txt"
HONGUO_API = "csp_HongGuo"


def call(host, port, path, body, timeout=60):
    url = "http://%s:%d/spider-api%s" % (host, port, path)
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def try_call(host, port, path, body, timeout=60):
    try:
        return True, call(host, port, path, body, timeout)
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:600]
        return False, "HTTP %s: %s" % (e.code, detail)
    except urllib.error.URLError as e:
        return False, "连接失败: %s（客户端服务未启动或端口不通）" % e.reason
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=DEFAULT_HOST)
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--jar", default=MYTV_JAR)
    ap.add_argument("--api", default=HONGUO_API)
    ap.add_argument("--timeout", type=int, default=60)
    args = ap.parse_args()

    print("=" * 72)
    print("影视仓客户端侧红果诊断  →  %s:%d" % (args.host, args.port))
    print("=" * 72)

    # ---- 1. 连通性 ----
    ok, res = try_call(args.host, args.port, "/version", {}, args.timeout)
    if not ok:
        print("\n[0] 服务连通性: %s" % res)
        print("\n>>> 请确认：")
        print("    · 影视仓已启动并开启网络服务（多数版本在「设置」里开启，端口默认 9978）")
        print("    · 手机与电脑同网段；或用 `adb forward tcp:9978 tcp:9978` 后本机访问")
        print("    · 部分魔改版关闭了该服务，此时请改用「爬虫调试」日志")
        return 2
    print("\n[0] 服务连通: OK  version=%s" % str(res)[:120])

    # ---- 2. 枚举 jar 内 csp 类 ----
    print("\n[1] 枚举 jar 内可用 csp 类（判断 jar 能否加载）")
    ok, res = try_call(args.host, args.port, "/spiders", {"jar": args.jar}, args.timeout)
    if not ok:
        print("    FAIL: %s" % res)
    else:
        spiders = res.get("spiders") if isinstance(res, dict) else None
        if isinstance(spiders, list) and spiders:
            print("    OK: jar 可加载，共 %d 个 csp 类" % len(spiders))
            print("    含 %s: %s" % (args.api, args.api in spiders))
            print("    前 20 个: %s" % ", ".join(spiders[:20]))
        else:
            print("    返回: %s" % str(res)[:300])
            print("    >>> 枚举为空 = jar 加载失败（下载失败 / md5 不符 / 加壳校验失败 / 架构不兼容）")

    # ---- 3. 加载并运行 ----
    print("\n[2] 加载 %s" % args.api)
    ok, res = try_call(args.host, args.port, "/load",
                       {"api": args.api, "jar": args.jar, "ext": "{}"}, args.timeout)
    if not ok:
        print("    FAIL: %s" % res)
        print("    >>> 这里就是故障点：jar 加载或类初始化失败")
        return 1
    print("    state=%s loaded=%s" % (res.get("state"), res.get("loaded")))
    if res.get("state") not in (None, "done", "ready"):
        print("    输出: %s" % str(res.get("result"))[:800])

    # ---- 4. 跑 homeContent ----
    print("\n[3] 运行 homeContent")
    ok, res = try_call(args.host, args.port, "/run",
                       {"method": "homeContent", "args": [True]}, args.timeout)
    if not ok:
        print("    FAIL: %s" % res)
        return 1
    out = res.get("result") or ""
    print("    state=%s elapsed=%sms" % (res.get("state"), res.get("elapsed")))
    if out:
        try:
            d = json.loads(out) if isinstance(out, str) else out
            if isinstance(d, dict):
                types = d.get("class") or []
                lst = d.get("list") or []
                print("    分类数=%d 推荐数=%d" % (len(types), len(lst)))
                print("    分类: %s" % [t.get("type_name") for t in types][:12])
                if not types and not lst:
                    print("    >>> 数据为空但调用成功 = 该爬虫本身无数据/接口失效")
        except Exception:
            print("    原始输出: %s" % out[:600])
    else:
        print("    输出为空")

    print("\n" + "=" * 72)
    return 0


if __name__ == "__main__":
    sys.exit(main())
