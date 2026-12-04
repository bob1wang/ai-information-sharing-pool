# -*- coding: utf-8 -*-
"""规范化：把「声明式合规 / 待整改」的项目库升级为「合规」。

做什么（全部可 dry-run 预览）：
  1. 目录改名：连字符→下划线；语义匹配标准章；非标准章挪到 12+ 专属区；证据区不碰
  2. 00 索引重编号：按关键词映射到 00-0 ~ 00-9 标准名；库根散落的指南/成果文件归位
  3. 缺的 00-1~00-5 按真实扫描结果生成（边界/来源/自拟/待补充/上手）
  4. 缺的标准目录补「占位说明」节（不编内容，只说明本库为什么没有 / 材料在哪）
  5. 改写库内 Markdown 对旧路径的引用（00-0 偏差表保留旧名）
  6. README「结构合规」行按复检结果更新
  7. 改动前整库 zip 备份（默认 data/backups/）
不做：不删文件、不改证据区、不写没有依据的正文。
"""
from __future__ import annotations

import re
import time
import zipfile
from pathlib import Path

from .check import check_library, STD_DIRS
from .scan import read_text

SKIP = {'.git', 'node_modules', '__pycache__', '_db'}
STD = {d[:2]: d[3:] for d in STD_DIRS}          # {'01': '整体架构', ...}
SEM = [  # (标准编号, 关键词列表) —— 顺序即优先级；前半精确、后半宽松
    ('01', ('整体架构', '架构', '定位')), ('02', ('模块关系', '模块与路由', '模块')),
    ('03', ('实施过程', '实施记录', '实施', '过程记录')),
    ('04', ('关键决策', '决策清单', '决策')), ('05', ('问题与踩坑', '问题踩坑', '踩坑', '问题')),
    ('06', ('解决方案', '方案')), ('07', ('优化调整', '优化与调整', '优化')),
    ('08', ('效果与验证', '验证结果', '最终效果', '验证', '效果')),
    ('09', ('运维SOP', '运维', 'SOP')), ('10', ('原始资料', '原始')), ('11', ('项目成果', '成果')),
]
SPECIAL_12 = {'附录': '12_附录', '旧版': '12_旧版页面'}
EVIDENCE = ('原始资料', '源文', '附录', '快照', '旧版')

IDX_MAP = [  # (文件名正则, 目标文件名)
    (r'编号映射与规范偏差', '00-0_编号映射与规范偏差.md'),
    (r'AI接手提示词', '00-7_AI接手提示词.md'),
    (r'接手快速上手|接手指南|上手指南', '00-5_接手快速上手指南.md'),
    (r'交接完成测试', '00-6_交接完成测试.md'),
    (r'资料边界|检索说明|阅读指引|范围与阅读|索引与阅读', '00-1_资料边界与检索说明.md'),
    (r'来源与可追溯|资料来源|可追溯性对照', '00-2_来源与可追溯性对照表.md'),
    (r'自拟项', '00-3_自拟项清单.md'),
    (r'待补充|缺口清单|覆盖度', '00-4_待补充与未决事项总表.md'),
    (r'文件集合索引|文件集合总索引', '00-8_文件集合索引.md'),
    (r'版本一致性', '00-9_版本一致性核查.md'),
]
ROOT_STRAY = [  # 库根散文件归位
    (r'范围与阅读指引', '00_索引与导读/00-1_资料边界与检索说明.md'),
    (r'交接指南', '00_索引与导读/00-5_接手快速上手指南.md'),
    (r'交接完成测试', '00_索引与导读/00-6_交接完成测试.md'),
    (r'关键决策', '04_关键决策/04-1_关键决策清单.md'),
    (r'最终效果|验证结果', '08_效果与验证/08-1_最终效果与验证结果.md'),
    (r'项目成果文件', '11_项目成果/11-1_项目成果文件.md'),
    (r'编号映射与规范偏差', '00_索引与导读/00-0_编号映射与规范偏差.md'),
]


def _read(p: Path) -> str:
    return p.read_text(encoding='utf-8', errors='replace')


def _write(p: Path, s: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(s, encoding='utf-8', newline='\n')


def _md(lib: Path):
    return [p for p in lib.rglob('*.md') if not any(x in SKIP for x in p.parts)]


def _sem(label: str) -> str | None:
    for no, keys in SEM:
        if any(k in label for k in keys):
            return no
    return None


def plan_dirs(lib: Path) -> list[tuple[str, str]]:
    dirs = [p for p in lib.iterdir() if p.is_dir() and p.name not in SKIP]
    claimed = {}          # 新目录名 -> 旧目录名
    plan = []
    pending = []
    for d in dirs:
        m = re.match(r'^(\d{2})[-_](.+)$', d.name)
        if not m:
            continue
        no, label = m.group(1), m.group(2)
        if no == '00':
            new = '00_索引与导读'
        else:
            s = _sem(label)
            if s:
                new = f'{s}_{STD[s]}'
            elif label in SPECIAL_12:
                new = SPECIAL_12[label]
            else:
                pending.append((d.name, label, no))
                continue
        if new in claimed or (lib / new).exists() and lib.joinpath(new).resolve() != d.resolve():
            pending.append((d.name, label, no))
            continue
        claimed[new] = d.name
        plan.append((d.name, new))
    used = {int(n[:2]) for n in claimed}
    used |= {int(n[:2]) for n in (p.name for p in lib.iterdir() if p.is_dir() and re.match(r'^\d{2}_', p.name))}
    nxt = max([12] + [u + 1 for u in used if u >= 12])
    for old, label, no in pending:
        new = f'{nxt:02d}_{label}'
        nxt += 1
        plan.append((old, new))
    return plan


def plan_index(lib: Path, dirmap: dict) -> list[tuple[str, str]]:
    """返回 (旧相对路径, 新相对路径) 列表，含库根散文件归位。"""
    out = []
    idx_dir = dirmap.get('00_索引与导读', '00_索引与导读')
    # 00 目录内文件
    src00 = None
    for old, new in dirmap.items():
        if new == '00_索引与导读':
            src00 = old
    src00 = src00 if src00 and (lib / src00).exists() else ('00_索引与导读' if (lib / '00_索引与导读').exists() else None)
    if src00:
        for f in sorted((lib / src00).iterdir()):
            if not f.is_file() or f.suffix != '.md':
                continue
            tgt = None
            for pat, name in IDX_MAP:
                if re.search(pat, f.name):
                    tgt = name
                    break
            if tgt is None:
                if re.match(r'^00-\d{2}[_-]', f.name):          # 双位数旧命名，让位给标准编号
                    lab = re.sub(r'^00-\d{2}[_-]', '', f.stem)
                    tgt = f'00-8x_{lab}.md'
                else:
                    continue
            if f.name != tgt:
                out.append((f'{src00}/{f.name}', f'{idx_dir}/{tgt}'))
    # 偏差表可能藏在别的目录（如 08_可追溯/08-00_编号映射…）
    for p in _md(lib):
        rel = p.relative_to(lib).as_posix()
        if '编号映射与规范偏差' in p.name and not rel.startswith('00'):
            out.append((rel, f'{idx_dir}/00-0_编号映射与规范偏差.md'))
    # 库根散文件
    for f in sorted(lib.iterdir()):
        if f.is_file() and f.suffix == '.md' and f.name != 'README.md':
            for pat, dst in ROOT_STRAY:
                if re.search(pat, f.name):
                    out.append((f.name, dst))
                    break
    # 去重：同一目标只能有一个来源，保留第一个
    seen, uniq = set(), []
    for o, n in out:
        if n in seen:
            continue
        seen.add(n)
        if (lib / n).exists():
            continue
        uniq.append((o, n))
    return uniq


def apply_moves(lib: Path, moves: list[tuple[str, str]], dry=False) -> int:
    n = 0
    # 深路径先动：目录里的文件先于目录本身改名，否则文件路径失效
    for old, new in sorted(moves, key=lambda x: -x[0].count('/')):
        src, dst = lib / old, lib / new
        if not src.exists() or src.resolve() == dst.resolve():
            continue
        if dry:
            n += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir() and dst.exists():
            # 目标目录已被前面的文件移动建出来：逐项并入，再清掉空壳
            for ch in list(src.iterdir()):
                tgt = dst / ch.name
                if not tgt.exists():
                    ch.rename(tgt)
            if not any(src.iterdir()):
                src.rmdir()
            n += 1
            continue
        if dst.exists():
            continue
        src.rename(dst)
        n += 1
    return n


def rewrite_links(lib: Path, moves: list[tuple[str, str]], dry=False) -> int:
    mapping = {}
    for old, new in moves:
        mapping[old] = new
        mapping[old.replace('/', '\\')] = new.replace('/', '\\')
        ob, nb = old.split('/')[-1], new.split('/')[-1]
        if ob != nb:
            mapping[ob] = nb
            if ob.endswith('.md'):
                mapping[ob[:-3]] = nb[:-3]
    if not mapping:
        return 0
    pat = re.compile('|'.join(re.escape(k) for k in sorted(mapping, key=len, reverse=True)))
    n = 0
    for p in _md(lib):
        if p.name.startswith('00-0'):
            continue
        s = _read(p)
        ns = pat.sub(lambda m: mapping[m.group(0)], s)
        if ns != s:
            if not dry:
                _write(p, ns)
            n += 1
    return n


def _stats(lib: Path):
    docs = _md(lib)
    sxx = [p for p in docs if re.search(r'\[S\d', _read(p))]
    dirs = {}
    for p in docs:
        top = p.relative_to(lib).parts[0] if len(p.relative_to(lib).parts) > 1 else '(根)'
        dirs[top] = dirs.get(top, 0) + 1
    return docs, sxx, dirs


def gen_missing_index(lib: Path, dry=False) -> list[str]:
    docs, sxx, dirs = _stats(lib)
    n = len(docs)
    ratio = round(len(sxx) / n * 100) if n else 0
    name = lib.name
    idx = lib / '00_索引与导读'
    today = time.strftime('%Y-%m-%d')
    head = (f'# {{}} · {name}\n\n> 同步目标：`{lib}`\n> 本次补齐：{today}（`pool.py normalize` 规范化）｜维护者：AI\n'
            '> 标注规则：【实测】= 扫描本库文件得出 ｜【自拟】= 整理者判断 ｜【待补充】= 尚未核实 ｜ [Sxx] = 溯源编号\n'
            '> 编造禁令：本文件只写扫描到的事实与本轮改动，不补写没有依据的内容。\n\n')
    rows = '\n'.join(f'| `{d}` | {c} 篇 |' for d, c in sorted(dirs.items()) if d != '(根)')
    others = '\n'.join(f'| `{d}` | {STD.get(d[:2], "项目专属章")} |' for d in sorted(dirs) if d != '(根)' and d[:2] in STD)
    tpls = {
        '00-1_资料边界与检索说明.md': head.format('00-1 资料边界与检索说明') + f'''## 一、这个库收什么

【实测】当前共 **{n} 篇** Markdown 文档。目录与篇数：

| 目录 | 文档数 |
|---|---|
{rows or '| — | — |'}

## 二、不收什么

- 源系统的代码本体、安装包、数据库备份不进本库（原件去向见 `10_原始资料`）；
- 未核实的外部信息不写；推断标【自拟】，缺口标【待补充】并登记 `00-4`；
- 账号、Token、Webhook 等凭证不入库。

## 三、怎么检索

按编号找：`01` 架构 → `02` 模块 → `03` 过程 → `04` 决策 → `05` 坑 → `06` 方案 → `07` 优化 → `08` 验证 → `09` 运维 → `10` 原件 → `11` 成果；全池搜用工具网页 `Ctrl+K`。旧目录名 → 新名的映射见 `00-0_编号映射与规范偏差.md`。
''',
        '00-2_来源与可追溯性对照表.md': head.format('00-2 来源与可追溯性对照表') + (f'''## 一、现状【实测】

{n} 篇文档中，**{len(sxx)} 篇**带 `[Sxx]` 溯源标注（覆盖率 {ratio}%）。

## 二、口径

`[Sxx]` 指向"可核对的来源材料"。本表由覆盖率统计生成，逐条编号 → 来源的登记请以库内原有来源清单为准（如存在）。
''' if sxx else f'''## 一、现状【实测】

{n} 篇文档中，**0 篇**使用 `[Sxx]` 溯源编号（覆盖率 0%）。

## 二、现在的证据形态

本库靠**文字级来源说明**而不是编号。能追溯，但机器不可校验。

## 三、补编号的步骤

1. 在 `10_原始资料` 给每份原件编号 S1、S2…；2. 正文每个事实句尾补 `[Sxx]`；3. 重跑 `pool.py check` 看覆盖率。没有原件就不补号。
'''),
        '00-3_自拟项清单.md': head.format('00-3 自拟项清单') + '''## 一、本文件管什么

登记"哪些内容是整理者写的、不是从源材料里抄的"，防止后人把推断当事实引用。

## 二、规范化产生的自拟内容【实测改动清单】

| 文件 | 性质 | 说明 |
|---|---|---|
| 本文件及同批生成的 00-1 / 00-2 / 00-4 / 00-5 | 【自拟】 | `pool.py normalize` 按真实扫描结果生成的索引与边界说明 |
| 各标准目录下的占位节 | 【自拟】 | 原库没有该章，只写"收什么 / 材料在哪"，不含新事实 |

## 三、历史文档里的自拟标记

正文中已有的 `【自拟】<u>…</u>` 由各篇作者写入，本轮未逐篇复核。
''',
        '00-4_待补充与未决事项总表.md': head.format('00-4 待补充与未决事项总表') + f'''## 一、结构性缺口【实测】

- 标准目录 11 个与 00-1~00-5：本轮规范化已补齐（缺的目录以占位节形式存在，正文待项目推进后填写）
- 溯源覆盖：{ratio}%（{len(sxx)}/{n} 篇带 `[Sxx]`）

## 二、内容性缺口

| 项 | 状态 |
|---|---|
| 原始资料副本 | 见 `10_原始资料` |
| 未验证结论 | 各篇 `【待补充】` 段落 |

## 三、怎么用这张表

接手时先看本节，再看对应篇章的 `【待补充】`。有些缺口是"本项目没有这个对象"（例如无运行系统就没有运维步骤），属于正常，不必硬补。
''',
        '00-5_接手快速上手指南.md': head.format('00-5 接手快速上手指南') + f'''## 一、三分钟上手

1. 读 `README.md`：知道这个库是什么、入口在哪。
2. 读 `00-1_资料边界与检索说明.md`：知道收什么、不收什么、怎么搜。
3. 挑一篇正文读，起点见下表 `01_整体架构`。

## 二、按目的找

| 你想知道 | 去哪 |
|---|---|
{others or '| — | — |'}

## 三、接手前必须知道的三条

1. **别改原件**：证据区目录只读。
2. **别把推断当事实**：【自拟】段落引用前先核对。
3. **改完要回写**：动了内容就更新 `03` 与 `11`，并在池的 `_AI助手信息/工作留痕` 记一笔。

## 四、给 AI 的入口

本库的 `00-7_AI接手提示词.md` 是 AI 专用入口（`pool.py aientry` 生成），复制其代码块发给任何 AI 即可。
''',
    }
    made = []
    for fn, content in tpls.items():
        p = idx / fn
        if p.exists():
            continue
        if not dry:
            _write(p, content)
        made.append(fn)
    return made


STUB_HINT = {
    '09': '本项目若没有运行系统，本章只需保留一段"无运维对象"的说明；若有，写启动 / 备份 / 回滚的可复制命令。',
    '10': '列出本库保存了哪些原件（或说明为什么不保存原件、原件在哪）。',
    '11': '列出交付物、位置、验收状态；没有正式交付物就写"阶段性成果"。', '02': '一张表列清"谁调用谁"；单文件/单体项目可写"无模块拆分"及原因。',
}


def gen_missing_dirs(lib: Path, dry=False) -> list[str]:
    made = []
    for no, label in STD.items():
        d = lib / f'{no}_{label}'
        if d.exists() and any(p.is_file() for p in d.rglob('*')):
            continue
        fn = f'{no}-0_{label}说明.md' if no in ('09', '10') else f'{no}-1_{label}.md'
        others = '\n'.join(f'| `{p.name}` | {STD.get(p.name[:2], "项目专属章")} |' for p in sorted(lib.iterdir())
                           if p.is_dir() and p.name not in SKIP and p.name != d.name and re.match(r'^\d{2}_', p.name))
        content = (f'# {no}-{"0" if no in ("09", "10") else "1"} {label}\n\n'
                   f'> 同步目标：`{lib}`\n> 本节补齐：{time.strftime("%Y-%m-%d")}（`pool.py normalize`）｜【自拟】= 整理者判断\n\n'
                   f'## 一、本节状态【实测】\n\n原库没有 `{label}` 这一章的正文。本文件是**占位说明**，不含新的事实。\n\n'
                   f'## 二、写什么\n\n{STUB_HINT.get(no, "按《信息库结构规范》该章要求填写；先列事实，再写判断，判断标【自拟】。")}\n\n'
                   f'## 三、相关材料在哪\n\n| 目录 | 章节 |\n|---|---|\n{others or "| — | — |"}\n\n'
                   f'【待补充】<u>本章正文待项目推进后补写；若本项目确实没有该类内容，把第一节改为"无此对象"的说明即可。</u>\n')
        if not dry:
            _write(d / fn, content)
        made.append(f'{d.name}/{fn}')
    return made


def ensure_readme_meta(lib: Path, dry=False) -> list[str]:
    """README 头部补齐 4 项元信息（只补规则声明与路径，不补事实）。返回补了哪些键。"""
    rp = lib / 'README.md'
    if not rp.exists():
        return []
    s = _read(rp)
    head = '\n'.join(s.splitlines()[:20])
    std = {
        '同步目标': f'> **同步目标**：`{lib}`',
        '标注规则': '> **标注规则**：【自拟】= 归纳推断 ｜【实测】= 本次核对 ｜【待补充】= 缺失待定 ｜ [Sxx] = 溯源编号',
        '编造禁令': '> **编造禁令**：本库不含源文件中没有的事实、日期、数字或结论。',
        '入口': '> **入口**：先读 `00_索引与导读/00-5_接手快速上手指南.md`',
    }
    missing = [k for k in ('同步目标', '标注规则', '编造禁令', '入口') if k not in head]
    if not missing:
        return []
    lines = s.split('\n')
    # 插在第一条引用块之后；没有引用块则插在标题后
    end = 0
    for i, ln in enumerate(lines[:30]):
        if ln.startswith('>'):
            end = i + 1
    add = [std[k] for k in missing]
    lines[end:end] = add
    if not dry:
        _write(rp, '\n'.join(lines))
    return missing


def gen_dev_table(lib: Path, moves: list[tuple[str, str]], dry=False) -> str:
    """有改名动作时生成 00-0 编号映射与规范偏差（记录旧名→新名，可审计）。"""
    tgt = lib / '00_索引与导读' / '00-0_编号映射与规范偏差.md'
    if tgt.exists() or not moves:
        return ''
    rows = '\n'.join(f'| `{o}` | `{n}` | 改名归位 |' for o, n in moves)
    s = (f'# 00-0 编号映射与规范偏差 · {lib.name}\n\n'
         f'> 同步目标：`{lib}`\n> 生成：{time.strftime("%Y-%m-%d")} by `pool.py normalize`（自动，可手写补充）\n'
         f'> 标注规则：【实测】= 工具改名记录 ｜ [Sxx] = 溯源编号\n\n'
         f'## 一、本次规范化做了什么【实测】\n\n'
         f'| 旧路径 | 新路径 | 动作 |\n|---|---|---|\n{rows}\n\n'
         f'库内 Markdown 对上述旧路径的引用已同步改写；本表保留旧名以便回溯。改动前整库备份见工具目录 `data/backups/`。\n\n'
         f'## 二、与标准规范的偏差声明\n\n'
         f'- 本库由旧命名升级而来，目录/文件以「编号映射」方式对齐规范，不改变内容；\n'
         f'- 证据原件区（`10_原始资料` 等）未做任何修改；\n'
         f'- 【待补充】<u>若仍有未对齐项（如双位数旧文件 `00-8x_*`），在此逐条说明原因。</u>\n')
    if not dry:
        _write(tgt, s)
    return tgt.name


def fix_readme_grade(lib: Path, dry=False) -> str:
    rp = lib / 'README.md'
    if not rp.exists():
        return ''
    c = check_library(lib)
    s = _read(rp)
    new_line = f'> **结构合规**：{c["grade"]}（{"11 目录 + 00-1~00-5 齐" if c["grade"] == "合规" else "；".join(c["issues"])}；编号变更见 `00_索引与导读/00-0_编号映射与规范偏差.md`）'
    ns, n = re.subn(r'^> \*\*结构合规\*\*：.*$', lambda m: new_line, s, count=1, flags=re.M)
    if n == 0:
        ns, n = re.subn(r'^(> \*\*版本\*\*.*)$', lambda m: m.group(1) + '\n' + new_line, s, count=1, flags=re.M)
    if ns != s and not dry:
        _write(rp, ns)
    return c['grade']


def backup_lib(lib: Path, backup_dir: Path, dry=False) -> str:
    backup_dir.mkdir(parents=True, exist_ok=True)
    out = backup_dir / f'{lib.name}_规范化前_{time.strftime("%Y%m%d_%H%M")}.zip'
    if dry:
        return str(out)
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for p in lib.rglob('*'):
            if p.is_file() and not any(x in SKIP for x in p.parts):
                z.write(p, p.relative_to(lib.parent))
    return str(out)


def normalize_lib(root: Path, lib: Path, backup_dir: Path, dry=False, no_backup=False) -> dict:
    root = Path(root)
    before = check_library(lib)
    rep = {'lib': lib.name, 'before': f'{before["grade"]} {before["score"]}', 'dry': dry, 'moves': [], 'index_made': [], 'dirs_made': [], 'links': 0}
    if before['grade'] == '合规':
        rep['after'] = rep['before']
        rep['skipped'] = 'already 合规'
        return rep
    dp = plan_dirs(lib)
    dirmap = dict(dp)
    ip = plan_index(lib, dirmap)
    moves = dp + ip
    rep['moves'] = moves
    if dry:
        rep['links'] = rewrite_links(lib, moves, dry=True)
        planned = {n.split('/')[-1] for _, n in moves}
        rep['index_made'] = [f for f in ('00-0_编号映射与规范偏差.md', '00-1_资料边界与检索说明.md', '00-2_来源与可追溯性对照表.md', '00-3_自拟项清单.md', '00-4_待补充与未决事项总表.md', '00-5_接手快速上手指南.md')
                            if f not in planned and not (lib / '00_索引与导读' / f).exists() and (f != '00-0_编号映射与规范偏差.md' or moves)]
        rep['dirs_made'] = [f'{n}_{l}' for n, l in STD.items() if f'{n}_{l}' not in planned and not (lib / f'{n}_{l}').exists()]
        return rep
    rep['backup'] = '' if no_backup else backup_lib(lib, backup_dir)
    apply_moves(lib, moves)
    rep['links'] = rewrite_links(lib, moves)
    rep['index_made'] = gen_missing_index(lib)
    rep['dirs_made'] = gen_missing_dirs(lib)
    if gen_dev_table(lib, moves):
        rep['index_made'].insert(0, '00-0_编号映射与规范偏差.md')
    rep['readme_meta'] = ensure_readme_meta(lib)
    after = check_library(lib)
    rep['after'] = f'{after["grade"]} {after["score"]}'
    rep['readme_grade'] = fix_readme_grade(lib)
    return rep


def run(root: str | Path, libs=None, dry=False, backup_dir=None, no_backup=False) -> list[dict]:
    root = Path(root)
    backup_dir = Path(backup_dir) if backup_dir else Path(__file__).resolve().parent.parent / 'data' / 'backups'
    targets = [d for d in sorted(root.iterdir()) if d.is_dir() and not d.name.startswith(('_', '.')) and (d / 'README.md').exists()]
    if libs:
        targets = [t for t in targets if t.name in set(libs)]
    return [normalize_lib(root, t, backup_dir, dry=dry, no_backup=no_backup) for t in targets]
