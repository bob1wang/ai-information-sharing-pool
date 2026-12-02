# -*- coding: utf-8 -*-
"""项目包的导出 / 导入（.poolpkg = 带清单的 zip）。

导出：勾选项目库 → 打包（逐文件 sha256 + 体检结论），可单选可多选，也可整池。
导入：先预检（路径穿越 / 同名冲突），再按策略落地；默认不覆盖，落 _incoming。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
import zipfile
from pathlib import Path

from .check import check_library

SCHEMA = 1
SKIP = {'.git', 'node_modules', '__pycache__', '.venv'}


def sha256_of(p: Path) -> str:
    h = hashlib.sha256()
    with p.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def export_libs(root: str | Path, libs: list[str], out_path: str | Path) -> dict:
    root = Path(root)
    out_path = Path(out_path)
    if not libs:
        libs = [p.name for p in sorted(root.iterdir())
                if p.is_dir() and not p.name.startswith(('_', '.')) and p.name not in SKIP]
    manifest = {'schemaVersion': SCHEMA, 'type': 'pool-lib-package',
                'exportedAt': time.strftime('%Y-%m-%d %H:%M:%S'),
                'source': {'pool': root.name, 'root': str(root)},
                'libs': []}
    total_files = 0
    total_bytes = 0
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name in libs:
            lib = root / name
            if not lib.is_dir():
                continue
            files = []
            for p in sorted(lib.rglob('*')):
                if not p.is_file() or any(x in SKIP for x in p.parts):
                    continue
                rel = p.relative_to(root).as_posix()
                z.write(p, rel)
                files.append({'path': rel, 'size': p.stat().st_size, 'sha256': sha256_of(p)})
                total_files += 1
                total_bytes += p.stat().st_size
            try:
                chk = check_library(lib)
            except Exception:
                chk = {}
            manifest['libs'].append({'name': name, 'files': len(files), 'bytes': sum(f['size'] for f in files),
                                     'check': {'grade': chk.get('grade'), 'score': chk.get('score')},
                                     'fileList': files})
        manifest['totals'] = {'libs': len(manifest['libs']), 'files': total_files, 'bytes': total_bytes}
        z.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=1))
    return {'out': str(out_path), 'libs': [l['name'] for l in manifest['libs']],
            'files': total_files, 'bytes': total_bytes,
            'mb': round(out_path.stat().st_size / 1048576, 2)}


def inspect_package(pkg: str | Path) -> dict:
    pkg = Path(pkg)
    with zipfile.ZipFile(pkg) as z:
        names = z.namelist()
        bad = []
        for n in names:
            if n.startswith(('/', '\\')) or '..' in Path(n).parts or ':' in n:
                bad.append(n)
        manifest = {}
        if 'manifest.json' in names:
            manifest = json.loads(z.read('manifest.json').decode('utf-8'))
        tops = sorted({n.split('/')[0] for n in names if '/' in n and not n.startswith('manifest')})
    return {'package': str(pkg), 'entries': len(names), 'unsafe': bad,
            'libs': tops, 'manifest': manifest,
            'schema': manifest.get('schemaVersion'), 'exportedAt': manifest.get('exportedAt'),
            'totals': manifest.get('totals')}


def import_package(root: str | Path, pkg: str | Path, strategy: str = 'incoming') -> dict:
    """strategy: incoming(默认，冲突则落 _incoming) / skip(跳过冲突库) / versioned(改名并存)"""
    root = Path(root)
    pkg = Path(pkg)
    info = inspect_package(pkg)
    if info['unsafe']:
        return {'ok': False, 'error': '包含不安全路径，已拒绝', 'unsafe': info['unsafe']}

    stamp = time.strftime('%Y%m%d')
    result = []
    with zipfile.ZipFile(pkg) as z:
        for lib in info['libs']:
            target = root / lib
            exists = target.exists()
            if exists and strategy == 'skip':
                result.append({'lib': lib, 'action': 'skipped', 'note': '同名库已存在，按策略跳过'})
                continue
            if exists and strategy == 'versioned':
                newname = f'{lib}_{stamp}'
                target = root / newname
                action = f'并存为 {newname}'
            elif exists and strategy == 'incoming':
                target = root / '_incoming' / pkg.stem / lib
                action = f'落 _incoming/{pkg.stem}/{lib}'
            else:
                action = '落地'
            for n in z.namelist():
                if n == 'manifest.json' or not n.startswith(lib + '/'):
                    continue
                dst = target.parent / Path(n)
                dst.parent.mkdir(parents=True, exist_ok=True)
                with z.open(n) as src, dst.open('wb') as f:
                    shutil.copyfileobj(src, f)
            chk = check_library(target) if target.is_dir() else {}
            result.append({'lib': lib, 'action': action, 'path': str(target),
                           'grade': chk.get('grade'), 'docs': chk.get('docs')})
    return {'ok': True, 'package': pkg.name, 'strategy': strategy, 'items': result}
