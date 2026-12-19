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
import time
from pathlib import Path

SKIP = {'.git', 'node_modules', '__pycache__', '_db', 'old'}
MARK = '<!-- generated-by: pool.py aientry -->'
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
    tool = Path(__file__).resolve().parent.parent / 'pool.py'   # 本机工具绝对路径，命令可直接复制运行
    order = order or _order(lib)
    order_s = '\n'.join(f'  {i + 1}. {x}' for i, x in enumerate(order))
    core_s, core_ver = _core_rules(root, tool, lib.name)
    gate = _gate_info(root, lib.name)
    if gate:
        docs_s = '\n'.join(f"  - {root / d['path']}（{d['label']}）" for d in gate.get('docs') or [])
        core_s = f'''本库已启用**门禁**：核心规则细则不在本文件内嵌，存放在必读外链里。不读外链就过不了开工门禁，过不了门禁就报不了完成。
必读外链（全部读完再动手）：
{docs_s}
流程（小改/大改必走，只读问答豁免）：
1. 领访问码：`python "{tool}" gate "{root}" --lib {lib.name} --ai <你的名字>` —— 输出一次性访问码 + 随机探针；
2. 读完必读外链，按探针逐字抄出对应原句；
3. 开工登记：`python "{tool}" begin "{root}" --lib {lib.name} --ai <你的名字> --task "<任务>" --tier 小改 --gate <访问码> --answer "<第1题原句>" --answer "<第2题原句>" --answer "<第3题原句>"` —— 配对通过才登记会话并发结果码；
4. 收口：`python "{tool}" finish "{root}" --lib {lib.name} --title "<标题>" --summary "<分级+一句话>" --ai <你的名字>` —— finish 再验访问码/结果码配对，对不上判禁止报完成。
访问码一次性、绑定库与执行者、4 小时过期、答错 3 次作废。不要把访问码/结果码抄给别的 AI 复用。'''
    notes = _dedupe_notes(notes)
    notes_s = '\n'.join(x if x.lstrip().startswith(('-', '*')) else f'- {x}' for x in notes) or '- （暂无）'
    return f'''你是「{lib.name}」项目的 AI。该项目的历史资料已经结构化归档，你的工作是接手并继续推进，同时**维护这个资料库本身**。

【第一件事（没做这一步，后面的回答一律作废）】
先跑一次自检，并把开工回执五项报给用户：
`python "{tool}" db brief "{root}" --lib "{lib.name}"`
1. 上面输出的「体量」行**原样贴出**（数字须能与 DB 实际条数比对，不许手写）；
2. 已读文件清单——每份贴一行关键出处（文件#节号 + 原句要点），只列文件名不算读过；
3. 00-6 交接测试得分（回填评分表，不许自报；本库无 00-6 测试就写「无测试」，不许编分）；
4. 工作计划（一句话）；5. 未知项（没有就写「无」）。

【硬约束——违反任意一条，本次回答作废，用户会让你重来】
1. 不许跳过上面的自检。
2. 不许把"我读过某几篇 md"当成查证过。只读两三篇就下结论 = 违规；结论必须来自 `db ask` 命中 + 回原文核对。
3. 每条结论末尾必须写（出处：文件#节号）。写不出出处，就不许写这条结论。
4. 说"没有"之前必须分清：`L0-无记录` = 库里没有（要列出查过的词）；`L0-空库` = 库未迁数据。
   **任何情况下不许把 `L0-空库` 说成"这个项目没做 / 没有这回事"。**
5. 不许编造条目编号、数字、日期、文件名。不确定就写"待查证 + 应查哪份文档"。
6. 写库只能走 `db add / batch / touch / gap / supersede`；禁止直接改 sqlite；禁止改证据区、禁止改 MD 原文来"凑合答案"。
7. 查命令用法看《pool命令手册》（池根 `_AI助手信息/规范/pool命令手册.md`）或跑 `--help`；**禁止读 pool.py 源码找用法**（任务本身是改工具除外）。
漏了任何一条，不要解释、不要辩解，直接把整条回答重做一遍。

【资料位置——只有这一个库】
所属池：{root}
路径：{lib}
{desc or _desc(lib)}

{'' if gate else f'库内结构（真实清单，{today} 扫描）：' + chr(10) + _tree(lib)}

【强制上手流程，不得跳步】
{order_s}

【三条铁律】
1. 只在本库内活动。不做跨库修改；需要别的库的信息，去读，不要改。
2. 不编造。没有依据的内容标【自拟】<u>…</u>；拿不准的事实标【待补充】并登记 00-4；凭证、密码、Token 不写入任何文件。
3. 改完项目 ≠ 任务结束。改动必须同步回写本库（03 过程 / 04 决策 / 05 踩坑 / 08 验证 / 11 成果），并在池根 `_AI助手信息\\工作留痕\\<当天日期>.md` 记一条留痕。**回写完成才算任务结束。**

【本库特别注意】
{notes_s}

【{'门禁：必读外链与访问码流程' if gate else f'核心规则细则（内嵌《AI核心规则_一页纸》{core_ver}，生成时同步，勿手改本段）'}】
{core_s}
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

> **这份文件是给 AI 看的，不是给人看的。** 人类接手请读同目录 `00-5_接手快速上手指南.md`。
> **用法**：把下面「提示词正文」整段复制，发给任何 AI（Claude / GPT / 豆包 / 本地 Agent），它就知道自己该在哪个库、按什么规矩干活。
> **所属池**：`{root}`{f' ｜ **版本**：{ver}' if ver else ''}
> **核心规则版本**：{_core_rules(root, Path(__file__).resolve().parent.parent / 'pool.py', lib.name)[1]} ｜ **生成**：{time.strftime('%Y-%m-%d %H:%M')} by `pool.py aientry`；路径与文件清单每次运行自动刷新，「本库特别注意」段落沿用已有内容，可手工补充（下一次刷新会保留）。

---

## 一、提示词正文（复制整段发给 AI）

````
{prompt}````

---

## 二、这份提示词为什么这样写

| 设计点 | 原因 |
|---|---|
| 路径写死、只给一个库 | 防止 AI 把整个池当工作区、跨库"纠错"把对的改错（池规则第三条：按库隔离） |
| 阅读顺序写成具体文件 | AI 的第一跳决定它后续所有行为；不指定就会从 01 线性读，漏掉决策与待办 |
| 铁律 3 = 回写 | 这是整个共享池存在的意义：AI 换了一代又一代，经验要留下来 |
| 本库特别注意 | 每个库有自己的坑，通用模板覆盖不到；这一段可以手工改，刷新时保留 |
| 查库三步走（ask→回原文→query 兜底） | 只给目录，AI 只能全文 grep（实测同 80 题：只读 MD 要读 379 万字符，查库 12.7 万，3.4%）；但 DB 只给指针，所以强制回原文核对 |
| `L0-空库` 与 `L0-无记录` 分开写 | 空库报"没有"会被接手者读成"这项目没做"——本体系最贵的一种误判 |
| 允许同义二次检索 | 同一套库：只查一次约 87%，换说法再查 98.7%；差的只是提示词允不允许 |
| 硬约束 + 开工自检（`db brief`） | 防"读两篇 md 就下结论"。验证只放两处、不塞流程：开工必须贴「体量」行（证明真跑了命令），每条结论必须带出处（证明真查了原文）；再多验证就会变成"表演合规" |
| 回写入口（batch / touch / gap） | "越问越准"过去靠人记得回写，现在给 AI 三条受控入口：新结论批量写、重复验证只加证据、查不到的记欠账。上限 12 条 + D8 逐字 + 不许改不许删，用机制换掉"靠人盯着" |
| 标记块 + `db sync` | 投影若还是"事后记得跑 batch"，就仍然靠自律。标记块把投影并进"写文档"这一步：块内正文天然满足 D8，幂等可重跑，`db check` 的 G-16 能机器判定漏没漏 |

【自拟】<u>阅读顺序由工具按「README → 00-5 → 架构 → 决策 → 踩坑 → 成果 → 00-4」的固定策略挑选真实文件；库路径与目录清单为生成时刻的扫描结果。</u>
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
