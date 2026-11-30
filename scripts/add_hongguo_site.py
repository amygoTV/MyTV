# -*- coding: utf-8 -*-
"""在站点汇总配置里新增「红果短剧」站点（py 脚本，不依赖 jar）。

字符级插入到 sites 数组末尾，保留 BOM/CRLF/缩进；写盘前 JSON + 站点数断言。
"""
import json
import re
from pathlib import Path

FILES = [
    'YSCv3/YSCSites_v2.json',       # 王炸资源订阅入口
    'YSCv3/YSCSites.json',
    'YSCv2/YSCSites.json',
    'YSCSites.json',
    'TVBoxDesktop.json',
    'DesktopShell/config/YSCSites.json',
    'DesktopShell/config/TVBoxDesktop.json',
    'DesktopShell/seed/subscription.json',
]

API = 'https://cdn.jsdelivr.net/gh/amygoTV/MyTV@master/xiaosa/api/红果短剧.py'
KEY = '红果短剧'
NAME = '🍎红果┃短剧'


def sites_array_span(txt):
    """Find 'sites' array: return (start of last element region, position of closing ])."""
    m = re.search(r'"sites"\s*:\s*\[', txt)
    if not m:
        raise RuntimeError('no sites array')
    open_br = txt.index('[', m.start())
    depth = 0
    i = open_br
    in_str = False
    esc = False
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
            elif c == '[':
                depth += 1
            elif c == ']':
                depth -= 1
                if depth == 0:
                    return open_br, i + 1
        i += 1
    raise RuntimeError('sites array not closed')


def main():
    done = []
    for f in FILES:
        p = Path(f)
        if not p.exists():
            print('跳过(不存在):', f)
            continue
        raw = p.read_bytes()
        txt = raw.decode('utf-8-sig')
        crlf = '\r\n' in txt
        work = txt.replace('\r\n', '\n')
        before = json.loads(work)
        if any(str(s.get('key')) == KEY for s in before['sites']):
            print('跳过(已有红果):', f)
            continue

        # 推断站点对象缩进：取最后一个 "key" 行的缩进
        km = list(re.finditer(r'^(\s*)"key"\s*:', work, re.M))
        indent = km[-1].group(1) if km else '    '
        item_indent = indent[:-2] if len(indent) >= 2 else '  '
        obj_lines = [
            item_indent + '{',
            indent + '"key": "' + KEY + '",',
            indent + '"name": "' + NAME + '",',
            indent + '"type": 3,',
            indent + '"api": "' + API + '",',
            indent + '"searchable": 1,',
            indent + '"quickSearch": 1,',
            indent + '"changeable": 0,',
            indent + '"genre": "shortdrama"',
            item_indent + '}',
        ]
        block = '\n'.join(obj_lines)

        lb, rb = sites_array_span(work)
        # 找 sites 数组的收尾 ']' 所在行的缩进
        close_br = rb - 1
        line_start = work.rfind('\n', 0, close_br) + 1
        bracket_indent = work[line_start:close_br]
        assert bracket_indent.strip() == '', f + ' bracket line unexpected: ' + repr(bracket_indent)
        head = work[:line_start].rstrip()   # 到最后一个元素 '}' 或 ','
        tail = work[rb:]                    # ']' 之后的内容
        assert head.endswith('}') or head.endswith(','), f + ' sites end unexpected'
        sep = '' if head.endswith(',') else ','
        work = head + sep + '\n' + block + '\n' + bracket_indent + ']' + tail

        after = json.loads(work)  # 合法性硬校验
        assert len(after['sites']) == len(before['sites']) + 1, f + ' count mismatch'
        hg = [s for s in after['sites'] if str(s.get('key')) == KEY]
        assert len(hg) == 1 and hg[0]['api'] == API, f + ' hongguo bad'

        if crlf:
            work = work.replace('\n', '\r\n')
        data = work.encode('utf-8')
        if raw[:3] == b'\xef\xbb\xbf':
            data = b'\xef\xbb\xbf' + data
        p.write_bytes(data)
        done.append((f, len(before['sites']), len(after['sites'])))

    print('新增红果短剧 %d 份:' % len(done))
    for f, b, a in done:
        print('  %-42s sites %d->%d' % (f, b, a))


if __name__ == '__main__':
    main()
