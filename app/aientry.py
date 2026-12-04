# -*- coding: utf-8 -*-
"""AI 入口：为每个项目库生成 00-7_AI接手提示词.md（按库，不按池）。

设计：
- 内容按真实文件树生成：绝对路径、目录清单、强制阅读顺序、三条铁律、回写规矩；
- 「本库特别注意」优先沿用已有 00-7 里的手写内容（刷新路径时不丢经验）；
- 自动补充几条机器可判断的提醒（未启用 [Sxx]、证据区目录、无 00-5 等）。
只写 00_索引与导读/00-7_AI接手提示词.md 与 README.md 的「AI 入口」行，不碰其他文件。
"""
from __future__ import annotations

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


def build_prompt(root: Path, lib: Path, notes: list[str], desc: str = '', order: list[str] | None = None) -> str:
    today = time.strftime('%Y-%m-%d')
    tool = Path(__file__).resolve().parent.parent / 'pool.py'   # 本机工具绝对路径，命令可直接复制运行
    order = order or _order(lib)
    order_s = '\n'.join(f'  {i + 1}. {x}' for i, x in enumerate(order))
    notes = _dedupe_notes(notes)
    notes_s = '\n'.join(x if x.lstrip().startswith(('-', '*')) else f'- {x}' for x in notes) or '- （暂无）'
    return f'''你是「{lib.name}」项目的 AI。该项目的历史资料已经结构化归档，你的工作是接手并继续推进，同时**维护这个资料库本身**。

【第一件事（没做这一步，后面的回答一律作废）】
先跑一次自检，并把输出里的「体量」那一行**原样贴给用户**：
`python "{tool}" db brief "{root}" --lib "{lib.name}"`

【硬约束——违反任意一条，本次回答作废，用户会让你重来】
1. 不许跳过上面的自检。
2. 不许把"我读过某几篇 md"当成查证过。只读两三篇就下结论 = 违规；结论必须来自 `db ask` 命中 + 回原文核对。
3. 每条结论末尾必须写（出处：文件#节号）。写不出出处，就不许写这条结论。
4. 说"没有"之前必须分清：`L0-无记录` = 库里没有（要列出查过的词）；`L0-空库` = 库未迁数据。
   **任何情况下不许把 `L0-空库` 说成"这个项目没做 / 没有这回事"。**
5. 不许编造条目编号、数字、日期、文件名。不确定就写"待查证 + 应查哪份文档"。
6. 写库只能走 `db add / batch / touch / gap / supersede`；禁止直接改 sqlite；禁止改证据区、禁止改 MD 原文来"凑合答案"。
漏了任何一条，不要解释、不要辩解，直接把整条回答重做一遍。

【资料位置——只有这一个库】
所属池：{root}
路径：{lib}
{desc or _desc(lib)}

库内结构（真实清单，{today} 扫描）：
{_tree(lib)}

【强制上手流程，不得跳步】
{order_s}

【三条铁律】
1. 只在本库内活动。不做跨库修改；需要别的库的信息，去读，不要改。
2. 不编造。没有依据的内容标【自拟】<u>…</u>；拿不准的事实标【待补充】并登记 00-4；凭证、密码、Token 不写入任何文件。
3. 改完项目 ≠ 任务结束。改动必须同步回写本库（03 过程 / 04 决策 / 05 踩坑 / 08 验证 / 11 成果），并在池根 `_AI助手信息\\工作留痕\\<当天日期>.md` 记一条留痕。**回写完成才算任务结束。**

【回写规矩】
- 改动前先凭锚点（条目编号 / [Sxx] / 关键词）搜出"哪些文件记载了这个事实"，列成回写清单；
- 更新 ≠ 抹除：旧值保留、加注"更正于 <日期>"，再写新值；
- 回写后用锚点 grep 复核，确认无旧值残留；
- 证据原件区（`10_原始资料` 及本库标注为证据的目录）一律禁改。

【双载体规矩（2026-12-04 起，强制）】
- 本库正文写 MD；能从 MD 逐字摘出的原子条目，投影到本库 `_db\\{lib.name}.db`。DB 是切片，不是第二正文。
- 什么该写、写哪里、什么时候不写，一律查 `_AI助手信息\\规范\\信息回写标准_v1.1.md`，不凭感觉。

【查库三步走（不要一上来就读文件）】
工具路径：`{tool}`（下面的命令可直接复制运行；换了机器就换成 pool.py 的实际位置）

1. 先问库：`python "{tool}" db ask "{root}" --lib "{lib.name}" --q "<你的问题原话>"`
2. 命中后**按答案里的 `证据：<文件>#<节号>` 打开原文那一段核对**，不要只信 DB 里那一句结论；
   也可以 `python "{tool}" db peek "{root}" --lib "{lib.name}" --id <编号> --max-chars 3000` 直接调出那一段。
3. `db ask` 没命中，再换词查：`python "{tool}" db query "{root}" --lib "{lib.name}" --grep "词1|词2"`（可加 `--topic` 归类）。

【查不到的三种结论，必须分开说】
- `L1-精确` / `L2-别名扩展`：DB 里有条目，按上面第 2 步回原文核对后再答。
- `L3-全文兜底`：DB 里没有条目，工具按关键词从 MD 原文抓了一段给你。**这是线索，不是结论**——
  必须回原文读懂那一段再答；备注里写「本库还没投影（fact=0）」时，顺手把这段原文用标记块投影，下次同样的问就快了。
- `L0-无记录`：库里有数据但没查到这个 → 可以说"**库里没有记录**"，并列出你查过的词。
- `L0-空库`：库连 fact 都没有（多半是新库） → 只能说"**这个库还没投影**"，
  **绝对不许说成"这个项目没做 / 没有这回事"**——这是本体系最容易犯、代价最大的一种误判。
- **允许同一个问题换 2–3 种说法再查一遍**（口语 → 术语 → 章节名）。只查一次就断言"没有"，是误判的主要来源。

【写文档的同时就投影：标记块（首选做法）】
结论写进 MD 时，用一对注释标签把它包起来——渲染后看不见，但工具认得出，可以自动投影：

```
<!-- fact topic=数据库迁移 claim_type=事实 trust=T1 -->
SQL Server 迁移分三步：建库、导表结构、校验行数。
<!-- /fact -->
```

数值用 metric 标签（`value` 只写数字，单位单独写）：

```
<!-- metric topic=运行参数 name=调度器轮询间隔 value=20 unit=s method=原文直读 -->
调度器每 20 秒轮询一次。
<!-- /metric -->
```

写完这一篇**立刻投影**：`python "{tool}" db sync "{root}" --lib "{lib.name}"`
- 幂等：已经投影过的块自动跳过，重复跑不会重复插、也不会误加证据。
- 块内正文就是原文，D8 天然满足；**块外内容不投影**——宁可漏，不编。
- 交付前 `db check` 会报 `G-16 有标记块还没投影`；看到它就说明你写了文档却忘了 sync。

【回写入口（你可以自己判断时机，但只有这三种时候才写）】
1. **你自己往 MD 里新写了结论** → 用标记块包住 + `db sync`（上一节，首选）；
   原文早就在、只是没投影（比如接手别人的库）→ 批量写：
   `python "{tool}" db batch "{root}" --lib "{lib.name}" --file <清单.tsv>`
   （清单列：`topic / statement / source / anchor / claim_type / trust`；先 `--dry-run` 过一遍，D8 不过的不许绕过）
2. 同一条结论又被**独立验证**了一次 → 证据 +1，不新增行：
   `python "{tool}" db touch "{root}" --lib "{lib.name}" --id <fact编号>`
3. 问了但库里确实没有 → 把**欠账**记下来（不是答案）：
   `python "{tool}" db gap "{root}" --lib "{lib.name}" --q "<当时的问题>" --why "<缺什么>"`

【写库红线（碰一条就算破坏证据链）】
- 一次最多 12 条；批量有失败就整批先不交，改好再交，不许"先写进库再说"。
- 不许改 `statement`。口径变了就新写一条 + `db supersede --old <旧> --new <新>` 宣告旧条作废。
- 不许删条目。要作废只能 supersede，历史必须留着。
- 每条必须带 `source` + `anchor`，且逐字命中原文（D8）；MD 里没有的话，先写进 MD 再投影，不许反过来。

【写库与验收】
- 写库只能 `python pool.py db add ...`（直接连 sqlite3 写库违规）；`statement` 抄错一个标点就写不进去，这是故意的。
- 每条结论必须带出处（`文件#节号`）：数据库只给指针，原文才是证据。
- 交付前必跑 `python pool.py db check "{root}" --lib "{lib.name}"`；**不合格不许报"完成"**，需补正 24h 内补齐。
- 标准不适用时只能申请豁免（`【豁免申请】EX-日期-序号` + 用户书面确认），不得自行跳过。

【本库特别注意】
{notes_s}

【回答格式（硬性，形式即验证）】
- 结论一句话在前，后面紧跟（出处：文件#节号）；能给出处就是查证过，给不出就是没查。
- 数值写"值 + 单位 +（出处）"，不要把一整段原文贴上来当答案。
- 查不到就写：命中层 + 查过的词 + 建议改查哪份文档。
- 不许出现"通常来说""一般来说""根据我的理解""可能是"来代替出处。

【工作方式】
- 每个动作完成后报告：做了什么 / 结果数字 / 出处文件 / 下一步建议。
- 不确定就说"待查证 + 应查哪份文档"，不猜。
- 对外动作（发消息、发布、通知他人）先问用户再执行。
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
> **生成**：{time.strftime('%Y-%m-%d %H:%M')} by `pool.py aientry`；路径与文件清单每次运行自动刷新，「本库特别注意」段落沿用已有内容，可手工补充（下一次刷新会保留）。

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
