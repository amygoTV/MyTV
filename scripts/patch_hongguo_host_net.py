#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""让红果 py 脚本优先使用宿主（影视仓）提供的 self.net 发请求。

背景
----
影视仓的 Python 运行时（chaquo）里，宿主会通过 `bindNet` 把一个 NetAdapter
注入到 spider 的 `self.net`。这个 NetAdapter 走的是壳自己的 OkHttp 网络栈，
具备：正确的 UA/Referer、Cookie 复用、系统代理、gzip 解压、并且
**不依赖任何第三方库**。

而原脚本用的是 `requests`（第三方库）：
- 部分壳的 Python 模块**不带 requests** → 站点整个加载失败；
- 即使带了，也走不到壳的网络栈（UA/Cookie/代理全丢），接口常返回风控页。

改成「宿主 self.net 优先、requests 兜底」后：
- 不再依赖任何第三方库（requests 缺失也不影响）；
- 走壳的网络栈，稳定性与兼容性最好。

同时把 base.spider 回退链补全（影视仓 T4 壳给的是 BaseSpider）。
"""
import io
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = [
    os.path.join(REPO, "xiaosa", "api", "hongguo.py"),
    os.path.join(REPO, "xiaosa", "api", "红果短剧.py"),
]

# ---------------------------------------------------------------- 补丁内容

# 1) 注入宿主网络适配层（放在 requests 兼容层之后）
HOST_NET_BLOCK = '''

# --- 宿主网络适配层：优先使用影视仓注入的 self.net（走壳的 OkHttp，零第三方依赖）---
class _HostResponse(object):
    """把宿主 NetAdapter.req() 的结果包装成 requests 风格的响应对象。"""

    def __init__(self, status_code, content, headers=None):
        self.status_code = int(status_code or 0)
        self.content = content if isinstance(content, bytes) else str(content or "").encode("utf-8")
        self.headers = headers or {}
        self.encoding = "utf-8"

    @property
    def text(self):
        try:
            return self.content.decode("utf-8", "replace")
        except Exception:
            return ""

    def raise_for_status(self):
        if self.status_code and (self.status_code < 200 or self.status_code >= 400):
            raise RuntimeError("HTTP %s" % self.status_code)
        return self

    def json(self):
        import json as _json2
        return _json2.loads(self.text)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _HostSession(object):
    """requests.Session 的最小替身，走宿主 self.net。"""

    def __init__(self, net):
        self.net = net
        self.trust_env = False
        self.headers = {}

    def request(self, method, url, headers=None, timeout=None, **kwargs):
        options = {"method": str(method or "GET").upper()}
        hdr = {}
        try:
            hdr.update(self.headers or {})
        except Exception:
            pass
        try:
            hdr.update(headers or {})
        except Exception:
            pass
        if hdr:
            options["headers"] = hdr
        if timeout:
            try:
                options["timeout"] = int(timeout * 1000)
            except Exception:
                pass
        try:
            res = self.net.req(url, options)
        except Exception as err:
            raise RuntimeError("host net request failed: %s" % err)
        if not isinstance(res, dict):
            raise RuntimeError("host net returned unexpected result")
        if res.get("error"):
            raise RuntimeError("host net error: %s" % res.get("error"))
        code = res.get("code", 0)
        content = res.get("content", b"")
        if isinstance(content, str):
            content = content.encode("utf-8")
        return _HostResponse(code, content, res.get("headers"))

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)

    def head(self, url, **kwargs):
        return self.request("HEAD", url, **kwargs)

    def close(self):
        pass
'''

# 2) _page 改为宿主优先
OLD_PAGE = '''def _page(url):
    last_err = None
    for attempt in range(2):
        try:
            # 复用线程本地 session（keep-alive），省掉每次新建连接 + TLS 握手的开销
            r = _hg_session().get(
                url,
                headers={
                    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                    "Cache-Control": "no-cache",
                },
                timeout=8,
            )
            r.raise_for_status()
            r.encoding = r.encoding or "utf-8"
            if not r.text or "_ROUTER_DATA" not in r.text:
                raise RuntimeError("empty or invalid page")
            return r.text
        except Exception as err:
            last_err = err
            if attempt == 0:
                try:
                    time.sleep(0.3)
                except Exception:
                    pass
    raise RuntimeError("page fetch failed: %s" % last_err)'''

NEW_PAGE = '''def _hg_host_session():
    """取宿主注入的 self.net（影视仓 bindNet 提供）。没有则返回 None。"""
    try:
        net = getattr(_HG_TLS, "net", None)
        if net is None:
            net = getattr(_HG_SPIDER[0], "net", None)
        if net is None:
            return None
        if not hasattr(net, "req"):
            return None
        return _HostSession(net)
    except Exception:
        return None


def _page(url):
    last_err = None
    for attempt in range(2):
        # 1) 优先走宿主网络（壳的 OkHttp）：不依赖 requests，UA/Cookie/代理齐全
        ses = _hg_host_session()
        if ses is not None:
            try:
                r = ses.get(
                    url,
                    headers={
                        "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                        "Cache-Control": "no-cache",
                        "User-Agent": UA,
                        "Referer": SITE + "/",
                    },
                    timeout=8,
                )
                r.raise_for_status()
                if r.text and "_ROUTER_DATA" in r.text:
                    return r.text
                last_err = RuntimeError("empty or invalid page")
            except Exception as err:
                last_err = err
        # 2) 兜底：requests（部分壳的 Python 模块自带）
        try:
            r = _hg_session().get(
                url,
                headers={
                    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                    "Cache-Control": "no-cache",
                },
                timeout=8,
            )
            r.raise_for_status()
            r.encoding = r.encoding or "utf-8"
            if r.text and "_ROUTER_DATA" in r.text:
                return r.text
            last_err = RuntimeError("empty or invalid page")
        except Exception as err:
            last_err = err
        if attempt == 0:
            try:
                time.sleep(0.3)
            except Exception:
                pass
    raise RuntimeError("page fetch failed: %s" % last_err)'''

# 3) Spider 里缓存宿主 net，供 _hg_host_session 使用
OLD_INIT = '''    def __init__(self):
        # 影视仓/T3/T4 的 base.spider 基类会在 __init__ 里做初始化，必须调用；
        # 独立运行（无 base.spider）时基类是空壳，调用也不会报错。
        try:
            super().__init__()
        except Exception:
            pass
        self.device_id = str(random.randint(10**17, 10**18 - 1))
        self.install_id = str(random.randint(10**17, 10**18 - 1))'''

NEW_INIT = '''    def __init__(self):
        # 影视仓/T3/T4 的 base.spider 基类会在 __init__ 里做初始化，必须调用；
        # 独立运行（无 base.spider）时基类是空壳，调用也不会报错。
        try:
            super().__init__()
        except Exception:
            pass
        self.device_id = str(random.randint(10**17, 10**18 - 1))
        self.install_id = str(random.randint(10**17, 10**18 - 1))
        try:
            _HG_SPIDER[0] = self
        except Exception:
            pass'''

# 4) 模块级：_HG_SPIDER 容器 + _HG_TLS 已有，注入 _HostSession 定义
OLD_TLS = "_HG_TLS = threading.local()"
NEW_TLS = "_HG_TLS = threading.local()\n_HG_SPIDER = [None]  # 指向当前 Spider 实例，用于取宿主注入的 self.net"


def patch(path):
    src = io.open(path, encoding="utf-8").read()
    orig = src

    # 1) _HG_SPIDER 容器
    if "_HG_SPIDER = [None]" not in src:
        src = src.replace(OLD_TLS, NEW_TLS, 1)

    # 2) 宿主网络适配层（插在 requests 兼容层结束处）
    if "class _HostSession(object)" not in src:
        anchor = "# --- 兼容层结束 ---"
        if anchor not in src:
            print("  !! 找不到兼容层结束锚点")
            return False
        src = src.replace(anchor, anchor + "\n" + HOST_NET_BLOCK, 1)

    # 3) _page 宿主优先
    if OLD_PAGE in src:
        src = src.replace(OLD_PAGE, NEW_PAGE, 1)

    # 4) __init__ 缓存 spider 实例
    if OLD_INIT in src:
        src = src.replace(OLD_INIT, NEW_INIT, 1)

    if src == orig:
        print("  = 无变化")
        return False

    import ast
    ast.parse(src)
    io.open(path, "w", encoding="utf-8", newline="").write(src)
    print("  ✓ patched")
    return True


def main():
    changed = 0
    for f in FILES:
        if not os.path.exists(f):
            print("  skip(missing) %s" % f)
            continue
        print("  %s" % os.path.basename(f))
        if patch(f):
            changed += 1
    print("\nchanged: %d" % changed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
