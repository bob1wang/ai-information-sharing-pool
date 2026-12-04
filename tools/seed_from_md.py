"""从 MD 里扫"结论型"句子，作为 DB 候选（P2 建议的工程化落地）。

用法：
  python tools/seed_from_md.py <池> --lib portal            # 只出候选清单
  python tools/seed_from_md.py <池> --lib portal --apply    # 逐条写入（statement=quote=原句）

口径：只摘含强结论词的整句，每篇最多 4 条；quote 就是原句，保证能逐字命中。
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db as dbm  # noqa: E402

KEY = re.compile(r'决定|改为|不再|必须|不允许|禁止|一律|只能|已推翻|更正|上限|唯一数据源|'
                 r'铁律|替代|回滚|缺失|纠缠|冲突|未实现|判定|口径|为准|_judge|准绳|只认')
BAD = re.compile(r'标注规则|溯源编号|├|└|│|http|详见|见 \.\.|^\d|^\|')
SKIP = {'_db', '_AI助手信息', '_提案', '_incoming', 'node_modules'}
HEAD2 = re.compile(r'^##\s*([0-9]+(?:\.[0-9]+)*|[A-Za-z]+\d+[\w\-]*)\s*[\.．·、]?')
HEAD_TXT = re.compile(r'^#{1,4}\s*(.+?)\s*$')


def _cells(line: str):
    """表格行 → 各单元格原文（跳过空列与 |---|---| 分隔列）。"""
    parts = line.strip().strip('|').split('|')
    out = []
    for p in parts:
        c = p.strip()
        if not c or re.fullmatch(r':?-{2,}:?', c):
            continue
        out.append(c)
    return out


def _tidy(s: str) -> str:
    s = s.replace('**', '').replace('<u>', '').replace('</u>', '').replace('`', '')
    s = re.sub(r'\[S[^\]\[]*\]', '', s).replace('[自拟]', '')
    return re.sub(r'\s+', ' ', s).strip()


def sentences(line: str):
    raw = line.strip().lstrip('>').strip()
    # 表格行：整行会被"｜分隔"污染，改为按单元格摘结论（P16）
    if raw.startswith('|'):
        for cell in _cells(raw):
            c = _tidy(cell)
            if 12 <= len(c) <= 150 and KEY.search(c):
                yield c
        return
    s = re.sub(r'^\s*[-*+]\s+', '', raw)
    s = s.replace('**', '').replace('<u>', '').replace('</u>', '').replace('`', '')
    s = re.sub(r'\[S[^\]\[]*\]', '', s)
    s = s.replace('[自拟]', '')
    if s.count('|') > 2 or BAD.search(s):
        return
    for part in re.split(r'(?<=[。；;])', s):
        part = part.strip().strip('|').strip()
        part = re.sub(r'\s+', ' ', part)
        if 20 <= len(part) <= 150 and KEY.search(part) and not BAD.search(part):
            if part.endswith('：') or part.endswith(':'):
                continue        # "以下几件事："这种是引子，不是结论
            yield part

def scan(lib_root: Path, per_doc: int = 4):
    out, seen_stmt = [], set()
    for f in sorted(lib_root.rglob('*.md')):
        rel = f.relative_to(lib_root)
        if any(p in SKIP or p.startswith('.') for p in rel.parts):
            continue
        text = f.read_text(encoding='utf-8', errors='replace')
        anchor, n, fence = '', 0, False
        topic = rel.parts[0].split('_', 1)[-1] if len(rel.parts) > 1 else '概览'
        for line in text.splitlines():
            ls = line.strip()
            if ls.startswith('```') or ls.startswith('~~~'):
                fence = not fence
                continue
            if fence:
                continue
            if ls.startswith('#'):
                m = HEAD_TXT.match(ls)
                if m:
                    # anchor 取标题原文（去掉编号），不要只留"1.2"这种，回原文时找不到
                    anchor = re.sub(r'^[0-9]+(\.[0-9]+)*[\.、·]?\s*', '', m.group(1)).strip()[:28]
                continue
            for s in sentences(line):
                if s in seen_stmt:
                    continue
                seen_stmt.add(s)
                out.append({'topic': topic, 'source': rel.as_posix(),
                            'anchor': anchor, 'statement': s})
                n += 1
                if n >= per_doc:
                    break
            if n >= per_doc:
                break
    return out


def clean(line: str) -> str:
    s = line.strip().lstrip('>').strip()
    s = re.sub(r'^\s*[-*+]\s+', '', s)
    s = re.sub(r'^\|', '', s).rstrip('|').strip()
    s = s.replace('**', '').replace('<u>', '').replace('</u>', '').replace('`', '')
    s = re.sub(r'\[S[^\]\[]*\]', '', s).replace('[自拟]', '')
    return re.sub(r'\s+', ' ', s).strip()


def scan_kw(lib_root: Path, kws, per_kw: int = 2):
    """定点补种：按关键词抓所在整行，用于补"该有却没有"的结论（覆盖率缺口）。"""
    out, seen, cnt = [], set(), {k: 0 for k in kws}
    for f in sorted(lib_root.rglob('*.md')):
        rel = f.relative_to(lib_root)
        if any(p in SKIP or p.startswith('.') for p in rel.parts):
            continue
        text = f.read_text(encoding='utf-8', errors='replace')
        anchor, fence = '', False
        topic = rel.parts[0].split('_', 1)[-1] if len(rel.parts) > 1 else '概览'
        for line in text.splitlines():
            ls = line.strip()
            if ls.startswith('```') or ls.startswith('~~~'):
                fence = not fence
                continue
            if fence:
                continue
            if ls.startswith('#'):
                m = HEAD_TXT.match(ls)
                if m:
                    anchor = re.sub(r'^[0-9]+(\.[0-9]+)*[\.、·]?\s*', '', m.group(1)).strip()[:28]
                continue
            for kw in kws:
                if cnt[kw] >= per_kw or kw not in line:
                    continue
                s = clean(line)
                if kw in s and 16 <= len(s) <= 180 and s not in seen:
                    seen.add(s)
                    cnt[kw] += 1
                    out.append({'topic': topic, 'source': rel.as_posix(),
                                'anchor': anchor, 'statement': s})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('pool')
    ap.add_argument('--lib', required=True)
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--per-doc', type=int, default=4)
    ap.add_argument('--kw', default='', help='定点补种：关键词，逗号分隔')
    a = ap.parse_args()
    root = dbm.lib_path(a.pool, a.lib)
    cands = scan(root, a.per_doc)
    if a.kw:
        kws = [x.strip() for x in a.kw.split(',') if x.strip()]
        cands = scan_kw(root, kws, per_kw=a.per_doc)
        print(f'定点补种关键词：{kws}')
    print(f'候选 {len(cands)} 条（{a.lib}）')
    for c in cands:
        print(f"  [{c['topic']}] {c['source']}#{c['anchor'] or '-'}  {c['statement']}")
    if not a.apply:
        return 0
    ok = dup = bad = 0
    for c in cands:
        try:
            r = dbm.add(a.pool, a.lib, 'fact', topic=c['topic'], statement=c['statement'],
                        quote=c['statement'], source=c['source'], anchor=c['anchor'],
                        claim_type='事实', trust='T2', holder='原文')
            ok += 1 if r.get('action') == 'insert' else 0
            dup += 1 if r.get('action') != 'insert' else 0
        except SystemExit as e:
            bad += 1
            msg = str(e).splitlines()[0] if str(e) else ''
            if '已存在' not in msg:
                print(f'  ! {msg[:80]}')
    print(f'写入 {ok} 条，重复 {dup} 条，拒写 {bad} 条')
    return 0


if __name__ == '__main__':
    sys.exit(main())
