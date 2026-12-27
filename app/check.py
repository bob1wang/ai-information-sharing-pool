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
META_KEYS = ['同步目标', '标注规则', '编造禁令', '入口']
SKIP = {'.git', 'node_modules', '__pycache__', '_db'}


def check_library(lib: Path) -> dict:
    dirs = [p.name for p in lib.iterdir() if p.is_dir() and p.name not in SKIP]
    hits = [d for d in STD_DIRS if d in dirs]
    idx_dirs = [d for d in dirs if d.startswith('00')]
    idx_files = []
    if idx_dirs:
        idx_files = [p.name for p in (lib / idx_dirs[0]).iterdir() if p.is_file()]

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
    if readme.exists():
        head = '\n'.join(read_text(readme).splitlines()[:20])
        meta_hit = sum(1 for k in META_KEYS if k in head)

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
        '' if idx_dirs else '缺 00 索引目录',
        '' if not missing else '缺必备文件 ' + '/'.join(missing),
        '' if meta_hit == 4 else f'元信息头缺 {4 - meta_hit} 项',
        '' if sxx_ratio > 0.5 else f'溯源覆盖偏低 {round(sxx_ratio*100)}%',
        '' if dev else '无 00-0 偏差声明',
        '' if empty == 0 else f'{empty} 个空目录',
    ] if x]
    if grade == '合规':  # 已合规的库不再提示偏差声明
        issues = [x for x in issues if '偏差声明' not in x]

    return {
        'name': lib.name,
        'docs': len(md),
        'skeleton': f'{len(hits)}/11',
        'skeleton_hits': len(hits),
        'index_dir': idx_dirs[0] if idx_dirs else '',
        'required': '齐' if not missing and not old else ('缺 ' + '/'.join(missing) if missing else '旧命名 ' + '/'.join(old)),
        'required_missing': missing,
        'required_old': old,
        'meta': f'{meta_hit}/4',
        'sxx': f'{round(sxx_ratio * 100)}% ({sxx}/{len(content)})',
        'sxx_ratio': round(sxx_ratio, 3),
        'dev': '有' if dev else '无',
        'empty_dirs': empty,
        'grade': grade,
        'score': round(score),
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
