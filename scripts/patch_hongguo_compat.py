# -*- coding: utf-8 -*-
"""给 xiaosa/api/红果短剧.py 打兼容补丁：让 TVBox/影视仓内置 Python 运行时也能加载。

问题：脚本模块顶层 `import requests`（第三方库）。TVBox / 影视仓 / 各类壳内置的
Python 运行时（Chaquopy / T3 / T4）普遍不带 requests，模块导入即抛 ImportError，
导致站点「无分类页 + 推荐为空」——连脚本里静态写死的分类常量都取不到。

同时补齐两处同类隐患：
1. `import lzma`：部分精简运行时未编入 lzma，改成惰性按需 import。
2. `base.spider` 回退链不完整：只认 `base.spider.Spider`，而 T4 壳提供的是
   `base.spider.BaseSpider` / `t4.base.spider.BaseSpider`（同族脚本 世界听书.py
   已采用该回退链）。

补丁策略：字符级精确替换，保持文件其余内容逐字节不变（BOM/CRLF/LF 均不改动）。
"""

import io
import sys

TARGET = "xiaosa/api/红果短剧.py"

# --- 1) requests 兼容层（纯 urllib 实现，覆盖脚本用到的 API 子集） -------------

SHIM = '''# --- 兼容层：requests 缺失时用 urllib 兜底（TVBox/影视仓内置 Python 不带 requests）---
try:
    import requests
except Exception:  # pragma: no cover - 取决于运行时装了哪些第三方库
    import io as _io
    import json as _json
    import ssl as _ssl
    import gzip as _gzip
    import zlib as _zlib
    import urllib.request as _urllib_request
    import urllib.error as _urllib_error
    import urllib.parse as _urllib_parse

    class _RequestsRequestException(Exception):
        pass

    class _RequestsConnectionError(_RequestsRequestException):
        pass

    class _RequestsTimeout(_RequestsRequestException):
        pass

    class _RequestsHTTPError(_RequestsRequestException):
        pass

    class _CompatResponse(object):
        """最小 requests.Response 替身：只实现本脚本用到的属性。"""

        def __init__(self, status_code, headers, content, url):
            self.status_code = status_code
            self.headers = headers or {}
            self.content = content or b""
            self.url = url
            self.encoding = None

        @property
        def text(self):
            raw = self.content
            enc = self.encoding or "utf-8"
            try:
                return raw.decode(enc, "replace")
            except Exception:
                return raw.decode("utf-8", "replace")

        def json(self):
            return _json.loads(self.text)

        def raise_for_status(self):
            if self.status_code >= 400:
                raise _RequestsHTTPError("HTTP %s for %s" % (self.status_code, self.url))
            return None

        def iter_content(self, chunk_size=1):
            data = self.content
            if not chunk_size or chunk_size <= 0:
                chunk_size = 8192
            for i in range(0, len(data), chunk_size):
                yield data[i:i + chunk_size]

        def close(self):
            pass

        @property
        def ok(self):
            return self.status_code < 400

    def _decompress_body(raw, encoding):
        if not raw:
            return raw
        enc = (encoding or "").lower()
        try:
            if enc == "gzip":
                return _gzip.GzipFile(fileobj=_io.BytesIO(raw)).read()
            if enc == "deflate":
                try:
                    return _zlib.decompress(raw)
                except Exception:
                    return _zlib.decompress(raw, -zlib.MAX_WBITS)
        except Exception:
            return raw
        return raw

    def _compat_request(method, url, params=None, data=None, headers=None,
                        timeout=None, allow_redirects=True, stream=False, **kwargs):
        if params:
            sep = "&" if ("?" in url) else "?"
            url = url + sep + _urllib_parse.urlencode(params, doseq=True)
        hdrs = dict(headers or {})
        body = data
        if isinstance(body, str):
            body = body.encode("utf-8")
        req = _urllib_request.Request(url, data=body, headers=hdrs, method=method)
        ctx = None
        try:
            ctx = _ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = _ssl.CERT_NONE
        except Exception:
            ctx = None
        handlers = []
        if not allow_redirects:
            class _NoRedirect(_urllib_request.HTTPRedirectHandler):
                def redirect_request(self, *args, **kwargs):
                    return None

            handlers.append(_NoRedirect())
        opener = _urllib_request.build_opener(*handlers)
        if ctx is not None:
            opener.add_handler(_urllib_request.HTTPSHandler(context=ctx))
        try:
            resp = opener.open(req, timeout=timeout)
        except _urllib_error.HTTPError as err:
            try:
                body_bytes = err.read()
            except Exception:
                body_bytes = b""
            return _CompatResponse(err.code, dict(err.headers or {}), body_bytes, url)
        except _urllib_error.URLError as err:
            reason = getattr(err, "reason", err)
            if isinstance(reason, Exception) and "timed out" in str(reason).lower():
                raise _RequestsTimeout(str(reason))
            raise _RequestsConnectionError(str(reason))
        except Exception as err:
            raise _RequestsConnectionError(str(err))
        with resp:
            raw = resp.read()
            hdrs_out = dict(resp.headers or {})
        content = _decompress_body(raw, hdrs_out.get("Content-Encoding"))
        out = _CompatResponse(getattr(resp, "status", 200) or 200, hdrs_out, content, url)
        return out

    class _CompatSession(object):
        """最小 requests.Session 替身。"""

        def __init__(self):
            self.headers = {}
            self.trust_env = True

        def request(self, method, url, **kwargs):
            merged = dict(self.headers or {})
            merged.update(kwargs.pop("headers", None) or {})
            return _compat_request(method, url, headers=merged, **kwargs)

        def get(self, url, **kwargs):
            return self.request("GET", url, **kwargs)

        def post(self, url, **kwargs):
            return self.request("POST", url, **kwargs)

        def head(self, url, **kwargs):
            return self.request("HEAD", url, **kwargs)

        def close(self):
            pass

    class _CompatRequests(object):
        """模块级替身，暴露 requests.get/post/head/Session 等名字。"""

        RequestException = _RequestsRequestException
        ConnectionError = _RequestsConnectionError
        Timeout = _RequestsTimeout
        HTTPError = _RequestsHTTPError
        Response = _CompatResponse
        Session = _CompatSession

        @staticmethod
        def request(method, url, **kwargs):
            return _compat_request(method, url, **kwargs)

        @staticmethod
        def get(url, **kwargs):
            return _compat_request("GET", url, **kwargs)

        @staticmethod
        def post(url, **kwargs):
            return _compat_request("POST", url, **kwargs)

        @staticmethod
        def head(url, **kwargs):
            return _compat_request("HEAD", url, **kwargs)

    requests = _CompatRequests()
# --- 兼容层结束 ---
'''

# --- 2) lzma 改为惰性 import -----------------------------------------------
LZMA_OLD = "import lzma\n"
LZMA_NEW = "try:\n    import lzma\nexcept Exception:  # 精简运行时可能未编入 lzma\n    lzma = None\n"

# --- 3) base.spider 回退链补全（T4 壳提供 BaseSpider） ---------------------
BASE_OLD = '''try:
    from base.spider import Spider as _BaseSpider
except Exception:
    try:
        import sys as _sys
        _sys.path.append("..")
        from base.spider import Spider as _BaseSpider
    except Exception:
        class _BaseSpider:
            pass
'''

BASE_NEW = '''try:
    from base.spider import Spider as _BaseSpider
except Exception:
    try:
        import sys as _sys
        _sys.path.append("..")
        from base.spider import Spider as _BaseSpider
    except Exception:
        try:
            # T4 壳提供的是 BaseSpider
            from base.spider import BaseSpider as _BaseSpider
        except Exception:
            try:
                from t4.base.spider import BaseSpider as _BaseSpider
            except Exception:
                class _BaseSpider:
                    pass
'''

# --- 4) lzma 解压处兜底（无 lzma 时给出可读错误而不是 AttributeError） ----
BRANCH_OLD = "        _branch_one_bytes.value = lzma.decompress(base64.b85decode(_BRANCH_ONE_B85))"
BRANCH_NEW = """        if lzma is None:
            raise RuntimeError("当前 Python 运行时缺少 lzma 模块，无法解析红果签名参数")
        _branch_one_bytes.value = lzma.decompress(base64.b85decode(_BRANCH_ONE_B85))"""


def main():
    raw = open(TARGET, "rb").read()
    has_bom = raw[:3] == b"\xef\xbb\xbf"
    crlf = raw.count(b"\r\n")
    text = raw.decode("utf-8-sig")

    patches = [
        ("import requests\n", SHIM),
        (LZMA_OLD, LZMA_NEW),
        (BASE_OLD, BASE_NEW),
        (BRANCH_OLD, BRANCH_NEW),
    ]
    for old, new in patches:
        if old in text:
            text = text.replace(old, new, 1)
        elif new in text:
            continue  # 已打过补丁
        else:
            print("MISS:", repr(old[:60]))
            return 1

    out = text.encode("utf-8")
    if has_bom:
        out = b"\xef\xbb\xbf" + out
    if crlf:
        out = out.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    open(TARGET, "wb").write(out)
    print("patched:", TARGET, "bytes", len(raw), "->", len(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
