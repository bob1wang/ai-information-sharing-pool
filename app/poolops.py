# -*- coding: utf-8 -*-
"""池内库自动扫描与项目归档。

- scan：发现池根下「像库但未登记」的目录（有 README 或 00_* 索引、非下划线开头），
  自动登记门禁、初始化 _db、生成 00-7，并在根 README 记一行。
- archive：把库整体移入 `_归档/<库名>/`（扫描器会跳过下划线目录），从门禁清单移除，
  文件不删除，可 restore 恢复。
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

ARCHIVE_DIR = '_归档'
MANIFEST_REL = '_AI助手信息/规范/门禁清单.json'


def _root(pool) -> Path:
    return Path(pool).resolve()


def _is_lib_dir(p: Path) -> bool:
    """判断一个目录是不是项目库：有 README.md，或有 00 开头的索引目录。"""
    if not p.is_dir() or p.name.startswith(('_', '.')):
        return False
    if (p / 'README.md').is_file():
        return True
    return any(c.is_dir() and c.name.startswith('00') for c in p.iterdir())


def _manifest(root: Path) -> tuple[Path, dict]:
    p = root / MANIFEST_REL
    try:
        man = json.loads(p.read_text(encoding='utf-8')) if p.is_file() else {}
    except Exception:
        man = {}
    man.setdefault('gated_libs', [])
    return p, man


def _save_manifest(p: Path, man: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(man, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def _append_readme(root: Path, line: str) -> None:
    """在根 README 末尾维护「## 库登记（自动）」段，只追加不改旧内容。"""
    f = root / 'README.md'
    if not f.is_file():
        return
    txt = f.read_text(encoding='utf-8')
    head = '## 库登记（自动）'
    if head not in txt:
        txt = txt.rstrip() + f'\n\n{head}\n\n> 由 `pool scan` / `pool archive` 自动追加，记录库的纳入与归档。\n'
    if line not in txt:
        txt = txt.rstrip() + '\n' + line + '\n'
    f.write_text(txt, encoding='utf-8')


def _note_log(root: Path, title: str, body: str) -> None:
    f = root / '_AI助手信息' / '工作留痕' / f"{time.strftime('%Y-%m-%d')}.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    with f.open('a', encoding='utf-8') as fh:
        fh.write(f"\n## {time.strftime('%H:%M')} · {title}\n\n{body}\n")


def discover(pool) -> list[str]:
    """返回池根下未登记门禁的库目录名。"""
    root = _root(pool)
    _, man = _manifest(root)
    known = set(man['gated_libs'])
    return sorted(p.name for p in root.iterdir() if _is_lib_dir(p) and p.name not in known)


def scan_register(pool, apply: bool = True) -> dict:
    """扫描并（apply=True 时）登记新库：门禁 + _db + 00-7 + README 一行 + 留痕。"""
    from . import db as dbmod
    from . import aientry

    root = _root(pool)
    new = discover(pool)
    done = []
    if apply:
        man_p, man = _manifest(root)
        for name in new:
            if name not in man['gated_libs']:
                man['gated_libs'].append(name)
            try:
                dbmod.init_lib(root, name)
            except Exception:
                pass
            try:
                aientry.gen_lib(root, root / name)
            except Exception:
                pass
            line = f"- {time.strftime('%Y-%m-%d')} 纳入 `{name}`（pool scan 自动登记：门禁 + _db + 00-7）"
            _append_readme(root, line)
            _note_log(root, f'自动纳入项目库「{name}」',
                      f'- **操作**：pool scan 发现未登记库「{name}」，已登记门禁、初始化 _db、生成 00-7')
            done.append(name)
        if done:
            _save_manifest(man_p, man)
    return {'found': new, 'registered': done}


def archive_lib(pool, name: str) -> dict:
    """把库移入 _归档/<库名>/，从门禁清单移除；文件保留，可 restore。"""
    root = _root(pool)
    src = root / name
    if not src.is_dir():
        return {'ok': False, 'error': f'库不存在：{name}'}
    if name.startswith(('_', '.')):
        return {'ok': False, 'error': f'不是可归档的库目录：{name}'}
    dst_root = root / ARCHIVE_DIR
    dst = dst_root / name
    if dst.exists():
        return {'ok': False, 'error': f'归档区已有同名目录：{ARCHIVE_DIR}/{name}'}
    dst_root.mkdir(exist_ok=True)
    shutil.move(str(src), str(dst))
    man_p, man = _manifest(root)
    if name in man['gated_libs']:
        man['gated_libs'].remove(name)
        _save_manifest(man_p, man)
    line = f"- {time.strftime('%Y-%m-%d')} 归档 `{name}` → `{ARCHIVE_DIR}/{name}`（pool archive，文件保留，可 pool restore 恢复）"
    _append_readme(root, line)
    _note_log(root, f'归档项目库「{name}」',
              f'- **操作**：pool archive 移入 `{ARCHIVE_DIR}/{name}`，已从门禁清单移除；可 `pool restore "{name}"` 恢复')
    return {'ok': True, 'from': name, 'to': f'{ARCHIVE_DIR}/{name}'}


def restore_lib(pool, name: str) -> dict:
    """从 _归档/<库名>/ 恢复回池根并重新登记门禁。"""
    root = _root(pool)
    src = root / ARCHIVE_DIR / name
    dst = root / name
    if not src.is_dir():
        return {'ok': False, 'error': f'归档中无此库：{ARCHIVE_DIR}/{name}'}
    if dst.exists():
        return {'ok': False, 'error': f'池根已有同名目录：{name}，无法恢复'}
    shutil.move(str(src), str(dst))
    man_p, man = _manifest(root)
    if name not in man['gated_libs']:
        man['gated_libs'].append(name)
        _save_manifest(man_p, man)
    line = f"- {time.strftime('%Y-%m-%d')} 恢复 `{name}`（从 `{ARCHIVE_DIR}` 回到池根，pool restore）"
    _append_readme(root, line)
    _note_log(root, f'恢复项目库「{name}」',
              f'- **操作**：pool restore 从 `{ARCHIVE_DIR}/{name}` 移回池根，已重新登记门禁')
    return {'ok': True, 'name': name}


def list_archived(pool) -> list[str]:
    d = _root(pool) / ARCHIVE_DIR
    if not d.is_dir():
        return []
    return sorted(p.name for p in d.iterdir() if p.is_dir() and not p.name.startswith('.'))
