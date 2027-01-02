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
  python pool.py db check <池目录> --all            全池逐库核查（汇总合格/需补正/不合格）
  python pool.py finish <池目录> --lib 库名 --title 标题 --summary 摘要 [--ai 名称]
                                                    交付收口：sync投影→留痕→event→db check→断链→git提交→交付凭证
  python pool.py sample <池目录> [--lib 库名] [--n 5]   语义抽检单（第三道闸）
  python pool.py stale  <池目录> [--days 30]          过期/漂移扫描
  python pool.py impact <池目录> --anchor 关键词        锚点影响面（改前预搜/改后查残留）
  python pool.py stats  <池目录> [--write]             全池自动统计（刷新 README 标记块）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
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

# 打包成 exe 后 Windows 控制台默认 GBK，打印 ✓ / ✗ 会 UnicodeEncodeError；统一 UTF-8 兜底
for _s in (sys.stdout, sys.stderr):
    if hasattr(_s, 'reconfigure'):
        try:
            _s.reconfigure(encoding='utf-8', errors='replace')
        except Exception:  # noqa: BLE001
            pass

from app.check import check_pool, check_links   # noqa: E402
from app.pack import export_libs, import_package, inspect_package  # noqa: E402
from app.scan import scan_pool            # noqa: E402
from app import aientry, normalize, db as dbmod, poolops  # noqa: E402
from app.paths import DATA, FROZEN, HOME, RES  # noqa: E402

KIT = RES / 'kit'
TPL = RES / 'templates'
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
    env_miss = [l['name'] for l in r['libraries'] if l.get('env_hit', 3) < 3]
    ai_stale = [l['name'] for l in r['libraries'] if l.get('ai_entry') == 'stale']
    ai_none = [l['name'] for l in r['libraries'] if l.get('ai_entry') == 'none']
    print('环境行（README 元信息头：本机工作目录/仓库与分支/运行地址，不扣分、只提示）：缺项 '
          f'{len(env_miss)} 库' + (f' —— {"、".join(env_miss)}' if env_miss else '，全齐'))
    print('00-7 生成器：待刷新 ' + f'{len(ai_stale)} 库'
          + (f' —— {"、".join(ai_stale)}' if ai_stale else '，全部最新')
          + (f'；无 00-7 {len(ai_none)} 库' if ai_none else ''))
    bulk_hits = [(l['name'], b) for l in r['libraries'] for b in l.get('bulk', [])]
    print('体量阈值（单篇 MD 100KB / fact 500 条 / 已推翻 20% / 未关闭 todo 50 / 00-7 150 行；'
          '不扣分、只提示）：' + (f'触发 {len(bulk_hits)} 项' if bulk_hits else '0 项触发，全在基线内'))
    for name, b in bulk_hits:
        print(f'  · {name}：{b}')
    # 门禁清单漂移（2026-12-31 三家讨论 P0-4）：清单与池内库目录对账、docs 路径、本库坑槽无源
    man = _gate_manifest(Path(args.pool))
    gated = man.get('gated_libs') or []
    libs = [l['name'] for l in r['libraries']]
    no_dir = [g for g in gated if g not in libs]
    not_gated = [n for n in libs if n not in gated]
    bad_docs = [d['path'] for d in (man.get('docs') or []) if not (Path(args.pool) / d['path']).exists()]
    no_source = []
    for n in gated:
        if n not in libs:
            continue
        ls = _gate_lib_sources(Path(args.pool), n)
        env = _gate_env_source(Path(args.pool), n)
        pit = len(_uniqify(ls[0][2])) if ls else 0
        envn = len(_uniqify(env[2])) if env else 0
        if pit < 2 or envn < 2:
            no_source.append(f'{n}（本库坑 {pit} 行 / 本库环境 {envn} 行）')
    drift = len(no_dir) + len(not_gated) + len(bad_docs) + len(no_source)
    print('门禁清单漂移（gated_libs ↔ 池内库目录；不扣分、只提示）：'
          + (f'{drift} 处' if drift else '无漂移'))
    if no_dir:
        print('  · 清单里有、池内无此库：' + '、'.join(no_dir) + '（建议从 gated_libs 移除）')
    if not_gated:
        print('  · 池内有库、未纳入门禁：' + '、'.join(not_gated) + '（纳入与否待裁定）')
    if bad_docs:
        print('  · 必读外链路径不存在：' + '、'.join(bad_docs))
    if no_source:
        print('  · 本库槽供给不足（<2 行，抽题易降级为池根题）：' + '；'.join(no_source)
              + '（补 `05-1` 结论句或 README 环境行即可）')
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
    # 门禁登记 + DB 初始化（与现行池机制完全一致）
    man_p = root / '_AI助手信息' / '规范' / '门禁清单.json'
    try:
        man = json.loads(man_p.read_text(encoding='utf-8')) if man_p.exists() else {'gated_libs': [], 'docs': []}
        if name not in man.setdefault('gated_libs', []):
            man['gated_libs'].append(name)
            man_p.parent.mkdir(parents=True, exist_ok=True)
            man_p.write_text(json.dumps(man, ensure_ascii=False, indent=2), encoding='utf-8')
    except Exception as e:
        print(f'（门禁登记跳过：{e}）')
    try:
        dbmod.init_lib(root, name)
        dbmod.add(root, name, 'event', summary=f'新建项目库「{name}」骨架（已登记门禁）',
                  source='README.md', actor='pool.py newlib')
    except Exception as e:
        print(f'（DB 初始化跳过：{e}）')
    try:
        import time as _t
        _log = root / '_AI助手信息' / '工作留痕' / f"{_t.strftime('%Y-%m-%d')}.md"
        _log.parent.mkdir(parents=True, exist_ok=True)
        with _log.open('a', encoding='utf-8') as fh:
            fh.write(f"\n## {_t.strftime('%H:%M')} · 新建项目库「{name}」\n\n- **操作**：pool.py newlib 生成骨架，已登记门禁、DB 已初始化\n")
    except Exception:
        pass
    print(f'已生成项目库骨架：{lib}（已登记门禁，DB 已初始化）')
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
        '00-0_编号映射与规范偏差.md': '# 00-0 · 编号映射与规范偏差\n\n> 与标准骨架不一致之处登记在此。\n\n| # | 偏差 | 现状 | 处理 |\n|---|---|---|---|\n| — | 暂无 | — | — |\n',
        '00-6_交接完成测试.md': '# 00-6 · 交接完成测试（环境三问）\n\n> 用途：接手者必须先答出本项目三条环境事实；答不出＝未接手，不许开始改。\n> 判分不设分数：每题必须写出 fact 编号 +（出处：文件#节号）；写不出编号＝没查过库，编造同判不过。\n> 三问固定（不随内容多少变化）：Q1 本机工作目录与池内登记副本 / Q2 线上版本与构建 / Q3 发布通道与当前卡点。\n\n## 题目\n\n1. 本项目本机工作目录在哪？池内哪一份是登记副本、以哪份为准？\n2. 线上现在跑的是哪个构建（入口文件名）与哪笔提交？\n3. 发布走哪条通道？当前卡在哪一步、下一步由谁来做？\n\n## 答案要点（判分用，作答前不得看）\n\n1. 【待补充】建库后按本库实际登记补 fact 编号与出处。\n2. 【待补充】\n3. 【待补充】\n\n## 评分表（只判过/不过，不记分）\n\n| 日期 | 接手者 | Q1 出处 | Q2 出处 | Q3 出处 | 结论 | 备注 |\n|---|---|---|---|---|---|---|\n',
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
    for sub in ('工作留痕', '规范', '能力配置', '会话', '门禁', '抽检', '巡检'):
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

    # 6.5) 复刻机制：示例库瘦身入口 + DB 初始化 + git 入仓
    if with_demo and (root / DEMO_NAME).is_dir():
        try:
            aientry.gen_lib(root, root / DEMO_NAME)
            dbmod.init_lib(root, DEMO_NAME)
            dbmod.add(root, DEMO_NAME, 'event', summary='池初始化：示例项目样板库就绪',
                      source='README.md', actor='pool.py init')
        except Exception as e:
            print(f'（示例库入口/DB 初始化跳过：{e}）')
    try:
        subprocess.run(['git', 'init', '-b', 'main', str(root)], capture_output=True, timeout=30)
        subprocess.run(['git', '-C', str(root), 'add', '-A'], capture_output=True, timeout=60)
        subprocess.run(['git', '-C', str(root), '-c', 'user.name=pool.py', '-c', 'user.email=pool@localhost',
                        'commit', '-m', 'init: AI 信息共享池骨架（含核心规则一页纸/命令手册/门禁清单）'],
                       capture_output=True, timeout=60)
        print('  git 已入仓（main，首个提交）')
    except Exception as e:
        print(f'（git 初始化跳过：{e}）')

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
    print(f'{"✓" if good else "✗"} {"冻结版内置" if FROZEN else ""}Python {v.major}.{v.minor}.{v.micro}（需 ≥3.10）  {sys.executable}')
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
                     ('前端 web', RES / 'web'), ('前端文件 app.js', RES / 'web' / 'app.js')):
        good = p.exists()
        optional = label.startswith('备用模板包')
        mark = '✓' if good else ('!' if optional else '✗')
        extra = '（可选，公开版无 kit）' if optional and not good else ''
        print(f'{mark} {label}  {p}{extra}')
        if not optional:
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


def cmd_config(args):
    """读 data/config.json 的单项值（给 启动.bat 在有无 Python 时都能读配置）。"""
    p = DATA / 'config.json'
    cfg = {}
    if p.exists():
        try:
            cfg = json.loads(p.read_text(encoding='utf-8'))
        except Exception:  # noqa: BLE001
            pass
    default = 8765 if args.key == 'port' else ''
    print(cfg.get(args.key, default))
    return 0


def cmd_kit(args):
    src = Path(args.pool)
    kit_out = (HOME / 'kit') if FROZEN else KIT
    kit_out.mkdir(exist_ok=True)
    items = ['README.md', '信息共享池规则.md', '通用建库提示词模板.md', '通用AI接手提示词模板.md', '_AI助手信息']
    n = 0
    for it in items:
        p = src / it
        if not p.exists():
            print(f'  跳过（不存在）：{it}')
            continue
        dst = kit_out / it
        if p.is_dir():
            # 运行时与个人数据不进模板包：会话/门禁/抽检/巡检/归档/pool.json/带日期留痕
            def _ignore(dirpath, names):
                skip = {'会话', '门禁', '抽检', '巡检', '归档', 'pool.json'}
                return [n for n in names if n in skip or re.match(r'20\d\d-\d\d-\d\d\.md$', n)]
            shutil.copytree(p, dst, dirs_exist_ok=True, ignore=_ignore)
        else:
            shutil.copy2(p, dst)
        n += 1
    (kit_out / 'kit.json').write_text(json.dumps(
        {'snapshotAt': __import__('time').strftime('%Y-%m-%d %H:%M:%S'), 'from': str(src), 'items': n},
        ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'模板包已更新：{kit_out}（{n} 项）')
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

    if sub == 'check' and args.all and not libs:
        libs = [d.name for d in sorted(root.iterdir())
                if d.is_dir() and not d.name.startswith(('_', '.'))]
    if not libs:
        print('✗ 需要 --lib 库名（check 可用 --all 全池）')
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
        _ask_ledger(root, lib, 'query', (args.sql or args.grep or args.topic or ''),
                    {'count': len(rows)}, actor=args.actor or 'AI')
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=1))
        else:
            print(f'\n查询  {lib} · {args.table}  命中 {len(rows)} 条')
            _dump_rows(rows, full=args.full)
        return 0

    if sub == 'peek':
        r = dbmod.peek(args.pool, lib, fid=args.id, rel=args.source,
                       anchor=args.anchor, max_chars=args.max_chars)
        _ask_ledger(root, lib, 'peek', (args.source or '') + str(args.id or ''), {}, actor=args.actor or 'AI')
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
            print(f'库：{r["root"]}　｜　体量：{r["docs"]} 篇 MD / {r["chars"]:,} 字节　｜　DB：**尚未建立**')
            print('→ 这个库还没迁数据。先说"库未迁移"，不要当成"项目没做"。')
            return 0
        print(f'库：{r["root"]}　｜　体量：{r["docs"]} 篇 MD / {r["chars"]:,} 字节　｜　'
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
        print('  5) 【先查硬约束】问到路径/目录/地址/端口/账号/版本/仓库/发布/部署/副本 → 必须先 db ask')
        print('     （环境类可直接 `db ask ... --env` 列全部带路径/IP 的条目），回答必须以 fact 编号+出处落地；')
        print('     扫盘（Get-ChildItem、看 mtime、翻 D:\\!Project）只能当旁证，不能当答案，更不能拿它断言"库里没写"。')
        print('  6) 要说"库里没这条"之前，至少换 2 种说法再 ask 一次，并写出查过的词；fact 条数没变 ≠ 库里没有旧条目。')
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
        if not args.q and not args.env:
            print('✗ 需要 --q "问题"（环境类问题可加 --env 直接列全部环境事实）')
            return 2
        if not args.q:
            args.q = '（环境事实清单：路径/IP/端口/部署）'
        r = dbmod.ask(args.pool, lib, args.q, limit=args.limit, actor=args.actor, env=args.env)
        _ask_ledger(root, lib, 'ask', args.q, r, actor=args.actor or 'AI')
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
        verdicts = {}
        problems = []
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
                if level in ('不合格', '需补正'):
                    hint = dbmod.fix_hint(cid, msg)
                    if hint:
                        print(f'        → 怎么修：{hint}')
            if r['verdict'] != '合格':
                problems.append(f'{l}（{r["verdict"]}：{", ".join(sorted({i[0] for i in r["items"] if i[1] != "提示"}))}）')
            bad += 1 if r['verdict'] == '不合格' else 0
            verdicts[r['verdict']] = verdicts.get(r['verdict'], 0) + 1
        print('\n汇总：' + ' ｜ '.join(f'{k} {v} 库' for k, v in verdicts.items())
              + f'（共 {len(libs)} 库）')
        if problems:
            print('待处置：' + '；'.join(problems))
        sample_tip = dbmod.semantic_sample_hint(args.pool)
        if sample_tip:
            print(f'语义抽检提醒（不判失败）：{sample_tip}')
        print('判定口径：不合格 → 禁止报完成；需补正 → 24h 内补齐；合格 → 可报完成。')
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

    if sub == 'metric-supersede':
        if args.old is None or args.new is None:
            print('✗ 需要 --old 旧metric id --new 新metric id')
            return 2
        r = dbmod.metric_supersede(args.pool, lib, args.old, args.new, args.note)
        print(f'✓ metric#{r["old"]} 已置「已推翻」，superseded_by → metric#{r["new"]}')
        return 0

    if sub == 'resolve':
        if args.id is None:
            print('✗ 需要 --id contradiction 编号')
            return 2
        r = dbmod.resolve_contradiction(args.pool, lib, args.id, args.note, args.arbiter)
        print(f'✓ contradiction#{r["id"]} 已裁决关闭（{r["resolved_at"]}）')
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



# ── P1 工具包（2026-12-19）：sample / stale / impact / stats ──────────────

def _lib_names(root: Path) -> list[str]:
    return [d.name for d in sorted(root.iterdir())
            if d.is_dir() and not d.name.startswith(('_', '.'))]


def _db_query(root: Path, lib: str, sql: str, params=()) -> list[dict]:
    dbp = root / lib / '_db' / f'{lib}.db'
    if not dbp.exists():
        return []
    c = sqlite3.connect(f'file:{dbp}?mode=ro', uri=True)
    c.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in c.execute(sql, params).fetchall()]
    except sqlite3.Error:
        return []
    finally:
        c.close()


def cmd_sample(args):
    """语义抽检：随机抽 fact 生成抽检单，供人回原文核对（回写标准第三道闸）。"""
    import hashlib
    import random
    root = Path(args.pool)
    libs = [args.lib] if args.lib else _lib_names(root)
    today = time.strftime('%Y-%m-%d')
    seed = args.seed or today
    rows = []
    for lib in libs:
        for r in _db_query(root, lib,
                           "SELECT id,topic,statement,claim_type,trust_tier,source_path,anchor,evidence_count "
                           "FROM fact WHERE status='有效'"):
            r['lib'] = lib
            rows.append(r)
    if not rows:
        print('✗ 没有可抽检的 fact')
        return 2
    rng = random.Random(int(hashlib.sha256((seed + '|' + ','.join(libs)).encode()).hexdigest()[:12], 16))
    picked = rng.sample(rows, min(args.n, len(rows)))
    out_dir = root / '_AI助手信息' / '抽检'
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f'{today}_抽检单.md'
    md = [f'# 语义抽检单 · {today}', '',
          f'- 范围：{", ".join(libs)}（有效 fact 共 {len(rows)} 条，抽 {len(picked)} 条，种子 {seed}）',
          '- 核法：逐条打开出处文件，核对原句语义是否与 statement 一致、类型/信任层是否标对。',
          '- 勾选：正确打 [x] 正确；错误打 [x] 错误并写明问题，错误条目须登记更正或 supersede。', '']
    for i, r in enumerate(picked, 1):
        md += [f'## {i}. [{r["lib"]}] fact#{r["id"]} · {r["topic"] or ""}',
               f'- statement：{r["statement"]}',
               f'- 类型/信任：{r["claim_type"] or "?"} / {r["trust_tier"] or "?"}；证据计数 {r["evidence_count"]}',
               f'- 出处：{r["lib"]}/{r["source_path"] or "?"}' + (f'（锚点 {r["anchor"]}）' if r['anchor'] else ''),
               '- [ ] 正确  [ ] 错误：', '']
    md += ['## 结论', '', f'- 正确 __ / {len(picked)}；错误 __ 条，错误率 __%',
           '- 抽检人：____  日期：____', '']
    out.write_text('\n'.join(md), encoding='utf-8')
    print(f'抽检单已生成：{out}（{len(picked)} 条，种子 {seed}，同日重跑结果一致）')
    for i, r in enumerate(picked, 1):
        print(f'  {i}. [{r["lib"]}] fact#{r["id"]} {str(r["statement"])[:60]}')
    return 0


def cmd_stale(args):
    """过期/漂移扫描：核对超期、预测到期、todo 超龄、长期无 event、源文件新于文档。"""
    import datetime
    root = Path(args.pool)
    today = datetime.date.today()
    limit = args.days
    items = []

    def age_days(datestr):
        try:
            return (today - datetime.date.fromisoformat(str(datestr)[:10])).days
        except Exception:
            return None

    # 根 README 最后核对
    readme = root / 'README.md'
    if readme.exists():
        m = re.search(r'最后核对[^0-9]*(\d{4}-\d{2}-\d{2})', readme.read_text(encoding='utf-8', errors='replace'))
        if m:
            a = age_days(m.group(1))
            if a is not None and a > limit:
                items.append(f'[README] 根 README 最后核对 {m.group(1)}，已 {a} 天（阈值 {limit}）')
    for lib in _lib_names(root):
        libdir = root / lib
        # 库 README 核对日期
        lreadme = libdir / 'README.md'
        if lreadme.exists():
            m = re.search(r'(?:最后核对|最后验证|核对日期)[^0-9]*(\d{4}-\d{2}-\d{2})',
                          lreadme.read_text(encoding='utf-8', errors='replace'))
            if m:
                a = age_days(m.group(1))
                if a is not None and a > limit:
                    items.append(f'[{lib}] 库 README 最后核对 {m.group(1)}，已 {a} 天')
        # 预测到期仍有效
        for r in _db_query(root, lib,
                           "SELECT id,topic,target_date FROM fact WHERE claim_type='预测' "
                           "AND status='有效' AND target_date IS NOT NULL AND target_date<>''"):
            a = age_days(r['target_date'])
            if a is not None and a > 0:
                items.append(f'[{lib}] 预测 fact#{r["id"]}（{r["topic"]}）到期 {r["target_date"]}，已过 {a} 天仍为有效')
        # todo 超龄未关闭
        for r in _db_query(root, lib,
                           "SELECT id,code,statement,created_at,status FROM todo "
                           "WHERE status NOT IN ('已完成','已关闭','完成','关闭')"):
            a = age_days(r['created_at'])
            if a is not None and a > limit:
                items.append(f'[{lib}] todo#{r["id"]} {r["code"] or ""} 已 {a} 天未关闭：{str(r["statement"])[:50]}')
        # 长期无 event
        ev = _db_query(root, lib, 'SELECT MAX(day) AS d FROM event')
        if ev and ev[0]['d']:
            a = age_days(ev[0]['d'])
            if a is not None and a > limit:
                items.append(f'[{lib}] 最近 event {ev[0]["d"]}，已 {a} 天无流水')
        elif ev:
            items.append(f'[{lib}] event 为空，库可能从未真正运转')
        # 原始资料新于库 README（源更新了、文档没跟上）
        raw = libdir / '10_原始资料'
        if raw.exists() and lreadme.exists():
            newest = max((p.stat().st_mtime for p in raw.rglob('*') if p.is_file()), default=0)
            if newest > lreadme.stat().st_mtime + 86400:
                nd = time.strftime('%Y-%m-%d', time.localtime(newest))
                items.append(f'[{lib}] 10_原始资料最新文件 {nd}，新于库 README，文档可能未同步')
    print(f'\n过期/漂移扫描  池：{root}  阈值 {limit} 天  命中 {len(items)} 项')
    for it in items:
        print('  · ' + it)
    if not items:
        print('  全部在保鲜期内')
    return 1 if items else 0



def cmd_impact(args):
    """锚点影响面：改动前列出所有记载该锚点的文档与 DB 条目；改完再跑查旧值残留。"""
    root = Path(args.pool)
    anchor = args.anchor
    libs = [args.lib] if args.lib else None
    print(f'\n锚点影响面  锚点：{anchor}  范围：{args.lib or "全池"}')
    doc_hits = 0
    for f in sorted(root.rglob('*.md')):
        rel = f.relative_to(root)
        if any(part in ('_db', '.git') for part in rel.parts):
            continue
        if libs and rel.parts[0] != libs[0]:
            continue
        try:
            lines = f.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            continue
        hits = [(i + 1, ln.strip()) for i, ln in enumerate(lines) if anchor in ln]
        if hits:
            doc_hits += len(hits)
            print(f'  {rel.as_posix()}（{len(hits)} 处）')
            for no, ln in hits[:8]:
                print(f'    L{no}: {ln[:120]}')
            if len(hits) > 8:
                print(f'    …另 {len(hits) - 8} 处')
    db_hits = 0
    for lib in (libs or _lib_names(root)):
        for table, cols in [('fact', 'id,topic,statement,status'),
                            ('todo', 'id,code,statement,status'),
                            ('event', 'id,summary,day')]:
            text_col = 'summary' if table == 'event' else 'statement'
            for r in _db_query(root, lib,
                               f'SELECT {cols} FROM {table} WHERE {text_col} LIKE ? OR '
                               + ('topic LIKE ?' if table == 'fact' else '1=0'),
                               (f'%{anchor}%', f'%{anchor}%') if table == 'fact' else (f'%{anchor}%',)):
                db_hits += 1
                print(f'  [DB {lib}.{table}#{r["id"]}] {str(r.get(text_col) or "")[:100]}')
    print(f'合计：文档 {doc_hits} 处，DB {db_hits} 条。改动后重跑本命令，旧值应为 0 处（历史更正注除外）。')
    return 0


STATS_START = '<!-- pool-stats:start 工具自动生成，勿手改 -->'
STATS_END = '<!-- pool-stats:end -->'


def _stats_block(root: Path) -> str:
    libs = _lib_names(root)
    chk = check_pool(root)
    totals = {'fact': 0, 'metric': 0, 'todo': 0, 'event': 0}
    verdicts = {}
    for lib in libs:
        for t in totals:
            rows = _db_query(root, lib, f'SELECT COUNT(*) AS n FROM {t}')
            totals[t] += rows[0]['n'] if rows else 0
        v = dbmod.check_lib(str(root), lib)['verdict']
        verdicts[v] = verdicts.get(v, 0) + 1
    files = [f for f in root.rglob('*') if f.is_file() and '.git' not in f.parts]
    md = [f for f in files if f.suffix.lower() == '.md']
    size_mb = sum(f.stat().st_size for f in files) / 1048576
    now = time.strftime('%Y-%m-%d %H:%M')
    grades = ' ｜ '.join(f'{k} {v} 库' for k, v in chk['grades'].items())
    dbv = ' ｜ '.join(f'{k} {v} 库' for k, v in verdicts.items())
    return '\n'.join([
        STATS_START,
        f'> **自动统计**（{now} 由 `pool.py stats` 生成，勿手改）：{len(libs)} 个项目库，'
        f'结构评级 {grades}，平均 {chk["avg_score"]} 分；db check {dbv}；'
        f'fact {totals["fact"]} / metric {totals["metric"]} / todo {totals["todo"]} / event {totals["event"]}；'
        f'全池 {len(files)} 个文件、{len(md)} 篇 Markdown、约 {size_mb:.1f} MB（不含 .git）。',
        STATS_END,
    ])


def _refresh_readme_stats(root: Path) -> bool:
    readme = root / 'README.md'
    if not readme.exists():
        return False
    s = readme.read_text(encoding='utf-8')
    block = _stats_block(root)
    if STATS_START in s and STATS_END in s:
        s = re.sub(re.escape(STATS_START) + r'.*?' + re.escape(STATS_END), block, s, flags=re.S)
    else:
        lines = s.splitlines()
        insert_at = next((i for i, ln in enumerate(lines) if ln.strip() == '---'), min(10, len(lines)))
        lines.insert(insert_at, block)
        s = '\n'.join(lines) + '\n'
    readme.write_text(s, encoding='utf-8', newline='\n')
    return True


def cmd_stats(args):
    root = Path(args.pool)
    if args.write:
        ok = _refresh_readme_stats(root)
        print('README 自动统计已刷新' if ok else '✗ 根 README 不存在')
        return 0 if ok else 2
    print(_stats_block(root))
    return 0


def cmd_scan(args):
    """自动扫描池内未登记的信息库并纳入。"""
    r = poolops.scan_register(args.pool, apply=not args.dry_run)
    found = r['found']
    if not found:
        print(f'池内扫描：未发现未登记的信息库（池：{args.pool}）')
        return 0
    if args.dry_run:
        print(f'池内扫描（dry-run，未登记）：{"、".join(found)}')
        return 0
    print(f'池内扫描：新纳入 {len(r["registered"])} 个库：{"、".join(r["registered"])}')
    print('  已登记门禁、初始化 _db、生成 00-7，并在根 README「库登记（自动）」段与当日留痕各记一行。')
    return 0


def cmd_archive(args):
    """归档 / 恢复 / 列出项目库。"""
    if args.list:
        names = poolops.list_archived(args.pool)
        print(f'已归档（_归档/）：{"、".join(names) if names else "（空）"}')
        return 0
    if args.restore:
        r = poolops.restore_lib(args.pool, args.restore)
        if not r['ok']:
            print('✗ ' + r['error'])
            return 1
        print(f'✓ 已恢复：{r["name"]}（回到池根，已重新登记门禁）')
        return 0
    if not args.lib:
        print('✗ 需要 --lib <库名>（或 --list / --restore <库名>）')
        return 2
    r = poolops.archive_lib(args.pool, args.lib)
    if not r['ok']:
        print('✗ ' + r['error'])
        return 1
    print(f'✓ 已归档：{r["from"]} → {r["to"]}（已从门禁清单移除；pool archive --restore "{r["from"]}" 可恢复）')
    return 0



def _git_lines(root, *a):
    r = subprocess.run(['git', '-c', f'safe.directory={root.as_posix()}', '-C', str(root), *a],
                       capture_output=True, text=True, encoding='utf-8', errors='replace')
    return [ln for ln in r.stdout.splitlines() if ln.strip()]


# ── 门禁：强制先读必读外链（访问码/结果码配对，2026-12-19 SOP 试点）──
def _gate_manifest(root):
    f = root / '_AI助手信息' / '规范' / '门禁清单.json'
    if not f.exists():
        return {'gated_libs': [], 'docs': [], 'probes': 3, 'expiry_hours': 4, 'max_attempts': 3}
    try:
        return json.loads(f.read_text(encoding='utf-8'))
    except Exception:
        return {'gated_libs': [], 'docs': [], 'probes': 3, 'expiry_hours': 4, 'max_attempts': 3}


_FOLD = {'“': '"', '”': '"', '‘': "'", '’': "'", '「': '"', '」': '"', '『': '"', '』': '"',
         '（': '(', '）': ')', '：': ':', '，': ',', '。': '.', '；': ';', '！': '!', '？': '?', '、': ','}


def _gate_norm(t, ver=2):
    """归一化答案/原行。ver=1 为 2026-12-31 之前的旧口径（老码沿用），ver=2 追加全半角与引号折叠。"""
    t = re.sub(r'[*`>]', '', t or '')
    t = re.sub(r'^[-\d.、\s]+', '', t.strip())
    if (ver or 1) >= 2:
        for k, v in _FOLD.items():
            t = t.replace(k, v)
        t = t.strip('"\'()')
    return re.sub(r'\s+', '', t)


def _gate_hash(t, ver=2):
    import hashlib
    return hashlib.sha256(_gate_norm(t, ver).encode('utf-8')).hexdigest()


def _probe_rows(path):
    """从一份文档抽出可作探针的行（口径同旧版：≥25 字普通正文，跳过表格/引用/代码块）。"""
    out = []
    if not path.exists():
        return out
    section = '（开头）'
    for ln in path.read_text(encoding='utf-8').splitlines():
        t = ln.strip()
        if t.startswith('#'):
            section = t.lstrip('#').strip()
            continue
        mb = re.match(r'^\*\*([^*。"/]{2,12})\*\*[：:]', t)
        if mb:
            section = mb.group(1)
        clean = _gate_norm(t)
        if len(clean) >= 25 and not t.startswith(('|', '>', '```')) and '{' not in t:
            out.append({'section': section, 'hash': _gate_hash(t), 'clean': clean})
    return out


def _uniqify(rows):
    """给每行挑文内唯一前缀（10/16/24/36 自适应）；挑不到唯一的丢弃，避免答者无法定位。"""
    keep = []
    for r in rows:
        for n in (10, 16, 24, 36):
            pref = r['clean'][:n]
            if sum(1 for x in rows if x['clean'].startswith(pref)) == 1:
                rr = dict(r)
                rr['prefix'] = pref
                keep.append(rr)
                break
    return keep


def _pick_one(rows, used=()):
    import random
    rows = [r for r in _uniqify(rows) if r['hash'] not in used]
    if not rows:
        return None
    random.shuffle(rows)
    return rows[0]


def _gate_lib_sources(root, lib):
    """本库坑槽：按 05-1 正文 > 00-6 > 00-4 优先级，收集所有有候选行的文档。"""
    d = root / lib
    out = []
    for sub, pat, label in (('05_问题与踩坑', '05-*.md', '本库踩坑'),
                            ('00_索引与导读', '00-6*.md', '本库自检'),
                            ('00_索引与导读', '00-4*.md', '本库未决')):
        base = d / sub
        if not base.exists():
            continue
        for f in sorted(base.glob(pat)):
            rows = _probe_rows(f)
            if rows:
                out.append((label, f, rows))
    return out


def _gate_env_source(root, lib):
    """本库环境槽：README 环境行优先（本机工作目录/仓库/分支/运行地址/端口），其后 00-6 答案要点。"""
    d = root / lib
    readme = d / 'README.md'
    if readme.exists():
        rows = []
        for ln in readme.read_text(encoding='utf-8').splitlines():
            t = ln.strip()
            if not t or t.startswith(('|', '>', '```', '#')):
                continue
            if re.search(r'(本机工作目录|仓库|分支|运行地址|端口|发布|版本)', t):
                clean = _gate_norm(t)
                if len(clean) >= 12:
                    rows.append({'section': 'README 环境行', 'hash': _gate_hash(t), 'clean': clean})
        if rows:
            return ('README 环境行', readme, rows)
    for f in sorted((d / '00_索引与导读').glob('00-6*.md')) if (d / '00_索引与导读').exists() else []:
        rows = _probe_rows(f)
        if rows:
            return ('本库自检', f, rows)
    return None


def _show_probes(root, rec):
    print('先读完必读外链：')
    for d in (_gate_manifest(root).get('docs') or []):
        print(f'  - {root / d["path"]}')
    if rec.get('degraded'):
        print(f'  ! 本槽缺源已降级：{"/".join(rec["degraded"])}（该库缺对应文档或文档无可抽行）')
    print('探针（逐字抄出整行，标点照抄）：')
    for i, pr in enumerate(rec.get('probes') or [], 1):
        tag = pr.get('slot', '池根')
        print(f'  {i}. 【{tag}】《{pr["doc"]}》「{pr["section"]}」一节中，以「{pr["prefix"]}」开头的那一行')
    ans = ' '.join(f'--answer "第{i}题原句"' for i in range(1, len(rec.get('probes') or []) + 1))
    print('读完后把答案交给 begin 校验配对（对上才登记会话并发结果码）：')
    print(f'  python pool.py begin "{root}" --lib {rec["lib"]} --ai {rec["ai"]} --task "任务" --tier 小改 --gate {rec["code"]} {ans}')
    print(f'  不确定答案可先预校验（不消耗次数）：python pool.py gate "{root}" --lib {rec["lib"]} --ai {rec["ai"]} --verify-code {rec["code"]} --answer "…" --answer "…" --answer "…"')


def cmd_gate(args):
    """发访问码：池根 1 + 本库坑 1 + 本库环境 1，随机抽行；支持复用/注销/预校验。"""
    import random, secrets
    root = Path(args.pool)
    man = _gate_manifest(root)
    docs = man.get('docs') or []
    if not docs:
        print('门禁清单无必读文档（_AI助手信息/规范/门禁清单.json），无需门禁。')
        return 1
    gate_dir = root / '_AI助手信息' / '门禁'
    gate_dir.mkdir(parents=True, exist_ok=True)
    ai = args.ai or 'AI'

    if getattr(args, 'abandon', ''):
        f = gate_dir / f'{args.abandon}.json'
        if not f.exists():
            print(f'✗ 访问码 {args.abandon} 不存在')
            return 2
        rec = json.loads(f.read_text(encoding='utf-8'))
        rec.update({'used': True, 'abandoned': True,
                    'abandoned_at': time.strftime('%Y-%m-%d %H:%M:%S'),
                    'abandon_reason': (args.reason or '未填')})
        f.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'✓ 已注销 {args.abandon}（原因：{rec["abandon_reason"]}），统计里记「领了未用-已注销」')
        return 0

    if getattr(args, 'verify_code', ''):
        f = gate_dir / f'{args.verify_code}.json'
        if not f.exists():
            print(f'✗ 访问码 {args.verify_code} 不存在')
            return 2
        rec = json.loads(f.read_text(encoding='utf-8'))
        ver = rec.get('norm', 1)
        probes = rec.get('probes') or []
        answers = args.answer or []
        if len(answers) != len(probes):
            print(f'✗ 预校验需要 {len(probes)} 个 --answer，你给了 {len(answers)} 个')
            return 2
        bad = [i + 1 for i, (a, pr) in enumerate(zip(answers, probes)) if _gate_hash(a, ver) != pr['hash']]
        if bad:
            print('✗ 预校验未过：第 ' + '、'.join(map(str, bad)) + ' 题与原句不一致（预校验不消耗次数，也不给答案）')
            return 1
        print('✓ 预校验通过（未消耗次数、未写盘），可以正式 begin')
        return 0

    if not getattr(args, 'new', False):
        cands = []
        for f in gate_dir.glob('G-*.json'):
            try:
                rec = json.loads(f.read_text(encoding='utf-8'))
            except Exception:
                continue
            if (rec.get('lib') == args.lib and rec.get('ai') == ai and not rec.get('used')
                    and not rec.get('abandoned') and not rec.get('attempts')
                    and time.strftime('%Y-%m-%d %H:%M:%S') <= rec.get('expires_at', '')):
                cands.append(rec)
        if cands:
            rec = max(cands, key=lambda r: r.get('issued_at', ''))
            print(f'○ 复用未用访问码：{rec["code"]}（{rec["expires_at"]} 前有效，复用不延长过期；'
                  f'要新码加 --new）')
            _show_probes(root, rec)
            return 0

    docs_rows = []
    for d in docs:
        f = root / d['path']
        if not f.exists():
            print(f'必读文档缺失：{d["path"]}')
            return 1
        rows = _probe_rows(f)
        if rows:
            docs_rows.append((d['label'], f, rows))
    if not docs_rows:
        print('必读文档里抽不到探针行。')
        return 1

    want = int(man.get('probes', 3))
    slots, degraded, used_hashes = [], [], set()

    def add(slot, label, f, row):
        slots.append({'doc': label, 'path': str(f.relative_to(root)).replace('\\', '/'),
                      'section': row['section'], 'prefix': row['prefix'],
                      'hash': row['hash'], 'slot': slot})
        used_hashes.add(row['hash'])

    label, f, rows = random.choice(docs_rows)
    r = _pick_one(rows)
    if r:
        add('池根', label, f, r)

    for slot, cand in (('本库坑', (_gate_lib_sources(root, args.lib) or [None])[0]),
                       ('本库环境', _gate_env_source(root, args.lib))):
        if not cand:
            degraded.append(slot)
            continue
        label, f, rows = cand
        r = _pick_one(rows, used_hashes)
        if r:
            add(slot, label, f, r)
        else:
            degraded.append(slot)

    while len(slots) < want:
        label, f, rows = random.choice(docs_rows)
        r = _pick_one(rows, used_hashes)
        if not r:
            break
        add('池根补齐', label, f, r)

    while True:
        code = 'G-' + secrets.token_hex(3).upper()
        if not (gate_dir / f'{code}.json').exists():
            break
    now = time.time()
    rec = {'code': code, 'lib': args.lib, 'ai': ai,
           'issued_at': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now)),
           'expires_at': time.strftime('%Y-%m-%d %H:%M:%S',
                                       time.localtime(now + float(man.get('expiry_hours', 4)) * 3600)),
           'used': False, 'attempts': 0, 'result_code': '', 'norm': 2,
           'probes': slots, 'degraded': degraded}
    (gate_dir / f'{code}.json').write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'访问码：{code}（库 {args.lib}，执行 {ai}，{rec["expires_at"]} 前有效，一次性）')
    _show_probes(root, rec)
    return 0



def _gate_verify(root, lib, ai, code, answers):
    """校验访问码+探针答案；成功返回 (result_code, '')，失败返回 ('', 原因)。"""
    import secrets
    man = _gate_manifest(root)
    f = root / '_AI助手信息' / '门禁' / f'{code}.json'
    if not code or not f.exists():
        return '', '访问码不存在，先跑 pool.py gate 领码并读必读外链'
    rec = json.loads(f.read_text(encoding='utf-8'))
    if rec.get('used'):
        return '', f'访问码 {code} 已用过（一次性），重新领码'
    if rec.get('lib') != lib or rec.get('ai') != ai:
        return '', f'访问码绑定的是 {rec.get("lib")}/{rec.get("ai")}，与本次 {lib}/{ai} 不符'
    if time.strftime('%Y-%m-%d %H:%M:%S') > rec.get('expires_at', ''):
        return '', f'访问码 {code} 已过期（{rec.get("expires_at")}），重新领码'
    if rec.get('attempts', 0) >= int(man.get('max_attempts', 3)):
        return '', f'访问码 {code} 答错次数超限，已作废，重新领码'
    probes = rec.get('probes') or []
    ver = rec.get('norm', 1)
    answers = answers or []
    bad = []
    if len(answers) != len(probes):
        bad = list(range(1, len(probes) + 1))
    else:
        bad = [i + 1 for i, (a, pr) in enumerate(zip(answers, probes)) if _gate_hash(a, ver) != pr['hash']]
    if bad:
        rec['attempts'] = rec.get('attempts', 0) + 1
        f.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding='utf-8')
        where = '第 ' + '、'.join(map(str, bad)) + ' 题' if len(answers) == len(probes) else '题数不对'
        return '', (f'探针答案不对（{where}与原句不一致；第 {rec["attempts"]} 次失败，上限 '
                    f'{man.get("max_attempts", 3)}）：回去把必读外链读完再答')
    rec['used'] = True
    rec['result_code'] = 'R-' + secrets.token_hex(3).upper()
    rec['verified_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
    f.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding='utf-8')
    return rec['result_code'], ''

def cmd_begin(args):
    """会话登记：开工前记录基线（git HEAD/未提交文件/库条数），finish 时比对并关闭。"""
    root = Path(args.pool)
    ai = args.ai or 'AI'
    man = _gate_manifest(root)
    gate_info = None
    if args.lib in (man.get('gated_libs') or []) and args.tier != '只读':
        result_code, err = _gate_verify(root, args.lib, ai, getattr(args, 'gate', ''), getattr(args, 'answer', []))
        if err:
            print(f'✗ 门禁未过：{err}')
            audit = _gate_audit(root, args.lib, ai, err, access_code=getattr(args, 'gate', '') or '',
                                kind='begin 未过')
            if audit:
                print(f'  已自动记录：{audit}')
            print(f'  本库已启用门禁：先跑 python pool.py gate "{root}" --lib {args.lib} --ai {ai} 领访问码，读完必读外链再 begin。')
            return 1
        gate_info = {'access_code': args.gate, 'result_code': result_code}
        print(f'✓ 门禁配对通过：访问码 {args.gate} → 结果码 {result_code}（finish 时再验配对）')
    sess_dir = root / '_AI助手信息' / '会话'
    sess_dir.mkdir(parents=True, exist_ok=True)
    head = _git_lines(root, 'rev-parse', '--short', 'HEAD')
    dirty = _git_lines(root, 'status', '--porcelain')
    counts = {}
    dbs = list((root / args.lib / '_db').glob('*.db'))
    if dbs:
        import sqlite3
        con = sqlite3.connect(f'file:{dbs[0]}?mode=ro', uri=True)
        for t in ('fact', 'event', 'todo'):
            try:
                counts[t] = con.execute(f'select count(*) from {t}').fetchone()[0]
            except Exception:
                counts[t] = None
        con.close()
    stamp = time.strftime('%Y%m%d-%H%M%S')
    sess = {'lib': args.lib, 'ai': ai, 'task': args.task, 'tier': args.tier,
            'started_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'status': 'open',
            'git_head': head[0] if head else '', 'dirty_baseline': dirty, 'counts': counts,
            'gate': gate_info}
    f = sess_dir / f'{stamp}_{args.lib}_{ai}.json'
    f.write_text(json.dumps(sess, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'✓ 会话已登记：{f.name}')
    print(f'  库 {args.lib} 执行 {ai} 分级 {args.tier} 基线 HEAD {sess["git_head"]} 未提交 {len(dirty)} 处 条数 {counts}')
    print('  收口时跑 finish 将自动比对基线并关闭本会话。')
    return 0


def _gate_reason_code(reason):
    """把失败原因归一成可统计的原因码（供 gateaud 查高频）。"""
    r = reason or ''
    pairs = [
        ('访问码不存在', '码不存在'),
        ('已用过', '码已用'),
        ('绑定的是', '绑定不符'),
        ('已过期', '码过期'),
        ('答错次数超限', '超次作废'),
        ('探针答案不对', '探针答错'),
        ('结果码对不上', '配对不符'),
        ('没有访问码', '无配对'),
        ('未走 gate', '无配对'),
    ]
    for k, v in pairs:
        if k in r:
            return v
    return '其他'


def _gate_audit(root, lib, ai, reason, access_code='', result_code='', kind='配对未对上'):
    """门禁未通过时自动落账（Bob 2026-12-31）：追加一行到 _AI助手信息/门禁/审计.md，并留 jsonl 备机读。

    返回写盘后的相对路径；失败只打印不中断收口（审计不能反过来挡住收口）。
    """
    try:
        d = root / '_AI助手信息' / '门禁'
        d.mkdir(parents=True, exist_ok=True)
        md = d / '审计.md'
        head = ('# 门禁审计（自动记录，勿手改）\n\n'
                '> 由 `pool.py` 在门禁未通过时自动追加：finish 阶段会话配对未对上（含门禁缺失）。\n'
                '> 查高频失败点：`python pool.py gateaud "<池>" --days 30`（读 `审计.jsonl`，只读统计）。\n\n'
                '| 时间 | 库 | 执行 | 类型 | 访问码 | 结果码 | 原因 |\n'
                '|---|---|---|---|---|---|---|\n')
        if not md.exists():
            md.write_text(head, encoding='utf-8')
        row = f'| {time.strftime("%Y-%m-%d %H:%M:%S")} | {lib} | {ai} | {kind} | ' \
              f'{access_code or "-"} | {result_code or "-"} | {reason} |\n'
        with md.open('a', encoding='utf-8') as f:
            f.write(row)
        jl = d / '审计.jsonl'
        with jl.open('a', encoding='utf-8') as f:
            f.write(json.dumps({'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'lib': lib, 'ai': ai,
                                'kind': kind, 'code': _gate_reason_code(reason),
                                'access_code': access_code,
                                'result_code': result_code, 'reason': reason},
                               ensure_ascii=False) + '\n')
        return str(md.relative_to(root)).replace('\\', '/')
    except Exception as e:  # noqa: BLE001
        print(f'  ! 门禁审计写入失败：{e}')
        return ''


def _ask_ledger(root, lib, kind, q, r, actor='AI'):
    """查证记账（Bob 2026-12-31 同意）：每次 db ask/query/peek 落一行元数据到 _AI助手信息/查证/<日期>.jsonl。

    只存元数据与问题哈希（不存原问题全文，避免把询问内容散进公共目录）；写盘失败只提示，不影响查询。
    """
    try:
        d = root / '_AI助手信息' / '查证'
        d.mkdir(parents=True, exist_ok=True)
        day = time.strftime('%Y-%m-%d')
        f = d / f'{day}.jsonl'
        row = {
            'at': time.strftime('%Y-%m-%d %H:%M:%S'),
            'lib': lib, 'ai': actor, 'kind': kind,
            'q_hash': hashlib.sha1((q or '').encode('utf-8')).hexdigest()[:12],
            'q_len': len(q or ''),
            'layer': r.get('layer') or ('L0' if kind == 'ask' else ''),
            'hits': len(r.get('answers') or []) if kind == 'ask' else (r.get('count') if isinstance(r.get('count'), int) else ''),
            'terms': (r.get('terms') or [])[:8],
            'nearest': [x.get('doc') for x in (r.get('nearest') or [])][:3],
        }
        with f.open('a', encoding='utf-8') as fp:
            fp.write(json.dumps(row, ensure_ascii=False) + '\n')
    except Exception as e:  # noqa: BLE001
        print(f'  ! 查证记账写入失败：{e}')


def _ask_stats(root, days=None):
    """读查证账本，回报（总次数, L0 次数）。"""
    d = root / '_AI助手信息' / '查证'
    n = l0 = 0
    cutoff = ''
    if days:
        cutoff = time.strftime('%Y-%m-%d', time.localtime(time.time() - days * 86400))
    if not d.exists():
        return 0, 0
    for f in d.glob('*.jsonl'):
        if cutoff and f.stem < cutoff:
            continue
        for ln in f.read_text(encoding='utf-8').splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                rec = json.loads(ln)
            except Exception:
                continue
            n += 1
            if str(rec.get('layer', '')).startswith('L0'):
                l0 += 1
    return n, l0


def cmd_gateaud(args):
    """门禁审计汇总：漏斗（领码→begin→finish）+ 同源率 + 按库/类型/原因码/执行者，只读。"""
    from collections import Counter
    root = Path(args.pool)
    gdir = root / '_AI助手信息' / '门禁'
    jl = gdir / '审计.jsonl'
    cutoff = ''
    if args.days:
        cutoff = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(time.time() - args.days * 86400))
    now = time.strftime('%Y-%m-%d %H:%M:%S')

    codes = []
    for f in sorted(gdir.glob('G-*.json')):
        try:
            rec = json.loads(f.read_text(encoding='utf-8'))
        except Exception:
            continue
        if args.lib and rec.get('lib') != args.lib:
            continue
        if cutoff and rec.get('issued_at', '') < cutoff:
            continue
        codes.append(rec)

    rows = []
    if jl.exists():
        for ln in jl.read_text(encoding='utf-8').splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                d = json.loads(ln)
            except Exception:
                continue
            if args.lib and d.get('lib') != args.lib:
                continue
            if cutoff and d.get('at', '') < cutoff:
                continue
            rows.append(d)

    # 会话：判断「已用未 finish」
    closed = set()
    sdir = root / '_AI助手信息' / '会话'
    if sdir.exists():
        for f in sdir.glob('*.json'):
            try:
                s = json.loads(f.read_text(encoding='utf-8'))
            except Exception:
                continue
            if s.get('status') == 'closed' and (s.get('gate') or {}).get('access_code'):
                closed.add(s['gate']['access_code'])

    used = [c for c in codes if c.get('used') and not c.get('abandoned')]
    aband = [c for c in codes if c.get('abandoned')]
    unused = [c for c in codes if not c.get('used') and not c.get('abandoned')]
    expired = [c for c in unused if c.get('expires_at', '') < now]
    pending = [c for c in unused if c.get('expires_at', '') >= now]
    used_finished = [c for c in used if c['code'] in closed]
    used_no_finish = [c for c in used if c['code'] not in closed]
    same_doc = [c for c in codes if len({(p.get('doc') or '') for p in (c.get('probes') or [])}) == 1]

    def rate(a, b):
        return f'{a}/{b}（{(a / b * 100):.1f}%）' if b else f'{a}/0'

    print(f'\n门禁审计  池：{root}  范围：{args.lib or "全池"}  窗口：{"全部" if not args.days else str(args.days) + " 天"}')
    print('  水位线：审计记账自 2026-12-31 13:22 起；此前的失败只打印不记账（无数据 ≠ 没失败）')
    if not codes and not rows:
        print('  窗口内没有领码记录，也没有失败记录。')
        return 0
    print(f'\n  漏斗（分母＝同窗领出的访问码总数 {len(codes)}）')
    print(f'    ├ 领码            {len(codes)}')
    print(f'    ├ begin 未过      {len([r for r in rows if r.get("kind") == "begin 未过"])}')
    print(f'    ├ 已用（发结果码） {len(used)}')
    print(f'    │   ├ finish 配对✓ {len(used_finished)}')
    print(f'    │   └ 已用未 finish {len(used_no_finish)}')
    print(f'    ├ finish 配对未对上 {len([r for r in rows if r.get("kind") != "begin 未过"])}')
    print(f'    ├ 领了未用        {rate(len(unused), len(codes))}'
          f'（显式注销 {len(aband)}；推断过期未用 {len(expired)}；仍在有效期 {len(pending)}）')
    print(f'    └ 探针同源率（3 题同一份文档） {rate(len(same_doc), len(codes))}')

    for title, key in (('按类型', 'kind'), ('按原因码', 'code'), ('按库', 'lib'), ('按执行者', 'ai')):
        if not rows:
            break
        cnt = Counter(r.get(key) or '-' for r in rows).most_common(args.top)
        print(f'  {title}：' + '，'.join(f'{k} {v}' for k, v in cnt))
    if aband:
        why = Counter(c.get('abandon_reason') or '未填' for c in aband).most_common(args.top)
        print('  注销原因（显式）：' + '，'.join(f'{k} {v}' for k, v in why))
    if rows:
        print('  最近 3 条失败：')
        for r in rows[-3:]:
            print(f"    {r.get('at')} {r.get('lib')} {r.get('kind')}({r.get('code')}) {r.get('reason')[:40]}")
    print('  注：未用码分因中「过期未用」「同人重领」为推断口径，与显式注销分列，不混算。')
    return 0



def _close_session(root, lib, ai):
    """finish 时找同库同执行者最新 open 会话，关闭并返回比对摘要；无登记返回提示。"""
    sess_dir = root / '_AI助手信息' / '会话'
    if not sess_dir.exists():
        return '无会话登记（未跑 begin）', False
    cands = []
    for f in sess_dir.glob('*.json'):
        try:
            d = json.loads(f.read_text(encoding='utf-8'))
        except Exception:
            continue
        if d.get('status') == 'open' and d.get('lib') == lib and d.get('ai') == ai:
            cands.append((f, d))
    if not cands:
        return '无会话登记（未跑 begin）', False
    f, d = sorted(cands)[-1]
    man = _gate_manifest(root)
    gate_note, gate_ok = '', True
    g = d.get('gate')
    if lib in (man.get('gated_libs') or []) and d.get('tier') != '只读':
        if not g:
            gate_note, gate_ok = ' 门禁缺失（会话无访问码/结果码配对）', False
            audit = _gate_audit(root, lib, ai, '会话没有访问码/结果码（未走 gate/begin 配对）')
            if audit:
                gate_note += f'，已记 {audit}'
        else:
            gf = root / '_AI助手信息' / '门禁' / f"{g.get('access_code', '')}.json"
            rec = json.loads(gf.read_text(encoding='utf-8')) if gf.exists() else {}
            if rec.get('used') and rec.get('result_code') == g.get('result_code'):
                gate_note = f" 门禁配对✓ {g['access_code']}→{g['result_code']}"
            else:
                gate_note, gate_ok = ' 门禁配对✗（结果码与访问码对不上）', False
                audit = _gate_audit(root, lib, ai,
                                    f"结果码对不上（记录 {g.get('result_code') or '-'}，"
                                    f"门禁记录 {rec.get('result_code') or '缺失'}）",
                                    access_code=g.get('access_code', ''), result_code=g.get('result_code', ''))
                if audit:
                    gate_note += f'，已记 {audit}'
    now_dirty = _git_lines(root, 'status', '--porcelain')
    base = set(d.get('dirty_baseline') or [])
    new_changes = [ln for ln in now_dirty if ln not in base]
    d['status'] = 'closed'
    d['finished_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
    d['changed_vs_baseline'] = new_changes
    f.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding='utf-8')
    return f'{f.name} 基线后新增变更 {len(new_changes)} 处（登记分级 {d.get("tier", "?")}）{gate_note}', gate_ok


def cmd_finish(args):
    """交付收口一条命令：sync 投影 → 留痕 → event → db check → 断链 → git 提交 → 交付凭证。

    目的：把回写标准的收口动作从「靠 AI 自觉逐项做」变成一条命令自动做完，
    并输出可核对的凭证。check 不合格仍会留痕和提交（历史不抹除），但退出码为 1，
    凭证里明确标注，禁止据此报「完成」。
    """
    root = Path(args.pool)
    lib = args.lib
    ai = args.ai or 'AI'
    today = time.strftime('%Y-%m-%d')
    print(f'\n交付收口 finish  池：{root}  库：{lib}  执行：{ai}')

    # 1) 标记块投影（幂等）
    r = dbmod.sync(args.pool, lib, actor=ai)
    sync_fail = len(r.get('fail') or [])
    print(f"  [1/7] sync 投影：标记块 {r.get('total', 0)}，新写 {len(r.get('ok') or [])}，"
          f"跳过 {len(r.get('skip') or [])}，失败 {sync_fail}")

    # 2) 刷新本库 00-7：事件驱动——谁收口，谁的入口就不会落后于生成器（2026-12-31 B 方案）
    try:
        g = aientry.gen_lib(root, root / lib, force=True)
        print(f"  [2/7] 00-7 已刷新（{g.get('action')}，生成器 {aientry.GEN_VER}）")
    except Exception as e:  # noqa: BLE001
        print(f'  [2/7] 00-7 刷新失败：{e}')

    # 3) 留痕 + 台账
    log_args = argparse.Namespace(pool=args.pool, title=args.title, body=args.summary,
                                  lib=lib, result='finish 收口，核查结果见交付凭证',
                                  has_secret=False)
    cmd_log(log_args)
    print('  [3/7] 留痕与台账已记')

    # 3) event 流水（真实工作才有 event；本命令即工作收口）
    ev = dbmod.add(args.pool, lib, 'event', summary=f'{args.title}：{args.summary}',
                   source=f'_AI助手信息/工作留痕/{today}.md', actor=ai)
    print(f"  [4/7] event#{ev['id']} 已写入")

    # 4) db check 本库
    chk = dbmod.check_lib(args.pool, lib)
    verdict = chk['verdict']
    print(f'  [5/7] db check {lib}：{verdict}')
    for cid, level, msg in chk['items']:
        print(f'        [{level}] {cid}  {msg}')
        if level in ('不合格', '需补正'):
            hint = dbmod.fix_hint(cid, msg)
            if hint:
                print(f'             → 怎么修：{hint}')

    # 5) 全池断链
    bad_links = [b for b in check_links(args.pool) if b['kind'] != 'soft']
    print(f'  [6/7] 断链检查：硬断链 {len(bad_links)} 处')
    for b in bad_links[:20]:
        print(f'        [{b["kind"]}] {b["file"]}  →  {b["target"]}')

    # 5.5) 导出 CSV 副本 + 刷新 README 自动统计（保证 git 里的是最新）
    try:
        exp = dbmod.export_lib(args.pool, lib)
        print(f"       CSV 导出：{exp['rows']} 行 → {exp['out']}")
    except Exception as e:  # noqa: BLE001
        print(f'       CSV 导出失败：{e}')
    if _refresh_readme_stats(root):
        print('       README 自动统计已刷新')

    sess_note, sess_ok = _close_session(root, lib, ai)
    print(f'       会话：{sess_note}')

    # 6) git 提交（池已入 git 时）
    commit = '（池未入 git，跳过）'
    if (root / '.git').exists() and not args.no_commit:
        def git(*a):
            return subprocess.run(['git', '-c', f'safe.directory={root.as_posix()}',
                                   '-C', str(root), *a],
                                  capture_output=True, text=True, encoding='utf-8',
                                  errors='replace')
        git('add', '-A')
        st = git('status', '--porcelain')
        changed = [ln for ln in st.stdout.splitlines() if ln.strip()]
        if changed:
            msg = f'[{lib}] {args.title}（{ai}·finish，db check {verdict}）'
            c = git('-c', f'user.name={ai}', '-c', 'user.email=ai@pool.local',
                    'commit', '-m', msg)
            h = git('rev-parse', '--short', 'HEAD')
            commit = f'{h.stdout.strip()}（{len(changed)} 个文件变更）' if c.returncode == 0 \
                else f'提交失败：{(c.stderr or c.stdout).strip()[:200]}'
        else:
            h = git('rev-parse', '--short', 'HEAD')
            commit = f'{h.stdout.strip()}（无文件变更，未新建提交）'
    print(f'  [7/7] git：{commit}')

    ok = verdict != '不合格' and not bad_links and sync_fail == 0 and sess_ok
    print('\n── 交付凭证 ─────────────────────────────')
    print(f'  时间：{time.strftime("%Y-%m-%d %H:%M:%S")}  库：{lib}  执行：{ai}')
    print(f'  标题：{args.title}')
    print(f'  sync：新写 {len(r.get("ok") or [])} / 失败 {sync_fail}')
    print(f'  db check：{verdict}  硬断链：{len(bad_links)}  git：{commit}')
    print(f'  留痕：_AI助手信息/工作留痕/{today}.md  event#{ev["id"]}')
    ask_n, ask_l0 = _ask_stats(root, days=None)
    print(f'  查证：本次会话窗口内记账 累计 {ask_n} 次（L0 {ask_l0} 次，L0={ask_l0} 表示查了但库里没有）')
    print(f'  会话：{sess_note}')
    print(f'  结论：{"可报完成" if ok else "禁止报完成，先补正上列问题"}')
    print('────────────────────────────────────────')
    return 0 if ok else 1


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

    p = sub.add_parser('config', help='读 data/config.json 单项值（--key pool|port）')
    p.add_argument('--key', default='pool', choices=['pool', 'port'])
    p.set_defaults(func=cmd_config)

    p = sub.add_parser('kit-snapshot', help='把当前池机制区固化为模板包')
    p.add_argument('pool')
    p.set_defaults(func=cmd_kit)

    p = sub.add_parser('db', help='每库微型数据库：init|add|query|ask|brief|peek|check|index|export|sync|supersede|retopic', epilog='例子（完整说明见池内 _AI助手信息/规范/pool命令手册.md，勿读源码）：\n  db brief <池> --lib SOP\n  db ask <池> --lib SOP --q "题库多少题"\n  db add <池> --lib SOP --table fact --topic 题库 --statement "MD里逐字原句" --from 出处文件.md --anchor 节号 --claim-type 事实 --trust T1\n  db supersede <池> --lib SOP --old 160 --new 194 --note 原因\n  db check <池> --lib SOP   /   db check <池> --all', formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('dbcmd', help='init / add / query / ask / brief / peek / check / index / export / sync / supersede / metric-supersede / retopic / resolve')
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
    p.add_argument('--env', action='store_true',
                   help='ask 时直接列出本库全部环境事实（带盘符路径/IP/端口），用于"项目在哪/线上哪版"')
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

    p = sub.add_parser('log', help='追加一行工作留痕，并在一致性台账记一行', epilog='例子：log <池> "标题" "做了什么" --lib SOP（标题正文是位置参数）', formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('pool')
    p.add_argument('title', help='条目标题，如「AI 入口刷新」')
    p.add_argument('body', help='做了什么（一句话）')
    p.add_argument('--lib', default='', help='涉及的项目库名；填了才记台账')
    p.add_argument('--result', default='', help='结果/影响')
    p.add_argument('--has-secret', action='store_true', help='本条含凭证（写入前须已脱敏）')
    p.set_defaults(func=cmd_log)

    p = sub.add_parser('begin', help='会话登记：开工记录基线，finish 比对并关闭', epilog='例子：begin <池> --lib SOP --ai 名字 --task 任务 --tier 小改 --gate G-XXXXXX --answer 原句1 --answer 原句2 --answer 原句3', formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('pool')
    p.add_argument('--lib', required=True, help='本次工作的项目库名')
    p.add_argument('--ai', default='AI', help='执行者名称')
    p.add_argument('--task', default='', help='任务一句话')
    p.add_argument('--tier', default='小改', help='分级：只读/小改/大改')
    p.add_argument('--gate', default='', help='门禁访问码（gate 命令发放）')
    p.add_argument('--answer', action='append', default=[], help='探针答案原句，可重复')
    p.set_defaults(func=cmd_begin)

    p = sub.add_parser('gate', help='门禁：发一次性访问码+随机探针，强制先读必读外链', epilog='例子：gate <池> --lib SOP --ai 名字；读完必读外链答探针，再 begin --gate 访问码 --answer 原句...', formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('pool')
    p.add_argument('--lib', required=True, help='本次工作的项目库名')
    p.add_argument('--ai', default='AI', help='执行者名称')
    p.add_argument('--new', action='store_true', help='强制发新码（默认同库同人已有未用未过期码时复用）')
    p.add_argument('--abandon', default='', help='注销一个访问码（任务取消/改判只读时用）')
    p.add_argument('--reason', default='', help='配合 --abandon：注销原因（重复领码/放弃/改判只读）')
    p.add_argument('--verify-code', default='', help='预校验：只比对答案、不消耗次数不写盘')
    p.add_argument('--answer', action='append', default=[], help='配合 --verify-code：探针答案，按题序重复传')
    p.set_defaults(func=cmd_gate)

    p = sub.add_parser('gateaud', help='门禁审计汇总：按库/类型/原因码统计失败次数，找高频卡点（只读）', epilog='例子：gateaud <池> --days 30；--lib SOP 只看某库', formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('pool')
    p.add_argument('--lib', default='', help='只统计某库；留空=全池')
    p.add_argument('--days', type=int, default=30, help='回看天数（0=全部，默认 30）')
    p.add_argument('--top', type=int, default=5, help='每类列前 N（默认 5）')
    p.set_defaults(func=cmd_gateaud)

    p = sub.add_parser('finish', help='交付收口：sync→留痕→event→db check→断链→git提交→交付凭证', epilog='例子：finish <池> --lib SOP --title 标题 --summary "分级：小改；一句话" --ai 名字', formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('pool')
    p.add_argument('--lib', required=True, help='本次交付涉及的项目库名')
    p.add_argument('--title', required=True, help='交付标题')
    p.add_argument('--summary', required=True, help='做了什么（一句话）')
    p.add_argument('--ai', default='AI', help='执行者名称（写入留痕/event/git 作者）')
    p.add_argument('--no-commit', action='store_true', help='只核查留痕，不做 git 提交')
    p.set_defaults(func=cmd_finish)

    p = sub.add_parser('sample', help='语义抽检：随机抽 fact 生成抽检单（第三道闸）')
    p.add_argument('pool')
    p.add_argument('--lib', default='', help='只抽某库；留空=全池')
    p.add_argument('--n', type=int, default=5, help='抽几条（默认 5）')
    p.add_argument('--seed', default='', help='随机种子（默认当天日期，同日重跑一致）')
    p.set_defaults(func=cmd_sample)

    p = sub.add_parser('stale', help='过期/漂移扫描：核对超期/预测到期/todo超龄/长期无event/源新于文档')
    p.add_argument('pool')
    p.add_argument('--days', type=int, default=30, help='保鲜阈值天数（默认 30）')
    p.set_defaults(func=cmd_stale)

    p = sub.add_parser('impact', help='锚点影响面：列出记载该锚点的全部文档与 DB 条目')
    p.add_argument('pool')
    p.add_argument('--anchor', required=True, help='关键词/编号/旧值')
    p.add_argument('--lib', default='', help='只查某库；留空=全池')
    p.set_defaults(func=cmd_impact)

    p = sub.add_parser('stats', help='全池自动统计（--write 刷新根 README 标记块）')
    p.add_argument('pool')
    p.add_argument('--write', action='store_true', help='写入根 README 自动统计块')
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser('scan', help='自动扫描池内未登记的信息库并纳入（门禁 + _db + 00-7）',
                       epilog='例子：scan "<池>"            扫描并登记\n      scan "<池>" --dry-run  只列出不登记',
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('pool')
    p.add_argument('--dry-run', action='store_true', help='只列出未登记的库，不登记')
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser('archive', help='归档项目库：移入 _归档/ 并从活跃清单移除（文件保留，可 restore）',
                       epilog='例子：archive "<池>" --lib 某库     归档\n      archive "<池>" --list         列出已归档\n      archive "<池>" --restore 某库 恢复',
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('pool')
    p.add_argument('--lib', default='', help='要归档的库名')
    p.add_argument('--list', action='store_true', help='列出 _归档 下的库')
    p.add_argument('--restore', default='', help='从 _归档 恢复指定库')
    p.set_defaults(func=cmd_archive)

    args = ap.parse_args()
    sys.exit(args.func(args))


if __name__ == '__main__':
    main()
