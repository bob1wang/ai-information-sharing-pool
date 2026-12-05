# AI 信息共享池工具 · pool.py

把「AI 信息共享池」——一个按项目分库、结构化沉淀经验与资料的本地方案——变成**一个可以带走的工具**：
指定池的位置 → 浏览器里看所有项目、进展、经历、沉淀 → 勾选项目打包带走 → 一键备份到 Cloudflare R2（S3 兼容）。

**零第三方依赖**：Python 3.10+ 标准库（sqlite3 / FTS5）即可运行，不需要 `pip install`。
A zero-dependency local web tool for a file-based, per-project knowledge pool: browse, search, lint, package, back up (S3/R2), and hand any project library to any AI with a per-library prompt.

## 它解决什么问题

一个人用多个 AI 做多个项目，每次换 AI、换电脑、换环境，之前的经验就散了。这个工具把「项目信息库」标准化（11 个编号目录 + 00 索引区 + 溯源编号 + 留痕台账），并提供：

| 能力 | 入口 |
|---|---|
| 网页浏览全部项目、目录树、时间线、待补充总账、全文检索 | `serve` → `http://127.0.0.1:8765` |
| 规范体检（合规 / 声明式合规 / 待整改，百分制） | `check` / 网页「体检」 |
| **AI 入口按库不按池**：每个库一份 `00-7_AI接手提示词.md`，写明库的本机路径、阅读顺序、硬规则，整段复制给任何 AI 即可接手 | `aientry` |
| 不合规的库一键升级为合规（先 dry-run 看计划，自动整库备份，不编内容） | `normalize` |
| 断链检查（硬断链 / 仅写文件名的软提示分级） | `links` |
| 一行留痕 + 一致性台账 | `log` |
| 按项目勾选打包 `.poolpkg`（manifest + sha256 + 体检结论），三策略导入 | `export` / `import` / 网页 |
| 从零初始化一个标准池（给没用过的人） | `init`（交互向导）/ 网页「一键建池」 |
| 云备份到 Cloudflare R2 或任何 S3 兼容存储（rclone） | `backup init\|push\|pull\|ls\|check` |
| 只读静态站导出，拷 U 盘双击可看（**仅用于分发**：一次性快照，不随源码/文档更新；自己看池一律用 `serve`） | `site` |

## 快速开始

```powershell
git clone https://github.com/bob1wang/ai-information-sharing-pool.git
cd ai-information-sharing-pool
python pool.py doctor                      # 环境自检：全 ✓ 再往下
python pool.py init D:\AI信息共享池          # 从零建池：问三句（池名 / 维护者 / 带不带示例库）
python pool.py serve D:\AI信息共享池          # 打开 http://127.0.0.1:8765
python pool.py newlib D:\AI信息共享池 "第一个项目"
```

Windows 也可以双击 `启动.bat`。整个文件夹拷到任何盘、任何目录都能直接跑——代码里没有硬编码路径，`data\config.json` 只记池的位置和端口。

已有池？直接 `python pool.py serve <你的池目录>` 即可。

## 全部命令

| 命令 | 说明 |
|---|---|
| `serve <池> [--port 8765] [--no-browser]` | 本地服务（只绑 127.0.0.1）。同池已在跑时不再起第二个实例，直接开浏览器；端口被别的池占着则自动顺延 |
| `check <池>` | 规范体检：骨架 / 必备索引 / 元信息头 / 溯源覆盖 / 偏差声明 / 空目录 |
| `aientry <池> [--libs a,b] [--force]` | 按库生成 / 刷新 AI 入口 `00-7_AI接手提示词.md`，并挂到库 README；搬家后 `--force` 刷路径 |
| `normalize <池> [--dry-run] [--no-backup]` | 不合规库 → 合规：改名归位、补 00-0~00-5、补目录占位、改写引用、补 README 元信息；自动整库备份 |
| `links <池> [--all]` | 断链扫描；只列硬断链，`--all` 连软提示一起看 |
| `log <池> "标题" "做了什么" --lib 库名` | 追加当日工作留痕，并在一致性台账记一行 |
| `export <池> [--libs a,b] [-o x.poolpkg]` | 按项目打包导出 |
| `import <池> <包> [--strategy incoming\|skip\|versioned] [--dry-run]` | 导入项目包 |
| `site <池> [-o dist]` | 导出只读静态站 |
| `newlib <池> <项目名>` | 新建标准项目库骨架（每节带「写什么」提示，自带 AI 入口） |
| `init <目录> [--name] [--owner] [--demo\|--no-demo] [--yes]` | 从零铺一个标准池 |
| `doctor` | 环境自检（Python / FTS5 / 模板 / 写权限 / rclone） |
| `kit-snapshot <池>` | 把当前池的机制区固化为自己的模板包 |
| `backup <池> init\|push\|pull\|ls\|check` | 云备份（rclone / Cloudflare R2） |

## 网页里能做什么

七个视图：总览（评分环、17 周活跃热力图、每库改动走势）、项目库（目录活跃度、目录树、最近改动）、文档（正文 + 大纲联动）、时间线、规范体检、待补充总账、设置（换池 / 端口 / R2 / 重建索引 / 建池 / 导入）。
弹层：一键建池向导、新建项目库、导入（拖拽 + 冲突策略）、导出（勾库打包）、文件夹浏览、**⇪ AI 入口**（展示该库 00-7 代码块 + 绝对路径，一键复制）、命令面板（`Ctrl+K`）。

## 目录

```
├── pool.py            # CLI 入口
├── app\               # scan / md2html / check / pack / search / server / site / backup / aientry / normalize
├── web\               # 前端（index.html / style.css / app.js），服务与静态站共用
├── templates\         # 通用匿名模板包（init 默认用它，任何人可用；含示例项目库）
├── data\              # 运行时生成：config.json、pool.db 索引缓存、backups\（不入库）
├── dist\              # site 导出的静态站（不入库）
└── 启动.bat
```

## 三条设计约束

1. **对池只读**：除显式的建 / 导 / 维护命令（`init / newlib / import / normalize / aientry / log`）外，其余命令不写盘。
2. **索引可重建**：`data\pool.db` 是缓存，删了自动重建。
3. **只绑本机**：服务固定 `127.0.0.1`；池里常有内部资料，不要改成 `0.0.0.0`。凭证只存本机 `config.json`，永不进池、不进导出包。

## 给 AI 用这个池：口径

**AI 入口按库，不按池。** 干哪个项目的活，就发哪个库的 `00_索引与导读\00-7_AI接手提示词.md`，不要把整池 README 丢给 AI 让它「自己看着办」。每个库 README 头部都有一行 `> **AI 入口**：` 指向它。

## License

MIT
