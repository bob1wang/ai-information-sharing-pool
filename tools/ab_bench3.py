"""三列基准：A=只读 MD，B=关键词查库 + peek，C=db ask（自然语言，三层回退）。

用法：python tools/ab_bench3.py <池> portal tools/bench/portal_40.tsv [--no-log]
"""
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db as dbm  # noqa: E402

SKIP = {'_db'}
AGG = {'聚合'}


def main():
    dbm._utf8_stdout()
    pool, lib, tsv = sys.argv[1], sys.argv[2], sys.argv[3]
    no_log = '--no-log' in sys.argv
    root = dbm.lib_path(pool, lib)
    docs = []
    for f in sorted(root.rglob('*.md')):
        rel = f.relative_to(root)
        if any(p in SKIP or p.startswith('.') for p in rel.parts):
            continue
        docs.append((rel.as_posix(), f.read_text(encoding='utf-8', errors='replace')))
    full = sum(len(t) for _, t in docs)
    rows = list(csv.DictReader(open(tsv, encoding='utf-8'), delimiter='\t'))

    print(f'\n三列基准  {lib}：{len(docs)} 篇 / {full} 字符 / {len(rows)} 题')
    print('-' * 104)
    print(f'{"#":<4}{"类":<7}{"A":<3}{"B":<3}{"C":<3}{"A读":>7}{"B读":>7}{"C读":>7}{"C层":<15}问题')
    lay = {}
    T = {}
    tot = {'A': 0, 'B': 0, 'C': 0, 'Cn': 0, 'Ai': 0, 'Bi': 0, 'Ci': 0}
    missB, missC, invalid = [], [], []
    ORFIX = []

    def bump(typ, key, val=1):
        d = T.setdefault(typ, {'A': 0, 'B': 0, 'C': 0, 'Cn': 0, 'n': 0})
        d[key] += val

    def _q2(grep):
        """B 列查库：fact 与 metric 一起查，数值不能只躺在 metric 里没人查。"""
        out = []
        for tb in ('fact', 'metric'):
            for x in dbm.query(pool, lib, table=tb, grep=grep, limit=8):
                x['_table'] = tb
                if tb == 'metric':
                    x['quotes'] = f'{x.get("name")} {x.get("value"):g} {x.get("unit")}'
                    x['statement'] = (f'{x.get("statement")}｜{x["quotes"]}'
                                      if x.get('statement') else x['quotes'])
                out.append(x)
        return out[:16]

    def _pick(rows):
        return next((x for x in rows
                     if g in dbm.strip_md(dbm.norm((x.get('statement') or '') +
                                                   (x.get('quotes') or '')))), None)

    for i, r in enumerate(rows, 1):
        typ = (r.get('type') or '').strip()
        q = (r.get('q') or '').strip()
        kw = (r.get('kw') or '').strip()
        gold = (r.get('gold') or '').strip()
        sql = (r.get('sql') or '').strip()
        g = dbm.strip_md(dbm.norm(gold))

        if typ in AGG:
            ans = dbm.query(pool, lib, sql=sql)
            s = json.dumps(ans, ensure_ascii=False)
            hit = bool(ans) and (gold in s if gold else True)
            a_in = b_in = c_in = full if not s else len(s)
            a_hit = b_hit = hit
            c_hit = None
            layer = '—(SQL)'
            a_in = full
        else:
            a_files = [(rel, t) for rel, t in docs if g and g in dbm.strip_md(dbm.norm(t))]
            if typ != '负向' and not a_files:
                invalid.append((i, q, gold))
                print(f'{i:<4}{typ:<7}{"—":<3}{"—":<3}{"—":<3}{0:>7}{0:>7}{0:>7}{"":<15}{q}  [INVALID]')
                continue
            a_in = len(a_files[0][1]) if a_files else full
            a_hit = True

            if typ == '负向':
                b_rows = _q2(kw)
                b_hit, b_in = (len(b_rows) == 0), 1
            else:
                b_rows = _q2(kw)
                hit_row = _pick(b_rows)
                if hit_row is None and (r.get('kw2') or '').strip():
                    # 首轮没命中就按同义词再查一次——AI 实际就是这么做的
                    b_rows = _q2(kw + '|' + r['kw2'].strip())
                    hit_row = _pick(b_rows)
                    if hit_row is not None:
                        b_in = 0
                        ORFIX.append((i, q, r['kw2'].strip()))
                b_hit = hit_row is not None
                if b_hit:
                    try:
                        pk = dbm.peek(pool, lib, fid=hit_row['id'], max_chars=6000,
                                      table=hit_row.get('_table') or 'fact')
                        b_in = pk['chars'] if pk['mode'] != 'whole_first' else a_in
                    except SystemExit:
                        b_in = a_in
                else:
                    b_in = a_in
                    missB.append((i, q, kw))

            a = dbm.ask(pool, lib, q, limit=5, use_log=not no_log)
            layer = a['layer']
            lay[layer] = lay.get(layer, 0) + 1
            if typ == '负向':
                c_hit = layer.startswith('L0')
                c_in = 1
            else:
                blob = ' '.join(dbm.strip_md(dbm.norm(x['statement'] + ' ' + x['quote_line']))
                                for x in a['answers'])
                blob += dbm.strip_md(dbm.norm(a['fallback']))
                c_hit = bool(g) and g in blob
                c_in = len(blob) or 1
                if not c_hit:
                    missC.append((i, q, layer, a['terms'][:4]))

        tot['A'] += 1 if a_hit else 0
        tot['B'] += 1 if b_hit else 0
        if c_hit is not None:
            tot['C'] += 1 if c_hit else 0
            tot['Cn'] += 1
        tot['Ai'] += a_in
        tot['Bi'] += b_in
        tot['Ci'] += c_in or 0
        bump(typ, 'n')
        bump(typ, 'A', 1 if a_hit else 0)
        bump(typ, 'B', 1 if b_hit else 0)
        if c_hit is not None:
            bump(typ, 'C', 1 if c_hit else 0)
            bump(typ, 'Cn')
        print(f'{i:<4}{typ:<7}{"✓" if a_hit else "✗":<3}{"✓" if b_hit else "✗":<3}'
              f'{"·" if c_hit is None else ("✓" if c_hit else "✗"):<3}'
              f'{a_in:>7}{b_in:>7}{c_in or 0:>7}{layer:<15}{q}')

    n = max(tot['A'], 1)
    print('-' * 104)
    print(f'A 只读MD {tot["A"]}/{n} ｜ B 关键词查库 {tot["B"]}/{n} ｜ C 自然语言 ask {tot["C"]}/{max(tot["Cn"],1)}')
    print(f'读入合计  A {tot["Ai"]} ｜ B {tot["Bi"]}（{tot["Bi"]/max(tot["Ai"],1):.1%}）'
          f' ｜ C {tot["Ci"]}（{tot["Ci"]/max(tot["Ai"],1):.1%}）')
    print('\n分类型：')
    for k, v in T.items():
        cpart = f'C {v["C"]}/{v["Cn"]}' if v['Cn'] else 'C —'
        print(f'  {k:<6} n={v["n"]:<3} A {v["A"]}/{v["n"]} ｜ B {v["B"]}/{v["n"]} ｜ {cpart}')
    print('\nC 的命中层分布：' + '  '.join(f'{k}={v}' for k, v in sorted(lay.items())))
    if invalid:
        print(f'\n题目失效 {len(invalid)}：' + '；'.join(f'#{i} {q}' for i, q, _ in invalid))
    if missB:
        print(f'\nB 未命中 {len(missB)}：' + '；'.join(f'#{i}' for i, *_ in missB))
    if ORFIX:
        print(f'\n靠同义词二次命中 {len(ORFIX)}：' + '；'.join(f'#{i}({k})' for i, q, k in ORFIX))
    if missC:
        print(f'\nC 未命中 {len(missC)}：')
        for i, q, layer, terms in missC:
            print(f'  #{i} {q}  [{layer}] 词={terms}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
