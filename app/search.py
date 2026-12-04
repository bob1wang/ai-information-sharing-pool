# -*- coding: utf-8 -*-
"""检索：SQLite FTS5 + 中文 bigram 预切。索引可随时删掉重建。"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from pathlib import Path

from .scan import read_text

CJK = re.compile(r'[\u4e00-\u9fff]+')
WORD = re.compile(r'[A-Za-z0-9_]+')
SKIP = {'.git', 'node_modules', '__pycache__', '_db', '.venv'}


def tokens(text: str) -> str:
    """中文切 bigram，英文/数字保留整词；结果以空格分隔。"""
    out = []
    for run in CJK.findall(text):
        if len(run) == 1:
            out.append(run)
        else:
            out.extend(run[i:i + 2] for i in range(len(run) - 1))
    out.extend(w.lower() for w in WORD.findall(text))
    return ' '.join(out)


class Searcher:
    def __init__(self, root: str | Path, db_path: str | Path):
        self.root = Path(root)
        self.db_path = Path(db_path)
        self.lock = threading.Lock()
        self.fts_ok = True
        self.docs = {}
        self.built_at = None

    def build(self) -> dict:
        t0 = time.time()
        bodies, metas = [], []
        for p in self.root.rglob('*.md'):
            if any(x in SKIP for x in p.parts):
                continue
            rel = p.relative_to(self.root).as_posix()
            txt = read_text(p)
            lib = rel.split('/')[0] if '/' in rel else '根目录'
            title = next((l[2:].strip() for l in txt.splitlines() if l.startswith('# ')), p.stem)
            bodies.append((rel, lib, title, txt))
        self.docs = {b[0]: b for b in bodies}

        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if self.db_path.exists():
            self.db_path.unlink()
        con = sqlite3.connect(str(self.db_path))
        try:
            con.execute('CREATE VIRTUAL TABLE fts USING fts5(path UNINDEXED, lib UNINDEXED, title, toks)')
        except sqlite3.OperationalError:
            self.fts_ok = False
            con.execute('CREATE TABLE fts (path TEXT, lib TEXT, title TEXT, toks TEXT)')
        rows = [(rel, lib, title, tokens(title + '\n' + txt)) for rel, lib, title, txt in bodies]
        con.executemany('INSERT INTO fts (path, lib, title, toks) VALUES (?,?,?,?)', rows)
        con.commit()
        con.close()
        self.built_at = time.strftime('%Y-%m-%d %H:%M:%S')
        return {'docs': len(rows), 'seconds': round(time.time() - t0, 2), 'fts': self.fts_ok}

    def _snippet(self, path: str, query: str) -> str:
        txt = self.docs.get(path, ('', '', '', ''))[3]
        flat = re.sub(r'\s+', ' ', txt)
        key = query.strip()
        pos = flat.find(key)
        if pos < 0 and len(key) > 2:
            pos = flat.find(key[:2])
        if pos < 0:
            return flat[:120]
        s = max(0, pos - 50)
        return ('…' if s else '') + flat[s:pos + 110] + '…'

    def search(self, q: str, lib: str = '', limit: int = 30) -> list[dict]:
        q = (q or '').strip()
        if not q:
            return []
        con = sqlite3.connect(str(self.db_path))
        con.row_factory = sqlite3.Row
        res = []
        try:
            if self.fts_ok and len(tokens(q).split()) >= 1:
                tk = tokens(q).split()
                expr = ' AND '.join('"' + t.replace('"', '') + '"' for t in tk[:8])
                sql = 'SELECT path, lib, title, bm25(fts) AS r FROM fts WHERE fts MATCH ?'
                args = [expr]
                if lib:
                    sql += ' AND lib = ?'
                    args.append(lib)
                sql += ' ORDER BY r LIMIT ?'
                args.append(limit)
                res = [dict(r) for r in con.execute(sql, args)]
        except sqlite3.OperationalError:
            res = []
        if not res:
            like = f'%{q}%'
            sql = 'SELECT path, lib, title FROM fts WHERE (title LIKE ? OR toks LIKE ?)'
            args = [like, like]
            if lib:
                sql += ' AND lib = ?'
                args.append(lib)
            sql += ' LIMIT ?'
            args.append(limit)
            res = [dict(r) for r in con.execute(sql, args)]
        con.close()
        for r in res:
            r['snippet'] = self._snippet(r['path'], q)
        return res
