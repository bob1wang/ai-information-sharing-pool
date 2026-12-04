"""扫 MD 里的数值，产出 metric 候选（不写库，只出清单让人核）。

用法：python tools/scan_metric.py <池> <库> [--apply 候选TSV]
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db as dbm  # noqa: E402

SKIP = {'_db', '_AI助手信息', '_提案', '_incoming'}
HEAD2 = re.compile(r'^#{1,6}\s*([0-9]+(?:\.[0-9]+)*)\s*[\.．·、]?')
NUM = re.compile(r'(\d+(?:\.\d+)?)\s*(条|个|篇|次|秒|分钟|小时|天|%|元|MB|KB|人|行|张|端口|ms|s)')
BADCTX = re.compile(r'[0-9]{4}-[0-9]{2}|v?[0-9]+\.[0-9]+\.[0-9]+|#[0-9]|_db|\.py|\.md|\.vue|\.sql')
UNIT_OK = {'条', '个', '篇', '次', '秒', '分钟', '小时', '天', '%', '元', 'MB', 'KB', '人', '行', '张', '端口', 'ms', 's'}


def lines_of(text):
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s.startswith('#'):
            continue
        if s.startswith('|'):
            for cell in s.strip('|').split('|'):
                c = cell.strip()
                if c and not re.fullmatch(r':?-{2,}:?', c):
                    yield c
            continue
        yield s


def main():
    pool, lib = sys.argv[1], sys.argv[2]
    root = dbm.lib_path(pool, lib)
    out = []
    for f in sorted(root.rglob('*.md')):
        rel = f.relative_to(root)
        if any(p in SKIP or p.startswith('.') for p in rel.parts):
            continue
        text = f.read_text(encoding='utf-8', errors='replace')
        anchor, topic = '', rel.parts[0].split('_', 1)[-1] if len(rel.parts) > 1 else '概览'
        for ln in text.splitlines():
            m = HEAD2.match(ln.strip())
            if m:
                anchor = m.group(1)
        for s in lines_of(text):
            if BADCTX.search(s):
                continue
            for m in NUM.finditer(s):
                val, unit = m.group(1), m.group(2)
                if len(val) > 6:
                    continue
                ctx = dbm.re.sub(r'[`*]', '', s)
                if len(ctx) > 120:
                    ctx = ctx[:120]
                out.append((topic, val, unit, ctx, rel.as_posix(), anchor))
    print(f'候选 {len(out)} 条\n')
    for i, (t, v, u, ctx, rel, anc) in enumerate(out, 1):
        print(f'{i:<4}{t:<8}{v}{u:<4}{rel}#{anc or "-"}  {ctx[:88]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
