# -*- coding: utf-8 -*-
"""构建免装 Python 的单文件 pool.exe（A03）。

用法：python tools/build_exe.py
产物：dist/pool.exe（约 9 MB，内含 web/templates/kit）＋ dist/data/config.json（若本机已有配置）
注意：pool.exe 是构建产物，改完 pool.py/app/web 后必须重跑本脚本。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
DIST = HERE / 'dist'
BUILD = Path(tempfile.gettempdir()) / 'pool_exe_build'


def main() -> int:
    cmd = [
        sys.executable, '-m', 'PyInstaller', '-F', '-n', 'pool',
        '--distpath', str(BUILD / 'dist'),
        '--workpath', str(BUILD / 'work'),
        '--specpath', str(BUILD),
        '--add-data', f'{HERE / "web"};web',
        '--add-data', f'{HERE / "kit"};kit',
        '--add-data', f'{HERE / "templates"};templates',
        '--hidden-import=app.server',
        '--hidden-import=app.site',
        '--hidden-import=app.paths',
        str(HERE / 'pool.py'),
    ]
    print('构建命令：', ' '.join(cmd))
    r = subprocess.run(cmd, cwd=str(HERE))
    if r.returncode:
        print('✗ PyInstaller 构建失败')
        return r.returncode
    DIST.mkdir(exist_ok=True)
    src_exe = BUILD / 'dist' / 'pool.exe'
    dst_exe = DIST / 'pool.exe'
    shutil.copy2(src_exe, dst_exe)
    cfg = HERE / 'data' / 'config.json'
    if cfg.exists():
        (DIST / 'data').mkdir(exist_ok=True)
        shutil.copy2(cfg, DIST / 'data' / 'config.json')
    print(f'✓ 已输出 {dst_exe}（{dst_exe.stat().st_size / 1024 / 1024:.1f} MB）')
    print('  双击 启动.bat 即优先使用 dist\\pool.exe，无需 Python；'
          '无配置文件时启动可传池路径参数。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
