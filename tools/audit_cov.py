"""题库覆盖与排序审计：把"查不到"拆成两种原因。

对每道非聚合题回答三个问题：
  1) 金句在库里吗？      → cov（覆盖）
  2) 在的话，grep 排第几？→ rank（排序）
  3) 不在的话，原文有吗？ → md（是没摘出来，还是原文就没写）

用法：python tools/audit_cov.py <池> <库> <题库.tsv>
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db as dbm  # noqa: E402

NEG = '负向'
AGG = {'聚合', '统计', '求数'}


def main():
    pool, lib, tsv = sys.argv[1], sys.argv[2], sys.argv[3]
    root = dbm.lib_path(pool, lib)
    docs = {}
    for f in sorted(root.rglob('*.md')):
        rel = f.relative_to(root)
        if any(p in {'_db', '_AI助手信息', '_提案', '_incoming'} or p.startswith('.')
               for p in rel.parts):
            continue
        docs[rel.as_posix()] = dbm.strip_md(dbm.norm(f.read_text(encoding='utf-8', errors='replace')))

    c = dbm.connect(pool, lib)
    facts = [dict(r) for r in c.execute(
        "SELECT id,statement,quotes,topic FROM fact WHERE lib=? AND status!='已推翻'", (lib,))]
    c.close()

    rows = list(csv.DictReader(open(tsv, encoding='utf-8'), delimiter='\t'))
    miss = []
    print(f'{"#":<4}{"类型":<7}{"覆盖":<5}{"排名":<6}{"原文":<5}  问题')
    for i, r in enumerate(rows, 1):
        typ, q = (r.get('type') or '').strip(), (r.get('q') or '').strip()
        kw, gold = (r.get('kw') or '').strip(), (r.get('gold') or '').strip()
        if typ in AGG or typ == NEG:
            continue
        g = dbm.strip_md(dbm.norm(gold))
        if not g:
            continue
        holder = [f for f in facts if g in dbm.strip_md(dbm.norm((f['statement'] or '') + ' ' + (f['quotes'] or '')))]
        cov = bool(holder)
        rank = '-'
        if cov:
            hit = dbm.query(pool, lib, table='fact', grep=kw, limit=10)
            ids = [x['id'] for x in hit]
            pos = next((j + 1 for j, x in enumerate(hit)
                        if g in dbm.strip_md(dbm.norm((x.get('statement') or '') + (x.get('quotes') or '')))), None)
            rank = pos if pos else '>10'
            if pos is None:
                idx = [j for j, x in enumerate(hit) if x['id'] in {h['id'] for h in holder}]
                rank = f'>{len(hit)}' if not idx else idx[0] + 1
        md = any(g in t for t in docs.values())
        print(f'{i:<4}{typ:<7}{("有" if cov else "无"):<5}{str(rank):<6}{("有" if md else "无"):<5}  {q}')
        if not cov or str(rank).startswith('>'):
            miss.append((i, typ, q, '覆盖缺' if not cov else '排序漏', md))

    print('\n漏题定性：')
    for m in miss:
        print(f'  #{m[0]} {m[3]}（原文{"有" if m[4] else "无"}） {m[2]}')
    print(f'\n合计漏 {len(miss)} 题：覆盖缺 {sum(1 for m in miss if m[3]=="覆盖缺")} / 排序漏 {sum(1 for m in miss if m[3]=="排序漏")}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
