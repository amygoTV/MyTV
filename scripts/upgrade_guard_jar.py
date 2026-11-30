# -*- coding: utf-8 -*-
"""把引用 fan_v2 老 jar 的配置升级到新版 Guard jar，并修复 bili 站点类。

- spider: fan_v2.txt;md5;654fb7dc... -> hg_guard.txt;md5;fa149671...
- api: csp_Bili -> csp_BiliGuard
- ext: 去掉 bili 站点多余的 cookie 字段（对齐上游 csp_BiliGuard 写法）
字符级替换，保留 BOM/CRLF；写盘前 JSON 合法性 + 站点数断言。
"""
import json
import re
import subprocess
from pathlib import Path

OLD_JAR = 'spider/fan_v2.txt;md5;654fb7dcb0aeaaea7dba0e662395f38e'
NEW_JAR = 'spider/hg_guard.txt;md5;fa149671d3bfb3a718b98c77f47cef45'
OLD_API = 'csp_Bili'
NEW_API = 'csp_BiliGuard'


def tracked_json():
    out = subprocess.check_output(
        ['git', '-c', 'core.quotePath=false', 'ls-files'], text=True)
    for f in out.split('\n'):
        if not f.strip() or not f.endswith('.json'):
            continue
        if 'scripts/' in f or 'dist-exe' in f:
            continue
        yield f


def is_bili_obj(obj):
    return re.search(r'"key"\s*:\s*"bili"', obj) is not None


def object_spans(txt):
    """ Yield (start, end) for top-level site objects containing key bili """
    for m in re.finditer(r'"key"\s*:\s*"bili"', txt):
        # find enclosing object start: nearest '{' that is preceded by [ or ,
        start = txt.rfind('{', 0, m.start())
        depth = 0
        i = start
        in_str = False
        esc = False
        end = None
        while i < len(txt):
            c = txt[i]
            if in_str:
                if esc:
                    esc = False
                elif c == '\\':
                    esc = True
                elif c == '"':
                    in_str = False
            else:
                if c == '"':
                    in_str = True
                elif c == '{':
                    depth += 1
                elif c == '}':
                    depth -= 1
                    if depth == 0:
                        end = i + 1
                        break
            i += 1
        if end:
            yield start, end


def main():
    changed = []
    for f in tracked_json():
        raw = Path(f).read_bytes()
        txt = raw.decode('utf-8-sig')
        crlf = '\r\n' in txt
        work = txt.replace('\r\n', '\n')
        if OLD_JAR not in work:
            continue
        try:
            before = json.loads(work)
        except Exception:
            continue
        if not isinstance(before, dict):
            continue
        if OLD_JAR not in work:
            continue

        notes = []
        work = work.replace(OLD_JAR, NEW_JAR)
        notes.append('spider')

        # bili: api csp_Bili -> csp_BiliGuard（全库只有 bili 用非 Guard 的 csp_Bili）
        work2, n = re.subn(r'("api"\s*:\s*)"csp_Bili"', r'\1"csp_BiliGuard"', work)
        if n:
            work = work2
            notes.append('bili.api')
            # bili 对象里 ext 的 ", "cookie": """ 去掉（对齐上游 Guard 写法）
            for start, end in list(object_spans(work)):
                obj = work[start:end]
                if '"csp_BiliGuard"' not in obj:
                    continue
                obj2 = re.sub(r',\s*"cookie"\s*:\s*""', '', obj)
                if obj2 != obj:
                    work = work[:start] + obj2 + work[end:]
                    notes.append('bili.ext')
                break

        after = json.loads(work)
        assert len(after.get('sites', [])) == len(before.get('sites', [])), f + ' sites count changed'
        # bili must be Guard now
        for s in after.get('sites', []):
            if str(s.get('key')) == 'bili':
                assert s.get('api') == NEW_API, f + ' bili api not upgraded'
                ext = s.get('ext') or {}
                assert 'cookie' not in ext, f + ' bili ext still has cookie'
        assert OLD_JAR not in work, f + ' old jar remains'

        if crlf:
            work = work.replace('\n', '\r\n')
        data = work.encode('utf-8')
        if raw[:3] == b'\xef\xbb\xbf':
            data = b'\xef\xbb\xbf' + data
        Path(f).write_bytes(data)
        changed.append((f, notes))

    print('升级 %d 个文件:' % len(changed))
    for f, notes in changed:
        print('  %-42s %s' % (f, ','.join(notes)))


if __name__ == '__main__':
    main()
