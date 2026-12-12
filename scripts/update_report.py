#!/usr/bin/env python3
"""
把识别好的名单、日期、金句、达标线、以及"截图勾选"注入出图网页，
生成一个当天的可交互 HTML。纪委在浏览器打开该 HTML，勾选自证/请假后
点“刷新预览图”看效果、“下载 PNG”保存长图。

用法:
  python3 update_report.py --names names.txt --out 日报.html \
      [--date 2026年12月12日] [--quote "每日金句"] [--threshold 6999] \
      [--checks checks.txt] [--alias alias.txt] [--template /path/to/assets/report.html]

names.txt 格式：每行 "昵称 空格 步数"，昵称可含空格，最后一个数字为步数。

checks.txt（可选）格式：每行 "昵称 空格 self|leave"
  self  -> 已自证（发过步数截图）
  leave -> 已请假
  这些会在网页打开时自动勾上（与手勾合并，刷新不丢）。
"""
import argparse, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TPL = os.path.join(HERE, '..', 'assets', 'report.html')


def read_checks(path):
    """读 checks.txt -> [{name, k}]"""
    out = []
    if not path:
        return out
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            m = re.match(r'^(.*?)[\s\u3000]+(self|leave|自证|请假)\s*$', line)
            if not m:
                print('跳过无法解析的勾选行:', line, file=sys.stderr)
                continue
            k = m.group(2)
            k = 'self' if k in ('self', '自证') else 'leave'
            out.append({'name': m.group(1).strip(), 'k': k})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--names', required=True, help='名单文本文件')
    ap.add_argument('--out', required=True, help='输出 HTML 路径')
    ap.add_argument('--date', default='', help='日期，如 2026年12月12日')
    ap.add_argument('--quote', default='', help='每日金句')
    ap.add_argument('--threshold', default='', help='达标步数')
    ap.add_argument('--checks', default='', help='截图勾选文件（昵称 self|leave）')
    ap.add_argument('--not-in-board', default='',
                    help='群里在、但步数榜上没有的人（每行一个昵称），用于第 5 栏"请赶紧点小程序入群啊喂"')
    ap.add_argument('--extra-self', default='',
                    help='榜外已自证名单（每行一个昵称）：发了截图但不在步数榜上，列进"已自证"组并标注榜外')
    ap.add_argument('--exclude', default='',
                    help='永久排除名单（每行一个昵称，如纪委本人/小号），任何分组都不出现')
    ap.add_argument('--alias', default='',
                    help='别名归并文件（每行「微信原名 制表符 榜上新名」）：改过微信名的人，原名不再算"未进榜"')
    ap.add_argument('--template', default=DEFAULT_TPL, help='网页模板路径')
    args = ap.parse_args()

    with open(args.names, encoding='utf-8') as f:
        names = f.read().strip()

    with open(args.template, encoding='utf-8') as f:
        html = f.read()

    # 1) 注入名单
    replacement = 'var DEFAULT_NAMES = ' + json.dumps(names) + ';'
    html, n1 = re.subn(
        r'var DEFAULT_NAMES = (".*?"|\[.*?\]|\'[^\']*\'|null);',
        lambda _m: replacement,
        html, count=1, flags=re.S,
    )
    if n1 != 1:
        print('警告：未找到 DEFAULT_NAMES 赋值，名单可能未注入', file=sys.stderr)

    # 2) 注入截图勾选（INJECTED + 版本+1 触发合并）
    checks = read_checks(args.checks)
    if checks:
        payload = json.dumps(checks, ensure_ascii=False)
        html, n2 = re.subn(
            r'var INJECTED = \[.*?\];',
            'var INJECTED = ' + payload + ';',
            html, count=1, flags=re.S,
        )
        # 版本号递增（读当前值再 +1），保证换名单/更新勾选时能触发合并
        def bump(m):
            try:
                return 'var INJECT_VERSION = %d;' % (int(m.group(1)) + 1)
            except Exception:
                return 'var INJECT_VERSION = 2;'
        html = re.sub(r'var INJECT_VERSION = (\d+);', bump, html, count=1)
        if n2 != 1:
            print('警告：未找到 INJECTED 数组，勾选可能未注入', file=sys.stderr)

    # 3) 注入"群里未进榜"名单（第 5 栏）
    if args.not_in_board:
        with open(args.not_in_board, encoding='utf-8') as f:
            ninners = [x.strip() for x in f if x.strip() and not x.strip().startswith('#')]
        payload = json.dumps(ninners, ensure_ascii=False)
        html, n3 = re.subn(
            r'var NOT_IN_BOARD = \[.*?\];',
            'var NOT_IN_BOARD = ' + payload + ';',
            html, count=1, flags=re.S,
        )
        if n3 != 1:
            print('警告：未找到 NOT_IN_BOARD 数组，第 5 栏可能未注入', file=sys.stderr)
    else:
        ninners = []

    # 3.2) 榜外已自证（发了截图但没进榜的人）
    extra = []
    if args.extra_self:
        with open(args.extra_self, encoding='utf-8') as f:
            extra = [x.strip() for x in f if x.strip() and not x.strip().startswith('#')]
        html, n4 = re.subn(r'var EXTRA_SELF = \[.*?\];',
                          'var EXTRA_SELF = ' + json.dumps(extra, ensure_ascii=False) + ';',
                          html, count=1, flags=re.S)
        if n4 != 1:
            print('警告：未找到 EXTRA_SELF 数组，榜外自证可能未注入', file=sys.stderr)

    # 3.5) 永久排除名单（本人/小号，任何分组都不出现），--exclude 可追加
    if args.exclude:
        with open(args.exclude, encoding='utf-8') as f:
            extra = [x.strip() for x in f if x.strip() and not x.strip().startswith('#')]
        if extra:
            m = re.search(r'var EXCLUDE_ALWAYS = \[(.*?)\];', html, re.S)
            if m:
                try:
                    cur = json.loads('[' + m.group(1) + ']')
                except Exception:
                    cur = []
                for e in extra:
                    if e not in cur:
                        cur.append(e)
                html = html[:m.start()] + 'var EXCLUDE_ALWAYS = ' + json.dumps(cur, ensure_ascii=False) + ';' + html[m.end():]

    # 3.8) 别名归并：改过微信名的人（原名:榜上新名），原名不再算"未进榜"
    if args.alias:
        pairs = {}
        with open(args.alias, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                parts = re.split(r'[\t\u3000]|\s{2,}|,|，|=>|=', line, maxsplit=1)
                if len(parts) == 2 and parts[0].strip() and parts[1].strip():
                    pairs[parts[0].strip()] = parts[1].strip()
                else:
                    print('跳过无法解析的别名行:', line, file=sys.stderr)
        if pairs:
            html, n5 = re.subn(r'var ALIAS = \{.*?\};',
                              'var ALIAS = ' + json.dumps(pairs, ensure_ascii=False) + ';',
                              html, count=1, flags=re.S)
            if n5 != 1:
                print('警告：未找到 ALIAS 对象，别名归并可能未注入', file=sys.stderr)

    # 4) 日期
    if args.date:
        html = re.sub(r'(id="date"[^>]*value=")[^"]*(")',
                      lambda m: m.group(1) + args.date + m.group(2), html, count=1)
    # 4) 金句
    if args.quote:
        q = args.quote.replace('"', '&quot;')
        html = re.sub(r'(id="quote"[^>]*value=")[^"]*(")',
                      lambda m: m.group(1) + q + m.group(2), html, count=1)
    # 5) 达标线
    if args.threshold:
        html = re.sub(r'(id="threshold"[^>]*value=")[^"]*(")',
                      lambda m: m.group(1) + args.threshold + m.group(2), html, count=1)

    with open(args.out, 'w', encoding='utf-8') as f:
        f.write(html)
    print('已生成:', args.out, '| 名单行数:', len([x for x in names.splitlines() if x.strip()]),
          '| 截图勾选:', len(checks), '| 未进榜:', len(ninners), '| 榜外自证:', len(extra))


if __name__ == '__main__':
    main()
