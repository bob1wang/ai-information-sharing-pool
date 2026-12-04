# -*- coding: utf-8 -*-
"""共享池扫描器：把「目录 + Markdown」翻译成结构化数据。

只读，不修改池内任何文件。
"""
from __future__ import annotations

import os
import re
import sqlite3
import time
from pathlib import Path

SKIP_DIRS = {'.git', 'node_modules', '__pycache__', '_db', '.venv'}
TEXT_EXT = {'.md', '.txt', '.csv', '.json', '.sql', '.py', '.ps1', '.bat', '.html', '.yml', '.yaml'}

# 00–12 编号语义（与《信息库结构规范》v1.0 一致）
SECTION_LABELS = {
    '00': '索引与导读',
    '01': '整体架构',
    '02': '模块关系',
    '03': '实施过程',
    '04': '关键决策',
    '05': '问题与踩坑',
    '06': '解决方案',
    '07': '优化调整',
    '08': '效果与验证',
    '09': '运维SOP',
    '10': '原始资料',
    '11': '项目成果',
    '12': '扩展区',
}

MECH_DIR = '_AI助手信息'
RE_SECTION = re.compile(r'^(\d{2})[_\-\s]?(.*)$')
RE_FILE_SEQ = re.compile(r'^(\d{2})[_\-(]?(\d{1,2})?[_\-\s]*(.*)$')


def section_label(no: str, raw: str) -> str:
    """目录名 → 语义标签；与名称不一致时并列显示，避免误导。"""
    base = SECTION_LABELS.get(no)
    name = re.sub(r'^(\d{2})[_\-\s]?', '', raw).strip(' _-')
    if base and name and name != base and no not in ('12',):
        # 例如 portal 的 09-追溯与缺口（标准是运维SOP）→ 显示「运维SOP（实为：追溯与缺口）」
        if base not in name:
            return f'{base}（本库：{name}）'
    return name or base or raw


def read_text(p: Path) -> str:
    try:
        return p.read_text(encoding='utf-8', errors='replace')
    except Exception:
        return ''


def first_heading(text: str, fallback: str) -> str:
    for line in text.splitlines():
        s = line.strip()
        if s.startswith('# '):
            return s[2:].strip()
    return fallback


def parse_meta_header(text: str) -> dict:
    """从 README 前 30 行抓元信息头。"""
    meta = {'version': '', 'last_check': '', 'compliance': '', 'target': ''}
    head = '\n'.join(text.splitlines()[:30])
    for key, field in (('版本', 'version'), ('最后核对', 'last_check'), ('结构合规', 'compliance'), ('同步目标', 'target')):
        m = re.search(rf'{key}\*\*[：:]\s*([^｜|\n]+)', head)
        if m:
            meta[field] = m.group(1).strip(' *')
    m = re.search(r'\*\*版本\*\*[：:]\s*(v[\d.]+)', head)
    if m:
        meta['version'] = m.group(1)
    return meta


def intro_of(text: str) -> str:
    """取正文第一段（跳过标题、引用块、分隔线）。"""
    lines = text.splitlines()
    started = False
    buf = []
    for line in lines:
        s = line.strip()
        if s.startswith('## '):
            started = True
            continue
        if not started:
            continue
        if not s or s.startswith('>') or s.startswith('---') or s.startswith('#') or s.startswith('|'):
            if buf:
                break
            continue
        buf.append(s)
        if len(''.join(buf)) > 160:
            break
    txt = re.sub(r'<[^>]+>|\[([^\]]+)\]\([^)]+\)|\*\*|【自拟】|【实测】', r'\1', ''.join(buf))
    return txt[:220]


def count_sxx(text: str) -> int:
    return len(set(re.findall(r'\[S\d{1,3}\]', text)))


def _db_counts(lib_dir: Path) -> dict:
    """读 `_db/<库名>.db` 的条目数（只读）。前端靠它区分「有文档」和「有可检索的索引」。"""
    out = {'fact': 0, 'metric': 0, 'todo': 0, 'alias': 0, 'ready': False}
    p = lib_dir / '_db' / f'{lib_dir.name}.db'
    if not p.is_file():
        return out
    out['ready'] = True
    try:
        c = sqlite3.connect(f'file:{p.as_posix()}?mode=ro', uri=True)
        for k in ('fact', 'metric', 'todo', 'alias'):
            try:
                out[k] = c.execute(f'SELECT COUNT(*) FROM {k} WHERE lib=?',
                                   (lib_dir.name,)).fetchone()[0]
            except sqlite3.Error:
                out[k] = 0
        c.close()
    except sqlite3.Error:
        pass
    return out


def scan_library(lib_dir: Path, root: Path) -> dict:
    docs = []
    total_bytes = 0
    for p in lib_dir.rglob('*'):
        if not p.is_file():
            continue
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        total_bytes += p.stat().st_size
        if p.suffix.lower() == '.md':
            rel = p.relative_to(root).as_posix()
            txt = read_text(p)
            docs.append({
                'path': rel,
                'name': p.name,
                'dir': p.parent.relative_to(root).as_posix(),
                'title': first_heading(txt, p.stem),
                'bytes': p.stat().st_size,
                'mtime': time.strftime('%Y-%m-%d %H:%M', time.localtime(p.stat().st_mtime)),
                'sxx': count_sxx(txt),
            })

    # 分区
    sections = []
    root_docs = []
    dirs = {}
    for p in sorted(lib_dir.iterdir()):
        if p.is_dir() and p.name not in SKIP_DIRS:
            m = RE_SECTION.match(p.name)
            no = m.group(1) if m else ''
            label = section_label(no, p.name) if no else p.name
            dirs[p.name] = {'no': no, 'label': label, 'dir': p.relative_to(root).as_posix(), 'docs': []}
    for d in docs:
        parts = d['dir'].split('/')
        key = parts[1] if len(parts) > 1 else ''
        if key in dirs:
            dirs[key]['docs'].append(d)
        elif d['dir'] == lib_dir.relative_to(root).as_posix():
            root_docs.append(d)
    for name in dirs:
        sec = dirs[name]
        sec['docs'].sort(key=lambda x: x['name'])
        if sec['docs']:
            sections.append(sec)
    sections.sort(key=lambda s: (s['no'] or '99', s['label']))
    if root_docs:
        sections.append({'no': '', 'label': '库根（未入目录）', 'dir': lib_dir.relative_to(root).as_posix(), 'docs': sorted(root_docs, key=lambda x: x['name'])})

    readme = lib_dir / 'README.md'
    rtext = read_text(readme) if readme.exists() else ''
    meta = parse_meta_header(rtext) if rtext else {}

    return {
        'name': lib_dir.name,
        'path': lib_dir.relative_to(root).as_posix(),
        'doc_count': len(docs),
        'bytes': total_bytes,
        'meta': meta,
        'intro': intro_of(rtext) if rtext else '',
        'readme': readme.relative_to(root).as_posix() if readme.exists() else '',
        'sections': sections,
        'sxx_docs': sum(1 for d in docs if d['sxx']),
        'db': _db_counts(lib_dir),
    }


def _pool_name(root: Path) -> str:
    """池显示名：优先 _AI助手信息/pool.json 里的 name，否则用目录名。"""
    for rel in ('_AI助手信息/pool.json', 'pool.json'):
        p = root / rel
        if p.is_file():
            try:
                import json as _json
                n = _json.loads(p.read_text(encoding='utf-8')).get('name', '').strip()
                if n:
                    return n
            except Exception:
                pass
    return root.name


def scan_pool(root: str | Path) -> dict:
    root = Path(root)
    libs = []
    mech = None
    root_files = []
    for p in sorted(root.iterdir()):
        if p.name in SKIP_DIRS:
            continue
        if p.is_dir():
            if p.name.startswith('_') or p.name.startswith('.'):
                if p.name == MECH_DIR:
                    mech = {'name': p.name, 'path': p.name, 'docs': []}
                    for f in sorted(p.rglob('*.md')):
                        if any(part in SKIP_DIRS for part in f.parts):
                            continue
                        mech['docs'].append({
                            'path': f.relative_to(root).as_posix(),
                            'name': f.name,
                            'title': first_heading(read_text(f), f.stem),
                        })
                continue
            libs.append(scan_library(p, root))
        elif p.suffix.lower() == '.md':
            root_files.append({'name': p.name, 'path': p.name, 'title': first_heading(read_text(p), p.stem)})

    docs_total = sum(l['doc_count'] for l in libs)
    bytes_total = sum(l['bytes'] for l in libs) + sum(p.stat().st_size for p in root.glob('*.md'))
    return {
        'root': str(root),
        'name': _pool_name(root),
        'scanned_at': time.strftime('%Y-%m-%d %H:%M:%S'),
        'totals': {'libs': len(libs), 'docs': docs_total, 'bytes': bytes_total,
                   'mb': round(bytes_total / 1048576, 2)},
        'libraries': libs,
        'root_files': root_files,
        'mechanism': mech,
    }


# ---------- 结构化抽取：待补充 / 决策 / 时间线 ----------

RE_TODO_ROW = re.compile(r'^\|\s*`?(A\d{2})`?\s*\|(.+)$')
RE_DEC_ROW = re.compile(r'^\|\s*`?([CDG]\d{2,3})`?\s*\|(.+)$')
RE_DATE_NAME = re.compile(r'(20\d{6})')
RE_TIME_ENTRY = re.compile(r'^##\s*(\d{1,2}:\d{2})\s*[·・]\s*(.+)$')


def split_row(line: str) -> list[str]:
    cells = [c.strip() for c in line.strip().strip('|').split('|')]
    return cells


def extract_todos(root: Path) -> list[dict]:
    out = []
    for lib in sorted(root.iterdir()):
        if not lib.is_dir() or lib.name.startswith(('_', '.')):
            continue
        for f in lib.rglob('*00-*待补充*'):
            if not f.is_file():
                continue
            for line in read_text(f).splitlines():
                m = RE_TODO_ROW.match(line.strip())
                if not m:
                    continue
                cells = split_row(line)
                if len(cells) < 3:
                    continue
                out.append({'lib': lib.name, 'code': cells[0].strip('`'),
                            'item': cells[1], 'status': cells[-1],
                            'path': f.relative_to(root).as_posix()})
    return out


def extract_decisions(root: Path) -> list[dict]:
    out = []
    for lib in sorted(root.iterdir()):
        if not lib.is_dir() or lib.name.startswith(('_', '.')):
            continue
        for f in lib.rglob('*04-*决策*'):
            if not f.is_file():
                continue
            for line in read_text(f).splitlines():
                m = RE_DEC_ROW.match(line.strip())
                if not m:
                    continue
                cells = split_row(line)
                if len(cells) < 3:
                    continue
                out.append({'lib': lib.name, 'code': cells[0].strip('`'),
                            'topic': cells[1], 'summary': cells[2] if len(cells) > 2 else '',
                            'path': f.relative_to(root).as_posix()})
    return out


def extract_timeline(root: Path) -> list[dict]:
    events = []
    # 1) 03 批次文件名里的日期
    for lib in sorted(root.iterdir()):
        if not lib.is_dir() or lib.name.startswith(('_', '.')):
            continue
        for f in lib.rglob('*'):
            if not f.is_file() or f.suffix.lower() != '.md':
                continue
            if not re.search(r'[\\/]0?3[_\-\s]|\\03_', str(f)):
                continue
            m = RE_DATE_NAME.search(f.name)
            if not m:
                continue
            d = m.group(1)
            events.append({'date': f'{d[:4]}-{d[4:6]}-{d[6:]}', 'time': '', 'kind': '批次',
                           'lib': lib.name, 'title': f.stem.split('_')[-1] if '_' in f.stem else f.stem,
                           'path': f.relative_to(root).as_posix()})
    # 2) 工作留痕
    memo = root / MECH_DIR / '工作留痕'
    if memo.is_dir():
        for f in sorted(memo.glob('20??-??-??.md')):
            date = f.stem
            cur = ''
            for line in read_text(f).splitlines():
                m = RE_TIME_ENTRY.match(line.strip())
                if m:
                    cur = f'{m.group(1)} {m.group(2)}'
                    hhmm = m.group(1).zfill(5)
                    events.append({'date': date, 'time': hhmm, 'kind': '留痕', 'lib': '机制区',
                                   'title': cur, 'path': f.relative_to(root).as_posix()})
    # 3) 成果
    for lib in sorted(root.iterdir()):
        if not lib.is_dir() or lib.name.startswith(('_', '.')):
            continue
        for f in lib.rglob('*'):
            if not f.is_file() or f.suffix.lower() != '.md':
                continue
            if not re.search(r'[\\/]11[_\-\s]', str(f)):
                continue
            st = f.stat()
            events.append({'date': time.strftime('%Y-%m-%d', time.localtime(st.st_mtime)),
                           'time': time.strftime('%H:%M', time.localtime(st.st_mtime)),
                           'kind': '成果', 'lib': lib.name,
                           'title': first_heading(read_text(f), f.stem),
                           'path': f.relative_to(root).as_posix()})
    # 同一天内按时间倒序（最新在最上）；无具体时间的（批次）排在当天末尾
    events.sort(key=lambda e: (e['date'], e.get('time', ''), e['kind']), reverse=True)
    return events
