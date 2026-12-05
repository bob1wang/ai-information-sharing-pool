# -*- coding: utf-8 -*-
"""AI 信息共享池工具 · 命令行入口

用法：
  python pool.py serve  <池目录> [--port 8765]      启动本地服务（浏览器查看）
  python pool.py check  <池目录>                    规范体检（七库红黄绿）
  python pool.py export <池目录> --libs A,B -o x.poolpkg   导出所选项目库
  python pool.py import <池目录> <包.poolpkg> [--strategy incoming|skip|versioned]
  python pool.py site   <池目录> -o <输出目录>      导出只读静态站（U 盘/内网可看）
  python pool.py newlib <池目录> <项目名>           按规范生成新项目库骨架
  python pool.py init   <新池目录> [--name 名称] [--owner 我] [--no-demo] [--yes]
                                                    从零搭一个标准池（新手入口，可带示例库）
  python pool.py doctor                            环境自检（Python/FTS5/模板/写权限/库路径）
  python pool.py db init|add|query|check|export <池目录> --lib 库名
                                                    每库微型数据库（MD 的切片索引 + 流水）
  python pool.py kit-snapshot <池目录>              把当前池的机制区固化为模板包
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import re
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# pythonw 启动时没有控制台，sys.stdout/stderr 是 None，任何 print 都会直接崩。
# "双击打开信息池"走的就是 pythonw，所以这里统一兜底到临时日志文件。
if sys.stdout is None or sys.stderr is None:
    import tempfile
    try:
        _log = open(Path(tempfile.gettempdir()) / 'pool_serve.log', 'a', encoding='utf-8', buffering=1)
    except Exception:  # noqa: BLE001
        class _Null:
            def write(self, *_a): return 0
            def flush(self): pass
        _log = _Null()
    if sys.stdout is None:
        sys.stdout = _log
    if sys.stderr is None:
        sys.stderr = _log

from app.check import check_pool, check_links   # noqa: E402
from app.pack import export_libs, import_package, inspect_package  # noqa: E402
from app.scan import scan_pool            # noqa: E402
from app import aientry, normalize, db as dbmod  # noqa: E402

KIT = HERE / 'kit'
TPL = HERE / 'templates'
DATA = HERE / 'data'
STD_SECS = [
    ('00', '索引与导读'), ('01', '整体架构'), ('02', '模块关系'), ('03', '实施过程'),
    ('04', '关键决策'), ('05', '问题与踩坑'), ('06', '解决方案'), ('07', '优化调整'),
    ('08', '效果与验证'), ('09', '运维SOP'), ('10', '原始资料'), ('11', '项目成果'),
]
DEMO_NAME = '示例项目'


def _w(s: str) -> int:
    return sum(2 if ord(c) > 127 else 1 for c in s)


def _pad(s: str, n: int, right: bool = False) -> str:
    s = str(s)
    gap = max(0, n - _w(s))
    return (' ' * gap + s) if right else (s + ' ' * gap)


def cmd_check(args):
    r = check_pool(args.pool)
    print(f'\nAI信息共享池 · 规范体检   {r["checked_at"]}')
    print(f'根目录：{r["root"]}   平均分：{r["avg_score"]}\n')
    cols = [('库', 16), ('文档', 5), ('骨架', 12), ('必备', 22), ('元信息', 7), ('溯源', 17), ('声明', 5), ('空', 3), ('分', 4), ('评级', 12)]
    print(''.join(_pad(c, w) for c, w in cols))
    print('-' * 100)
    for l in r['libraries']:
        row = [l['name'], l['docs'], l['skeleton'], l['required'], l['meta'], l['sxx'], l['dev'], l['empty_dirs'], l['score'], l['grade']]
        print(''.join(_pad(v, w) for v, (_, w) in zip(row, cols)))
    print('-' * 100)
    print(f'评级汇总：{r["grades"]}   需整改：{r["need_fix"] or "无"}')
    for l in r['libraries']:
        if l['issues'] and l['grade'] != '合规':
            print(f'  · {l["name"]}：' + '；'.join(l['issues']))
    return 0


def cmd_serve(args):
    from app.server import _probe, _same_root, serve
    # 这个池已经在跑：别再刷新一遍 00-7、也别起第二个实例，直接开浏览器。
    # "打开信息池"是高频随手动作，重复双击不该有副作用。
    running = _probe(args.port)
    if running is not None and _same_root(running.get('root', ''), args.pool):
        return serve(args.pool, args.port, open_browser=not args.no_browser)
    # 启动前先刷新每库的 AI 入口提示词：路径、文件清单、规矩都随工具版本走，
    # 免得"工具更新了、发给别的 AI 的还是旧提示词"（2026-12-04）。
    if not getattr(args, 'no_refresh_entry', False):
        try:
            if aientry.list_libs(Path(args.pool)):
                res = aientry.run(args.pool)
                n = sum(1 for r in res if r.get('action') in ('created', 'updated'))
                skip = sum(1 for r in res if r.get('action', '').startswith('skipped'))
                msg = f'· 已刷新 AI 入口提示词：{n} 个库'
                if skip:
                    msg += f'（{skip} 个手写 00-7 未覆盖）'
                print(msg)
        except Exception as e:
            print(f'! AI 入口刷新失败（不影响服务启动）：{e}')
    return serve(args.pool, args.port, open_browser=not args.no_browser)


def cmd_export(args):
    libs = [x.strip() for x in (args.libs or '').split(',') if x.strip()]
    out = args.out or f'pool-{args.libs.replace(",", "-") if args.libs else "all"}.poolpkg'
    info = export_libs(args.pool, libs, out)
    print(f'已导出：{info["out"]}')
    print(f'  包含 {len(info["libs"])} 个库：{"、".join(info["libs"]) or "（无）"}')
    print(f'  {info["files"]} 个文件，原体积 {info["bytes"] / 1048576:.2f} MB，压缩包 {info["mb"]} MB')
    return 0


def cmd_import(args):
    info = inspect_package(args.package)
    print(f'预检：{info["package"]}')
    print(f'  条目 {info["entries"]}，库 {info["libs"]}，schema {info["schema"]}，导出于 {info["exportedAt"]}')
    if info['unsafe']:
        print(f'  ✗ 发现不安全路径：{info["unsafe"][:5]}')
        return 2
    if args.dry_run:
        print(f'  将导入 {len(info["libs"])} 个库：{"、".join(info["libs"])}（dry-run，未写入）')
        return 0
    r = import_package(args.pool, args.package, args.strategy)
    if not r['ok']:
        print('导入失败：', r)
        return 2
    for it in r['items']:
        print(f'  · {it["lib"]} → {it["action"]}（{it.get("docs")} 篇，{it.get("grade")}）')
    return 0


def cmd_site(args):
    from app.site import export_site
    info = export_site(args.pool, args.out)
    print(f'静态站已生成：{info["out"]}')
    print(f'  页面 {info["docs"]} 篇，整站 {info["mb"]} MB（只读，可直接双击 index.html）')
    print(f'  直接用浏览器打开：{Path(info["out"]) / "index.html"}')
    return 0


def cmd_newlib(args):
    root = Path(args.pool)
    name = args.name
    lib = root / name
    if lib.exists():
        print(f'已存在同名目录：{lib}')
        return 2
    lib.mkdir(parents=True)
    for no, label in STD_SECS:
        (lib / f'{no}_{label}').mkdir()
    (lib / '00_索引与导读').mkdir(exist_ok=True)
    write_readme(lib, name)
    write_index_stubs(lib, name)
    stub = lib / '01_整体架构' / '01-1_项目定位与目标.md'
    stub.write_text('''# 项目定位与目标

> 状态：骨架 ｜ 写清"为什么做、做到什么算成、不做什么"

## 一、一句话

【待补充】谁，在什么场景，用它解决什么问题。

## 二、目标（可验收）

| 编号 | 目标 | 怎么算达成 |
|---|---|---|
| G1 | 【待补充】 | 【待补充：可观测的数字或现象】 |

## 三、边界（明确不做）

- 【待补充】容易被误解为"也该做"的事，列出来挡掉。
''', encoding='utf-8')
    hints = {
        '02': '模块 / 接口 / 依赖 / 数据流；一张表列清"谁调用谁"',
        '03': '按批次记：做了什么 → 出了什么问题 → 结论；文件名带日期更好',
        '04': '一条决策写三件事：选了什么、否了什么、为什么',
        '05': '症状 → 根因 → 修法 → 教训；没查明就写"未查明 + 【待补充】"',
        '06': '只写能复用的做法；一次性临时手段不放这',
        '07': '改前 → 改后 → 为什么有效 → 代价',
        '08': '只写测过的；没测的单独列"未验证"',
        '09': '怎么启动、怎么排错、怎么交接；命令要能直接复制',
    }
    for no, label in STD_SECS[2:10]:
        p = lib / f'{no}_{label}' / f'{no}-1_{label}.md'
        p.write_text(f'# {label}\n\n> 状态：骨架 ｜ 本节写什么：{hints.get(no, "随项目推进填写")}\n\n【待补充】\n', encoding='utf-8')
    (lib / '10_原始资料' / '10-0_原始资料清单.md').write_text(
        '# 原始资料清单\n\n> 原件只放不加工；登记来源、日期、支撑哪条结论。\n\n'
        '| 编号 | 文件 | 类型 | 来源 | 日期 | 支撑 |\n|---|---|---|---|---|---|\n| `[S01]` | （待放） | — | — | — | — |\n',
        encoding='utf-8')
    (lib / '11_项目成果' / '11-1_成果总表.md').write_text(
        '# 项目成果总表\n\n> 交付了什么、在哪、谁验的；下线也要留行。\n\n'
        '| 编号 | 交付物 | 位置 | 交付日期 | 验收人 | 状态 |\n|---|---|---|---|---|---|\n| D1 | （待填） | — | — | — | 草案 |\n',
        encoding='utf-8')
    print(f'已生成项目库骨架：{lib}')
    r = aientry.gen_lib(root, lib)
    print(f'  AI 入口：00_索引与导读/00-7_AI接手提示词.md（{r["action"]}），README 已挂「AI 入口」行')
    print(f'  下一步：填 README 第一节与 00-4 待补充总账；有内容后跑 pool.py check "{root}"；'
          f'内容多了跑 pool.py aientry "{root}" --lib "{name}" 刷新入口')
    return 0


def write_readme(lib: Path, name: str):
    (lib / 'README.md').write_text(f'''# {name} · 文件集合总索引

> **同步目标**：{lib}
> **版本**：v0.1 ｜ **最后核对**：{__import__("time").strftime("%Y-%m-%d")} ｜ **维护者**：（待填）
> **结构合规**：合规（骨架新建）
> **标注规则**：【自拟】= 归纳推断 ｜【实测】= 本次核对 ｜【待补充】= 缺失待定 ｜ [Sxx] = 溯源编号
> **编造禁令**：本库不含源文件中没有的事实、日期、数字或结论。
> **入口**：先读 `00_索引与导读/00-5_接手快速上手指南.md`

---

## 一、这个库是什么

【待补充】项目一句话定位。

## 二、目录树

```
{name}\\
├── README.md
├── 00_索引与导读\\  00-1 资料边界 / 00-2 来源对照 / 00-3 自拟项 / 00-4 待补充 / 00-5 上手
├── 01_整体架构\\ … 09_运维SOP\\
├── 10_原始资料\\    证据原件，只读
└── 11_项目成果\\    交付物与成果台账
```

## 三、阅读导航

| 你想干什么 | 读哪里 |
|---|---|
| 30 秒了解项目 | 本文第一节 |
| 接手前看欠账 | `00_索引与导读/00-4_待补充与未决事项总表.md` |
| 查信息出处 | `00_索引与导读/00-2_来源与可追溯性对照表.md` |
''', encoding='utf-8')


def write_index_stubs(lib: Path, name: str):
    d = lib / '00_索引与导读'
    docs = {
        '00-1_资料边界与检索说明.md': '# 资料边界与检索说明\n\n## 检索范围\n\n【待补充】\n\n## 纳入与排除\n\n【待补充】\n',
        '00-2_来源与可追溯性对照表.md': '# 来源与可追溯性对照表\n\n| 编号 | 来源 | 类型 | 位置 | 支撑的事实 |\n|---|---|---|---|---|\n| `[S01]` | （待填） | 会话口述 | — | — |\n',
        '00-3_自拟项清单.md': '# 自拟项清单\n\n| 编号 | 自拟内容 | 所在位置 | 依据 |\n|---|---|---|---|\n',
        '00-4_待补充与未决事项总表.md': '# 待补充与未决事项总表\n\n| 编号 | 事项 | 为什么重要 | 状态 |\n|---|---|---|---|\n| `A01` | 项目目标与边界 | 决定后面所有内容 | 待补充 |\n',
        '00-5_接手快速上手指南.md': f'# 接手快速上手指南\n\n## 一句话\n\n【待补充】\n\n## 阅读顺序\n\n1. README → 2. 00-4 欠账 → 3. 01-1 定位\n\n## 动手前红线\n\n| 红线 | 说明 |\n|---|---|\n| 不改 10_原始资料 | 证据原件只读 |\n| 凭证不入库 | 密码/Key 一律不写 |\n',
    }
    for fn, body in docs.items():
        (d / fn).write_text(body, encoding='utf-8')


def _ask(prompt: str, default: str) -> str:
    try:
        if not sys.stdin.isatty():
            return default
        s = input(f'{prompt} [{default}]: ').strip()
        return s or default
    except (EOFError, KeyboardInterrupt):
        return default


def _ask_yes(prompt: str, default: bool = True) -> bool:
    d = 'Y/n' if default else 'y/N'
    try:
        if not sys.stdin.isatty():
            return default
        s = input(f'{prompt} [{d}]: ').strip().lower()
    except (EOFError, KeyboardInterrupt):
        return default
    if not s:
        return default
    return s in ('y', 'yes', '是', '好', '1')


def _render_text(t: str, ctx: dict) -> str:
    for k, v in ctx.items():
        t = t.replace('{{' + k + '}}', str(v))
    return t


def _lib_table(root: Path) -> tuple[str, int]:
    """扫描池内项目库，生成 README 用的地图表。"""
    rows, n = [], 0
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        if d.name.startswith(('_', '.')):
            continue
        if not (d / 'README.md').exists():
            continue
        n += 1
        docs = len([p for p in d.rglob('*.md')])
        hint = '样板库，看完可删' if d.name == DEMO_NAME else '（待补充：一句话说明）'
        rows.append(f'| `{d.name}` | {docs} 篇 | {hint} | `{d.name}/README.md` |')
    if not rows:
        return ('| （还没有项目库） | — | 用 `newlib` 建第一个，或看 `示例项目` | — |', 0)
    head = '| 库 | 文档 | 是什么 | 入口 |\n|---|---|---|---|\n'
    return head + '\n'.join(rows), n


def cmd_init(args):
    root = Path(args.dir).expanduser().resolve()
    if root.exists() and any(root.iterdir()):
        print(f'目标目录非空，拒绝初始化：{root}')
        print('  换一个空目录，或先手动清空（init 不会覆盖已有内容）')
        return 2

    tpl = TPL if TPL.is_dir() and any(TPL.iterdir()) else KIT
    if not tpl.is_dir() or not any(tpl.iterdir()):
        print('✗ 找不到模板包（templates\\ 与 kit\\ 都没有内容）')
        print('  工具目录被裁剪过？重新获取完整工具目录再试。')
        return 2

    inter = not args.yes
    print('\n=== 初始化 AI 信息共享池 ===')
    name = args.name or (_ask('池名称', root.name or 'AI 信息共享池') if inter else (root.name or 'AI 信息共享池'))
    owner = args.owner or (_ask('维护者（你的名字/花名）', os.environ.get('USERNAME') or '我') if inter else (os.environ.get('USERNAME') or '我'))
    with_demo = True if args.demo is None else args.demo
    if args.demo is None and inter:
        with_demo = _ask_yes('是否放一个「示例项目」样板库（推荐，看懂后可删）', True)

    root.mkdir(parents=True, exist_ok=True)

    # 1) 模板 → 池（示例项目随后单独处理，避免被变量渲染以外的逻辑干扰）
    for p in tpl.iterdir():
        if p.name == DEMO_NAME:
            continue
        dst = root / p.name
        if p.is_dir():
            shutil.copytree(p, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(p, dst)

    # 2) 示例库
    if with_demo and (tpl / DEMO_NAME).is_dir():
        shutil.copytree(tpl / DEMO_NAME, root / DEMO_NAME)

    # 3) 机制区必需子目录 + 当日留痕
    for sub in ('工作留痕', '规范', '能力配置'):
        (root / '_AI助手信息' / sub).mkdir(parents=True, exist_ok=True)

    # 4) 变量渲染（文本文件全量替换）
    import time
    today = time.strftime('%Y-%m-%d')
    (root / '_AI助手信息' / 'pool.json').write_text(json.dumps({
        'name': name, 'owner': owner, 'createdAt': time.strftime('%Y-%m-%d %H:%M:%S'),
        'generator': 'pool.py init',
    }, ensure_ascii=False, indent=2), encoding='utf-8')
    ctx = {'POOL_NAME': name, 'POOL_PATH': str(root), 'OWNER': owner, 'DATE': today}
    lib_table, lib_count = _lib_table(root)
    ctx.update({'LIB_TABLE': lib_table, 'LIB_COUNT': lib_count,
                'FIRST_LIB': DEMO_NAME if with_demo else '（用 newlib 建第一个）'})
    exts = {'.md', '.txt', '.ps1', '.json', '.bat', '.cmd', '.yml', '.yaml'}
    touched = 0
    for p in root.rglob('*'):
        if p.is_file() and p.suffix.lower() in exts:
            try:
                t = p.read_text(encoding='utf-8')
            except UnicodeDecodeError:
                continue
            nt = _render_text(t, ctx)
            if nt != t:
                p.write_text(nt, encoding='utf-8')
                touched += 1

    # 5) 当日留痕第一条
    log = root / '_AI助手信息' / '工作留痕' / f'{today}.md'
    if not log.exists():
        log.write_text(f'''# {today} · 工作留痕

## {time.strftime('%H:%M')} · 池初始化

- **操作**：`pool.py init` 生成标准池骨架（{lib_count} 个项目库{('，含样板库 ' + DEMO_NAME) if with_demo else ''}）
- **结果**：根目录 6 个入口文件 + `_AI助手信息\\` 机制区 + 项目库骨架
- **下一步**：`python pool.py newlib "{root}" "<项目名>"` 建第一个真实项目；`python pool.py serve "{root}"` 打开网页
- **凭证检查**：本池不含任何凭证 ☑
''', encoding='utf-8')

    print(f'\n✓ 已生成标准池：{root}')
    print(f'  模板来源：{tpl}')
    print(f'  池名称：{name} ｜ 维护者：{owner} ｜ 项目库：{lib_count} 个')
    print(f'  变量渲染：{touched} 个文件')

    # 6) 记住池路径（工具侧 config.json）
    cfg_p = DATA / 'config.json'
    try:
        cfg = json.loads(cfg_p.read_text(encoding='utf-8')) if cfg_p.exists() else {}
        if not cfg.get('pool'):
            cfg['pool'] = str(root)
            cfg.setdefault('port', 8765)
            DATA.mkdir(parents=True, exist_ok=True)
            cfg_p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')
            print(f'  已记住池路径：{cfg_p}')
    except Exception as e:  # 配置写不进去不影响池本身
        print(f'  （配置未写入：{e}）')

    # 7) 自检 + 下一步
    try:
        r = check_pool(root)
        print(f'\n体检：{r["grades"]} ｜ 平均 {r["avg_score"]} 分')
        for l in r['libraries']:
            print(f'  · {l["name"]:<10} {l["grade"]:<6} {l["score"]} 分（{l["docs"]} 篇）')
    except Exception as e:
        print(f'（体检跳过：{e}）')

    print('\n接下来三步：')
    print(f'  1) python pool.py serve "{root}"          浏览器里看这个池')
    print(f'  2) python pool.py newlib "{root}" "我的第一个项目"')
    print(f'  3) 打开 {root / "开始使用.md"} 照着发给 AI')
    if with_demo:
        demo7 = root / DEMO_NAME / '00_索引与导读' / '00-7_AI接手提示词.md'
        if demo7.exists():
            print(f'\n  试试 AI 入口：把 {demo7} 里的代码块复制给任何 AI，它就知道只在这个库里干活。')
    return 0


def cmd_doctor(args):
    ok = True
    print('\n=== 环境自检 ===')
    v = sys.version_info
    good = v >= (3, 10)
    print(f'{"✓" if good else "✗"} Python {v.major}.{v.minor}.{v.micro}（需 ≥3.10）  {sys.executable}')
    ok &= good

    try:
        c = sqlite3.connect(':memory:')
        c.execute('CREATE VIRTUAL TABLE t USING fts5(x)')
        c.close()
        print('✓ SQLite FTS5 可用（全文检索依赖）')
    except Exception as e:
        print(f'✗ SQLite FTS5 不可用：{e}')
        ok = False

    for label, p in (('模板包 templates', TPL), ('备用模板包 kit', KIT),
                     ('前端 web', HERE / 'web'), ('前端文件 app.js', HERE / 'web' / 'app.js')):
        good = p.exists()
        print(f'{"✓" if good else "✗"} {label}  {p}')
        ok &= good

    try:
        DATA.mkdir(parents=True, exist_ok=True)
        probe = DATA / '.write_test'
        probe.write_text('ok', encoding='utf-8')
        probe.unlink()
        print(f'✓ 可写目录  {DATA}')
    except Exception as e:
        print(f'✗ 目录不可写：{DATA}（{e}）')
        ok = False

    cfg_p = DATA / 'config.json'
    if cfg_p.exists():
        try:
            cfg = json.loads(cfg_p.read_text(encoding='utf-8'))
            pool = cfg.get('pool', '')
            good = bool(pool) and Path(pool).exists()
            print(f'{"✓" if good else "!"} 配置池路径  {pool or "（未设置）"}')
        except Exception as e:
            print(f'! 配置文件解析失败：{e}')
    else:
        print('! 还没有 config.json（首次 init 或 serve 后自动生成）')

    print('\n结论：' + ('环境就绪，可以 pool.py init / serve' if ok else '有阻塞项，先解决上面标 ✗ 的'))
    return 0 if ok else 1


def cmd_kit(args):
    src = Path(args.pool)
    KIT.mkdir(exist_ok=True)
    items = ['README.md', '信息共享池规则.md', '通用建库提示词模板.md', '通用AI接手提示词模板.md', '_AI助手信息']
    n = 0
    for it in items:
        p = src / it
        if not p.exists():
            print(f'  跳过（不存在）：{it}')
            continue
        dst = KIT / it
        if p.is_dir():
            shutil.copytree(p, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(p, dst)
        n += 1
    (KIT / 'kit.json').write_text(json.dumps(
        {'snapshotAt': __import__('time').strftime('%Y-%m-%d %H:%M:%S'), 'from': str(src), 'items': n},
        ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'模板包已更新：{KIT}（{n} 项）')
    return 0


def cmd_aientry(args):
    libs = [x.strip() for x in (args.libs or '').split(',') if x.strip()]
    res = aientry.run(args.pool, libs or None, force=args.force)
    print(f'\nAI 入口（按库生成 00-7）  池：{args.pool}')
    for r in res:
        extra = '，README 加入口行' if r.get('readme_line') else ''
        print(f'  · {r["lib"]:<12} {r["action"]}{extra}')
    print('  口径：AI 入口按库不按池——干哪个项目的活，就发哪个库的 00-7。')
    return 0


def cmd_normalize(args):
    libs = [x.strip() for x in (args.libs or '').split(',') if x.strip()]
    res = normalize.run(args.pool, libs or None, dry=args.dry_run, backup_dir=args.backup_dir, no_backup=args.no_backup)
    print(f'\n规范化（升级为「合规」）  池：{args.pool}{"  [dry-run 预览]" if args.dry_run else ""}')
    for r in res:
        if r.get('skipped'):
            print(f'  · {r["lib"]:<12} 跳过（{r["skipped"]}）')
            continue
        print(f'  · {r["lib"]:<12} {r["before"]} → {r.get("after", "(预览)")}')
        for o, n in r['moves']:
            print(f'      改名  {o}  →  {n}')
        for f in r['index_made']:
            print(f'      新建  00_索引与导读/{f}')
        for f in r['dirs_made']:
            print(f'      新建  {f}')
        if r['links']:
            print(f'      链接  改写 {r["links"]} 篇引用')
        if r.get('backup'):
            print(f'      备份  {r["backup"]}')
    if args.dry_run:
        print('  确认无误后去掉 --dry-run 执行（执行前自动整库备份到 data/backups/）')
    bad = check_links(args.pool)
    hard = sum(1 for b in bad if b['kind'] != 'soft')
    print(f'  断链检查：硬断链 {hard} 处' + ('' if not bad else '（pool.py links 查看明细）'))
    return 0


def cmd_links(args):
    bad = check_links(args.pool)
    hard = [b for b in bad if b['kind'] != 'soft']
    soft = [b for b in bad if b['kind'] == 'soft']
    print(f'\n断链检查  池：{args.pool}   硬断链 {len(hard)} 处 ｜ 仅写文件名(可忽略) {len(soft)} 处')
    for b in hard:
        print(f'  [{b["kind"]}] {b["file"]}  →  {b["target"]}')
    if soft and args.all:
        print('  -- 以下为反引号里只写了文件名、实际文件在池内存在（口径问题，非真断链）--')
        for b in soft:
            print(f'  [soft] {b["file"]}  →  {b["target"]}')
    return 0 if not hard else 1


def _dump_rows(rows: list[dict], limit: int = 0, full: bool = False) -> None:
    if not rows:
        print('  （无记录）')
        return
    cap = 10 ** 6 if full else 120
    for r in rows[:limit or len(rows)]:
        keys = [k for k in ('id', 'code', 'topic', 'statement', 'summary', 'name', 'value', 'unit',
                            'claim_type', 'trust_tier', 'status', 'source_path', 'anchor',
                            'superseded_by', 'created_at') if k in r]
        bits = []
        for k in keys:
            v = r[k]
            if k in ('statement', 'summary') and v:
                v = (v[:cap] + '…') if len(str(v)) > cap else v
            if v not in (None, '', '[]'):
                bits.append(f'{v}' if k in ('id', 'statement', 'summary') else f'{k}={v}')
        print('  · ' + ' ｜ '.join(str(b) for b in bits))


def cmd_db(args):
    sub = args.dbcmd
    libs = [x.strip() for x in (args.lib or '').split(',') if x.strip()]
    root = Path(args.pool)

    if sub == 'init':
        if args.all and not libs:
            libs = [d.name for d in sorted(root.iterdir())
                    if d.is_dir() and not d.name.startswith(('_', '.'))]
        if not libs:
            print('✗ 需要 --lib 库名（或 --all）')
            return 2
        print(f'\n每库数据库初始化  池：{root}')
        for l in libs:
            r = dbmod.init_lib(args.pool, l, force=args.force)
            print(f'  · {r["lib"]:<10} {r["action"]}  {r["db"]}')
        print('  口径：MD 是正文，DB 只是可从正文逐字摘出的原子条目；_db 是数据，不可删。')
        return 0

    if not libs:
        print('✗ 需要 --lib 库名')
        return 2
    lib = libs[0]

    if sub == 'add':
        r = dbmod.add(args.pool, lib, args.table,
                      topic=args.topic, statement=args.statement, quote=args.quote,
                      source=args.source, anchor=args.anchor, claim_type=args.claim_type,
                      trust=args.trust, holder=args.holder, target_date=args.target_date,
                      confidence=args.confidence, summary=args.summary, detail=args.detail,
                      kind=args.kind, code=args.code, priority=args.priority,
                      value=args.value, unit=args.unit, method=args.method, name=args.name,
                      path=args.path, note=args.note, evidence_path=args.evidence_path,
                      left=args.left, right=args.right, severity=args.severity,
                      arbiter=args.arbiter, bump=args.bump, force=args.force,
                      status=args.status)
        tag = {'insert': '已写入', 'bump': f'证据累加（现 {r.get("evidence_count")} 条）'}.get(r.get('action'), '已写入')
        print(f'✓ {r["table"]}#{r["id"]} {tag}  {lib}/_db/{lib}.db')
        for w in r.get('warn') or []:
            print(f'  ! {w}')
        return 0

    if sub == 'query':
        rows = dbmod.query(args.pool, lib, sql=args.sql, table=args.table, topic=args.topic,
                           status=args.status, grep=args.grep, limit=args.limit)
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=1))
        else:
            print(f'\n查询  {lib} · {args.table}  命中 {len(rows)} 条')
            _dump_rows(rows, full=args.full)
        return 0

    if sub == 'peek':
        r = dbmod.peek(args.pool, lib, fid=args.id, rel=args.source,
                       anchor=args.anchor, max_chars=args.max_chars)
        print(f'\n定位  {lib} · {r["file"]}  #{r["anchor"] or "—"}  [{r["mode"]}]  {r["chars"]} 字符')
        print('-' * 64)
        print(r['text'])
        return 0

    if sub == 'brief':
        r = dbmod.brief(args.pool, lib, recent=args.limit if args.limit < 10 else 5)
        if args.json:
            print(json.dumps(r, ensure_ascii=False, indent=1))
            return 0
        cnt = r['counts']
        print(f'\n【开工自检 · {lib}】')
        if not r['db_exist']:
            print(f'库：{r["root"]}　｜　体量：{r["docs"]} 篇 MD / {r["chars"]:,} 字符　｜　DB：**尚未建立**')
            print('→ 这个库还没迁数据。先说"库未迁移"，不要当成"项目没做"。')
            return 0
        print(f'库：{r["root"]}　｜　体量：{r["docs"]} 篇 MD / {r["chars"]:,} 字符　｜　'
              f'DB：fact {cnt.get("fact", 0)} / metric {cnt.get("metric", 0)} / '
              f'alias {cnt.get("alias", 0)} / todo {cnt.get("todo", 0)}')
        if cnt.get('fact', 0) == 0 and cnt.get('metric', 0) == 0:
            print('⚠️ 库是空的：问什么都只能答"库未迁移"，不代表原文里没有。')
        if r['recent']:
            print('最近几条（说明库里有什么样的结论）：')
            for x in r['recent']:
                print(f'  · fact#{x["id"]} [{x["topic"]}] {x["statement"]}')
                print(f'    出处：{x["source"]}#{x["anchor"] or "—"}')
        print('【照做清单】')
        print('  1) 查信息先 db ask；命中后回原文核对，别一上来全文读')
        print('  2) 每条结论末尾写（出处：文件#节号），写不出就不许写结论')
        print('  3) 查不到要分清「库里没有」（L0-无记录）和「库未迁移」（L0-空库）')
        print('  4) 写库只能 db add；改完必须回写 MD；交付前跑 db check')
        print('把上面"体量"那一行原样贴给用户——这是你跑过自检的证据。')
        return 0

    if sub == 'batch':
        if not args.file:
            print('✗ 需要 --file 清单文件（TSV/CSV）')
            return 2
        r = dbmod.batch(args.pool, lib, args.file, table=args.table,
                        dry_run=args.dry_run, max_rows=args.max, actor=args.actor or 'AI')
        head = '试运行（不写库）' if r['dry_run'] else '写入'
        print(f'\n批量{r["table"]} · {head} ｜ 共 {r["total"]} 条 ｜ 通过 {len(r["ok"])} ｜ 失败 {len(r["fail"])}')
        for x in r['ok']:
            if r['dry_run']:
                print(f'  ✓ 第{x["line"]}行  D8 通过  {x["source"]}')
            else:
                print(f'  ✓ 第{x["line"]}行  {r["table"]}#{x["id"]}  {x["action"]}')
            for w in (x.get('warn') or []):
                print(f'     ! {w}')
        for x in r['fail']:
            print(f'  ✗ 第{x["line"]}行  {x["msg"]}')
        if r['fail']:
            print('  修好再交；不许"先写进库再说"。')
            return 1
        return 0

    if sub == 'touch':
        if args.id is None:
            print('✗ 需要 --id（fact 编号）')
            return 2
        r = dbmod.touch(args.pool, lib, args.id, quote=args.quote, source=args.source)
        print(f'✓ fact#{r["id"]} 证据累加，现 {r["evidence_count"]} 条（未新增行）')
        return 0

    if sub == 'gap':
        r = dbmod.gap(args.pool, lib, args.q, why=args.note, hint=args.source,
                      priority=args.priority or 'B', actor=args.actor or 'AI')
        if r['action'] == 'existing':
            print(f'= 已有同名缺口 todo#{r["id"]}，未重复登记')
        else:
            print(f'✓ 已登记缺口 {r["code"]}（todo#{r["id"]}）——这是欠账，不是答案')
        return 0

    if sub == 'sync':
        r = dbmod.sync(args.pool, lib, dry_run=args.dry_run, actor=args.actor or 'AI·sync')
        head = '试运行（不写库）' if r['dry_run'] else '投影'
        print(f'\n标记块{head} · {lib} ｜ 共 {r["total"]} 块 ｜ 新写入 {len([x for x in r["ok"] if x.get("action") == "insert"])}'
              f' ｜ 已存在 {len(r["skip"])} ｜ 失败 {len(r["fail"])}')
        for x in r['ok']:
            tag = 'D8 通过' if r['dry_run'] else f'{x.get("table") or ""}#{x["id"]} {x["action"]}'
            print(f'  ✓ {x["source"]}:{x["line"]}  {tag}')
        for x in r['fail']:
            print(f'  ✗ {x["source"]}:{x["line"]}  {x["msg"]}')
        if r['fail']:
            print('  块内正文必须能在同一篇 MD 里原样找到；改原文，不要改语句去迁就。')
            return 1
        return 0

    if sub == 'ask':
        if not args.q:
            print('✗ 需要 --q "问题"')
            return 2
        r = dbmod.ask(args.pool, lib, args.q, limit=args.limit, actor=args.actor)
        if args.json:
            print(json.dumps(r, ensure_ascii=False, indent=1))
            return 0
        print(f'\n提问  {lib}  ｜ {r["q"]}')
        head = f'命中层：{r["layer"]}'
        if r['alias_used']:
            head += '  ｜ 别名 ' + '，'.join(r['alias_used'])
        print(head)
        print('检索词：' + ' '.join(r['terms']))
        if r['answers']:
            print('结论（每条都过了"指针回原文"核对）：')
            for a in r['answers']:
                print(f'  · {a.get("table", "fact")}#{a["fact_id"]} ｜ {a["statement"][:120]}')
                print(f'    证据：{a["source"]}#{a["anchor"] or "—"} ｜ {a["quote_line"][:90]}')
        elif r['fallback']:
            print('DB 无条目，原文兜底：')
            print('  ' + r['fallback'].replace('\n', '\n  '))
        else:
            if r.get('empty_lib'):
                print('这个库还没迁数据——不是"原文没有"，别当成结论。')
            else:
                print('库里没有这条记录（L0）—— 不许编。')
        if r['nearest']:
            print('最接近：' + '；'.join(f'{x["doc"]}({x["hits"]}词)' for x in r['nearest']))
        if r['note']:
            print(f'备注：{r["note"]}')
        return 0

    if sub == 'alias':
        if args.list:
            rows = dbmod.query(args.pool, lib, table='alias', limit=500)
            print(f'\n别名表  {lib}  共 {len(rows)} 条')
            for r in rows:
                print(f'  · {r["spoken"]} → {r["canon"]}' + (f'  （{r["note"]}）' if r.get('note') else ''))
            return 0
        r = dbmod.add_alias(args.pool, lib, args.spoken, args.canon, args.note)
        print(f'{"✓ 已登记" if r["inserted"] else "· 已存在"}  {lib}：{r["spoken"]} → {r["canon"]}')
        return 0

    if sub == 'check':
        print(f'\n每库数据库核查  池：{root}')
        bad = 0
        for l in libs:
            r = dbmod.check_lib(args.pool, l, day=args.day or None)
            c = r['counts']
            print(f'\n── {l} ──  {r["verdict"]}'
                  f'   fact {c.get("fact", 0)} / metric {c.get("metric", 0)} / todo {c.get("todo", 0)}'
                  f' / event {c.get("event", 0)} / artifact {c.get("artifact", 0)}'
                  f' / contradiction {c.get("contradiction", 0)}')
            k = r.get('kpi') or {}
            if k:
                print(f'   KPI：' + '  '.join(f'{a} {b}' for a, b in k.items()))
            if not r['items']:
                print('   D1–D9 全过，G 类无缺口')
            for cid, level, msg in r['items']:
                print(f'   [{level}] {cid}  {msg}')
            bad += 1 if r['verdict'] == '不合格' else 0
        print('\n判定口径：不合格 → 禁止报完成；需补正 → 24h 内补齐；合格 → 可报完成。')
        return 1 if bad else 0

    if sub == 'index':
        for l in libs:
            r = dbmod.index_docs(args.pool, l)
            print(f'  · {r["lib"]}：登记 {r["docs"]} 篇')
        return 0

    if sub == 'export':
        for l in libs:
            r = dbmod.export_lib(args.pool, l)
            print(f'  · {r["lib"]}：{r["rows"]} 行 → {r["out"]}')
        return 0

    if sub == 'retopic':
        if args.old is None or not args.topic:
            print('✗ 需要 --old fact 编号 --topic 新主题')
            return 2
        r = dbmod.retopic(args.pool, lib, args.old, args.topic)
        print(f'✓ fact#{r["id"]} 主题：{r["from"]} → {r["to"]}')
        return 0

    if sub == 'supersede':
        if args.old is None or args.new is None:
            print('✗ 需要 --old 旧 fact 编号 --new 新 fact 编号')
            return 2
        r = dbmod.supersede(args.pool, lib, args.old, args.new, args.note)
        print(f'✓ fact#{r["old"]} 已置「已推翻」，superseded_by → fact#{r["new"]}')
        return 0

    print(f'✗ 不认识的子命令：{sub}')
    return 2


def cmd_log(args):
    """往池的工作留痕追加一条，并在一致性维护台账记一行。"""
    root = Path(args.pool)
    today = time.strftime('%Y-%m-%d')
    hhmm = time.strftime('%H:%M')
    log = root / '_AI助手信息' / '工作留痕' / f'{today}.md'
    if not log.exists():
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(f'# {today} · 工作留痕\n', encoding='utf-8')
    body = args.body.strip()
    entry = f'''

## {hhmm} · {args.title}{'（' + args.lib + '）' if args.lib else ''}

- **做了什么**：{body}
- **结果**：{args.result or '见上'}
- **凭证检查**：{'本条含凭证，已脱敏' if args.has_secret else '本条无敏感凭证 ☑'}
'''
    with log.open('a', encoding='utf-8') as f:
        f.write(entry)
    print(f'留痕已追加：{log}')
    ledger = root / '_AI助手信息' / '工作留痕' / '一致性维护规程.md'
    if ledger.exists() and args.lib:
        s = ledger.read_text(encoding='utf-8')
        nums = [int(x) for x in re.findall(r'^\|\s*(\d+)\s*\|', s, re.M)]
        row = f'| {max(nums) + 1 if nums else 1} | {today} | {args.lib} | {args.title} | {body[:120]} | {"见留痕 " + hhmm} | 已同步 | {args.result or "—"} |'
        lines = s.split('\n')
        last = max((i for i, ln in enumerate(lines) if re.match(r'^\|\s*\d+\s*\|', ln)), default=-1)
        if last >= 0:
            lines.insert(last + 1, row)          # 紧跟最后一条编号行，保持表格连续
            s = '\n'.join(lines)
        else:
            s = s.rstrip() + '\n\n' + row
        ledger.write_text(s, encoding='utf-8')
        print(f'台账已记一行：{ledger}')
    return 0


def main():
    ap = argparse.ArgumentParser(prog='pool', description='AI 信息共享池工具')
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('serve', help='启动本地服务')
    p.add_argument('pool')
    p.add_argument('--port', type=int, default=8765)
    p.add_argument('--no-browser', action='store_true', help='启动后不自动打开浏览器')
    p.add_argument('--no-refresh-entry', action='store_true',
                   help='不刷新各库 00-7 提示词（默认每次启动都会刷新，保证发出去的是当前版本）')
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser('check', help='规范体检')
    p.add_argument('pool')
    p.set_defaults(func=cmd_check)

    p = sub.add_parser('export', help='导出项目库')
    p.add_argument('pool')
    p.add_argument('--libs', default='', help='库名，逗号分隔；留空=全部')
    p.add_argument('-o', '--out', default='')
    p.set_defaults(func=cmd_export)

    p = sub.add_parser('import', help='导入项目包')
    p.add_argument('pool')
    p.add_argument('package')
    p.add_argument('--strategy', default='incoming', choices=['incoming', 'skip', 'versioned'])
    p.add_argument('--dry-run', action='store_true', help='只预检不写入')
    p.set_defaults(func=cmd_import)

    p = sub.add_parser('site', help='导出只读静态站')
    p.add_argument('pool')
    p.add_argument('-o', '--out', default='dist')
    p.set_defaults(func=cmd_site)

    p = sub.add_parser('newlib', help='新建项目库骨架')
    p.add_argument('pool')
    p.add_argument('name')
    p.set_defaults(func=cmd_newlib)

    p = sub.add_parser('init', help='从零初始化一个标准池（新手入口）')
    p.add_argument('dir')
    p.add_argument('--name', default='', help='池名称（默认取目录名）')
    p.add_argument('--owner', default='', help='维护者名字（默认系统用户名）')
    p.add_argument('--demo', dest='demo', action='store_true', help='放示例项目库')
    p.add_argument('--no-demo', dest='demo', action='store_false', help='不放示例项目库')
    p.add_argument('--yes', '-y', action='store_true', help='全部用默认值，不交互')
    p.set_defaults(demo=None)
    p.set_defaults(func=cmd_init)

    p = sub.add_parser('doctor', help='环境自检（Python/FTS5/模板/写权限/库路径）')
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser('kit-snapshot', help='把当前池机制区固化为模板包')
    p.add_argument('pool')
    p.set_defaults(func=cmd_kit)

    p = sub.add_parser('db', help='每库微型数据库：init|add|query|ask|brief|peek|check|index|export|sync|supersede|retopic')
    p.add_argument('dbcmd', help='init / add / query / ask / brief / peek / check / index / export / sync / supersede / retopic')
    p.add_argument('pool')
    p.add_argument('--lib', default='', help='库名，逗号分隔（check 可多库）')
    p.add_argument('--all', action='store_true', help='init 时覆盖全部项目库')
    p.add_argument('--table', default='fact',
                   help='fact / metric / todo / event / artifact / contradiction')
    p.add_argument('--topic', default='')
    p.add_argument('--statement', default='', help='结论原句（应与 --quote 一致）')
    p.add_argument('--quote', default='', help='MD 里的逐字原文，用于命中校验')
    p.add_argument('--from', dest='source', default='', help='出处文件（相对本库）')
    p.add_argument('--anchor', default='', help='条目编号 / 章节号')
    p.add_argument('--claim-type', default='', help='事实 / 判断 / 预测 / 直觉')
    p.add_argument('--trust', default='', help='T1 实测裁定 / T2 文档 / T3 自拟')
    p.add_argument('--holder', default='', help='谁下的判断')
    p.add_argument('--target-date', default='', help='预测的到期日 YYYY-MM-DD')
    p.add_argument('--confidence', default='')
    p.add_argument('--summary', default='', help='event 摘要')
    p.add_argument('--detail', default='')
    p.add_argument('--kind', default='', help='event 类别 / contradiction 类型')
    p.add_argument('--code', default='', help='todo 编号（对齐 00-4）')
    p.add_argument('--priority', default='')
    p.add_argument('--value', type=float, default=None, help='metric 数值')
    p.add_argument('--unit', default='')
    p.add_argument('--method', default='', help='metric 怎么测的（必填）')
    p.add_argument('--name', default='')
    p.add_argument('--path', default='', help='artifact 交付物路径')
    p.add_argument('--note', default='')
    p.add_argument('--evidence-path', default='', help='event 的证据（如当日留痕）')
    p.add_argument('--left', type=int, default=None, help='contradiction 左条 fact id')
    p.add_argument('--right', type=int, default=None, help='contradiction 右条 fact id')
    p.add_argument('--severity', default='')
    p.add_argument('--arbiter', default='')
    p.add_argument('--old', type=int, default=None, help='supersede 旧 fact id')
    p.add_argument('--new', type=int, default=None, help='supersede 新 fact id')
    p.add_argument('--sql', default='', help='query 时直接给 SELECT（只读）')
    p.add_argument('--status', default='', help='query 过滤状态')
    p.add_argument('--grep', default='', help='query 关键词')
    p.add_argument('--limit', type=int, default=30)
    p.add_argument('--day', default='', help='check 的基准日 YYYY-MM-DD')
    p.add_argument('--json', action='store_true')
    p.add_argument('--full', action='store_true', help='query 时不截断结论原文')
    p.add_argument('--id', type=int, default=None, help='peek 的 fact 编号')
    p.add_argument('--max-chars', type=int, default=6000, help='peek 最多返回多少字符')
    p.add_argument('--q', default='', help='ask 的问题原话 / gap 的缺口原问题')
    p.add_argument('--why', dest='note', default='', help='gap 缺的是什么')
    p.add_argument('--file', default='', help='batch 的清单文件（TSV/CSV）')
    p.add_argument('--max', type=int, default=12, help='batch 单次条数上限（默认 12）')
    p.add_argument('--dry-run', dest='dry_run', action='store_true', help='batch / sync 只校验不写库')
    p.add_argument('--spoken', default='', help='alias 的口语词')
    p.add_argument('--canon', default='', help='alias 的库内词')
    p.add_argument('--list', action='store_true', help='alias --list 列出现有别名')
    p.add_argument('--actor', default='', help='ask 记录提问人')
    p.add_argument('--bump', action='store_true', help='证据累加：同结论第二次验证时用')
    p.add_argument('--force', action='store_true')
    p.set_defaults(func=cmd_db)

    p = sub.add_parser('aientry', help='按库生成/刷新 AI 入口（00-7_AI接手提示词.md）并挂到 README')
    p.add_argument('pool')
    p.add_argument('--libs', default='', help='库名，逗号分隔；留空=全部库')
    p.add_argument('--force', action='store_true', help='手写的 00-7 也覆盖（保留「本库特别注意」段）')
    p.set_defaults(func=cmd_aientry)

    p = sub.add_parser('normalize', help='把不合规/声明式合规的库升级为合规（自动备份，不改证据区）')
    p.add_argument('pool')
    p.add_argument('--libs', default='', help='库名，逗号分隔；留空=全部库')
    p.add_argument('--dry-run', action='store_true', help='只看计划不写盘')
    p.add_argument('--no-backup', action='store_true', help='不自动备份（不建议）')
    p.add_argument('--backup-dir', default=str(DATA / 'backups'))
    p.set_defaults(func=cmd_normalize)

    p = sub.add_parser('links', help='扫描池内断链（Markdown 相对链接 + 反引号里的 .md 路径）')
    p.add_argument('pool')
    p.add_argument('--all', action='store_true', help='连「仅写文件名」的软提示也列出来')
    p.set_defaults(func=cmd_links)

    p = sub.add_parser('log', help='追加一行工作留痕，并在一致性台账记一行')
    p.add_argument('pool')
    p.add_argument('title', help='条目标题，如「AI 入口刷新」')
    p.add_argument('body', help='做了什么（一句话）')
    p.add_argument('--lib', default='', help='涉及的项目库名；填了才记台账')
    p.add_argument('--result', default='', help='结果/影响')
    p.add_argument('--has-secret', action='store_true', help='本条含凭证（写入前须已脱敏）')
    p.set_defaults(func=cmd_log)

    args = ap.parse_args()
    sys.exit(args.func(args))


if __name__ == '__main__':
    main()
