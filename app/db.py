# -*- coding: utf-8 -*-
"""每库微型数据库（`<库>\\_db\\<库名>.db`）——MD 的切片索引 + 流水。

设计口径（与《信息回写标准》v1.1 一致，改这里必须同批改标准）：
  1. MD 是正文，DB 只是"可从正文逐字摘出来的原子条目"的投影；
  2. 任何写入都必须带 --from（出处文件）与逐字命中校验，抄错一个标点就写不进去；
  3. 同一 (topic, statement) 只允许一条「有效」，重复验证走 evidence_count +1，不新增行；
  4. 零第三方依赖，只吃标准库 sqlite3。

对外只用三件事：init（建库）、add（闸门 + 写入）、check（D/G 核查）。
不允许 AI 直接用 sqlite3 连库写（标准 N-07），所有写入都经过 add 的校验。
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sqlite3
import time
from pathlib import Path

SCHEMA_VERSION = '1.2'
CLAIM_TYPES = ('事实', '判断', '预测', '直觉')
TRUST_TIERS = ('T1', 'T2', 'T3')
CONTRADICTION_KINDS = ('真矛盾', '时间性取代', '时间性回退', '否定伪影', '待判')
SKIP_DIRS = {'_db', '.git', 'node_modules', '__pycache__'}
MAX_STATEMENT = 200

DDL = '''
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS _meta (
  key   TEXT PRIMARY KEY,
  value TEXT
);

CREATE TABLE IF NOT EXISTS fact (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  lib            TEXT NOT NULL,
  topic          TEXT NOT NULL,
  statement      TEXT NOT NULL,
  claim_type     TEXT NOT NULL,
  trust_tier     TEXT NOT NULL DEFAULT 'T2',
  holder         TEXT DEFAULT '',
  source_path    TEXT NOT NULL,
  anchor         TEXT DEFAULT '',
  evidence_count INTEGER NOT NULL DEFAULT 1,
  quotes         TEXT NOT NULL DEFAULT '[]',
  target_date    TEXT DEFAULT '',
  confidence     TEXT DEFAULT '',
  status         TEXT NOT NULL DEFAULT '有效',
  superseded_by  INTEGER DEFAULT NULL,
  supersede_note TEXT DEFAULT '',
  match_mode     TEXT DEFAULT 'exact',
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL,
  actor          TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS metric (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  lib           TEXT NOT NULL,
  topic         TEXT NOT NULL,
  name          TEXT NOT NULL,
  value         REAL DEFAULT NULL,
  unit          TEXT DEFAULT '',
  method        TEXT DEFAULT '',
  statement     TEXT NOT NULL,
  source_path   TEXT NOT NULL,
  anchor        TEXT DEFAULT '',
  measured_at   TEXT DEFAULT '',
  match_mode    TEXT DEFAULT 'exact',
  status        TEXT DEFAULT '有效',
  superseded_by INTEGER DEFAULT NULL,
  supersede_note TEXT DEFAULT '',
  created_at    TEXT NOT NULL,
  actor         TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS todo (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  lib         TEXT NOT NULL,
  code        TEXT DEFAULT '',
  statement   TEXT NOT NULL,
  priority    TEXT DEFAULT 'B',
  status      TEXT DEFAULT '待办',
  owner       TEXT DEFAULT '',
  due         TEXT DEFAULT '',
  source_path TEXT NOT NULL,
  anchor      TEXT DEFAULT '',
  match_mode  TEXT DEFAULT 'exact',
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL,
  actor       TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS event (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  lib           TEXT NOT NULL,
  kind          TEXT NOT NULL,
  summary       TEXT NOT NULL,
  detail        TEXT DEFAULT '',
  source_path   TEXT DEFAULT '',
  evidence_path TEXT DEFAULT '',
  created_at    TEXT NOT NULL,
  day           TEXT NOT NULL,
  actor         TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS artifact (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  lib         TEXT NOT NULL,
  name        TEXT NOT NULL,
  path        TEXT DEFAULT '',
  sha256      TEXT DEFAULT '',
  bytes       INTEGER DEFAULT NULL,
  note        TEXT DEFAULT '',
  source_path TEXT DEFAULT '',
  created_at  TEXT NOT NULL,
  actor       TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS contradiction (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  lib         TEXT NOT NULL,
  topic       TEXT NOT NULL,
  left_fact   INTEGER NOT NULL,
  right_fact  INTEGER NOT NULL,
  kind        TEXT NOT NULL DEFAULT '待判',
  severity    TEXT NOT NULL DEFAULT '中',
  status      TEXT NOT NULL DEFAULT '待裁决',
  arbiter     TEXT DEFAULT '',
  note        TEXT DEFAULT '',
  source_path TEXT DEFAULT '',
  created_at  TEXT NOT NULL,
  resolved_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS doc_index (
  lib        TEXT NOT NULL,
  relpath    TEXT NOT NULL,
  title      TEXT DEFAULT '',
  bytes      INTEGER DEFAULT NULL,
  mtime      TEXT DEFAULT '',
  sha256     TEXT DEFAULT '',
  indexed_at TEXT NOT NULL,
  PRIMARY KEY (lib, relpath)
);

-- 关联图：节点与边（P1 只建表，先只写显式语义边；实体抽取留到攒够 200 条 fact 之后）
CREATE TABLE IF NOT EXISTS entity (
  id         TEXT PRIMARY KEY,
  lib        TEXT NOT NULL,
  kind       TEXT DEFAULT '',
  name       TEXT NOT NULL,
  alias      TEXT DEFAULT '[]',
  note       TEXT DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS edge (
  src_type TEXT NOT NULL,
  src_id   TEXT NOT NULL,
  rel      TEXT NOT NULL,
  dst_type TEXT NOT NULL,
  dst_id   TEXT NOT NULL,
  weight   REAL DEFAULT 1,
  evidence TEXT DEFAULT '',
  created_at TEXT NOT NULL,
  PRIMARY KEY (src_type, src_id, rel, dst_type, dst_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_fact_live ON fact(topic, statement) WHERE status = '有效';
-- 口语 → 库内词：解决"问法不一样就查不到"
CREATE TABLE IF NOT EXISTS alias (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  lib        TEXT NOT NULL,
  spoken     TEXT NOT NULL,
  canon      TEXT NOT NULL,
  note       TEXT DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE(lib, spoken, canon)
);

-- 问题 → 结论：同一问题第二次问，直接复用上次结论，再核对原文
CREATE TABLE IF NOT EXISTS qa_log (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  lib      TEXT NOT NULL,
  q        TEXT NOT NULL,
  fact_ids TEXT DEFAULT '[]',
  digest   TEXT DEFAULT '',
  layer    TEXT DEFAULT '',
  asked_at TEXT NOT NULL,
  actor    TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS ix_alias_spoken ON alias(lib, spoken);
CREATE INDEX IF NOT EXISTS ix_qa_q ON qa_log(lib, q);
CREATE INDEX IF NOT EXISTS ix_fact_topic ON fact(topic, status);
CREATE INDEX IF NOT EXISTS ix_fact_src ON fact(source_path);
CREATE INDEX IF NOT EXISTS ix_metric_topic ON metric(topic);
CREATE INDEX IF NOT EXISTS ix_todo_status ON todo(status);
CREATE INDEX IF NOT EXISTS ix_event_day ON event(day, lib);
CREATE INDEX IF NOT EXISTS ix_edge_src ON edge(src_type, src_id);
CREATE INDEX IF NOT EXISTS ix_edge_dst ON edge(dst_type, dst_id);
'''

CRED_PAT = re.compile(
    r'(password|passwd|pwd|secret|api[_-]?key|access[_-]?key|token)\s*[:=]\s*\S{6,}'
    r'|AKIA[0-9A-Z]{16}'
    r'|sk-[A-Za-z0-9]{16,}'
    r'|BEGIN [A-Z ]*PRIVATE KEY'
    r'|(mysql|postgres|postgresql|mssql|sqlserver|redis|mongodb)://[^\s:]+:[^\s@]+@'
    r'|Bearer\s+[A-Za-z0-9._-]{20,}',
    re.I)


# ---------------------------------------------------------------- 基础
def _utf8_stdout():
    for s in (os.sys.stdout, os.sys.stderr):
        try:
            s.reconfigure(encoding='utf-8', errors='replace')
        except Exception:  # noqa: BLE001
            pass


def lib_path(pool, lib: str) -> Path:
    p = Path(pool).expanduser().resolve() / lib
    if not p.is_dir():
        raise SystemExit(f'✗ 找不到项目库目录：{p}')
    return p


def db_file(pool, lib: str) -> Path:
    return lib_path(pool, lib) / '_db' / f'{lib}.db'


def connect(pool, lib: str, create: bool = False) -> sqlite3.Connection:
    p = lib_path(pool, lib)
    dbp = p / '_db' / f'{lib}.db'
    if not dbp.exists() and not create:
        raise SystemExit(f'✗ 该库还没有数据库：{dbp}\n  先跑：python pool.py db init "{pool}" --lib "{lib}"')
    dbp.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(dbp))
    c.row_factory = sqlite3.Row
    c.execute('PRAGMA foreign_keys = ON')
    # metric 作废机制迁移（2026-12-19）：旧库补 status/superseded_by/supersede_note
    try:
        cols = {r[1] for r in c.execute('PRAGMA table_info(metric)')}
        for col, ddl in (('status', "TEXT DEFAULT '有效'"), ('superseded_by', 'INTEGER DEFAULT NULL'),
                         ('supersede_note', "TEXT DEFAULT ''")):
            if cols and col not in cols:
                c.execute(f'ALTER TABLE metric ADD COLUMN {col} {ddl}')
        c.commit()
    except sqlite3.Error:
        pass
    return c


def norm(s: str) -> str:
    """折叠所有空白（含换行、全角空格）为单个半角空格，用于逐字比对。"""
    if not s:
        return ''
    s = s.replace('\u3000', ' ').replace('\u00a0', ' ')
    return re.sub(r'\s+', ' ', s).strip()


def strip_md(s: str) -> str:
    """去掉行内标记，仅用于"软命中"兜底判定（正文里有 **加粗**、`代码` 时）。"""
    s = re.sub(r'<[^>]{1,20}>', '', s or '')
    return re.sub(r'[`*_~]', '', s)


def find_quote(text: str, quote: str) -> str | None:
    """返回 'exact' / 'soft' / None。exact=折叠空白后逐字命中；soft=再去掉行内标记后命中。"""
    a, b = norm(text), norm(quote)
    if not b:
        return None
    if b in a:
        return 'exact'
    if strip_md(b) and strip_md(b) in strip_md(a):
        return 'soft'
    return None


def _rel_to_lib(pool, lib: str, path: Path) -> str:
    """出处相对路径：库内文件用库相对，池级文件（_AI助手信息等）用 ../ 相对。"""
    base = lib_path(pool, lib)
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        return '../' + path.relative_to(Path(pool).resolve()).as_posix()

def read_rel(pool, lib: str, rel: str) -> tuple[Path, str]:
    """把 --from 解析成库内绝对路径；同时兼容"相对池根"与"绝对路径"。"""
    rel = (rel or '').strip().replace('\\', '/').lstrip('./')
    base = lib_path(pool, lib)
    cands = [base / rel, Path(pool).resolve() / rel, Path(rel)]
    for c in cands:
        if c.is_file():
            return c, c.read_text(encoding='utf-8', errors='replace')
    raise SystemExit(f'✗ 出处文件不存在：{rel}\n  应写成相对本库的路径，如 04_关键决策/04-1_关键决策.md')


_DEFN = re.compile(r'唯一数据源|为准|一律|默认|上限|必须|禁止|不允许|只能|口径|规则|定义')
_STOP = {'的', '了', '吗', '呢', '是', '有', '在', '和', '与', '怎么', '什么', '哪些', '多少',
         '如何', '为什么', '那个', '这个', '一个', '可以', '能', '要', '还', '都', '用', '做',
         '过', '里', '上', '下', '为', '以', '对', '把', '被', '就', '也', '很', '太'}


def _now() -> str:
    return time.strftime('%Y-%m-%d %H:%M:%S')


def _today() -> str:
    return time.strftime('%Y-%m-%d')


def _meta_get(c, k, default=''):
    r = c.execute('SELECT value FROM _meta WHERE key=?', (k,)).fetchone()
    return r['value'] if r else default


def _meta_set(c, k, v):
    c.execute('INSERT INTO _meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (k, v))


# ---------------------------------------------------------------- init
def init_lib(pool, lib: str, force: bool = False) -> dict:
    p = lib_path(pool, lib)
    dbp = p / '_db' / f'{lib}.db'
    existed = dbp.exists()
    if existed and not force:
        c = connect(pool, lib)
        c.executescript(DDL)
        _meta_set(c, 'schema_version', SCHEMA_VERSION)
        c.commit()
        c.close()
        return {'lib': lib, 'db': str(dbp), 'action': 'migrate（已存在，只补新表）'}
    if existed and force:
        bak = dbp.with_suffix(f'.db.bak-{time.strftime("%Y%m%d-%H%M%S")}')
        dbp.replace(bak)
    c = connect(pool, lib, create=True)
    c.executescript(DDL)
    _meta_set(c, 'schema_version', SCHEMA_VERSION)
    _meta_set(c, 'lib', lib)
    _meta_set(c, 'created_at', _now())
    _meta_set(c, 'generator', 'pool.py db init')
    _meta_set(c, 'note', 'MD 为主，本库只存可从正文逐字摘出的原子条目；不可删除，不作缓存')
    c.commit()
    c.close()
    (p / '_db' / 'export').mkdir(exist_ok=True)
    (p / '_db' / 'README.md').write_text(_db_readme(lib), encoding='utf-8')
    return {'lib': lib, 'db': str(dbp), 'action': 'rebuilt' if existed else 'created'}


def _db_readme(lib: str) -> str:
    return f'''# `_db` 说明（{lib}）

> **这是数据，不是缓存。** 不要删；`data\\pool.db` 才是可删的索引缓存。
> **只能通过命令写**：`python pool.py db add ...`。直接连 sqlite3 写库违反《信息回写标准》N-07。

## 文件

| 文件 | 作用 |
|---|---|
| `{lib}.db` | 本库微型数据库（SQLite，零依赖） |
| `export\\*.csv` | `db export` 产出的可读副本，换机/丢库时用来核对与重建 |

## 表

| 表 | 装什么 | 谁写 |
|---|---|---|
| `fact` | 原子声称（四型 + 信任层 + 证据计数） | AI，经 `db add --table fact` |
| `metric` | 实测数值 | AI，经 `db add --table metric` |
| `todo` | 未决事项（与 00-4 行对应） | AI |
| `event` | 事件流水（每次改动至少一行） | AI |
| `artifact` | 交付物元数据 | AI |
| `contradiction` | 两条互斥声称 + 裁决状态 | AI，发现矛盾时 |
| `entity` / `edge` | 关联图节点与边 | 先空着，攒够 fact 后再填 |
| `doc_index` | 本文档的标题/大小/hash | `db index` |

## 三条铁律

1. 先写 MD，再投影 DB；`statement` 必须是 MD 里逐字存在的一句话（抄错一个标点写不进去）。
2. 同一 `(topic, statement)` 只留一条「有效」；第二次独立验证走 `--bump`，`evidence_count` +1，不新增行。
3. 交付前跑 `python pool.py db check "{lib}"`；有不合格项时**不许报完成**。
'''


# ---------------------------------------------------------------- add
def _check_common(lib, table, statement, source_path, text, quote):
    """写入前的闸门。返回 (match_mode, 警告列表)；不通过直接抛 SystemExit。"""
    if not statement:
        raise SystemExit('✗ 内容为空')
    if len(statement) > MAX_STATEMENT:
        raise SystemExit(f'✗ 太长（{len(statement)} 字 > {MAX_STATEMENT}）：DB 只存原子条目，整段正文留在 MD（N-08）')
    if CRED_PAT.search(statement) or CRED_PAT.search(quote or ''):
        raise SystemExit('✗ 疑似凭证（密码/Token/Key/连接串），一律不入库（N-04 / D7）')
    mode = find_quote(text, quote or statement)
    if not mode:
        raise SystemExit(
            '✗ 逐字命中失败（D8）——MD 里找不到这句话，所以不能投影进 DB。\n'
            f'  出处：{source_path}\n  待查：{(quote or statement)[:80]}\n'
            '  处理：先把这句话写进 MD（或从 MD 里原样复制），再重试。')
    warns = []
    if mode == 'soft':
        warns.append('软命中：正文里有行内标记（**加粗**/`代码`），已按去标记后比对通过——建议改成正文原文')
    return mode, warns


def add(pool, lib: str, table: str, **kw) -> dict:
    c = connect(pool, lib)
    now, day = _now(), _today()
    actor = kw.get('actor') or 'AI'
    topic = (kw.get('topic') or '').strip()
    anchor = (kw.get('anchor') or '').strip()
    src = (kw.get('source') or '').strip().replace('\\', '/')

    if table == 'event':
        if not kw.get('summary'):
            raise SystemExit('✗ event 需要 --summary')
        cur = c.execute(
            'INSERT INTO event(lib,kind,summary,detail,source_path,evidence_path,created_at,day,actor) '
            'VALUES(?,?,?,?,?,?,?,?,?)',
            (lib, kw.get('kind') or '变更', kw['summary'], kw.get('detail') or '',
             src, (kw.get('evidence_path') or '').strip(), now, day, actor))
        c.commit()
        rid = cur.lastrowid
        c.close()
        return {'table': 'event', 'id': rid, 'warn': []}

    statement = (kw.get('statement') or kw.get('quote') or '').strip()
    if not src:
        raise SystemExit('✗ 缺 --from（出处文件）：DB 里每一行都要能回到 MD')
    path, text = read_rel(pool, lib, src)
    rel = _rel_to_lib(pool, lib, path)
    mode, warns = _check_common(lib, table, statement, rel, text, kw.get('quote') or statement)

    if table == 'fact':
        ct = (kw.get('claim_type') or '').strip()
        st = (kw.get('status') or '').strip()
        if st and st != '有效':
            # 写口只产"有效"条目；作废必须走 supersede（留旧条 + superseded_by），
            # 否则"已推翻"的结论会带着自己的 id 出现在检索里，等于手工改写历史。
            raise SystemExit('✗ fact 只能写「有效」；要作废旧条请用 db supersede --old <id> --new <id>')
        if ct not in CLAIM_TYPES:
            raise SystemExit(f'✗ --claim-type 必须是 {" / ".join(CLAIM_TYPES)} 之一（D9）')
        if not topic:
            raise SystemExit('✗ fact 需要 --topic（同一主题才排得出矛盾与关联）')
        trust = (kw.get('trust') or 'T2').strip()
        if trust not in TRUST_TIERS:
            raise SystemExit('✗ --trust 必须是 T1 / T2 / T3')
        if ct == '事实' and trust == 'T3':
            raise SystemExit('✗ 自拟（T3）不得写成「事实」（G-15 / N-13）：改为 claim_type=判断，或补出处升到 T1/T2')
        if ct == '预测' and not (kw.get('target_date') or '').strip():
            raise SystemExit('✗ claim_type=预测 必须给 --target-date（否则永远挂"有效"）')
        row = c.execute('SELECT * FROM fact WHERE topic=? AND statement=? AND status="有效"',
                        (topic, statement)).fetchone()
        if row:
            if not kw.get('bump'):
                raise SystemExit(
                    f'✗ 已存在同一结论（fact#{row["id"]}，{row["source_path"]}）。\n'
                    '  若是第二次独立验证，用 --bump 追加证据（evidence_count+1，不新增行，W-13）；'
                    '  若是改了口径，先 --supersede 宣告旧条已推翻（W-07）。')
            quotes = json.loads(row['quotes'] or '[]')
            quotes.append({'quote': kw.get('quote') or statement, 'source': rel, 'at': now})
            c.execute('UPDATE fact SET evidence_count=evidence_count+1, quotes=?, updated_at=? WHERE id=?',
                      (json.dumps(quotes, ensure_ascii=False), now, row['id']))
            c.commit()
            c.close()
            return {'table': 'fact', 'id': row['id'], 'action': 'bump',
                    'evidence_count': row['evidence_count'] + 1, 'warn': warns}
        quotes = json.dumps([{'quote': kw.get('quote') or statement, 'source': rel, 'at': now}],
                            ensure_ascii=False)
        cur = c.execute(
            'INSERT INTO fact(lib,topic,statement,claim_type,trust_tier,holder,source_path,anchor,'
            'evidence_count,quotes,target_date,confidence,status,match_mode,created_at,updated_at,actor) '
            'VALUES(?,?,?,?,?,?,?,?,1,?,?,?,"有效",?,?,?,?)',
            (lib, topic, statement, ct, trust, kw.get('holder') or '', rel, anchor, quotes,
             (kw.get('target_date') or '').strip(), kw.get('confidence') or '', mode, now, now, actor))
        c.commit()
        rid = cur.lastrowid
        c.close()
        return {'table': 'fact', 'id': rid, 'action': 'insert', 'warn': warns}

    if table == 'metric':
        if not topic:
            raise SystemExit('✗ metric 需要 --topic')
        if not (kw.get('method') or '').strip():
            raise SystemExit('✗ metric 必须写 --method（怎么测的），否则数字没有意义（W-04）')
        cur = c.execute(
            'INSERT INTO metric(lib,topic,name,value,unit,method,statement,source_path,anchor,'
            'measured_at,match_mode,created_at,actor) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (lib, topic, kw.get('name') or topic, kw.get('value'), kw.get('unit') or '',
             kw['method'], statement, rel, anchor, kw.get('measured_at') or day, mode, now, actor))
        c.commit()
        rid = cur.lastrowid
        c.close()
        return {'table': 'metric', 'id': rid, 'warn': warns}

    if table == 'todo':
        code = (kw.get('code') or '').strip()
        if code:
            row = c.execute('SELECT * FROM todo WHERE lib=? AND code=? AND status NOT IN ("已完成","已取消")',
                            (lib, code)).fetchone()
            if row and not kw.get('force'):
                raise SystemExit(f'✗ 已存在同一编号的未结待办（todo#{row["id"]}：{row["statement"][:40]}）')
        cur = c.execute(
            'INSERT INTO todo(lib,code,statement,priority,status,owner,due,source_path,anchor,'
            'match_mode,created_at,updated_at,actor) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (lib, code, statement, kw.get('priority') or 'B', kw.get('status') or '待办',
             kw.get('owner') or '', kw.get('due') or '', rel, anchor, mode, now, now, actor))
        c.commit()
        rid = cur.lastrowid
        c.close()
        return {'table': 'todo', 'id': rid, 'warn': warns}

    if table == 'artifact':
        ap = (kw.get('path') or '').strip()
        sha = ''
        if ap:
            fp = Path(ap)
            if not fp.is_absolute():
                fp = lib_path(pool, lib) / ap
            if fp.is_file():
                sha = hashlib.sha256(fp.read_bytes()).hexdigest()[:16]
            else:
                warns.append(f'交付物路径不存在（D1）：{ap}')
        cur = c.execute(
            'INSERT INTO artifact(lib,name,path,sha256,bytes,note,source_path,created_at,actor) '
            'VALUES(?,?,?,?,?,?,?,?,?)',
            (lib, kw.get('name') or Path(ap).name or statement[:40], ap, sha,
             fp.stat().st_size if ap and fp.is_file() else None,
             kw.get('note') or statement[:120], rel, now, actor))
        c.commit()
        rid = cur.lastrowid
        c.close()
        return {'table': 'artifact', 'id': rid, 'warn': warns}

    if table == 'contradiction':
        lf, rf = kw.get('left'), kw.get('right')
        for x in (lf, rf):
            if not c.execute('SELECT 1 FROM fact WHERE id=?', (x,)).fetchone():
                raise SystemExit(f'✗ contradiction 引用的事实不存在：fact#{x}')
        kind = (kw.get('kind') or '待判')
        if kind not in CONTRADICTION_KINDS:
            raise SystemExit(f'✗ --kind 必须是 {" / ".join(CONTRADICTION_KINDS)} 之一')
        if not topic:
            raise SystemExit('✗ contradiction 需要 --topic')
        cur = c.execute(
            'INSERT INTO contradiction(lib,topic,left_fact,right_fact,kind,severity,status,arbiter,'
            'note,source_path,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
            (lib, topic, lf, rf, kind, kw.get('severity') or '中', kw.get('status') or '待裁决',
             kw.get('arbiter') or '', kw.get('note') or '', rel, now))
        c.commit()
        rid = cur.lastrowid
        c.close()
        return {'table': 'contradiction', 'id': rid, 'warn': warns}

    c.close()
    raise SystemExit(f'✗ 不认识的表：{table}（可选 fact / metric / todo / event / artifact / contradiction）')


def retopic(pool, lib: str, fid: int, topic: str) -> dict:
    """改主题词（只动分类，不动正文）。用于种子数据惯用词选错——这属于维护，不是改结论。"""
    if not topic.strip():
        raise SystemExit('✗ --topic 不能为空')
    c = connect(pool, lib)
    row = c.execute('SELECT * FROM fact WHERE id=?', (fid,)).fetchone()
    if not row:
        raise SystemExit(f'✗ fact#{fid} 不存在')
    dup = c.execute('SELECT id FROM fact WHERE topic=? AND statement=? AND status="有效" AND id<>?',
                    (topic, row['statement'], fid)).fetchone()
    if dup:
        raise SystemExit(f'✗ 目标主题下已有同一句话（fact#{dup["id"]}），改主题会撞唯一约束')
    c.execute('UPDATE fact SET topic=?, updated_at=? WHERE id=?', (topic, _now(), fid))
    c.commit()
    c.close()
    return {'id': fid, 'from': row['topic'], 'to': topic}


def supersede(pool, lib: str, old_id: int, new_id: int, note: str = '') -> dict:

    c = connect(pool, lib)
    old = c.execute('SELECT * FROM fact WHERE id=?', (old_id,)).fetchone()
    new = c.execute('SELECT * FROM fact WHERE id=?', (new_id,)).fetchone()
    if not old or not new:
        raise SystemExit('✗ 旧条或新条不存在')
    if new['status'] != '有效':
        raise SystemExit('✗ 新条不是「有效」状态，不能作为替代目标（D2）')
    now = _now()
    c.execute('UPDATE fact SET status="已推翻", superseded_by=?, supersede_note=?, updated_at=? WHERE id=?',
              (new_id, note or f'由 fact#{new_id} 取代', now, old_id))
    c.commit()
    c.close()
    return {'old': old_id, 'new': new_id}



def metric_supersede(pool, lib: str, old_id: int, new_id: int, note: str = '') -> dict:
    """metric 作废：旧值置「已推翻」并指向新值，不删行（与 fact supersede 同规矩）。"""
    c = connect(pool, lib)
    old = c.execute('SELECT * FROM metric WHERE id=?', (old_id,)).fetchone()
    new = c.execute('SELECT * FROM metric WHERE id=?', (new_id,)).fetchone()
    if not old or not new:
        raise SystemExit('✗ 旧 metric 或新 metric 不存在')
    if (new['status'] or '有效') != '有效':
        raise SystemExit('✗ 新 metric 不是「有效」状态，不能作为替代目标')
    if (old['status'] or '有效') == '已推翻':
        raise SystemExit(f'✗ metric#{old_id} 已作废（superseded_by → {old["superseded_by"]}），不重复作废')
    c.execute('UPDATE metric SET status="已推翻", superseded_by=?, supersede_note=? WHERE id=?',
              (new_id, note or f'由 metric#{new_id} 取代', old_id))
    c.commit(); c.close()
    return {'old': old_id, 'new': new_id}


def resolve_contradiction(pool, lib: str, cid: int, note: str = '', arbiter: str = '') -> dict:
    """关闭一条 contradiction：status→已裁决，写 resolved_at；不删行，历史保留。"""
    c = connect(pool, lib)
    row = c.execute('SELECT * FROM contradiction WHERE id=?', (cid,)).fetchone()
    if not row:
        raise SystemExit('✗ contradiction 不存在')
    if row['status'] == '已裁决':
        raise SystemExit('✗ 该 contradiction 已裁决，不重复关闭')
    now = _now()
    c.execute('UPDATE contradiction SET status="已裁决", resolved_at=?, note=?, arbiter=? WHERE id=?',
              (now, note or row['note'], arbiter or row['arbiter'], cid))
    c.commit(); c.close()
    return {'id': cid, 'resolved_at': now}


# ---------------------------------------------------------------- query
PROTECTED = re.compile(r'^\s*(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum)\b', re.I)


def query(pool, lib: str, sql: str = '', table: str = 'fact', topic: str = '',
          status: str = '', grep: str = '', limit: int = 30) -> list[dict]:
    c = connect(pool, lib)
    if sql:
        if PROTECTED.match(sql):
            raise SystemExit('✗ db query 只允许 SELECT（写库只能走 db add，N-07）')
        rows = [dict(r) for r in c.execute(sql).fetchall()][:limit]
        c.close()
        return rows
    table = table if table in ('fact', 'metric', 'todo', 'event', 'artifact', 'contradiction',
                               'alias', 'qa_log', 'entity', 'edge') else 'fact'
    where, args = ['lib=?'], [lib]
    if topic and table in ('fact', 'metric', 'contradiction'):
        where.append('topic LIKE ?')
        args.append(f'%{topic}%')
    if table == 'metric':
        where.append('status=?')
        args.append(status or '有效')  # 默认只查现行值，旧快照用 --status 已推翻 查
    elif status and table in ('fact', 'todo', 'contradiction'):
        where.append('status=?')
        args.append(status)
    if grep:
        cols = {
            'fact': ('statement', 'topic', 'quotes'),
            'metric': ('name', 'statement', 'topic'),
            'todo': ('statement', 'code'),
            'event': ('summary', 'detail'),
            'artifact': ('name', 'note', 'path'),
            'contradiction': ('topic', 'note'),
        }.get(table, ('statement',))
        # 词组分隔：逗号/顿号=同时出现（AND）；竖线=任选其一（OR，同义词扩展用）
        groups, terms = [], []
        for chunk in re.split(r'[,，、]', grep.strip()):
            chunk = chunk.strip()
            if not chunk:
                continue
            alts = [a.strip() for a in chunk.split('|') if a.strip() and a.strip() not in _STOP]
            alts = [a for a in alts if len(a) >= 2]
            if not alts:
                continue
            terms += alts
            groups.append('(' + ' OR '.join(
                ' OR '.join(f'{col} LIKE ?' for col in cols) for _a in alts) + ')')
            args += [f'%{a}%' for a in alts for _c in cols]
        if groups:
            where.append('(' + ' AND '.join(groups) + ')')
    order = 'created_at DESC' if table != 'event' else 'created_at DESC'
    q = f'SELECT * FROM {table} WHERE ' + ' AND '.join(where) + f' ORDER BY {order} LIMIT ?'
    args.append(200 if grep else limit)
    rows = [dict(r) for r in c.execute(q, args).fetchall()]
    c.close()
    if grep:
        terms = [t for t in re.split(r'[\s,，、]+', grep.strip())
                 if len(t) >= 2 and t not in _STOP]

        def _score(r: dict) -> int:
            s = 0
            st = r.get('statement') or r.get('summary') or ''
            for t in terms:
                if t in (r.get('topic') or '') or t in (r.get('name') or ''):
                    s += 3
                if t in (r.get('statement') or '') or t in (r.get('summary') or ''):
                    s += 2
                if t in (r.get('quotes') or '') or t in (r.get('note') or ''):
                    s += 1
            # 结论句的形状分：原子句加分、清单词堆与长段落减分（P16 副作用治理）
            if 16 <= len(st) <= 60:
                s += 2
            if st.count('、') >= 3:
                s -= 2
            if st.count('。') >= 2 or len(st) > 120:
                s -= 1
            # 定义句优先：流水记录只是"提到某个词"，定义句才是"说清某个词"（P23）
            if _DEFN.search(st):
                s += 3
            low = st.lower()
            if any(low.startswith(t.lower()) for t in terms):
                s += 2
            return s

        rows.sort(key=lambda r: (-_score(r), -(r.get('id') or 0)))
        rows = rows[:limit]
    return rows


# ---------------------------------------------------------------- 定点读原文
_HEAD = re.compile(r'^(#{1,6})\s*(.*)$')


def section_span(text: str, anchor: str, max_chars: int = 6000) -> tuple[str, str]:
    """按节号精确取一节。返回 (正文, 命中方式)。

    命中方式：section=标题精确命中 / table_row=表格行 / fuzzy=退化行窗口 / none=没找到。
    精确指 `## 4. xxx`、`### T1 · xxx` 这类「节号后紧跟分隔符或结尾」，不允许 4 命中 04-01。
    """
    anchor = (anchor or '').strip()
    if not anchor:
        return '', 'none'
    lines = text.splitlines()
    head = re.compile(r'^#{1,6}\s*' + re.escape(anchor) + r'(?=$|[\s\.．·、,，:：)）\]】\-—])')
    for i, raw in enumerate(lines):
        s = raw.strip()
        if not head.match(s):
            continue
        lvl = len(s) - len(s.lstrip('#'))
        end = len(lines)
        for j in range(i + 1, len(lines)):
            nxt = lines[j]
            if nxt.startswith('#'):
                h = len(nxt) - len(nxt.lstrip('#'))
                if h <= lvl:
                    end = j
                    break
        body = '\n'.join(lines[i:end]).strip()
        return body[:max_chars], 'section'
    row = re.compile(r'^\|\s*' + re.escape(anchor) + r'\s*\|')
    for raw in lines:
        if row.match(raw.strip()):
            return raw.strip(), 'table_row'
    for i, raw in enumerate(lines):
        if anchor in raw:
            a, b = max(0, i - 5), min(len(lines), i + 6)
            return '\n'.join(lines[a:b]).strip()[:max_chars], 'fuzzy'
    return '', 'none'


def peek(pool, lib: str, fid: int | None = None, rel: str = '', anchor: str = '',
         max_chars: int = 6000, table: str = '') -> dict:
    """DB 给指针、MD 给原文：按 fact 编号或 文件+节号 取回原文那一段。

    fact 与 metric 的 id 各自独立，光给编号会串行；调用方知道表名时传 table。
    """
    src, anc = rel, anchor
    if fid is not None:
        c = connect(pool, lib)
        row = None
        tables = (table,) if table else ('fact', 'metric', 'todo', 'artifact')
        for t in tables:
            try:
                row = c.execute(f'SELECT source_path, anchor FROM {t} WHERE id=? AND lib=?',
                                (fid, lib)).fetchone()
            except sqlite3.Error:
                row = None
            if row and row['source_path']:
                src = row['source_path']
                anc = anc or (row['anchor'] or '')
                break
        c.close()
        if not src:
            raise SystemExit(f'✗ {lib} 里找不到 #{fid} 的出处')
    if not src:
        raise SystemExit('✗ 需要 --id 或 --from')
    path, text = read_rel(pool, lib, src)
    body, mode = section_span(text, anc, max_chars=max_chars)
    if mode == 'none':
        body = text[:max_chars]
        mode = 'whole_first'
    return {'lib': lib, 'source': src, 'anchor': anc, 'mode': mode,
            'chars': len(body), 'text': body,
            'file': _rel_to_lib(pool, lib, path)}


# ---------------------------------------------------------------- 问答：三层回退 + 三源核对
STOPW = _STOP | {'这个', '那个', '东西', '怎么', '咋', '搞', '弄', '当初', '以前', '时候',
                 '现在', '还有', '是否', '吗', '呢', '吧', '啊', '请问', '帮我', '查', '问',
                 '什么', '怎么弄', '解决方案', '回事', '到底', '一下', '不是', '能看', '哪个', '多少', '一次', '几篇', '咋做', '咋跑', '是啥', '对不对', '有没有', '做过', '东西', '哪些', '多长', '这玩意', '玩意'}


def _bigrams(s: str) -> set:
    s = ''.join(ch for ch in s if ch.strip())
    return {s[i:i + 2] for i in range(len(s) - 1)} or ({s} if s else set())


def _sim(a: str, b: str) -> float:
    A, B = _bigrams(a), _bigrams(b)
    return len(A & B) / max(len(A | B), 1)


def _md_corpus(pool, lib: str, max_files: int = 400) -> str:
    """把库内 MD 拼成一段语料，供"DB 还没投影"时给片段计数用（真源在 MD，不在 DB）。"""
    root = lib_path(pool, lib)
    parts = []
    for f in sorted(_md_files(root))[:max_files]:
        parts.append(f.read_text(encoding='utf-8', errors='replace'))
    return '\n'.join(parts)


def _extract_terms(pool, lib: str, q: str, extra: list[str]) -> list[str]:
    """不引分词库：拿问句的所有 2–6 字片段去库里数出现次数。

    长的优先、罕见的优先；2 字片段若在库里出现 ≥5 次视为虚词弃用。
    宁可空手也不拿"没有""做过"凑数（P17）。
    """
    c = connect(pool, lib)
    blob = ' '.join(((r[0] or '') + ' ' + (r[1] or '')) for r in
                    c.execute("SELECT statement,quotes FROM fact WHERE lib=?", (lib,)))
    n_fact = c.execute("SELECT COUNT(*) FROM fact WHERE lib=?", (lib,)).fetchone()[0]
    c.close()
    b = strip_md(norm(blob))
    if not n_fact:
        # P35：没有 fact 就没有语料，片段计数恒为 0，一个词都抽不出来 → 全文兜底必然打空，
        # 明明原文里有答案也只能报 L0-空库。这里改用 MD（真源）当计数语料；
        # 只影响"一条都没投影"的库，已 seed 的库行为不变。
        b = strip_md(norm(_md_corpus(pool, lib)))
    qs = re.sub(r'[\s,，。？?！!、；;：:（）()\[\]「」“”"\'’]', '', q or '')
    empty_mode = not n_fact          # 空库用 MD 语料，词频尺度完全不同，规则要单独一套
    # 英文/型号按整词走（StockCount、MES），不要再切成「ou」「nt」这种 2 字噪声
    ascii_words = [w for w in re.findall(r'[A-Za-z][A-Za-z0-9_.\-]{2,}', q or '')]
    # 端口/编号这类 ≥3 位数字也是强信号（「还留 8600 吗」），纯数字片段走不了 CJK 计数那套，
    # 只把 3 位以上的收进来，避免「80」「2026」这种年份/常见数把噪声带进来
    num_words = [w for w in re.findall(r'\d{3,}', q or '')]
    cands = []
    for n in range(min(6, len(qs)), 1, -1):
        for i in range(len(qs) - n + 1):
            frag = qs[i:i + n]
            if frag in STOPW or len(frag) < 2:
                continue
            if re.fullmatch(r'[\x00-\x7f]+', frag):
                continue
            cnt = b.count(frag)
            if empty_mode and cnt < 2:
                continue      # 大语料里只出现一次的片段，基本是跨词切出来的噪声（「手的」「口是」）
            if cnt:
                cands.append((n, frag, cnt))
    if empty_mode:
        # 空库按「词频 × 长度」排序：专有名词在语料里会重复出现，跨词噪声不会
        cands.sort(key=lambda x: (-(x[2] * (x[0] - 1)), -x[2], -x[0]))
    else:
        cands.sort(key=lambda x: (-x[0], x[2]))
    terms, seen = [], set()
    for w in extra + ascii_words + num_words:
        if w and w not in seen:
            seen.add(w)
            terms.append(w)
    for n, frag, cnt in cands:
        if frag in seen:
            continue
        # 旧规则：DB 语料里出现 ≥5 次的 2 字词当虚词弃用（P17）。
        # 空库模式例外：此时语料是 MD 全文，词频尺度完全不同，高频 2 字词可能正是主题词
        # （「迁移」「推送」），丢了就整句空手；噪声靠"只出现 1 次就跳过"那条挡。
        if n == 2 and cnt >= 5 and not empty_mode:
            continue
        seen.add(frag)
        terms.append(frag)
        if len(terms) >= 8:
            break
    if not terms and cands:
        # 「推送助手」这类库：主题词本身就高频（「推送」出现 26 次），被"≥5 次即虚词"规则判死后
        # 整句一个词都抽不出来 → 明明有 105 条事实却报 L0。主题词不该和虚词一起被丢。
        # 兜底只放出现 ≥2 次的 2 字片段（长片段此时已确认计数为 0），最多 2 个，且必须过 STOPW。
        two = [c2 for c2 in cands if c2[0] == 2 and c2[2] >= 2]
        for _, frag, _ in sorted(two, key=lambda x: -x[2])[:2]:
            if frag not in seen:
                seen.add(frag)
                terms.append(frag)
    if not terms and cands:
        # 全被判成虚词时，只放"确实出现在数值表名里"的词（如「端口」）。
        # 泛词一律不放，否则负向题会被硬凑出假答案，违背 P17 的"宁可空手"。
        c = connect(pool, lib)
        mblob = strip_md(norm(' '.join(
            f'{r[0]} {r[1]}' for r in c.execute(
                "SELECT name,topic FROM metric WHERE lib=?", (lib,)))))
        c.close()
        for n, frag, cnt in sorted(cands, key=lambda x: x[2]):
            if frag in mblob and frag not in seen:
                seen.add(frag)
                terms.append(frag)
            if len(terms) >= 3:
                break
    return terms[:10]


def _search(pool, lib, terms: list[str], limit: int = 5) -> list[dict]:
    c = connect(pool, lib)
    bag: dict = {}
    for t in terms:
        for r in c.execute(
                "SELECT * FROM fact WHERE lib=? AND status!='已推翻' AND "
                "(statement LIKE ? OR topic LIKE ? OR quotes LIKE ?) LIMIT 40",
                (lib, f'%{t}%', f'%{t}%', f'%{t}%')).fetchall():
            d = dict(r)
            d['_table'] = 'fact'
            d['_score'] = bag.get(('fact', d['id']), {'_score': 0, '_hit': 0})['_score']
            d['_hit'] = bag.get(('fact', d['id']), {'_score': 0, '_hit': 0})['_hit'] + 1
            # 长枚举（表格单元格、多项并列）也算"命中"，但它几乎不会是对某一条问句的回答；
            # 给短句一个结论性加权，避免 100+ 字的清单把真正的短结论挤下去（点巡检那类问法实测）。
            d['_score'] += (3 if t in (d.get('topic') or '') else 0) + \
                           (2 if t in (d.get('statement') or '') else 0) + \
                           (1 if t in (d.get('quotes') or '') else 0) + \
                           (2 if len(d.get('statement') or '') <= 80 else 0)
            bag[('fact', d['id'])] = d
        # 数值表：写进 metric 的数字必须能被问出来，否则等于没迁（P27）
        for r in c.execute(
                "SELECT * FROM metric WHERE lib=? AND "
                "(name LIKE ? OR topic LIKE ? OR statement LIKE ? OR unit LIKE ?)",
                (lib, f'%{t}%', f'%{t}%', f'%{t}%', f'%{t}%')).fetchall():
            m = dict(r)
            m['_table'] = 'metric'
            # 原句 + 「名称 值 单位」并存：原句供原样核对，名称值供人/模型直接读
            m['quotes'] = f'{m["name"]} {m["value"]:g} {m["unit"]}'.strip()
            m['statement'] = f'{m["statement"]}｜{m["quotes"]}' if m.get('statement') else m['quotes']
            m['status'] = '有效'
            key = ('metric', m['id'])
            prev = bag.get(key, {'_score': 0, '_hit': 0})
            m['_score'] = prev['_score'] + (3 if t in (m.get('topic') or '') else 0) + \
                          (3 if t in (m.get('name') or '') else 0) + \
                          (1 if t in (m.get('method') or '') else 0)
            m['_hit'] = prev['_hit'] + 1
            bag[key] = m
    c.close()
    rows = sorted(bag.values(),
                  key=lambda r: (-r['_hit'], -r['_score'],
                                 0 if r.get('_table') == 'metric' else 1, -r['id']))
    return rows[:limit]


def add_alias(pool, lib: str, spoken: str, canon: str, note: str = '') -> dict:
    """登记一条口语→库内词。冒烟：80 题里 3 条泛词漏，全靠它救。"""
    spoken, canon = (spoken or '').strip(), (canon or '').strip()
    if not spoken or not canon:
        raise SystemExit('✗ --spoken 和 --canon 都要给')
    c = connect(pool, lib)
    cur = c.execute('INSERT OR IGNORE INTO alias(lib,spoken,canon,note,created_at) VALUES(?,?,?,?,?)',
                    (lib, spoken, canon, note, _now()))
    c.commit()
    n = cur.rowcount
    c.close()
    return {'lib': lib, 'spoken': spoken, 'canon': canon, 'inserted': n}


_ENV_PATH_RE = re.compile(r'([A-Za-z]:\\|(?:\d{1,3}\.){3}\d{1,3}|(?<![\d:]):\d{4}(?![\d]))')
_ENV_WORD_RE = re.compile(r'路径|目录|地址|在哪|位置|端口|账号|账户|版本|仓库|分支|发布|部署|副本|工作目录|线上|服务器|构建|提交')
_ENV_TOPIC_KW = ('环境', '路径', '地址', '部署', '发布', '仓库')


def _is_env_fact(statement: str, topic: str = '') -> bool:
    """判定一条 fact 是否属于「环境事实」：带盘符路径 / IP / 端口号，或主题属于环境类。"""
    s = statement or ''
    if _ENV_PATH_RE.search(s):
        return True
    return any(k in (topic or '') for k in _ENV_TOPIC_KW)


def _is_env_question(q: str) -> bool:
    """问句是否在问环境事实（在哪 / 什么地址 / 哪个版本 / 怎么发布……）。"""
    return bool(_ENV_WORD_RE.search(q or ''))


def _env_rank(statement: str, topic: str = '') -> int:
    """0 = 带盘符路径（"项目在哪"的答案几乎都在这类）；1 = IP/端口/环境主题；2 = 其它。"""
    s = statement or ''
    if re.search(r'[A-Za-z]:\\', s):
        return 0
    return 1 if _is_env_fact(s, topic) else 2


def ask(pool, lib: str, q: str, limit: int = 5, use_log: bool = True, actor: str = '',
        env: bool = False) -> dict:
    """三层回退（历史问 / 精确+别名 / 全文兜底）→ 三源核对 → 无证据则报 L0。

    env=True 时不检索，直接列出本库全部「环境事实」（带路径/IP/端口），
    用于"项目在哪 / 线上哪一版 / 怎么发布"这类问句——不查就答，正是 P24 那类误判的来源。
    """
    root = lib_path(pool, lib)
    res = {'lib': lib, 'q': q, 'layer': '', 'terms': [], 'alias_used': [],
           'answers': [], 'fallback': '', 'nearest': [], 'note': ''}

    c = connect(pool, lib)
    al = [dict(r) for r in c.execute("SELECT spoken,canon FROM alias WHERE lib=?", (lib,)).fetchall()]
    n_fact = c.execute("SELECT COUNT(*) FROM fact WHERE lib=?", (lib,)).fetchone()[0]
    n_metric = c.execute("SELECT COUNT(*) FROM metric WHERE lib=?", (lib,)).fetchone()[0]
    n_alias = len(al)
    hist = []
    if use_log:
        for r in c.execute("SELECT * FROM qa_log WHERE lib=? ORDER BY id DESC LIMIT 60", (lib,)).fetchall():
            if _sim(q, r['q']) >= 0.8 and (r['layer'] or '').startswith(('L1', 'L2')):
                hist.append(dict(r))
    c.close()

    for r in al:
        if r['spoken'] and r['spoken'] in q:
            res['alias_used'].append(f'{r["spoken"]}→{r["canon"]}')
    extra = [r['canon'] for r in al if r['spoken'] and r['spoken'] in q]
    terms = _extract_terms(pool, lib, q, extra)
    res['terms'] = terms

    def verify(rows, layer):
        out = []
        for r in rows:
            item = {'fact_id': r['id'], 'table': r.get('_table') or 'fact',
                    'statement': r['statement'], 'topic': r.get('topic') or '',
                    'source': r.get('source_path') or '', 'anchor': r.get('anchor') or '',
                    'status': r.get('status') or '', 'verified': False, 'mode': '', 'quote_line': ''}
            try:
                pk = peek(pool, lib, fid=r['id'], max_chars=6000,
                          table=r.get('_table') or 'fact')
                head = strip_md(norm(r['statement']))[:12]
                if item['table'] == 'metric':
                    # 数值条目核对法：数字必须在原文那一段里，名称的 2 字片段也要在
                    v = r.get('value')
                    vt = (f'{v:g}' if isinstance(v, (int, float)) else str(v or ''))
                    txt = strip_md(norm(pk['text']))
                    nm = strip_md(norm(r.get('name') or ''))
                    if vt and vt in txt and any(nm[i:i + 2] in txt for i in range(max(len(nm) - 1, 1))):
                        item['verified'] = True
                        item['mode'] = pk['mode']
                        for ln in pk['text'].splitlines():
                            if vt in strip_md(norm(ln)):
                                item['quote_line'] = ln.strip()[:160]
                                break
                elif head and head in strip_md(norm(pk['text'])):
                    item['verified'] = True
                    item['mode'] = pk['mode']
                    for ln in pk['text'].splitlines():
                        if head in strip_md(norm(ln)):
                            item['quote_line'] = ln.strip()[:160]
                            break
            except SystemExit:
                item['mode'] = 'no_source'
            if item['verified']:
                out.append(item)
        if out:
            if _is_env_question(q):
                out = sorted(out, key=lambda x: (_env_rank(x['statement'], x['topic']),
                                                x['statement'][:40]))
            res['layer'] = layer
            res['answers'] = out[:limit]
        return bool(out)

    # 0) --env：直接列本库全部环境事实，不打分、不检索
    if env:
        c2 = connect(pool, lib)
        rows = [dict(r) for r in c2.execute(
            "SELECT * FROM fact WHERE lib=? AND status!='已推翻'", (lib,)).fetchall()]
        c2.close()
        rows = [r for r in rows if _is_env_fact(r.get('statement'), r.get('topic'))]
        rows.sort(key=lambda r: (_env_rank(r.get('statement'), r.get('topic')), r.get('id') or 0))
        res['terms'] = ['--env']
        verify(rows, 'L1-环境清单')
        if not res['answers']:
            res['note'] = ('本库没有带路径/IP/端口的环境事实——先在 README 元信息头登记'
                           '（工作目录/仓库分支/线上地址与发布方式）再谈"库里没写"。')
        return res

    # 1) 历史同问：只作提示，不再直接把上次的条目当答案。
    #    老做法会把"上一次恰好答错/答偏"的结论固化成永久答案，等于把错误锁死（P28）。
    if hist:
        res['note'] = f'库里有 {len(hist)} 条相近的历史提问，仅作参考，答案仍重新检索'

    # 2) 精确 + 别名
    if not res['answers']:
        rows = _search(pool, lib, terms, limit=limit * 2)
        if rows:
            hard = [r for r in rows if any(t in norm((r['statement'] or '') + (r['topic'] or '')) for t in terms)]
            if len(hard) < len(rows):
                res['note'] = f'丢弃 {len(rows) - len(hard)} 条只在证据句命中的条目（防答非所问）'
            rows = hard
            verify(rows, 'L2-别名扩展' if res['alias_used'] else 'L1-精确')
            if not res['answers']:
                res['note'] = '库里有相近条目，但指针回原文核对未通过，已降级'
            elif _is_env_question(q):
                hint = '环境类问句：已把带路径/IP/端口的条目提到前面；要一次看全加 --env'
                res['note'] = f'{res["note"]}｜{hint}' if res['note'] else hint

    # 3) 全文兜底（只有库内没答案时才读盘）
    if not res['answers']:
        docs, n_md_total = [], 0
        for f in sorted(root.rglob('*.md')):
            rel = f.relative_to(root)
            if any(p in SKIP_DIRS or p.startswith('.') for p in rel.parts):
                continue
            n_md_total += 1
            # 索引类文档（00_/README）是导航不是内容，几乎命中所有词，参与排序会把真原文挤下去
            if (rel.parts and rel.parts[0].startswith('00_')) or rel.name.lower() == 'readme.md':
                continue
            docs.append((rel.as_posix(), f.read_text(encoding='utf-8', errors='replace')))
        ranked = []
        for rel, txt in docs:
            present = [t for t in terms if t in txt]
            if present:
                # 先看命中几个词（≥2 才算线索），再看在这篇里出现了多少次（密度高的才是正文）
                ranked.append((len(present), sum(txt.count(t) for t in present), rel, txt))
        ranked.sort(key=lambda x: (-x[0], -x[1], x[2]))
        res['nearest'] = [{'doc': rel, 'hits': n} for n, _, rel, _ in ranked[:3]]
        if ranked and ranked[0][0] >= 2:
            n, _, rel, txt = ranked[0]
            lines = txt.splitlines()
            best_i, best_n = 0, -1
            for i, ln in enumerate(lines):
                k = sum(1 for t in terms if t in ln)
                # 同分时选更长的那行：`|---|` 这种表格分隔线命中词多但没有信息
                score = k * 100 + min(len(ln), 100)
                if score > best_n:
                    best_i, best_n = i, score
            a, b = max(0, best_i - 1), min(len(lines), best_i + 2)
            res['layer'] = 'L3-全文兜底'
            res['fallback'] = '\n'.join(lines[a:b]).strip()[:800]
            res['note'] = (('本库还没投影（fact=0），此答来自 MD 原文；' if n_fact == 0 else '')
                           + f'定位到 {rel}（命中 {n} 个词）')
        else:
            if n_fact == 0 and n_metric == 0:
                # 空库的 L0 与"原文确实没有"的 L0 长得一样，AI 接手时最容易误判（P31）
                res['layer'] = 'L0-空库'
                res['empty_lib'] = True
                if docs:
                    res['note'] = (f'⚠️ 这个库还没投影（fact=0 / metric=0），但原文有 {n_md_total} 篇。'
                                   '本次按关键词粗查 MD 没命中，不等于原文里没有：'
                                   '让 AI 先跑 db sync（或 db batch）把结论投影进 DB，再问一次。')
                else:
                    res['note'] = ('⚠️ 这个库还没有内容（MD 0 篇 / fact=0）：'
                                   '先把原文贴进库，再谈查证。')
            else:
                res['layer'] = 'L0-无记录'
                res['note'] = '三层都没找到，必须如实说“库里没有”，并交代查过的词'

    if use_log:
        c = connect(pool, lib)
        c.execute('INSERT INTO qa_log(lib,q,fact_ids,digest,layer,asked_at,actor) VALUES(?,?,?,?,?,?,?)',
                  (lib, q, json.dumps([a['fact_id'] for a in res['answers']], ensure_ascii=False),
                   (res['answers'][0]['statement'][:120] if res['answers'] else res['fallback'][:120]),
                   res['layer'], _now(), actor))
        c.commit()
        c.close()
    return res


# ---------------------------------------------------------------- 文档索引
def index_docs(pool, lib: str) -> dict:
    p = lib_path(pool, lib)
    c = connect(pool, lib)
    now = time.strftime('%Y-%m-%d %H:%M:%S')
    n = 0
    for f in p.rglob('*.md'):
        if any(x in SKIP_DIRS for x in f.relative_to(p).parts):
            continue
        rel = f.relative_to(p).as_posix()
        txt = f.read_text(encoding='utf-8', errors='replace')
        title = next((l.lstrip('# ').strip() for l in txt.splitlines() if l.startswith('# ')), f.stem)
        c.execute('INSERT INTO doc_index(lib,relpath,title,bytes,mtime,sha256,indexed_at) '
                  'VALUES(?,?,?,?,?,?,?) ON CONFLICT(lib,relpath) DO UPDATE SET '
                  'title=excluded.title,bytes=excluded.bytes,mtime=excluded.mtime,'
                  'sha256=excluded.sha256,indexed_at=excluded.indexed_at',
                  (lib, rel, title, f.stat().st_size,
                   time.strftime('%Y-%m-%d %H:%M', time.localtime(f.stat().st_mtime)),
                   hashlib.sha256(txt.encode('utf-8')).hexdigest()[:16], now))
        n += 1
    c.commit()
    c.close()
    return {'lib': lib, 'docs': n}


# ---------------------------------------------------------------- brief：开工自检（一句话证明"我真的查了库"）
def brief(pool, lib: str, recent: int = 5) -> dict:
    """打印库的体量与形状，供接手 AI 作第一跳；输出第二行是可被用户核对的执行证据。"""
    p = lib_path(pool, lib)
    docs = _md_files(p) if p.exists() else []
    chars = sum(f.stat().st_size for f in docs)
    out = {'lib': lib, 'root': str(p), 'docs': len(docs), 'chars': chars,
           'counts': {}, 'recent': [], 'db_exist': (p / '_db' / f'{lib}.db').exists()}
    if not out['db_exist']:
        return out
    c = connect(pool, lib)
    for t in ('fact', 'metric', 'alias', 'todo', 'event', 'artifact', 'contradiction'):
        try:
            out['counts'][t] = c.execute(f'SELECT COUNT(*) FROM {t} WHERE lib=?', (lib,)).fetchone()[0]
        except sqlite3.Error:
            out['counts'][t] = 0
    try:
        for r in c.execute("SELECT id,topic,statement,source_path,anchor FROM fact "
                           "WHERE lib=? AND status='有效' ORDER BY id DESC LIMIT ?",
                           (lib, recent)).fetchall():
            out['recent'].append({'id': r['id'], 'topic': r['topic'],
                                  'statement': (r['statement'] or '')[:90],
                                  'source': r['source_path'], 'anchor': r['anchor']})
    except sqlite3.Error:
        pass
    c.close()
    return out


# ---------------------------------------------------------------- 回写入口（batch / touch / gap）
# 红线：不许改 statement（改口径走 supersede）、不许删（只能作废）、单次新增有上限、
#      每条都必须带 source + anchor 且逐字命中原文（D8）。这三条命令是给"AI 自己判断该回写"用的。

BATCH_MAX = 12
FACT_COLS = ('topic', 'statement', 'source', 'anchor', 'claim_type', 'trust')
METRIC_COLS = ('topic', 'name', 'value', 'unit', 'method', 'statement', 'source', 'anchor')


def _validate(pool, lib, table, kw) -> tuple[str, list]:
    """不落库，只做 add 会做的那套校验（供 --dry-run 用）。"""
    src = (kw.get('source') or '').strip().replace('\\', '/')
    statement = (kw.get('statement') or kw.get('quote') or '').strip()
    if not src:
        raise SystemExit('✗ 缺 source（每条都要能回到 MD）')
    path, text = read_rel(pool, lib, src)
    rel = _rel_to_lib(pool, lib, path)
    mode, warns = _check_common(lib, table, statement, rel, text, kw.get('quote') or statement)
    if table == 'fact':
        if (kw.get('claim_type') or '') not in CLAIM_TYPES:
            raise SystemExit('✗ claim_type 必须是 ' + ' / '.join(CLAIM_TYPES))
        if not kw.get('topic'):
            raise SystemExit('✗ 缺 topic')
        if (kw.get('trust') or 'T2') not in TRUST_TIERS:
            raise SystemExit('✗ trust 必须是 T1 / T2 / T3')
    elif table == 'metric':
        if not kw.get('topic'):
            raise SystemExit('✗ 缺 topic')
        if not (kw.get('method') or '').strip():
            raise SystemExit('✗ metric 缺 method（怎么测的）')
        if kw.get('value') in (None, ''):
            raise SystemExit('✗ metric 缺 value')
    return rel, warns


def read_batch_file(path, table: str) -> list[dict]:
    """读批量清单（TSV/CSV）：首行是表头就用表头，否则按固定列序。"""
    p = Path(path)
    if not p.exists():
        raise SystemExit(f'✗ 找不到清单文件：{p}')
    text = p.read_text(encoding='utf-8-sig')
    lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith('#')]
    if not lines:
        raise SystemExit('✗ 清单是空的')
    sep = '\t' if '\t' in lines[0] else ','
    first = [x.strip().lower() for x in lines[0].split(sep)]
    cols = FACT_COLS if table == 'fact' else METRIC_COLS
    if first[0] in ('topic', '主题'):
        cols, body = tuple(first), lines[1:]
    else:
        body = lines
    rows = []
    for i, l in enumerate(body, 1):
        cells = [x.strip() for x in l.split(sep)]
        d = {}
        for j, c in enumerate(cols):
            d[c] = cells[j] if j < len(cells) else ''
        if table == 'metric' and d.get('value') not in ('', None):
            try:
                d['value'] = float(d['value'])
            except ValueError:
                raise SystemExit(f'✗ 第 {i} 行的 value 不是数字：{d["value"]}')
        d['_line'] = i
        rows.append(d)
    return rows


def batch(pool, lib: str, path, table: str = 'fact', dry_run: bool = False,
          max_rows: int = BATCH_MAX, actor: str = 'AI') -> dict:
    rows = read_batch_file(path, table)
    if len(rows) > max_rows:
        raise SystemExit(f'✗ 一次最多 {max_rows} 条（防灌库）。拆成几次，或显式 --max {len(rows)}')
    ok, fail = [], []
    for r in rows:
        kw = {k: v for k, v in r.items() if k != '_line'}
        kw['actor'] = actor
        try:
            if dry_run:
                rel, warns = _validate(pool, lib, table, kw)
                ok.append({'line': r['_line'], 'source': rel, 'warn': warns})
            else:
                res = add(pool, lib, table, **kw)
                ok.append({'line': r['_line'], 'id': res['id'],
                           'action': res.get('action', 'insert'), 'warn': res.get('warn') or []})
        except SystemExit as e:
            fail.append({'line': r['_line'], 'msg': str(e).strip()})
        except Exception as e:                     # 单行出错不拖垮整批
            fail.append({'line': r['_line'], 'msg': f'{type(e).__name__}: {e}'})
    ins = [x for x in ok if x.get('action') == 'insert']
    if ins and not dry_run:                        # 写库就留一条 event，否则 db check 的 G-12 会判"空转"
        c = connect(pool, lib)
        c.execute('INSERT INTO event(lib,kind,summary,detail,source_path,evidence_path,created_at,day,actor) '
                  'VALUES(?,?,?,?,?,?,?,?,?)',
                  (lib, '回写', f'批量回写 {table} {len(ins)} 条（AI 自判时机）',
                   '新增：' + '、'.join(f'#{x["id"]}' for x in ins),
                   '（批量回写，来源见各条 source_path）', '', _now(), _today(), actor))
        c.commit()
        c.close()
    return {'table': table, 'dry_run': dry_run, 'ok': ok, 'fail': fail, 'total': len(rows)}


def touch(pool, lib: str, fid: int, quote: str = '', source: str = '') -> dict:
    """同一条结论又被独立验证一次：证据 +1，不新增行（比 add --bump 省事，不用重抄 statement）。"""
    c = connect(pool, lib)
    row = c.execute('SELECT * FROM fact WHERE id=? AND lib=?', (fid, lib)).fetchone()
    if not row:
        c.close()
        raise SystemExit(f'✗ {lib} 里没有 fact#{fid}')
    if row['status'] != '有效':
        c.close()
        raise SystemExit(f'✗ fact#{fid} 状态是「{row["status"]}」，不能累加证据')
    if quote:                                      # 给了新证据就照样过 D8
        src = (source or row['source_path']).replace('\\', '/')
        path, text = read_rel(pool, lib, src)
        _check_common(lib, 'fact', quote, _rel_to_lib(pool, lib, path), text, quote)
    else:                                          # 没给新原文也要留一条记录，否则 evidence_count 与 quotes 对不上（G-14）
        src = (source or row['source_path'])
        quote = row['statement']
    quotes = json.loads(row['quotes'] or '[]')
    quotes.append({'quote': quote, 'source': src, 'at': _now(),
                   'note': '' if quote == row['statement'] and source else '重复验证（未补新原文）'})
    c.execute('UPDATE fact SET evidence_count=evidence_count+1, quotes=?, updated_at=? WHERE id=?',
              (json.dumps(quotes, ensure_ascii=False), _now(), fid))
    c.commit()
    c.close()
    return {'id': fid, 'evidence_count': row['evidence_count'] + 1}


def gap(pool, lib: str, q: str, why: str = '', hint: str = '', priority: str = 'B',
        actor: str = 'AI') -> dict:
    """问了但库里确实没有：登记成待补缺口（不是答案，是欠账）。同名未完成时只累加不做新行。"""
    q = (q or '').strip()
    if not q:
        raise SystemExit('✗ 需要 --q "当时问的问题"')
    statement = f'缺口：{q}' + (f'（缺：{why}）' if why else '')
    c = connect(pool, lib)
    dup = c.execute("SELECT id,created_at FROM todo WHERE lib=? AND statement=? AND status='待办'",
                    (lib, statement)).fetchone()
    now, day = _now(), _today()
    if dup:
        c.close()
        return {'id': dup['id'], 'action': 'existing', 'code': ''}
    code = f'GAP-{day.replace("-", "")}-{c.execute("SELECT COUNT(*) FROM todo WHERE lib=?", (lib,)).fetchone()[0] + 1:02d}'
    cur = c.execute(
        'INSERT INTO todo(lib,code,statement,priority,status,owner,due,source_path,anchor,'
        'match_mode,created_at,updated_at,actor) VALUES(?,?,?,?,"待办","","",?,?,?,?,?,?)',
        (lib, code, statement, priority, (hint or '（待补：建议补哪份文档）'), '', 'exact', now, now, actor))
    c.commit()
    rid = cur.lastrowid
    c.close()
    return {'id': rid, 'action': 'insert', 'code': code}


# ---------------------------------------------------------------- 标记块投影（db sync）
# 写法：在 MD 正文里紧贴结论段包一对注释标签（渲染后不可见，不影响阅读）
#   <!-- fact topic=数据库迁移 claim_type=事实 trust=T1 -->
#   SQL Server 迁移分三步：建库、导表结构、校验行数。
#   <!-- /fact -->
#   <!-- metric topic=运行参数 name=调度器轮询间隔 value=20 unit=s method=原文直读 -->
#   调度器每 20 秒轮询一次。
#   <!-- /metric -->
# 为什么用标记块：投影变成"写文档的同一步"，不靠 AI 事后想起、也不靠人补命令；
# 块内正文就是原文，D8 天然满足；块外内容不投影，宁可漏也不编。

TAG_OPEN = re.compile(r'^<!--\s*(fact|metric)\s*(.*?)\s*-->$')
TAG_CLOSE = re.compile(r'^<!--\s*/\s*(fact|metric)\s*-->$')
_head_re = re.compile(r'^(#{1,6})\s*(.+)$')


def mark_attrs(s: str) -> dict:
    """解析标签里的 key=value（支持 "带空格的值"）。"""
    out = {}
    for m in re.finditer(r'([A-Za-z_][A-Za-z0-9_]*)\s*=\s*("(?:[^"]*)"|\'(?:[^\']*)\'|[^\s]+)', s or ''):
        out[m.group(1)] = m.group(2).strip('\'"')
    return out


def scan_marks(pool, lib: str) -> list[dict]:
    """扫全库 MD 里的 fact/metric 标记块。返回带 source + 最近标题（anchor）的待投影条目。"""
    root = lib_path(pool, lib)
    out = []
    for f in _md_files(root):
        rel = f.relative_to(root).as_posix()
        lines = f.read_text(encoding='utf-8', errors='replace').splitlines()
        head, i = '', 0
        fence = None      # (字符, 个数)：正在围栏里；只有同字符且个数≥开启时的才闭合（4 反引号包 3 反引号）
        while i < len(lines):
            s = lines[i].strip()
            fm = re.match(r'(`{3,}|~{3,})$', s) or re.match(r'(`{3,}|~{3,})\s*\S', s)
            if fm:
                ch, ln = fm.group(1)[0], len(fm.group(1))
                if fence is None:
                    # 代码围栏里的标记块是"示例"（00-7 提示词里要教怎么标），不是真结论：
                    # 不跳过的话每刷一次提示词都会凭空多出几个待投影块（G-16 假阳性）
                    fence = (ch, ln)
                elif ch == fence[0] and ln >= fence[1]:
                    fence = None
                i += 1
                continue
            if fence:
                i += 1
                continue
            m = _head_re.match(s)
            if m:
                head = m.group(2).strip()[:60]
                i += 1
                continue
            mo = TAG_OPEN.match(s)
            if not mo:
                i += 1
                continue
            table, attrs = mo.group(1), mark_attrs(mo.group(2))
            body, j, closed = [], i + 1, False
            while j < len(lines):
                if TAG_CLOSE.match(lines[j].strip()):
                    closed = True
                    break
                body.append(lines[j])
                j += 1
            text = norm('\n'.join(body))
            if closed and text:
                out.append({'table': table, 'attrs': attrs, 'statement': text,
                            'source': rel, 'anchor': head, 'line': i + 1})
            i = j + 1 if closed else i + 1
    return out


def sync(pool, lib: str, dry_run: bool = False, limit: int = 0, actor: str = 'AI·sync') -> dict:
    """把 MD 里的标记块投影进 DB。幂等：同一条已存在就跳过，不重复插、也不误 bump。"""
    marks = scan_marks(pool, lib)
    if limit:
        marks = marks[:limit]
    c = connect(pool, lib)
    live_fact = {r[0]: r[1] for r in c.execute(
        "SELECT statement,id FROM fact WHERE lib=? AND status='有效'", (lib,))}
    live_met = {(r[0], r[1]): r[2] for r in c.execute(
        'SELECT statement,name,id FROM metric WHERE lib=?', (lib,))}
    c.close()

    ok, skip, fail = [], [], []
    for mk in marks:
        a = dict(mk['attrs'])
        if 'table' in a:
            a.pop('table')
        kw = {k: v for k, v in a.items()}
        kw['statement'] = mk['statement']
        kw['source'] = mk['source']
        kw['anchor'] = kw.get('anchor') or mk['anchor']
        kw['actor'] = actor
        if mk['table'] == 'metric' and kw.get('value') not in (None, ''):
            try:
                kw['value'] = float(kw['value'])
            except ValueError:
                fail.append({'line': mk['line'], 'source': mk['source'],
                             'msg': f'value 不是数字：{kw["value"]}'})
                continue
        if mk['table'] == 'fact':
            done = kw['statement'] in live_fact
        else:
            done = (kw['statement'], kw.get('name') or kw.get('topic') or '') in live_met
        if done:
            skip.append({'line': mk['line'], 'source': mk['source']})
            continue
        try:
            if dry_run:
                _validate(pool, lib, mk['table'], kw)
                ok.append({'line': mk['line'], 'source': mk['source'], 'table': mk['table'],
                           'id': None, 'action': 'precheck'})
            else:
                res = add(pool, lib, mk['table'], **kw)
                ok.append({'line': mk['line'], 'source': mk['source'], 'table': mk['table'],
                           'id': res['id'], 'action': res.get('action', 'insert')})
        except SystemExit as e:
            fail.append({'line': mk['line'], 'source': mk['source'], 'msg': str(e).strip()})
        except Exception as e:
            fail.append({'line': mk['line'], 'source': mk['source'], 'msg': f'{type(e).__name__}: {e}'})

    ins = [x for x in ok if x.get('action') == 'insert']
    if ins and not dry_run:
        c = connect(pool, lib)
        c.execute('INSERT INTO event(lib,kind,summary,detail,source_path,evidence_path,created_at,day,actor) '
                  'VALUES(?,?,?,?,?,?,?,?,?)',
                  (lib, '回写', f'标记块投影 {len(ins)} 条（write-with-mark）',
                   '新增：' + '、'.join(f'#{x["id"]}' for x in ins), '（见各条 source_path）', '',
                   _now(), _today(), actor))
        c.commit()
        c.close()
    return {'lib': lib, 'total': len(marks), 'ok': ok, 'skip': skip, 'fail': fail,
            'dry_run': dry_run}


# ---------------------------------------------------------------- check
def _md_files(p: Path) -> list[Path]:
    return [f for f in p.rglob('*.md') if not any(x in SKIP_DIRS for x in f.relative_to(p).parts)]


def _is_generated(f: Path) -> bool:
    """工具生成的文档（00-7 等带 generated-by 标记）：不算"人改了正文"。"""
    try:
        t = f.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return False
    return 'generated-by: pool.py' in t


# 检查项 → 可执行修法（P17：报出来的数要能直接行动；只给命令口径，不替人裁决）
CHECK_FIX = {
    'D1': '出处文件不存在：核对 --from 路径与文件是否移位，修正后重跑 db add / db sync',
    'D2': '已推翻条目缺/superseded_by 无效：先 db add 新结论，再 db supersede --old <旧id> --new <新id> --note "原因"',
    'D6': '必填字段为空（metric 缺 method 等）：补齐字段后重新 db add 或 db sync',
    'D7': '疑似含凭证：立刻移除凭证文字、改占位符，不得写进库或 MD',
    'D8': '逐字命中失败：先在 MD 原文写好该句，再 db add 抄同一句（禁改 MD 凑答案）',
    'D9': 'claim_type 非法：只填 事实/预测/判断/自拟 四型之一',
    'G-01': '当天改了文件却没留痕：补 log "<池>" "标题" "做了什么" --lib <库>，或走 finish 自动落留痕',
    'G-02': '留痕提到本库但 event 0 行：补写当日 event（finish 会写；单独补记用 db add --table event）',
    'G-03': '正文有「更正于」却无已推翻 fact：先 db add 新结论，再 db supersede --old <旧id> --new <新id>',
    'G-04': '08 篇有实测数字但 metric 0 行：用 <!-- metric ... --> 标记块写进 08 篇，再 db sync',
    'G-05': 'A 类开放项超 30 天且 30 天 0 event：在 00-4 说明卡点或推进一条 event',
    'G-06': '11 台账有成果行但 artifact 0 行：补 artifact 条目或 db sync',
    'G-07': '_db 缺失或空转：跑 db init "<池>" --lib <库>，再 db sync 投影已有标记块',
    'G-08': 'fact.statement 在 MD 找不到逐字命中：回原文核对并修 statement，禁改 MD 凑答案',
    'G-09': '重复结论：用 db supersede 合并或保留一条、标明另一条来源',
    'G-10': '留痕有豁免申请但 00-4 无 E 行：在 00-4 补 E 类行或撤回豁免申请',
    'G-11': 'schema_version 漂移：跑 db index "<池>" --lib <库> 更新库元数据',
    'G-12': '当天文件变更但 event 为 0（空转）：补 event 或走 finish 收口',
    'G-13': '疑似矛盾未登记：人工回原文裁决——真矛盾用 db add --table contradiction 登记，非矛盾在复核记录里写明',
    'G-14': '预测过期或 evidence_count ≠ quotes 条数：核实预测是否兑现并 db supersede，或补齐 quotes 证据',
    'G-15': '自拟(T3)被写成事实：把 claim_type 改为 自拟 或补 T1 原文证据后重投影',
    'G-16': 'MD 标记块未投影：跑 db sync "<池>" --lib <库>',
}


def fix_hint(cid: str, msg: str = '') -> str:
    """给检查项附一条可直接照做的修法；未知编号返回空串。"""
    return CHECK_FIX.get(cid, '')


def semantic_sample_hint(pool, days: int = 7) -> str:
    """语义抽检提醒（不判失败、不设闸）：距上次抽检超过 days 天就提示。"""
    import datetime as _dt
    d = Path(pool).resolve() / '_AI助手信息' / '抽检'
    dates = []
    if d.is_dir():
        for f in d.glob('*_抽检单.md'):
            m = re.match(r'(\d{4}-\d{2}-\d{2})', f.name)
            if m:
                dates.append(m.group(1))
    today = _dt.date.today()
    if dates:
        last = max(dates)
        try:
            gap = (today - _dt.date.fromisoformat(last)).days
        except ValueError:
            gap = 0
        if gap <= days:
            return ''
        return f'上次语义抽检 {last}（距今 {gap} 天，规范建议每周一次）→ 跑 `pool sample "<池>" --n 5` 做人工语义复核'
    return f'尚无语义抽检记录（规范建议每周一次）→ 跑 `pool sample "<池>" --n 5` 做人工语义复核'


def check_lib(pool, lib: str, day: str | None = None) -> dict:
    p = lib_path(pool, lib)
    dbp = p / '_db' / f'{lib}.db'
    day = day or _today()
    res = {'lib': lib, 'db': str(dbp), 'items': [], 'verdict': '合格', 'counts': {}}
    if not dbp.exists():
        res['items'].append(('G-07', '不合格', '库有内容但没有 `_db`，db 未初始化'))
        res['verdict'] = '不合格'
        return res

    c = connect(pool, lib)
    add = res['items'].append

    facts = [dict(r) for r in c.execute('SELECT * FROM fact WHERE lib=?', (lib,)).fetchall()]
    metrics = [dict(r) for r in c.execute('SELECT * FROM metric WHERE lib=?', (lib,)).fetchall()]
    todos = [dict(r) for r in c.execute('SELECT * FROM todo WHERE lib=?', (lib,)).fetchall()]
    events = [dict(r) for r in c.execute('SELECT * FROM event WHERE lib=?', (lib,)).fetchall()]
    arts = [dict(r) for r in c.execute('SELECT * FROM artifact WHERE lib=?', (lib,)).fetchall()]
    cons = [dict(r) for r in c.execute('SELECT * FROM contradiction WHERE lib=?', (lib,)).fetchall()]
    res['counts'] = {'fact': len(facts), 'metric': len(metrics), 'todo': len(todos),
                     'event': len(events), 'artifact': len(arts), 'contradiction': len(cons)}

    md_cache: dict[str, str] = {}

    def md(rel: str) -> str:
        if rel not in md_cache:
            f = p / rel
            md_cache[rel] = f.read_text(encoding='utf-8', errors='replace') if f.is_file() else ''
        return md_cache[rel]

    # --- D 系列
    for f in facts:
        if not (p / f['source_path']).is_file():
            add(('D1', '不合格', f'fact#{f["id"]} 出处不存在：{f["source_path"]}'))
        if not f['statement'].strip() or not f['claim_type'].strip() or not f['topic'].strip():
            add(('D6', '不合格', f'fact#{f["id"]} 必填字段为空'))
        if CRED_PAT.search(f['statement']):
            add(('D7', '不合格', f'fact#{f["id"]} 疑似含凭证'))
        if f['claim_type'] not in CLAIM_TYPES:
            add(('D9', '不合格', f'fact#{f["id"]} claim_type 非法：{f["claim_type"]}'))
        if f['status'] == '已推翻':
            if not f['superseded_by']:
                add(('D2', '不合格', f'fact#{f["id"]} 已推翻但没填 superseded_by'))
            else:
                tgt = c.execute('SELECT status FROM fact WHERE id=?', (f['superseded_by'],)).fetchone()
                if not tgt or tgt['status'] != '有效':
                    add(('D2', '不合格', f'fact#{f["id"]} 的 superseded_by 指向无效行'))
        if f['claim_type'] == '事实' and f['trust_tier'] == 'T3':
            add(('G-15', '不合格', f'fact#{f["id"]} 自拟(T3)被写成「事实」'))
        if f['claim_type'] not in ('事实', '判断', '预测', '直觉'):
            continue
        if f['status'] == '已推翻':
            continue  # D8 只验现行条目；已推翻条目写入时已验，原文可随文档更新消失（D2 验 superseded_by）
        mode = find_quote(md(f['source_path']), f['statement'])
        if not mode:
            add(('D8', '不合格', f'fact#{f["id"]} 在 MD 中找不到逐字原文：{f["statement"][:30]}'))
    for m in metrics:
        if not (p / m['source_path']).is_file():
            add(('D1', '不合格', f'metric#{m["id"]} 出处不存在：{m["source_path"]}'))
        if not m['method'].strip():
            add(('D6', '不合格', f'metric#{m["id"]} 缺 method（怎么测的）'))

    # --- G 系列
    live = [f for f in facts if f['status'] == '有效']
    seen = {}
    for f in live:
        k = (f['topic'], f['statement'])
        if k in seen:
            add(('G-09', '需补正', f'重复结论：fact#{seen[k]} 与 fact#{f["id"]}'))
        seen[k] = f['id']

    for f in live:
        if f['claim_type'] == '预测' and f['target_date'] and f['target_date'] < day:
            add(('G-14', '需补正', f'fact#{f["id"]} 预测已过期（{f["target_date"]}）仍为「有效」'))
        if f['evidence_count'] != len(json.loads(f['quotes'] or '[]')):
            add(('G-14', '需补正', f'fact#{f["id"]} evidence_count 与 quotes 条数不一致'))

    for con in cons:
        if not con['status'].strip():
            add(('G-13', '不合格', f'contradiction#{con["id"]} status 为空'))
        if not con['arbiter'].strip():
            add(('G-13', '提示', f'contradiction#{con["id"]} 待裁决（无裁决人）'))

    # 矛盾遗漏：同 topic 下两条有效 fact 出现互斥词，且未登记
    POL = (('启用', '停用'), ('支持', '不支持'), ('能', '不能'), ('有', '没有'), ('是', '不是'))
    by_topic: dict[str, list[dict]] = {}
    for f in live:
        by_topic.setdefault(f['topic'], []).append(f)
    for topic, lst in by_topic.items():
        if len(lst) < 2:
            continue
        ids = {f['id'] for f in lst}
        registered = {x for con in cons for x in (con['left_fact'], con['right_fact']) if x in ids}
        for a, b2 in POL:
            if any(a in f['statement'] and b2 not in f['statement'] for f in lst) and \
               any(b2 in f['statement'] and a not in f['statement'] for f in lst):
                if not registered:
                    add(('G-13', '提示', f'topic「{topic}」疑似互斥却未登记 contradiction（词对 {a}/{b2}），待人工/AI 判定'))
                break

    if not (p / '_db').is_dir():
        add(('G-07', '不合格', '缺 _db 目录'))
    if len(_md_files(p)) >= 5 and not facts and not todos and '骨架新建' not in md('README.md') and lib != '示例项目':
        add(('G-07', '不合格', f'库有 {len(_md_files(p))} 篇文档，但 fact 与 todo 全空（空转）'))

    sv = _meta_get(c, 'schema_version', '')
    if sv != SCHEMA_VERSION:
        add(('G-11', '不合格', f'schema_version={sv or "缺失"}，工具版本={SCHEMA_VERSION}'))

    # 标记块未投影：写进了 MD 却没进 DB，ask 永远命中不到（P36）
    marks = scan_marks(pool, lib)
    if marks:
        live_st = {f['statement'] for f in facts if f['status'] == '有效'}
        met_st = {(m['statement'], m['name']) for m in metrics}
        pend = []
        for mk in marks:
            if mk['table'] == 'fact':
                if mk['statement'] not in live_st:
                    pend.append(mk)
            else:
                key = (mk['statement'], mk['attrs'].get('name') or mk['attrs'].get('topic') or '')
                if key not in met_st:
                    pend.append(mk)
        if pend:
            add(('G-16', '需补正',
                 f'有 {len(pend)} 个标记块还没投影（首个：{pend[0]["source"]}:{pend[0]["line"]}）——跑 db sync'))

    # 留痕 / event 对照
    logf = Path(pool).resolve() / '_AI助手信息' / '工作留痕' / f'{day}.md'
    log_txt = logf.read_text(encoding='utf-8', errors='replace') if logf.is_file() else ''
    touched, recent = 0, 0
    for f in _md_files(p):
        if _is_generated(f):
            # 00-7 这类工具生成的文档每天都会被重刷，把它算成"有人改了正文"会让每个库
            # 天天报 G-01/G-12（喊久了自己就麻木了，机制等于没有）。只管人工写的内容。
            continue
        mt = time.strftime('%Y-%m-%d', time.localtime(f.stat().st_mtime))
        if mt == day:
            touched += 1
    today_events = [e for e in events if e['day'] == day]
    if touched and lib not in log_txt:
        add(('G-01', '不合格', f'今天有 {touched} 篇被改，但当日留痕里没有「{lib}」'))
    if lib in log_txt and not today_events:
        add(('G-02', '不合格', '当日留痕提到本库，但 event 今天 0 行'))
    if touched and not today_events:
        add(('G-12', '不合格', f'今天有 {touched} 篇变更，event 为 0（空转）'))

    # 更正必须留推翻记录（"更正于 <日期>"这种真更正才算；规则说明里引用的那句话不算）
    has_zheng = False
    for f in _md_files(p)[:200]:
        if _is_generated(f):
            continue
        t = md(f.relative_to(p).as_posix())
        if re.search(r'更正于\s*(?:\d{4}|20\d\d[-./年])', t) or '已推翻' in t:
            has_zheng = True
            break
    if has_zheng and facts and not any(f['status'] == '已推翻' for f in facts):
        add(('G-03', '不合格', '正文出现「更正于」，但没有任何「已推翻」的 fact（旧结论没登记推翻）'))

    # 08 实测数字 / metric
    hit08 = 0
    for f in p.glob('08_*/*.md'):
        if re.search(r'(实测|耗时|共)\s*[0-9.]+\s*(秒|ms|MB|KB|篇|条)', f.read_text(encoding='utf-8', errors='replace')):
            hit08 += 1
    if hit08 and not metrics:
        add(('G-04', '需补正', f'08 篇有 {hit08} 处实测数字，但 metric 表 0 行'))

    # 11 台账 / artifact
    t11 = p / '11_项目成果'
    if t11.is_dir():
        rows11 = sum(1 for f in t11.rglob('*.md')
                     for ln in f.read_text(encoding='utf-8', errors='replace').splitlines()
                     if re.match(r'^\|\s*D\d+', ln))
        if rows11 and not arts and facts:
            add(('G-06', '需补正', f'11 台账有 {rows11} 行成果，但 artifact 表 0 行'))

    # 豁免
    for m in re.finditer(r'【豁免申请】\s*(EX-\d{8}-\d+)', log_txt):
        ex = m.group(1)
        t04 = next(iter(p.glob('00_*/*00-4*.md')), None)
        body = t04.read_text(encoding='utf-8', errors='replace') if t04 and t04.is_file() else ''
        if ex not in body:
            add(('G-10', '不合格', f'留痕有豁免 {ex}，但 00-4 没有 E 类行'))

    # 体量与保真率
    k3 = 1.0
    if facts:
        ok = sum(1 for f in facts if find_quote(md(f['source_path']), f['statement']))
        k3 = ok / len(facts)
    k6 = (sum(1 for f in facts if f['claim_type'].strip()) / len(facts)) if facts else 1.0
    res['kpi'] = {'K3_投影保真率': round(k3, 3), 'K6_类型完整率': round(k6, 3)}
    c.close()

    bad = [i for i in res['items'] if i[1] == '不合格']
    fix = [i for i in res['items'] if i[1] == '需补正']
    res['verdict'] = '不合格' if bad else ('需补正' if fix else '合格')
    return res


def check_pool(pool, libs: list[str] | None = None, day: str | None = None) -> list[dict]:
    root = Path(pool).resolve()
    names = libs or [d.name for d in sorted(root.iterdir())
                     if d.is_dir() and not d.name.startswith(('_', '.'))]
    return [check_lib(pool, n, day) for n in names]


# ---------------------------------------------------------------- export
def export_lib(pool, lib: str) -> dict:
    p = lib_path(pool, lib)
    out = p / '_db' / 'export'
    out.mkdir(parents=True, exist_ok=True)
    c = connect(pool, lib)
    n = 0
    for table in ('fact', 'metric', 'todo', 'event', 'artifact', 'contradiction'):
        rows = c.execute(f'SELECT * FROM {table} WHERE lib=?', (lib,)).fetchall()
        fp = out / f'{table}.csv'
        with fp.open('w', encoding='utf-8-sig', newline='') as fh:
            if rows:
                w = csv.DictWriter(fh, fieldnames=rows[0].keys())
                w.writeheader()
                for r in rows:
                    w.writerow(dict(r))
            else:
                fh.write('（空）\n')
        n += len(rows)
    c.close()
    (out / 'README.md').write_text(
        f'# `{lib}` 数据副本（{_today()}）\n\n'
        '由 `python pool.py db export` 生成。**只读快照**，不要手改；'
        '真正的数据在 `../' + lib + '.db`。换机或误删时用它核对、重建。\n', encoding='utf-8')
    return {'lib': lib, 'out': str(out), 'rows': n}
