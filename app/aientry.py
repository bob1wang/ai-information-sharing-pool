# -*- coding: utf-8 -*-
"""AI 入口：为每个项目库生成 00-7_AI接手提示词.md（按库，不按池）。

设计：
- 内容按真实文件树生成：绝对路径、目录清单、强制阅读顺序、三条铁律、回写规矩；
- 「本库特别注意」优先沿用已有 00-7 里的手写内容（刷新路径时不丢经验）；
- 自动补充几条机器可判断的提醒（未启用 [Sxx]、证据区目录、无 00-5 等）。
只写 00_索引与导读/00-7_AI接手提示词.md 与 README.md 的「AI 入口」行，不碰其他文件。
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from .paths import FROZEN

SKIP = {'.git', 'node_modules', '__pycache__', '_db', 'old'}
MARK = '<!-- generated-by: pool.py aientry -->'
# 生成器版本：改了提示词正文口径就 +1（g1 → g2 …）。
# 作用：check/stale 比对每库 00-7 里记的生成器版本，不一致即报"00-7 待刷新"，
# 免得"生成器改了、全池提示词却还是旧口径"没人发现（2026-12-31 事故，见 05-1 P24）。
GEN_VER = 'g4'
FILE = '00-7_AI接手提示词.md'
STD_LABEL = {
    '00': '索引与导读', '01': '整体架构', '02': '模块关系', '03': '实施过程', '04': '关键决策',
    '05': '问题与踩坑', '06': '解决方案', '07': '优化调整', '08': '效果与验证',
    '09': '运维SOP', '10': '原始资料', '11': '项目成果',
}
EVIDENCE_HINT = ('原始资料', '源文', '证据', '快照', '附录')


def _read(p: Path) -> str:
    return p.read_text(encoding='utf-8', errors='replace')


def _write(p: Path, s: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(s, encoding='utf-8', newline='\n')


def _md(lib: Path):
    return [p for p in lib.rglob('*.md') if not any(x in SKIP for x in p.parts)]


def _desc(lib: Path) -> str:
    rp = lib / 'README.md'
    if not rp.exists():
        return '（README 缺失，请先补一句话定位）'
    lines = _read(rp).splitlines()
    body = False
    buf = []
    for ln in lines:
        if ln.startswith('## '):
            if body and buf:
                break
            body = True
            continue
        if body and ln.strip() and not ln.startswith(('>', '|', '#', '```', '-', '!')):
            buf.append(ln.strip())
            if len(''.join(buf)) > 120:
                break
    s = ' '.join(buf)
    s = re.sub(r'【(自拟|实测|待补充)】<u>(.*?)</u>', r'\2', s)      # 去掉标注包装，只留内容
    s = re.split(r'[。；;]\s*依据[:：]', s)[0].strip()
    return s[:160] or '（README 第一节为空，请补一句话定位）'


def _existing_overrides(target: Path, lib: Path) -> tuple[str, list[str]]:
    """从已有 00-7 里抠手写的东西：一句话定位（「路径：」下一行）与阅读顺序清单；文件仍存在才沿用。"""
    if not target.exists():
        return '', []
    s = _read(target)
    desc = ''
    m = re.search(r'^路径[:：].*\n([^\n【\n][^\n]{4,200})$', s, re.M)
    if m:
        desc = m.group(1).strip()
    order = []
    m = re.search(r'【(?:强制上手流程|阅读顺序)[^\n]*】\n((?:\s+\d+\.\s+[^\n]+\n?)+)', s)
    if m:
        for ln in m.group(1).splitlines():
            f = re.sub(r'^\s*\d+\.\s*', '', ln).strip()
            if f and (lib / f).exists():
                order.append(f)
    return desc, order


def _tree(lib: Path, limit=24) -> str:
    out = []
    dirs = sorted([p for p in lib.iterdir() if p.is_dir() and p.name not in SKIP], key=lambda x: x.name)
    for d in dirs:
        n = sum(1 for _ in d.rglob('*.md'))
        first = next((p.name for p in sorted(d.iterdir()) if p.is_file()), '')
        label = STD_LABEL.get(d.name[:2], '项目专属章')
        out.append(f'├── {d.name}/   ({n} 篇，{label})' + (f'  例：{first}' if first else ''))
    roots = sorted(p.name for p in lib.iterdir() if p.is_file() and p.name != 'README.md')
    if roots:
        out.append(f'└── （库根散文件）{", ".join(roots[:6])}')
    return '\n'.join(out[:limit])


def _first_doc(lib: Path, dirname: str) -> str:
    d = lib / dirname
    if not d.is_dir():
        return ''
    c = sorted(p for p in d.iterdir() if p.suffix == '.md')
    return f'{dirname}/{c[0].name}' if c else ''


def _find_index(lib: Path, pat: str) -> str:
    d = lib / '00_索引与导读'
    if not d.is_dir():
        return ''
    c = sorted(p for p in d.iterdir() if p.suffix == '.md' and re.search(pat, p.name))
    return f'00_索引与导读/{c[0].name}' if c else ''


def _order(lib: Path) -> list[str]:
    o = ['README.md']
    for pat in (r'00-5[_-].*接手', r'00-5[_-].*上手'):
        f = _find_index(lib, pat)
        if f:
            o.append(f)
            break
    for d in ('01_整体架构', '04_关键决策', '05_问题与踩坑', '11_项目成果'):
        f = _first_doc(lib, d)
        if f:
            o.append(f)
    f = _find_index(lib, r'00-4[_-]')
    if f:
        o.append(f)
    return o


def _existing_notes(p: Path) -> str:
    """从已有 00-7 里抠出「本库特别注意」段落（保留手写经验）。"""
    if not p.exists():
        return ''
    s = _read(p)
    m = re.search(r'【本库特别注意】\n(.*?)(?=\n【|\n```|\Z)', s, re.S)
    return m.group(1).strip() if m else ''


def _auto_notes(lib: Path) -> list[str]:
    docs = _md(lib)
    notes = []
    sxx = sum(1 for p in docs if re.search(r'\[S\d', _read(p)))
    if docs and sxx == 0:
        notes.append('本库**未启用 [Sxx] 溯源编号**，证据靠文字级来源说明；不要凭空补编号，补号必须回原始材料核对。')
    ev = [d.name for d in lib.iterdir() if d.is_dir() and any(h in d.name for h in EVIDENCE_HINT)]
    if ev:
        notes.append(f'`{"`、`".join(ev)}` 是证据原件区，一律禁改。')
    if not (lib / '00_索引与导读' / '00-5_接手快速上手指南.md').exists() and not _find_index(lib, r'00-5[_-]'):
        notes.append('本库没有 00-5 接手指南，按上面的阅读顺序直接读正文。')
    todo = lib / '00_索引与导读' / '00-4_待补充与未决事项总表.md'
    if todo.exists():
        n = len(re.findall(r'^\|\s*[A-Z]?\d+', _read(todo), re.M))
        if n:
            notes.append(f'`00-4` 当前登记约 {n} 条待补充，动手前先扫一眼，别重复踩已知的坑。')
    return notes


def _note_key(line: str) -> str | None:
    if '00-4' in line and '待补充' in line:
        return 'todo04'
    if '证据原件区' in line:
        return 'evidence'
    if '00-5' in line and ('没有' in line or '缺' in line):
        return 'no05'
    if '[Sxx]' in line or 'Sxx' in line:
        return 'sxx'
    return None


def _dedupe_notes(notes: list[str]) -> list[str]:
    """同一条经验只留一条（按行去重，后来的覆盖先来的）。防「00-4 计数行」叠成两行。"""
    lines = []
    for n in notes:
        lines += [l for l in str(n).split('\n') if l.strip()]
    kept, keys = [], []
    for l in reversed(lines):          # 倒序遍历 = 新的优先
        k = _note_key(l)
        if k and k in keys:
            continue
        if k:
            keys.append(k)
        kept.append(l)
    return list(reversed(kept))


def _core_rules(root: Path, tool: Path, lib_name: str) -> tuple[str, str]:
    """读池级核心页并替换占位符，生成期内嵌进 00-7（方案C：单一来源+全文内嵌）。"""
    core = root / '_AI助手信息' / '规范' / 'AI核心规则_一页纸.md'
    if not core.exists():
        return '（核心页缺失：_AI助手信息/规范/AI核心规则_一页纸.md，请先补建）', '缺失'
    text = _read(core)
    m = re.search(r'\*\*版本\*\*：\s*(v[\d.]+)', text)
    ver = m.group(1) if m else '未标版本'
    body = text.split('\n\n', 2)[-1] if text.startswith('# ') else text
    body = body.replace('{tool}', str(tool)).replace('{root}', str(root)).replace('{lib}', lib_name)
    return body.strip(), ver


def _gate_info(root: Path, lib_name: str) -> dict | None:
    """门禁清单里启用了本库则返回清单，否则 None。启用门禁的库 00-7 瘦身：细则外移核心页，靠访问码探针强制先读。"""
    f = root / '_AI助手信息' / '规范' / '门禁清单.json'
    if not f.exists():
        return None
    try:
        man = json.loads(_read(f))
    except Exception:
        return None
    return man if lib_name in (man.get('gated_libs') or []) else None

def build_prompt(root: Path, lib: Path, notes: list[str], desc: str = '', order: list[str] | None = None) -> str:
    today = time.strftime('%Y-%m-%d')
    if FROZEN:
        tool = Path(sys.executable).resolve()
        py_cmd = f'"{tool}"'
    else:
        tool = Path(__file__).resolve().parent.parent / 'pool.py'
        py_cmd = f'python "{tool}"'
    order = order or _order(lib)
    order_s = '\n'.join(f'  {i + 1}. {x}' for i, x in enumerate(order))
    core_s, core_ver = _core_rules(root, tool, lib.name)
    gate = _gate_info(root, lib.name)
    if gate:
        docs_s = '、'.join(f"{root / d['path']}（{d['label']}）" for d in gate.get('docs') or [])
        core_s = f'''本库启用**门禁**：规则细则一律不在本文件内嵌，全在必读外链里；不读就过不了开工门禁。
必读：{docs_s}
四步：① `{py_cmd} gate "{root}" --lib {lib.name} --ai <名>` 领一次性访问码＋随机探针 → ② 读外链、按探针逐字抄原句 → ③ `begin "{root}" --lib {lib.name} --task "<任务>" --tier 小改|大改 --gate <码> --answer ×3` 通过才登记会话、发结果码 → ④ 干活后 `finish "{root}" --lib {lib.name} --title "<标题>" --summary "<分级+一句话>" --ai <名>` 再验配对，对不上判禁止报完成。
访问码一次性、绑定库与执行者、4 小时过期、错 3 次作废；不许转给别的 AI 复用。'''
    notes = _dedupe_notes(notes)
    if len(notes) > 8:
        notes = notes[:8] + [f'（另有 {len(notes) - 8} 条历史注意项，见本库 00-4 与 05-1）']
    notes_s = '\n'.join(x if x.lstrip().startswith(('-', '*')) else f'- {x}' for x in notes) or '- （暂无）'
    return f'''你是「{lib.name}」的 AI：接手推进本项目，同时**维护这个资料库本身**；只在本库活动。

【开工·不做则本次回答作废】先跑 `{py_cmd} db brief "{root}" --lib "{lib.name}"`，再回执五项：
1. 「体量」行**原样贴出**（不许手写）；2. 已读文件各一行关键出处（文件#节号＋原句要点，只列文件名不算读过）；
3. 00-6 环境三问（每题写 fact 编号＋出处；写不出编号＝没查库、判不过；本库无 00-6 写「无测试」）；4. 工作计划一句；5. 未知项（无则写「无」）。

【红线·碰一条即作废】
1. 不许把"读了几篇 md"当查证：结论必须来自 `db ask` 命中＋回原文核对。
2. 每条结论末尾写（出处：文件#节号）；写不出就不写这条结论。
3. `L0-无记录`＝库里没有（要列出查过的词）；`L0-空库`＝未迁数据，**不许说成"项目没做"**。
4. 不许编造条目编号/数字/日期/文件名；不确定写"待查证＋应查哪份文档"。
5. 写库只走 `db add/batch/touch/gap/supersede`；禁改 sqlite、禁改 `10_原始资料`、禁改 MD 原文凑答案。
6. 查命令用法看《pool命令手册》或 `--help`；**禁止读 pool.py 源码**（任务本身是改工具除外）。

【写库与回写】改完项目≠任务结束：回写 03/04/05/08/11，并在 `_AI助手信息\\工作留痕\\<当天日期>.md` 记一条；**回写完成才算任务结束**。凭证、密码、Token 不写进任何文件。

【位置】池 {root} ｜ 本库 {lib}
{desc or _desc(lib)}
上手顺序（AI 用；人类不必按此读）：{' → '.join(order)}（每份至少给一行关键出处）

【本库核心（≤8 条，超出的见本库 00-4）】
{notes_s}

【规矩全文】{core_s if gate else f'细则全在 `{root}\\_AI助手信息\\规范\\AI核心规则_一页纸.md`（{core_ver}）与《pool命令手册》；本文件只留最小执行口径，不复制全文。'}
'''


def build_doc(root: Path, lib: Path, notes: list[str], desc: str = '', order: list[str] | None = None) -> str:
    ver = ''
    rp = lib / 'README.md'
    if rp.exists():
        m = re.search(r'\*\*版本\*\*：\s*([^｜|\n]+)', _read(rp))
        ver = m.group(1).strip() if m else ''
    prompt = build_prompt(root, lib, notes, desc, order)
    return f'''{MARK}
# 00-7 AI 接手提示词 · {lib.name}

> **这份文件只给 AI 用。** 本池口径（2026-12-31 起）：信息库是 AI 的知识底座，**不作为人类交接材料**——人类读者不需要通读本库，也不按本库做交接验收。
> **用法**：把下面「提示词正文」整段复制，发给任何 AI（Claude / GPT / 豆包 / 本地 Agent），它就知道自己该在哪个库、按什么规矩干活。
> **所属池**：`{root}`{f' ｜ **版本**：{ver}' if ver else ''}
> **核心规则版本**：{_core_rules(root, Path(__file__).resolve().parent.parent / 'pool.py', lib.name)[1]} ｜ **生成器**：{GEN_VER} ｜ **生成**：{time.strftime('%Y-%m-%d %H:%M')} by `pool.py aientry`；路径自动刷新，「本库核心」沿用已有内容并可手工补充（下一次刷新保留，上限 8 条）。

---

## 一、提示词正文（复制整段发给 AI）

````
{prompt}````

---

## 二、维护说明

- 正文由 `pool.py aientry` 生成，**勿手改**：通用规则改写池根《AI核心规则_一页纸》，本库事实写进本库文档；改完都要重跑 `aientry`。
- 「本库核心」沿用已有注意项并去重，**上限 8 条**；多了说明该归档到 00-4 / 05-1，而不是继续堆在入口里。
- 生成器 `g4`（2026-12-31）：本池口径改为「信息库只服务 AI」，删掉指向人类交接的岔路；`00-5` 定位为 AI 上手速查，`00-6` 定位为 AI 自检题。`g3` 的设计依据见本库 `04-1` 决策 14。
'''


def ensure_readme_line(lib: Path) -> bool:
    rp = lib / 'README.md'
    if not rp.exists():
        return False
    s = _read(rp)
    if 'AI 入口' in s:
        return False
    line = '> **AI 入口**：`00_索引与导读/00-7_AI接手提示词.md` —— 把其中代码块整段发给任何 AI，它就知道只在本库工作、按规矩回写。'
    lines = s.split('\n')
    for i, ln in enumerate(lines):
        if ln.startswith('> **入口**'):
            lines.insert(i + 1, line)
            break
    else:
        for i, ln in enumerate(lines):
            if ln.startswith('> ') and i + 1 < len(lines) and not lines[i + 1].startswith('> '):
                lines.insert(i + 1, line)
                break
        else:
            lines.insert(1, line)
    _write(rp, '\n'.join(lines))
    return True


def gen_lib(root: Path, lib: Path, force=False, extra_notes=()) -> dict:
    target = lib / '00_索引与导读' / FILE
    if target.exists() and not force and MARK not in _read(target):
        return {'lib': lib.name, 'action': 'skipped(handwritten)'}
    notes = []
    hand = _existing_notes(target)
    notes += [hand] if hand else []
    notes += [x for x in _auto_notes(lib) if x not in hand]
    notes += list(extra_notes)
    desc, order = _existing_overrides(target, lib)
    action = 'updated' if target.exists() else 'created'
    _write(target, build_doc(root, lib, notes, desc, order))
    readme = ensure_readme_line(lib)
    return {'lib': lib.name, 'action': action, 'readme_line': readme, 'notes': len(notes)}


def list_libs(root: Path) -> list[Path]:
    out = []
    for d in sorted(root.iterdir()):
        if d.is_dir() and not d.name.startswith(('_', '.')) and (d / 'README.md').exists():
            out.append(d)
    return out


def run(root: str | Path, libs=None, force=False) -> list[dict]:
    root = Path(root)
    targets = list_libs(root)
    if libs:
        targets = [t for t in targets if t.name in set(libs)]
    return [gen_lib(root, t, force) for t in targets]
