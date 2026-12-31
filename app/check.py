# -*- coding: utf-8 -*-
"""规范体检：把《信息库结构规范》的检查项变成可计算的分数。只读。"""
from __future__ import annotations

import re
import time
from pathlib import Path

from .scan import read_text, parse_meta_header

STD_DIRS = ['01_整体架构', '02_模块关系', '03_实施过程', '04_关键决策', '05_问题与踩坑',
            '06_解决方案', '07_优化调整', '08_效果与验证', '09_运维SOP', '10_原始资料', '11_项目成果']
REQ = ['00-1', '00-2', '00-3', '00-4', '00-5']
INDEX_DIR_STD = '00_索引与导读'
# 索引目录改名识别（00-4 B04 / 07-1 体检增强）：只提示"非标准命名/改名"，不进评分。
INDEX_DIR_HINTS = ('索引', '交接指南')
META_KEYS = ['同步目标', '标注规则', '编造禁令', '入口']
# 环境三行（2026-12-31 B 方案）：只做"提示位"，不进评分——
# 缺了不扣分，但每次体检都点名，避免"项目在哪"又靠扫盘才找到（05-1 P25）。
ENV_KEYS = ['本机工作目录', '仓库与分支', '运行地址']
SKIP = {'.git', 'node_modules', '__pycache__', '_db'}
# 体量阈值（2026-12-31）：只提示、不进评分。"定期压缩"没人记得，改成阈值触发——
# 没触发就当基线，触发了才有人去看；10_原始资料 是证据原件区，不参与瘦身提示（04-1 决策 13）。
BULK_MD_KB = 100        # 单篇 MD 超 100KB → 建议按年/月分卷
BULK_FACT = 500         # 单库有效 fact 超 500 → 归档或合并同义
BULK_SUPERSEDED = 0.20  # 已推翻占比超 20% → 旧结论归档
BULK_TODO = 50          # 未关闭 todo 超 50 → 归档已关闭项
BULK_ENTRY_LINES = 150  # 00-7 超 150 行 → 瘦身入口


def _db_counts(lib: Path) -> dict:
    """读该库 SQLite 的行数（只读、失败静默）。没有库文件就返回空。"""
    import sqlite3
    p = lib / '_db' / f'{lib.name}.db'
    if not p.exists():
        return {}
    try:
        con = sqlite3.connect(f'file:{p.as_posix()}?mode=ro', uri=True)
        try:
            valid = con.execute("select count(*) from fact where status='有效'").fetchone()[0]
            gone = con.execute("select count(*) from fact where status='已推翻'").fetchone()[0]
            todo = con.execute("select count(*) from todo where status='待办'").fetchone()[0]
        finally:
            con.close()
        return {'valid': valid, 'superseded': gone, 'todo': todo}
    except Exception:  # noqa: BLE001
        return {}


def check_library(lib: Path) -> dict:
    dirs = [p.name for p in lib.iterdir() if p.is_dir() and p.name not in SKIP]
    hits = [d for d in STD_DIRS if d in dirs]
    idx_dirs = [d for d in dirs if d.startswith('00')]
    idx_renamed = [d for d in dirs if d != INDEX_DIR_STD and not d.startswith('00')
                   and any(h in d for h in INDEX_DIR_HINTS)]
    idx_files = []
    if idx_dirs:
        idx_files = [p.name for p in (lib / idx_dirs[0]).iterdir() if p.is_file()]
    elif idx_renamed:
        idx_files = [p.name for p in (lib / idx_renamed[0]).iterdir() if p.is_file()]
    if idx_dirs and idx_dirs[0] != INDEX_DIR_STD:
        idx_note = f'00 索引目录非标准命名 {idx_dirs[0]}（建议 {INDEX_DIR_STD}）'
    elif not idx_dirs and idx_renamed:
        idx_note = f'00 索引目录改名 {idx_renamed[0]}（建议改为 {INDEX_DIR_STD}）'
    elif not idx_dirs:
        idx_note = '缺 00 索引目录'
    else:
        idx_note = ''

    found, missing, old = [], [], []
    for r in REQ:
        n = r.split('-')[1]
        if any(re.match(rf'^00-{n}[_-]', f) for f in idx_files):
            found.append(r)
        elif any(re.match(rf'^00-0{n}[_-]', f) for f in idx_files):
            old.append(r)
        else:
            missing.append(r)

    readme = lib / 'README.md'
    meta_hit = 0
    env_hit = 0
    if readme.exists():
        head = '\n'.join(read_text(readme).splitlines()[:20])
        meta_hit = sum(1 for k in META_KEYS if k in head)
        env_hit = sum(1 for k in ENV_KEYS if k in head)

    md = [p for p in lib.rglob('*.md') if not any(x in SKIP for x in p.parts)]
    # 溯源口径（2026-12-19 修正）：只算正文文档（排除 00 索引与 README，它们是导航不是事实载体）；
    # 标记认 [S编号] 或头部「事实来源/来源：」册级声明（推送助手明示不设 Sxx、用册级声明，不算缺失）
    content = [p for p in md if not p.relative_to(lib).parts[0].startswith('00_') and p.name != 'README.md'
               and '状态：骨架' not in read_text(p)[:500]]  # 骨架占位文档不计溯源分母
    def _sourced(p):
        t = read_text(p)
        head = re.sub(r'事实来源：无[^\n]*', '', t[:2000])
        return bool(re.search(r'\[S\d', t) or re.search(r'事实来源|来源[:：]', head))
    sxx = sum(1 for p in content if _sourced(p))
    sxx_ratio = (sxx / len(content)) if content else 0

    dev = any(p.is_file() and '编号映射与规范偏差' in p.name for p in lib.rglob('*.md'))

    empty = 0
    for d in lib.iterdir():
        if d.is_dir() and d.name not in SKIP:
            if not any(x.is_file() for x in d.rglob('*')):
                empty += 1

    skel_ok = len(hits) == 11
    score = (30 * len(hits) / 11
             + 20 * len(found) / len(REQ)
             + 15 * meta_hit / 4
             + 20 * sxx_ratio
             + (10 if dev else 0)
             + (5 if empty == 0 else max(0, 5 - empty)))

    if skel_ok and not missing and not old and meta_hit == 4:
        # 溯源单项下限：低于 30% 不许被总分掩盖（2026-12-19 P1）
        grade = '合规' if sxx_ratio >= 0.3 else '合规（溯源红）'
    elif dev and meta_hit >= 3:
        grade = '声明式合规'
    else:
        grade = '待整改'

    issues = [x for x in [
        '' if skel_ok else f'缺标准目录 {11 - len(hits)} 个',
        idx_note,
        '' if not missing else '缺必备文件 ' + '/'.join(missing),
        '' if meta_hit == 4 else f'元信息头缺 {4 - meta_hit} 项',
        '' if sxx_ratio > 0.5 else f'溯源覆盖偏低 {round(sxx_ratio*100)}%',
        '' if dev else '无 00-0 偏差声明',
        '' if empty == 0 else f'{empty} 个空目录',
    ] if x]
    if grade == '合规':  # 已合规的库不再提示偏差声明
        issues = [x for x in issues if '偏差声明' not in x]

    # 00-7 生成器漂移：提示词是生成物，生成器改了却没重生成，全池会继续发旧口径
    ai_state = 'none'
    try:
        from .aientry import GEN_VER as _GEN_VER
    except Exception:  # noqa: BLE001
        _GEN_VER = ''
    idx_use = idx_dirs[0] if idx_dirs else (idx_renamed[0] if idx_renamed else '')
    if idx_use:
        p07 = lib / idx_use / '00-7_AI接手提示词.md'
        if p07.exists():
            m07 = re.search(r'\*\*生成器\*\*：\s*(\S+)', read_text(p07))
            ai_state = 'ok' if (m07 and m07.group(1) == _GEN_VER) else 'stale'

    # 体量/堆积提示位：只提示不扣分，不进 score 也不影响 grade
    biggest, big_bytes = '', 0
    for p in md:
        rel = p.relative_to(lib).as_posix()
        if rel.startswith('10_原始资料'):   # 证据原件区禁改，不提示瘦身
            continue
        b = p.stat().st_size
        if b > big_bytes:
            biggest, big_bytes = rel, b
    counts = _db_counts(lib)
    entry_lines = 0
    if idx_use:
        p07 = lib / idx_use / '00-7_AI接手提示词.md'
        if p07.exists():
            entry_lines = len(read_text(p07).splitlines())
    bulk = []
    if big_bytes > BULK_MD_KB * 1024:
        bulk.append(f'单篇 {biggest} {big_bytes // 1024}KB>{BULK_MD_KB}KB（建议分卷）')
    if counts.get('valid', 0) > BULK_FACT:
        bulk.append(f'fact 有效 {counts["valid"]}>{BULK_FACT} 条（归档或合并同义）')
    total_fact = counts.get('valid', 0) + counts.get('superseded', 0)
    if total_fact and counts.get('superseded', 0) / total_fact > BULK_SUPERSEDED:
        bulk.append(f'已推翻 {counts["superseded"]}/{total_fact}（旧结论归档）')
    if counts.get('todo', 0) > BULK_TODO:
        bulk.append(f'未关闭 todo {counts["todo"]}>{BULK_TODO}（归档已关项）')
    if entry_lines > BULK_ENTRY_LINES:
        bulk.append(f'00-7 {entry_lines} 行>{BULK_ENTRY_LINES}（瘦身入口）')

    return {
        'name': lib.name,
        'docs': len(md),
        'skeleton': f'{len(hits)}/11',
        'skeleton_hits': len(hits),
        'index_dir': idx_dirs[0] if idx_dirs else '',
        'index_dir_note': idx_note,
        'required': '齐' if not missing and not old else ('缺 ' + '/'.join(missing) if missing else '旧命名 ' + '/'.join(old)),
        'required_missing': missing,
        'required_old': old,
        'meta': f'{meta_hit}/4',
        'env': f'{env_hit}/3',
        'env_hit': env_hit,
        'ai_entry': ai_state,
        'sxx': f'{round(sxx_ratio * 100)}% ({sxx}/{len(content)})',
        'sxx_ratio': round(sxx_ratio, 3),
        'dev': '有' if dev else '无',
        'empty_dirs': empty,
        'grade': grade,
        'score': round(score),
        'bulk': bulk,
        'biggest_md': biggest,
        'biggest_kb': big_bytes // 1024,
        'entry_lines': entry_lines,
        'counts': counts,
        'issues': issues,
    }


def check_pool(root: str | Path) -> dict:
    root = Path(root)
    libs = []
    for p in sorted(root.iterdir()):
        if not p.is_dir() or p.name.startswith(('_', '.')) or p.name in SKIP:
            continue
        libs.append(check_library(p))
    grades = {}
    for l in libs:
        grades[l['grade']] = grades.get(l['grade'], 0) + 1
    avg = round(sum(l['score'] for l in libs) / len(libs)) if libs else 0
    return {'root': str(root), 'checked_at': time.strftime('%Y-%m-%d %H:%M:%S'),
            'libraries': libs, 'grades': grades, 'avg_score': avg,
            'need_fix': [l['name'] for l in libs if l['grade'] in ('待整改', '合规（溯源红）')]}


def check_links(root: str | Path) -> list[dict]:
    """扫描池内 Markdown 的相对链接与反引号里的库内 .md 路径，返回失效项。只读。"""
    root = Path(root)
    bad, seen = [], set()
    libs = [d for d in root.iterdir() if d.is_dir() and not d.name.startswith(('_', '.'))]
    names = {p.name for p in root.rglob('*.md')}            # 全池文件名集合，用于区分「硬断链」与「仅写文件名」
    for p in root.rglob('*.md'):
        if any(x in SKIP for x in p.parts) or '编号映射与规范偏差' in p.name or '规范' in p.parts:
            continue
        lib = next((d for d in libs if p.is_relative_to(d)), None)
        s = read_text(p)
        cands = [(m.group(1).split('#')[0], 'link') for m in re.finditer(r'\]\(([^)\s]+)\)', s)]
        cands += [(m.group(1), 'code') for m in re.finditer(r'`([^`\n]{6,90}?\.md)`', s)
                  if re.match(r'^\d{2}[_-]', m.group(1)) and not any(x in m.group(1) for x in ('*', '<', '>', 'D:\\', '…'))
                  and not re.search(r'[原旧]\s*$', s[max(0, m.start() - 3):m.start()])]   # 「原 xxx.md」是在说旧名，不算断链
        for t, kind in cands:
            if not t or t.startswith(('http://', 'https://', 'mailto:')):
                continue
            if (p.parent / t).exists() or (lib and (lib / t).exists()) or (root / t).exists():
                continue
            k = (str(p), t)
            if k in seen:
                continue
            seen.add(k)
            if kind == 'code' and Path(t).name in names:
                kind = 'soft'      # 反引号里只写了文件名/相对库路径，文件在池里存在：不算硬断链
            bad.append({'file': p.relative_to(root).as_posix(), 'target': t, 'kind': kind})
    return bad


def annotate_pool(pool: dict, check: dict | None = None) -> dict:
    """把体检评级挂到 pool 的每个库上，前端只认 check 一个口径。

    check 可传入已算好的 check_pool() 结果，省掉一次全池体检（每次体检要读一遍所有 MD）。
    """
    r = check or check_pool(pool['root'])
    by = {l['name']: l for l in r['libraries']}
    for lib in pool['libraries']:
        c = by.get(lib['name'], {})
        lib['grade'] = c.get('grade', '待整改')
        lib['score'] = c.get('score', 0)
        lib['issues'] = c.get('issues', [])
    pool['check'] = {'avg_score': r['avg_score'], 'grades': r['grades'],
                     'need_fix': r['need_fix'], 'checked_at': r['checked_at']}
    return pool
