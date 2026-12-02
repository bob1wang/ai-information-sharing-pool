# -*- coding: utf-8 -*-
"""本地服务：浏览 / 检索 / 体检 / 导出 / 初始化 / 设置。仅监听 127.0.0.1。

对池只读——只有显式的 init / newlib / import / export 会写盘。
"""
from __future__ import annotations

import json
import mimetypes
import os
import shutil
import string
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import md2html
from .check import annotate_pool, check_pool
from .pack import export_libs, import_package, inspect_package
from .scan import extract_decisions, extract_timeline, extract_todos, read_text, scan_pool
from .search import Searcher

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
WEB = TOOL / 'web'
DATA = TOOL / 'data'
POOL_PY = TOOL / 'pool.py'


def load_cfg() -> dict:
    p = DATA / 'config.json'
    if p.exists():
        try:
            return json.loads(p.read_text(encoding='utf-8'))
        except Exception:
            pass
    return {}


def save_cfg(cfg: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    (DATA / 'config.json').write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')


class Context:
    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self.data = DATA
        self.data.mkdir(parents=True, exist_ok=True)
        self.searcher = Searcher(self.root, self.data / 'pool.db')
        self._pool = None
        self._pool_at = 0
        self._lock = threading.Lock()

    def pool(self, max_age=3.0):
        now = time.time()
        if self._pool is None or now - self._pool_at > max_age:
            with self._lock:
                if self._pool is None or now - self._pool_at > max_age:
                    self._pool = annotate_pool(scan_pool(self.root))
                    self._pool_at = now
        return self._pool

    def invalidate(self):
        self._pool = None

    def switch(self, root: str) -> dict:
        self.root = Path(root).expanduser().resolve()
        self.searcher = Searcher(self.root, self.data / 'pool.db')
        self._pool = None
        self._pool_at = 0
        return self.searcher.build()


def safe_path(root: Path, rel: str) -> Path | None:
    rel = urllib.parse.unquote(rel or '')
    p = (root / rel).resolve()
    try:
        p.relative_to(root)
    except ValueError:
        return None
    return p


def _py() -> str:
    return sys.executable or 'python'


def run_pool(*args, timeout=180):
    """调用 pool.py 的某个子命令，返回 (ok, output)。"""
    try:
        r = subprocess.run([_py(), str(POOL_PY), *[str(a) for a in args]],
                           cwd=str(TOOL), capture_output=True, timeout=timeout)
        out = (r.stdout or b'').decode('utf-8', 'replace') + (r.stderr or b'').decode('utf-8', 'replace')
        return r.returncode == 0, out.strip()
    except Exception as e:  # noqa: BLE001
        return False, f'{type(e).__name__}: {e}'


class Handler(BaseHTTPRequestHandler):
    ctx: Context = None  # type: ignore
    server_version = 'PoolSvc/1.0'

    def log_message(self, fmt, *args):
        pass

    # ---------- 基础响应 ----------
    def _send(self, code, body: bytes, ctype='application/json; charset=utf-8', extra=None):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode('utf-8'))

    def _err(self, code, msg):
        self._json({'ok': False, 'error': msg}, code)

    def _body(self, limit=256 * 1024 * 1024) -> bytes:
        n = int(self.headers.get('Content-Length') or 0)
        if n <= 0:
            return b''
        left, buf = min(n, limit), bytearray()
        while left > 0:
            chunk = self.rfile.read(min(65536, left))
            if not chunk:
                break
            buf += chunk
            left -= len(chunk)
        return bytes(buf)

    def _json_body(self) -> dict:
        raw = self._body(2 * 1024 * 1024)
        if not raw:
            return {}
        try:
            return json.loads(raw.decode('utf-8'))
        except Exception:
            return {}

    # ---------- 路由 ----------
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        path = u.path
        try:
            if path in ('/', '/index.html'):
                return self._static('index.html')
            if path.startswith('/static/'):
                return self._static(path[len('/static/'):])

            if path == '/api/health':
                return self._json({'ok': True, 'root': str(self.ctx.root),
                                   'time': time.strftime('%F %T'), 'version': '1.0'})
            if path == '/api/pool':
                return self._json(self.ctx.pool())
            if path == '/api/check':
                return self._json(check_pool(self.ctx.root))
            if path == '/api/timeline':
                return self._json(extract_timeline(self.ctx.root)[:300])
            if path == '/api/todos':
                return self._json(extract_todos(self.ctx.root))
            if path == '/api/decisions':
                return self._json(extract_decisions(self.ctx.root))
            if path == '/api/doc':
                return self._doc(q.get('path', [''])[0])
            if path == '/api/search':
                return self._json(self.ctx.searcher.search(q.get('q', [''])[0],
                                                           q.get('lib', [''])[0],
                                                           int(q.get('limit', ['30'])[0])))
            if path == '/api/file':
                return self._file(q.get('path', [''])[0])
            if path == '/api/export':
                return self._export(q.get('libs', [''])[0])
            if path == '/api/reindex':
                self.ctx.invalidate()
                return self._json(self.ctx.searcher.build())
            if path == '/api/settings':
                return self._settings_get()
            if path == '/api/browse':
                return self._browse(q.get('path', [''])[0])
            if path == '/api/backup':
                return self._backup_status(q.get('action', ['status'])[0])
            if path == '/api/doctor':
                ok, out = run_pool('doctor', timeout=60)
                return self._json({'ok': ok, 'output': out})
            return self._err(404, 'not found')
        except Exception as e:  # noqa: BLE001
            return self._err(500, f'{type(e).__name__}: {e}')

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        path = u.path
        try:
            if path == '/api/settings':
                return self._settings_set(self._json_body())
            if path == '/api/switch':
                return self._switch(self._json_body())
            if path == '/api/newpool':
                return self._newpool(self._json_body())
            if path == '/api/newlib':
                return self._newlib(self._json_body())
            if path == '/api/import':
                return self._import(q.get('strategy', ['incoming'])[0],
                                    q.get('name', ['package.poolpkg'])[0])
            return self._err(404, 'not found')
        except Exception as e:  # noqa: BLE001
            return self._err(500, f'{type(e).__name__}: {e}')

    # ---------- 静态 ----------
    def _static(self, rel):
        p = safe_path(WEB, rel)
        if not p or not p.is_file():
            return self._err(404, 'static missing: ' + rel)
        ctype = mimetypes.guess_type(str(p))[0] or 'application/octet-stream'
        if ctype.startswith('text/') or ctype in ('application/javascript',):
            ctype += '; charset=utf-8'
        self._send(200, p.read_bytes(), ctype)

    # ---------- 池内容 ----------
    def _doc(self, rel):
        p = safe_path(self.ctx.root, rel)
        if not p or not p.is_file():
            return self._err(404, 'doc not found')
        if p.suffix.lower() != '.md':
            return self._err(400, 'not markdown')
        txt = read_text(p)
        base = p.parent.relative_to(self.ctx.root).as_posix()
        if base == '.':
            base = ''
        html = md2html.render(txt, base)
        head = txt[:400]
        meta = {}
        for k in ('版本', '最后核对', '结构合规', '维护者'):
            import re
            m = re.search(rf'{k}\*\*[：:]\s*([^｜|\n]+)', head)
            if m:
                meta[k] = m.group(1).strip(' *')
        ol = md2html.outline(txt)
        st = p.stat()
        self._json({
            'path': rel, 'title': ol[0]['text'] if ol else p.stem,
            'html': html, 'outline': ol, 'meta': meta,
            'bytes': st.st_size,
            'mtime': time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime)),
            'mtime_ts': int(st.st_mtime),
        })

    def _file(self, rel):
        p = safe_path(self.ctx.root, rel)
        if not p or not p.is_file():
            return self._err(404, 'file not found')
        ctype = mimetypes.guess_type(str(p))[0] or 'application/octet-stream'
        self._send(200, p.read_bytes(), ctype)

    def _export(self, libs_csv):
        libs = [x for x in libs_csv.split(',') if x.strip()] if libs_csv else []
        name = f'pool-{"-".join(libs) if libs else "all"}-{time.strftime("%Y%m%d-%H%M")}.poolpkg'
        tmp = Path(tempfile.gettempdir()) / name
        info = export_libs(self.ctx.root, libs, tmp)
        data = tmp.read_bytes()
        tmp.unlink(missing_ok=True)
        self._send(200, data, 'application/zip', {
            'Content-Disposition': f'attachment; filename="{urllib.parse.quote(name)}"',
            'X-Pool-Info': urllib.parse.quote(json.dumps(info, ensure_ascii=False))})

    # ---------- 设置 ----------
    def _settings_get(self):
        cfg = load_cfg()
        rclone = shutil.which('rclone')
        return self._json({
            'ok': True,
            'pool': str(self.ctx.root),
            'config_pool': cfg.get('pool', ''),
            'port': cfg.get('port', 8765),
            'backup': cfg.get('backup', {}),
            'rclone': rclone or '',
            'tool': str(TOOL),
            'python': _py(),
            'version': '1.0',
        })

    def _settings_set(self, body: dict):
        cfg = load_cfg()
        changed_pool = False
        pool = (body.get('pool') or '').strip()
        if pool:
            p = Path(pool).expanduser().resolve()
            if not p.is_dir():
                return self._err(400, f'池目录不存在：{p}')
            if p != self.ctx.root:
                cfg['pool'] = str(p)
                self.ctx.switch(str(p))
                changed_pool = True
        if body.get('port'):
            cfg['port'] = int(body['port'])
        if isinstance(body.get('backup'), dict):
            b = cfg.get('backup') or {}
            b.update({k: v for k, v in body['backup'].items() if v is not None})
            cfg['backup'] = b
        save_cfg(cfg)
        return self._json({'ok': True, 'pool': str(self.ctx.root), 'changed_pool': changed_pool,
                           'note': '端口改动需重启服务生效' if body.get('port') else ''})

    def _switch(self, body: dict):
        p = Path((body.get('path') or '').strip()).expanduser().resolve()
        if not p.is_dir():
            return self._err(400, f'目录不存在：{p}')
        cfg = load_cfg()
        cfg['pool'] = str(p)
        save_cfg(cfg)
        st = self.ctx.switch(str(p))
        return self._json({'ok': True, 'pool': str(p), 'index': st})

    def _browse(self, path):
        raw = urllib.parse.unquote(path or '').strip()
        if not raw:
            dirs = []
            for ch in string.ascii_uppercase:
                d = Path(f'{ch}:\\')
                if d.exists():
                    dirs.append({'name': f'{ch}:\\', 'path': str(d)})
            home = Path.home()
            return self._json({'ok': True, 'path': '', 'parent': '', 'dirs': dirs,
                               'home': str(home),
                               'quick': [{'name': '桌面', 'path': str(home / 'Desktop')},
                                         {'name': '文档', 'path': str(home / 'Documents')},
                                         {'name': '用户目录', 'path': str(home)}]})
        p = Path(raw).expanduser()
        if not p.is_dir():
            return self._err(400, f'不是目录：{p}')
        p = p.resolve()
        dirs = []
        try:
            for c in sorted(p.iterdir(), key=lambda x: x.name.lower()):
                if c.is_dir() and not c.name.startswith('.'):
                    dirs.append({'name': c.name, 'path': str(c),
                                 'pool': (c / 'README.md').exists() and (c / '_AI助手信息').is_dir(),
                                 'empty': not any(c.iterdir())})
        except PermissionError:
            return self._err(403, '无权限读取该目录')
        parent = str(p.parent) if p.parent != p else ''
        return self._json({'ok': True, 'path': str(p), 'parent': parent, 'dirs': dirs,
                           'is_pool': (p / 'README.md').exists() and (p / '_AI助手信息').is_dir()})

    def _backup_status(self, action):
        cfg = load_cfg()
        rc = shutil.which('rclone')
        b = cfg.get('backup') or {}
        if action == 'test':
            if not rc:
                return self._json({'ok': False, 'output': '未安装 rclone：先装 rclone 再测连接'})
            remote = b.get('remote') or 'r2'
            bucket = b.get('bucket') or ''
            if not bucket:
                return self._json({'ok': False, 'output': '还没填 bucket'})
            try:
                r = subprocess.run([rc, 'lsd', f'{remote}:{bucket}', '--max-depth', '1'],
                                   capture_output=True, timeout=25)
                out = (r.stdout or b'').decode('utf-8', 'replace') + (r.stderr or b'').decode('utf-8', 'replace')
                return self._json({'ok': r.returncode == 0, 'output': out.strip()[:2000]})
            except Exception as e:  # noqa: BLE001
                return self._json({'ok': False, 'output': f'{type(e).__name__}: {e}'})
        if action in ('push', 'pull', 'ls'):
            if not b.get('enabled'):
                return self._json({'ok': False, 'output': '备份未启用：先在设置里打开开关并填 bucket'})
            ok, out = run_pool('backup', self.ctx.root, action, timeout=600)
            return self._json({'ok': ok, 'output': out[-4000:]})
        return self._json({'ok': True, 'rclone': rc or '', 'backup': b,
                           'target': f"{b.get('remote') or 'r2'}:{b.get('bucket') or '（未填）'}/{b.get('prefix') or ''}"})

    # ---------- 建池 / 建库 / 导入 ----------
    def _newpool(self, body: dict):
        raw = (body.get('path') or '').strip()
        if not raw:
            return self._err(400, '请先选目录')
        target = Path(raw).expanduser().resolve()
        if target.exists() and any(target.iterdir()):
            return self._err(400, '目标目录非空，换个空目录（不会覆盖已有内容）')
        name = (body.get('name') or target.name or 'AI 信息共享池').strip()
        owner = (body.get('owner') or os.environ.get('USERNAME') or '我').strip()
        demo = '--demo' if body.get('demo', True) else '--no-demo'
        ok, out = run_pool('init', target, '--name', name, '--owner', owner, demo, '--yes')
        if not ok:
            return self._json({'ok': False, 'output': out}, 500)
        cfg = load_cfg()
        cfg['pool'] = str(target)
        cfg.setdefault('port', 8765)
        save_cfg(cfg)
        st = self.ctx.switch(str(target))
        return self._json({'ok': True, 'pool': str(target), 'output': out, 'index': st})

    def _newlib(self, body: dict):
        name = (body.get('name') or '').strip()
        if not name:
            return self._err(400, '请填项目名')
        bad = set('\\/:*?"<>|')
        if bad & set(name) or name.startswith('.'):
            return self._err(400, '项目名不能含 \\ / : * ? " < > |')
        ok, out = run_pool('newlib', self.ctx.root, name)
        if not ok:
            return self._json({'ok': False, 'output': out}, 400)
        self.ctx.invalidate()
        return self._json({'ok': True, 'name': name, 'output': out,
                           'path': str(self.ctx.root / name)})

    def _import(self, strategy, filename):
        if strategy not in ('incoming', 'skip', 'versioned'):
            strategy = 'incoming'
        raw = self._body()
        if not raw:
            return self._err(400, '没有收到文件')
        tmp = Path(tempfile.gettempdir()) / (Path(filename).name or 'upload.poolpkg')
        tmp.write_bytes(raw)
        try:
            info = inspect_package(tmp)
            res = import_package(self.ctx.root, tmp, strategy=strategy)
            self.ctx.invalidate()
            return self._json({'ok': True, 'inspect': info, 'result': res})
        except Exception as e:  # noqa: BLE001
            return self._json({'ok': False, 'error': f'{type(e).__name__}: {e}'}, 400)
        finally:
            tmp.unlink(missing_ok=True)


def serve(root: str, port: int = 8765, open_browser: bool = True):
    Handler.ctx = Context(root)
    stats = Handler.ctx.searcher.build()
    print(f'[索引] {stats}')
    httpd = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    url = f'http://127.0.0.1:{port}/'
    print(f'[服务] 池：{root}')
    print(f'[服务] 打开：{url}   (Ctrl+C 停止)')
    if open_browser:
        try:
            import webbrowser
            threading.Timer(1.0, lambda: webbrowser.open(url)).start()
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print('\n[停止]')
    finally:
        httpd.server_close()
