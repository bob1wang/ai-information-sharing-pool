"""按人工核过的清单写 metric（保证 statement 是原文片段，D8 能过）。

清单格式（tab 分隔）：source / anchor / needle / name / value / unit / topic
  needle  用来定位那一段的原文片段（反引号、加粗会被忽略再比对）
  statement 取"包含 needle 的最短原文段"，超过 150 字就在 needle 周围截 140 字

用法：python tools/seed_metric.py <池> <库> <清单.tsv> [--apply]
"""
import csv
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db as dbm  # noqa: E402

HEAD = re.compile(r'^#{1,6}\s*([0-9]+(?:\.[0-9]+)*)\.?\s+')


def clean(s: str) -> str:
    s = re.sub(r'^\s*[-*+>]\s*', '', s)
    s = s.replace('**', '').replace('<u>', '').replace('</u>', '')
    s = re.sub(r'<[^>]{1,30}>', '', s)
    s = re.sub(r'\[S[^\]\[]*\]', '', s).replace('[自拟]', '')
    return re.sub(r'\s+', ' ', s).strip()


def units(text: str):
    """把 md 切成可逐字引用的最小段：表格拆单元格，其余整行。
    anchor 优先用节号，无编号小节退化为标题文字（<=12 字）。"""
    cur = ''
    for ln in text.splitlines():
        s = ln.strip()
        m = HEAD.match(s)
        if m:
            cur = m.group(1)
        elif s.startswith('#') and len(s.lstrip('#')) < 30:
            cur = clean(s.lstrip('#'))[:12]
        if not s or s.startswith('#'):
            continue
        if s.startswith('|'):
            for cell in s.strip('|').split('|'):
                c = cell.strip()
                if c and not re.fullmatch(r':?-{2,}:?', c):
                    yield cur, clean(c)
            continue
        yield cur, clean(s)


def locate(root: Path, source: str, anchor: str, needle: str):
    """返回候选 [(anchor, 原句)]，按长度升序；先短后长，长的再按句切开。"""
    f = root / source
    if not f.is_file():
        return [], '文件不存在'
    hits = [(a, c) for a, c in units(f.read_text(encoding='utf-8', errors='replace'))
            if needle in c]
    if not hits:
        return [], '找不到包含该片段的行'
    same = [h for h in hits if anchor and h[0] == anchor]
    out = []
    for a, c in (same or hits):
        if len(c) <= 150:
            out.append((a, c))
            continue
        for seg in re.split(r'[。；]', c):
            seg = seg.strip(' ，、')
            if needle in seg and len(seg) <= 150:
                out.append((a, seg))
    out.sort(key=lambda x: len(x[1]))
    return out, '' if out else '长句切不出含该片段的短句'


def main():
    pool, lib, spec = sys.argv[1], sys.argv[2], sys.argv[3]
    apply_ = '--apply' in sys.argv
    root = dbm.lib_path(pool, lib)
    rows = list(csv.DictReader(open(spec, encoding='utf-8'), delimiter='\t'))
    ok = skip = bad = 0
    for r in rows:
        src, anc0 = r['source'].strip(), (r['anchor'] or '').strip()
        cands, err = locate(root, src, anc0, r['needle'].strip())
        if err:
            print(f'  ! {r["needle"][:24]} → {err}')
            bad += 1
            continue
        anc, st = cands[0]
        print(f'  {r["value"]:>7}{r["unit"]:<4} {r["name"]:<14} {src}#{anc}  {st[:56]}')
        if not apply_:
            continue
        try:
            have = dbm.query(pool, lib, table='metric', limit=500)
            if any(h.get('name') == r['name'].strip() for h in have):
                skip += 1
                continue
            for anc, st in cands:      # 长句逐级切，D8 过了才留
                try:
                    res = dbm.add(pool, lib, 'metric', topic=r.get('topic') or '运行参数',
                                  name=r['name'].strip(), value=r['value'].strip(),
                                  unit=r['unit'].strip(),
                                  method='原文直读（交接文档记载，非本机实测）',
                                  statement=st, source=src, anchor=anc)
                    ok += 1 if res.get('id') else 0
                    break
                except SystemExit:
                    continue
            else:
                bad += 1
                print(f'    ✗ {r["name"]}：{len(cands)} 个候选全被 D8 拒')
        except Exception as e:
            bad += 1
            print(f'    ✗ {str(e).splitlines()[0][:70]}')
    print(f'\n写入 {ok} 条，跳过 {skip} 条，失败 {bad} 条（共 {len(rows)}）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
