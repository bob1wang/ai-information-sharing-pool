# -*- coding: utf-8 -*-
"""构建免装 Python 的单文件 pool.exe 与便携 zip（A03 / GitHub Actions 共用）。

用法：python tools/build_exe.py
产物：
  dist/pool.exe                   约 9 MB，内置 web/templates（kit 存在时一并内嵌）
  dist/ai-info-pool-win64.zip      便携包：pool.exe + 启动.bat + README.md + LICENSE
  dist/data/config.json            仅本机存在 data/config.json 时复制，不进 zip / 仓库
注意：pool.exe 是构建产物，改完 pool.py/app/web 后必须重跑本脚本；
      CI 的 GitHub Actions 也是调用这同一个脚本，保证本地与远端产物一致。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
DIST = HERE / 'dist'
BUILD = Path(tempfile.gettempdir()) / 'pool_exe_build'
ZIP_NAME = 'ai-info-pool-win64.zip'

# GitHub Windows runner 默认 cp1252，打印中文提示会 UnicodeEncodeError
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, 'reconfigure'):
        try:
            _s.reconfigure(encoding='utf-8', errors='replace')
        except Exception:  # noqa: BLE001
            pass


def main() -> int:
    cmd = [
        sys.executable, '-m', 'PyInstaller', '-F', '-n', 'pool',
        '--distpath', str(BUILD / 'dist'),
        '--workpath', str(BUILD / 'work'),
        '--specpath', str(BUILD),
    ]
    # web/templates 是公开必备资源；kit 是本机私有快照，CI 干净 checkout 时不存在
    for d in ('web', 'templates', 'kit'):
        p = HERE / d
        if p.is_dir():
            cmd += ['--add-data', f'{p};{d}']
        elif d == 'kit':
            print('! 未找到 kit\\（公开版可省略，init 使用 templates\\）')
    cmd += [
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

    # 便携包只含公开文件，绝不带 data/、kit/、本机配置
    zip_path = DIST / ZIP_NAME
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as z:
        for name in ('pool.exe', '启动.bat', 'README.md', 'LICENSE'):
            src = dst_exe if name == 'pool.exe' else HERE / name
            z.write(src, name)
    print(f'✓ 已输出 {zip_path}（{zip_path.stat().st_size:,} 字节，含 4 个公开文件）')
    print('  双击 启动.bat 即优先使用 dist\\pool.exe，无需 Python；'
          '无配置文件时启动可传池路径参数。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
