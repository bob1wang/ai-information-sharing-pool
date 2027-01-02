# -*- coding: utf-8 -*-
"""本地服务：浏览 / 检索 / 体检 / 导出 / 初始化 / 设置。仅监听 127.0.0.1。

对池只读——只有显式的 init / newlib / import / export 会写盘。
"""
from __future__ import annotations

import json
import mimetypes
import os
import string
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import md2html
from .check import annotate_pool, check_pool
from .pack import export_libs, import_package, inspect_package
from .scan import extract_decisions, extract_timeline, extract_todos, read_text, scan_pool
from .search import Searcher
from .paths import DATA, FROZEN, HOME, RES

WEB = RES / 'web'
TOOL = HOME
POOL_PY = RES / 'pool.py'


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


FP_WINDOW = 1.5   # 目录指纹最多每 1.5s 重算一次：一次刷新会连发 pool/check/timeline/todos，共用同一次指纹
FP_SKIP = {'.git', 'node_modules', '__pycache__', '.venv'}   # _db 要纳入指纹：db add 后条数会变


def dir_fingerprint(root: Path) -> int:
    """目录指纹：只 stat 不读内容（Windows 下 scandir 自带 stat，约 0.25s / 千文件）。

    文件新增/删除/改名/内容改动（mtime 或 size 变化）都会让指纹变化；池没动就直接复用上次扫描结果。
    """
    h = 1469598103934665603
    stack = [str(root)]
    while stack:
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if e.name in FP_SKIP:
                            continue
                        h = ((h ^ hash(e.path)) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        st = e.stat(follow_symlinks=False)
                        h = ((h ^ hash(e.path)) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
                        h = ((h ^ (st.st_mtime_ns & 0xFFFFFFFFFFFFFFFF)) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
                        h = ((h ^ st.st_size) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
                except OSError:
                    continue
    return h


class Context:
    def __init__(self, root: str):
        self.root = Path(root).resolve()
        self.data = DATA
        self.data.mkdir(parents=True, exist_ok=True)
        self.searcher = Searcher(self.root, self.data / 'pool.db')
        self._cache = {}        # 指纹未变时，各接口直接从这里出
        self._fp = None         # 现有缓存对应的目录指纹
        self._fp_seen = 0.0     # 上次计算指纹的时间
        self._fp_now = None
        self._lock = threading.Lock()

    def _ensure(self):
        """必须在持锁状态下调用。指纹和缓存对不上就清缓存，让接口重新扫描。"""
        now = time.time()
        if self._fp_now is None or now - self._fp_seen > FP_WINDOW:
            self._fp_now = dir_fingerprint(self.root)
            self._fp_seen = now
        if self._fp_now != self._fp:
            self._cache.clear()
            self._fp = self._fp_now

    def _get(self, key: str, build):
        with self._lock:
            self._ensure()
            if key not in self._cache:
                self._cache[key] = build()
            return self._cache[key]

    def pool(self):
        """池结构。pool 与 check 一起算：体检只跑一次，两个接口共用。"""
        def build():
            chk = check_pool(self.root)
            self._cache['check'] = chk
            return annotate_pool(scan_pool(self.root), chk)
        return self._get('pool', build)

    def check(self):
        return self._get('check', lambda: check_pool(self.root))

    def timeline(self):
        return self._get('timeline', lambda: extract_timeline(self.root)[:300])

    def todos(self):
        return self._get('todos', lambda: extract_todos(self.root))

    def decisions(self):
        return self._get('decisions', lambda: extract_decisions(self.root))

    def invalidate(self):
        with self._lock:
            self._cache.clear()
            self._fp = None
            self._fp_now = None
            self._fp_seen = 0.0

    def switch(self, root: str) -> dict:
        self.root = Path(root).expanduser().resolve()
        self.searcher = Searcher(self.root, self.data / 'pool.db')
        self.invalidate()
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
    """调用 pool.py（打包后为 pool.exe 自身）的某个子命令，返回 (ok, output)。"""
    try:
        cmd = [sys.executable, *[str(a) for a in args]] if FROZEN else \
              [sys.executable, str(POOL_PY), *[str(a) for a in args]]
        r = subprocess.run(cmd, cwd=str(TOOL), capture_output=True, timeout=timeout)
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
    def _send(self, code, body: bytes, ctype='application/json; charset=utf-8', extra=None,
              cache='no-store'):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', cache)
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
                return self._json(self.ctx.check())
            if path == '/api/timeline':
                return self._json(self.ctx.timeline())
            if path == '/api/todos':
                return self._json(self.ctx.todos())
            if path == '/api/decisions':
                return self._json(self.ctx.decisions())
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
            if path == '/api/doctor':
                ok, out = run_pool('doctor', timeout=60)
                return self._json({'ok': ok, 'output': out})
            if path == '/api/archived':
                from . import poolops
                return self._json({'ok': True, 'libs': poolops.list_archived(self.ctx.root)})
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
            if path == '/api/scan':
                return self._scan()
            if path == '/api/archive':
                return self._archive(self._json_body())
            return self._err(404, 'not found')
        except Exception as e:  # noqa: BLE001
            return self._err(500, f'{type(e).__name__}: {e}')

    # ---------- 静态 ----------
    def _static(self, rel):
        p = safe_path(WEB, rel)
        if not p or not p.is_file():
            return self._err(404, 'static missing: ' + rel)
        ctype = mimetypes.guess_type(str(p))[0] or 'application/octet-stream'
        if ctype.startswith('text/') or ctype in ('application/javascript', 'image/svg+xml'):
            ctype += '; charset=utf-8'
        # 静态资源走 ETag 协商缓存：文件没改就 304，刷新不再重下 css/js
        st = p.stat()
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        if self.headers.get('If-None-Match') == etag:
            self.send_response(304)
            self.send_header('ETag', etag)
            self.send_header('Cache-Control', 'no-cache')
            self.end_headers()
            return
        self._send(200, p.read_bytes(), ctype, {'ETag': etag}, cache='no-cache')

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
        return self._json({
            'ok': True,
            'pool': str(self.ctx.root),
            'config_pool': cfg.get('pool', ''),
            'port': cfg.get('port', 8765),
            'tool': str(TOOL),
            'python': _py(),
            'version': '1.1',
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

    def _scan(self):
        from . import poolops
        r = poolops.scan_register(self.ctx.root, apply=True)
        if r['registered']:
            self.ctx.invalidate()
        return self._json({'ok': True, 'found': r['found'], 'registered': r['registered']})

    def _archive(self, body: dict):
        from . import poolops
        action = (body.get('action') or 'archive').strip()
        name = (body.get('name') or '').strip()
        if action == 'restore':
            r = poolops.restore_lib(self.ctx.root, name)
        else:
            r = poolops.archive_lib(self.ctx.root, name)
        if not r.get('ok'):
            return self._json({'ok': False, 'error': r.get('error', '')}, 400)
        self.ctx.invalidate()
        return self._json(r)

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


def _probe(port: int):
    """端口上若已有本工具的服务，返回它的 /api/pool；否则 None。"""
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/pool', timeout=2) as r:
            return json.loads(r.read().decode('utf-8'))
    except Exception:  # noqa: BLE001
        return None


def _same_root(a: str, b: str) -> bool:
    try:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    except Exception:  # noqa: BLE001
        return False


def serve(root: str, port: int = 8765, open_browser: bool = True):
    # 端口上已经在跑本工具的服务时，别再起第二个实例——直接打开浏览器。
    # 这是"双击打开信息池"的常态：上次的服务没关，重复双击不该报错。
    info = _probe(port)
    if info is not None:
        if _same_root(info.get('root', ''), root):
            url = f'http://127.0.0.1:{port}/'
            print(f'[已在运行] 这个池的服务就在这里：{url}')
            if open_browser:
                try:
                    import webbrowser
                    webbrowser.open(url)
                except Exception:  # noqa: BLE001
                    pass
            return 0
        # 端口被别的池占着：往后找一个空端口，不打断对方
        alt = None
        for p in range(port + 1, port + 20):
            if _probe(p) is None:
                alt = p
                break
        if alt is None:
            print(f'[占用] 端口 {port} 上是另一个池：{info.get("root")}，且 20 个端口内没有空位')
            return 2
        print(f'[占用] 端口 {port} 上是另一个池：{info.get("root")}，改用 {alt}')
        port = alt

    Handler.ctx = Context(root)
    try:
        from . import poolops
        auto = poolops.scan_register(root, apply=True)
        if auto['registered']:
            print(f'[扫描] 自动纳入 {len(auto["registered"])} 个新库：{"、".join(auto["registered"])}')
    except Exception as e:  # noqa: BLE001
        print(f'[扫描] 自动扫描跳过：{e}')
    stats = Handler.ctx.searcher.build()
    print(f'[索引] {stats}')
    try:
        httpd = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    except OSError as e:
        print(f'[失败] 端口 {port} 无法监听：{e}')
        return 2
    url = f'http://127.0.0.1:{port}/'
    print(f'[服务] 池：{root}')
    print(f'[服务] 打开：{url}   (Ctrl+C 停止)')
    # 后台预热一次扫描：浏览器打开时第一次加载不用等全池扫描
    threading.Thread(target=Handler.ctx.pool, daemon=True).start()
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
    return 0
