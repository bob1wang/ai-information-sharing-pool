# -*- coding: utf-8 -*-
"""云备份：封装 rclone（不自己实现 S3 签名）。

用户的决定是 Cloudflare R2（S3 兼容，10 GB 免费额度）。
本模块只做三件事：写配置、调 rclone、给出人话错误提示。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / 'data'
CONFIG = DATA / 'config.json'

DEFAULT = {
    'pool': '',
    'port': 8765,
    'backup': {
        'remote': 'r2',            # rclone remote 名，需先用 rclone config 建好（S3 类型）
        'bucket': '',              # 例如 ai-info-pool
        'prefix': 'ai-info-pool',  # bucket 内的目录前缀
        'exclude': ['.git', 'data/pool.db', 'node_modules', '__pycache__'],
    },
}


def load_config() -> dict:
    if CONFIG.exists():
        try:
            cfg = json.loads(CONFIG.read_text(encoding='utf-8'))
        except Exception:
            cfg = {}
    else:
        cfg = {}
    out = json.loads(json.dumps(DEFAULT))
    for k, v in cfg.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


def save_config(cfg: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')


def rclone() -> str | None:
    exe = shutil.which('rclone')
    if exe:
        return exe
    for p in (r'C:\Program Files\rclone\rclone.exe', r'C:\rclone\rclone.exe',
              str(Path.home() / 'rclone.exe')):
        if Path(p).exists():
            return p
    return None


def _target(cfg: dict, sub: str = '') -> str:
    b = cfg['backup']
    parts = [p for p in (b.get('prefix', '').strip('/'), sub) if p]
    return f"{b['remote']}:{b['bucket']}/{'/'.join(parts)}".rstrip('/')


def _run(args: list[str], dry: bool = False) -> int:
    exe = rclone()
    if not exe:
        print('✗ 没找到 rclone。请先安装：https://rclone.org/downloads/')
        print('  装好后执行一次 `rclone config`，新建一个 S3 类型 remote 指向 Cloudflare R2。')
        return 3
    cmd = [exe] + args
    print('$', ' '.join(cmd))
    if dry:
        print('  （--dry-run，不实际传输）')
        return 0
    try:
        return subprocess.call(cmd)
    except KeyboardInterrupt:
        return 130


def _guard(cfg: dict) -> bool:
    if not cfg['backup'].get('bucket'):
        print('✗ 还没配置 bucket。先运行：')
        print('  python pool.py backup <池目录> init --bucket <你的bucket名> [--remote r2] [--prefix ai-info-pool]')
        return False
    return True


def push(root: str | Path, cfg: dict, dry: bool = False) -> int:
    root = Path(root).resolve()
    if not _guard(cfg):
        return 2
    args = ['sync', str(root), _target(cfg), '--progress', '--transfers', '8']
    for pat in cfg['backup'].get('exclude', []):
        args += ['--exclude', pat]
    print(f'[备份] 池 → {_target(cfg)}')
    return _run(args, dry)


def pull(root: str | Path, cfg: dict, dry: bool = False) -> int:
    root = Path(root).resolve()
    if not _guard(cfg):
        return 2
    args = ['copy', _target(cfg), str(root), '--progress', '--transfers', '8']
    print(f'[恢复] {_target(cfg)} → 池')
    return _run(args, dry)


def ls(cfg: dict) -> int:
    if not _guard(cfg):
        return 2
    return _run(['lsjson', _target(cfg), '--max-depth', '1'])


def check(cfg: dict) -> int:
    exe = rclone()
    print(f'rclone：{exe or "未安装"}')
    if exe:
        subprocess.call([exe, 'version'])
    b = cfg['backup']
    print(f'remote：{b["remote"]}  bucket：{b["bucket"] or "（未填）"}  prefix：{b.get("prefix", "")}')
    print(f'目标：{_target(cfg) if b.get("bucket") else "（未配置）"}')
    print('配置 R2 的步骤：')
    print('  1) 在 Cloudflare 控制台 R2 → 创建 bucket，记下 Account ID')
    print('  2) rclone config → n → 名字填 %s → 存储类型选 s3 → provider 选 Cloudflare' % b['remote'])
    print('     → access_key_id / secret_access_key 用 R2 的 API Token')
    print('     → endpoint 填 https://<ACCOUNT_ID>.r2.cloudflarestorage.com')
    print('  3) python pool.py backup <池目录> init --bucket <bucket名>')
    print('  4) python pool.py backup <池目录> push')
    return 0


def init(pool: str | Path, remote: str, bucket: str, prefix: str) -> int:
    cfg = load_config()
    cfg['pool'] = str(Path(pool).resolve())
    cfg['backup'].update({'remote': remote, 'bucket': bucket, 'prefix': prefix})
    save_config(cfg)
    print(f'已写入 {CONFIG}')
    print(json.dumps(cfg, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print('用法: pool.py backup <池目录> {init|push|pull|ls|check}')
        return 2
    pool, cmd = argv[0], argv[1]
    cfg = load_config()
    opts = dict(zip(argv[2::2], argv[3::2]))
    if cmd == 'init':
        return init(pool, opts.get('--remote', 'r2'), opts.get('--bucket', ''),
                    opts.get('--prefix', 'ai-info-pool'))
    if cmd == 'push':
        return push(pool, cfg, '--dry-run' in argv)
    if cmd == 'pull':
        return pull(pool, cfg, '--dry-run' in argv)
    if cmd == 'ls':
        return ls(cfg)
    if cmd == 'check':
        return check(cfg)
    print('未知子命令：', cmd)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
