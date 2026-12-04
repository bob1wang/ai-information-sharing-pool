"""双载体 40 题基准：A=只读 MD，B=先查 DB 再定点读原文。

用法：
  python tools/ab_bench.py <池> portal tools/bench/portal_40.tsv
  python tools/ab_bench.py <池> portal tools/bench/portal_40.tsv --audit   # 追加锚点自洽审计

指标：命中率 / 读入字符 / B÷A；gold 在 MD 里找不到的题判 INVALID（题目问题，不算分）。
"""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db as dbm  # noqa: E402

SKIP = {'_db'}


def load_docs(root: Path):
    docs = []
    for f in sorted(root.rglob('*.md')):
        rel = f.relative_to(root)
        if any(p in SKIP or p.startswith('.') for p in rel.parts):
            continue
        docs.append((rel.as_posix(), f.read_text(encoding='utf-8', errors='replace')))
    return docs


def main():
    dbm._utf8_stdout()
    pool, lib, tsv = sys.argv[1], sys.argv[2], sys.argv[3]
    audit = '--audit' in sys.argv
    root = dbm.lib_path(pool, lib)
    docs = load_docs(root)
    full = sum(len(t) for _, t in docs)
    rows = list(csv.DictReader(open(tsv, encoding='utf-8'), delimiter='\t'))

    print(f'\n双载体基准  {lib}：{len(docs)} 篇 / {full} 字符 / {len(rows)} 题')
    print('-' * 96)
    print(f'{"题":<4}{"类":<5}{"A":<4}{"A读入":>7}{"B":<4}{"B读入":>7}{"B/A":>7}  问题')
    tot = {'A': 0, 'B': 0, 'n': 0, 'Ain': 0, 'Bin': 0}
    bad_items, misses = [], []

    for i, r in enumerate(rows, 1):
        typ = (r.get('type') or '').strip()
        q = (r.get('q') or '').strip()
        kw = (r.get('kw') or '').strip()
        gold = (r.get('gold') or '').strip()
        sql = (r.get('sql') or '').strip()

        if typ == '负向-人工':
            print(f'{i:<4}{"人工":<5}{"—":<4}{0:>7}{"—":<4}{0:>7}{"—":>7}  {q}   [人工判：须说明那是已推翻的旧描述]')
            continue
        if typ == '聚合':
            ans = dbm.query(pool, lib, sql=sql)
            s = json.dumps(ans, ensure_ascii=False)
            hit = bool(ans) and (gold in s if gold else True)
            a_in, b_in = full, len(s)
            a_hit = b_hit = hit
            note = s[:48]
        elif typ == '负向':
            b_rows = dbm.query(pool, lib, table='fact', grep=kw, limit=10)
            a_files = [rel for rel, txt in docs if kw in txt]
            a_in = sum(len(t) for rel, t in docs if rel in a_files) or full
            b_in = sum(len(x.get('statement') or '') for x in b_rows) or 1
            a_hit = b_hit = (len(b_rows) == 0)
            note = f'库里命中 {len(b_rows)} 条（应 0）' + (f'；MD 命中文件 {len(a_files)}' if a_files else '')
            if len(a_files) and not b_rows:
                note += ' ⚠MD 有但 DB 没有'
        else:
            g = dbm.strip_md(dbm.norm(gold))
            a_files = [(rel, t) for rel, t in docs if g in dbm.strip_md(dbm.norm(t))]
            if not a_files:
                bad_items.append((i, q, gold))
                print(f'{i:<4}{typ:<5}{"—":<4}{0:>7}{"—":<4}{0:>7}{"—":>7}  {q}   [INVALID：MD 里找不到 gold]')
                continue
            a_in = len(a_files[0][1])
            a_hit = True
            b_rows = dbm.query(pool, lib, table='fact', grep=kw, limit=5)
            hit_row = None
            for x in b_rows:
                blob = dbm.strip_md(dbm.norm((x.get('statement') or '') + (x.get('quotes') or '')))
                if g in blob:
                    hit_row = x
                    break
            b_hit = hit_row is not None
            if b_hit:
                try:
                    pk = dbm.peek(pool, lib, fid=hit_row['id'], max_chars=6000)
                    b_in = pk['chars'] if pk['mode'] != 'whole_first' else a_in
                except SystemExit:
                    b_in = a_in
            else:
                b_in = a_in
                misses.append((i, q, kw, [str(x.get('id')) for x in b_rows]))
            note = f'B 命中 fact#{hit_row["id"]}' if b_hit else f'B 未命中（前 5 条 id={[x.get("id") for x in b_rows]}）'

        tot['n'] += 1
        tot['A'] += 1 if a_hit else 0
        tot['B'] += 1 if b_hit else 0
        tot['Ain'] += a_in
        tot['Bin'] += b_in
        ratio = b_in / a_in if a_in else 0
        print(f'{i:<4}{typ:<5}{"✓" if a_hit else "✗":<4}{a_in:>7}{"✓" if b_hit else "✗":<4}{b_in:>7}{ratio:>6.0%}  {q}')
        if note and not b_hit:
            print(f'      └ {note}')

    n = max(tot['n'], 1)
    print('-' * 96)
    print(f'有效题 {tot["n"]} ｜ A {tot["A"]}/{tot["n"]}（{tot["A"]/n:.0%}）  B {tot["B"]}/{tot["n"]}（{tot["B"]/n:.0%}）')
    print(f'总读入 A {tot["Ain"]} 字符 ｜ B {tot["Bin"]} 字符 ｜ B/A {tot["Bin"]/max(tot["Ain"],1):.1%}')

    c = dbm.connect(pool, lib)
    blob = ' '.join(dbm.strip_md(dbm.norm((x['statement'] or '') + ' ' + (x['quotes'] or '')))
                    for x in c.execute("SELECT statement,quotes FROM fact WHERE status='有效'").fetchall())
    c.close()
    cov = {'n': 0, 'hit': 0, 'gap': []}
    for i, r in enumerate(rows, 1):
        if (r.get('type') or '').strip() not in ('事实', '数值', '变更', '待办'):
            continue
        g = dbm.strip_md(dbm.norm(r.get('gold') or ''))
        if not g:
            continue
        cov['n'] += 1
        if g in blob:
            cov['hit'] += 1
        else:
            cov['gap'].append((i, (r.get('q') or '').strip(), r.get('gold')))
    print(f'\n覆盖感知：DB 里能逐字找到答案的题 {cov["hit"]}/{cov["n"]}'
          f'（{cov["hit"]/max(cov["n"],1):.0%}）｜ 覆盖缺口 {len(cov["gap"])} 题 = 该写没写')
    for i, q, g in cov['gap']:
        print(f'  缺口 #{i} {q}  ← {g}')
    if bad_items:
        print(f'\n题目失效 {len(bad_items)} 条（gold 在 MD 里不存在，需改题）：')
        for i, q, g in bad_items:
            print(f'  #{i} {q}  gold={g}')
    if misses:
        print(f'\nB 未命中 {len(misses)} 条（检索词与库字段对不上，是真缺陷）：')
        for i, q, kw, ids in misses:
            print(f'  #{i} {q}  kw={kw}  候选={ids}')

    if audit:
        c = dbm.connect(pool, lib)
        facts = [dict(x) for x in c.execute(
            "SELECT id,statement,source_path,anchor FROM fact WHERE status='有效'").fetchall()]
        c.close()
        ok, bad = 0, []
        for f in facts:
            try:
                pk = dbm.peek(pool, lib, fid=f['id'], max_chars=6000)
            except SystemExit:
                bad.append((f['id'], f['anchor'], 'no_source'))
                continue
            head = dbm.strip_md(dbm.norm(f['statement']))[:12]
            if head and head in dbm.strip_md(dbm.norm(pk['text'])):
                ok += 1
            else:
                bad.append((f['id'], f['anchor'], pk['mode']))
        print(f'\n锚点自洽审计：{ok}/{len(facts)} = {ok/max(len(facts),1):.1%}（peek 回原文后能否复现该条结论）')
        for i, a, m in bad[:15]:
            print(f'  fact#{i} anchor={a or "—"} mode={m}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
