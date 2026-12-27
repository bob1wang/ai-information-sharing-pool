# -*- coding: utf-8 -*-
"""静态站导出：把池渲染成可直接双击打开的只读站点（U 盘 / 内网共享 / 发给别人）。

注意：静态模式下所有数据写成 .js（window.XXX = ...），而不是 .json，
因为浏览器在 file:// 下禁止 fetch 本地文件（CORS）。用 <script> 加载则不受限制。
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from . import md2html
from .check import annotate_pool, check_pool
from .scan import extract_timeline, extract_todos, read_text, scan_pool

HERE = Path(__file__).resolve().parent
WEB = HERE.parent / 'web'


def _js(path: Path, var: str, obj) -> None:
    path.write_text(f'window.{var}={json.dumps(obj, ensure_ascii=False)};', encoding='utf-8')


def export_site(root: str | Path, out: str | Path) -> dict:
    root = Path(root)
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    (out / 'static').mkdir(parents=True)
    (out / 'data' / 'doc').mkdir(parents=True)

    shutil.copy2(WEB / 'index.html', out / 'index.html')
    for f in ('app.js', 'style.css', 'logo.svg'):
        shutil.copy2(WEB / f, out / 'static' / f)

    chk = check_pool(root)
    pool = annotate_pool(scan_pool(root), chk)
    docs_index = []
    n = 0
    for lib in pool['libraries']:
        for sec in lib['sections']:
            for d in sec['docs']:
                n += 1
                doc_id = f'{n:04d}'
                d['docId'] = doc_id
                p = root / d['path']
                txt = read_text(p)
                base = p.parent.relative_to(root).as_posix()
                base = '' if base == '.' else base
                _js(out / 'data' / 'doc' / f'{doc_id}.js', '__DOC__', {
                    'path': d['path'], 'title': d['title'],
                    'html': md2html.render(txt, base),
                    'outline': md2html.outline(txt),
                    'mtime': d['mtime'], 'bytes': d['bytes'],
                })
                docs_index.append({'id': doc_id, 'p': d['path'], 'lib': lib['name'],
                                   't': d['title'], 'd': ' '.join(txt.split())[:260]})
    for rf in pool.get('root_files', []):
        n += 1
        doc_id = f'{n:04d}'
        p = root / rf['path']
        txt = read_text(p)
        _js(out / 'data' / 'doc' / f'{doc_id}.js', '__DOC__', {
            'path': rf['path'], 'title': rf['title'], 'html': md2html.render(txt, ''),
            'outline': md2html.outline(txt), 'mtime': '', 'bytes': p.stat().st_size,
        })
        docs_index.append({'id': doc_id, 'p': rf['path'], 'lib': '根目录',
                           't': rf['title'], 'd': ' '.join(txt.split())[:260]})

    _js(out / 'data' / 'pool.js', 'POOL', pool)
    _js(out / 'data' / 'index.js', 'INDEX', docs_index)
    _js(out / 'data' / 'check.js', 'CHECK', chk)
    _js(out / 'data' / 'timeline.js', 'TIMELINE', extract_timeline(root)[:200])
    _js(out / 'data' / 'todos.js', 'TODOS', extract_todos(root))
    _js(out / 'data' / 'meta.js', 'META', {
        'builtAt': time.strftime('%Y-%m-%d %H:%M:%S'), 'pool': pool['name'], 'docs': len(docs_index)})

    return {'out': str(out), 'docs': len(docs_index),
            'mb': round(sum(f.stat().st_size for f in out.rglob('*') if f.is_file()) / 1048576, 2)}
