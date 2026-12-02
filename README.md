# AI 信息共享池工具 · pool.py

把 `AI信息共享池` 渲染成一页可浏览、可检索、可体检、可打包、可云备份的工具。
**零第三方依赖**：只要 Python 3.10+（标准库自带 sqlite3/FTS5）。

## 快速开始

```powershell
cd D:\!Project\项目\AI信息共享池工具
python pool.py serve "D:\Desktop\AI信息共享池"      # 起服务，自动开浏览器 127.0.0.1:8765
python pool.py check "D:\Desktop\AI信息共享池"      # 命令行体检
python pool.py site  "D:\Desktop\AI信息共享池" -o dist   # 导出只读静态站（可拷 U 盘）
```

也可以双击 `启动.bat`（记住池路径后可直接双击，见 `data\config.json`）。

> **这个目录可以随便放**：`启动.bat` 用 `%~dp0` 定位自己，代码里没有硬编码路径；`data\config.json` 只记池的位置和端口。整个 `AI信息共享池工具` 文件夹拷到任何盘任何目录都能直接跑（当前位于 `D:\!Project\项目\AI信息共享池工具`）。

## 网页能做的事（v0.5，不用记命令）

服务起来后 `http://127.0.0.1:8765` 就是全部入口，七个视图：

- **总览**：全池评分环、合规/声明式/待整改分布、17 周活跃热力图、每个库 16 天改动走势、库卡片（评分环 + 评级 + 篇数/体积/溯源 + 最近改动）
- **项目库**：目录活跃度条形图、目录树、该库最近改动（= 这个项目的"过程"）
- **文档**：正文 + 右侧大纲随滚动高亮 + 复制路径
- **时间线**：按月分组、按类型（实施/决策/踩坑/验证…）筛
- **规范体检**：四统计卡 + 每库分数条 + 问题明细
- **待补充总账**：A/B/C 优先级筛选
- **设置**：池目录（内置文件夹浏览器，换池即时生效）、端口、环境信息、Cloudflare R2（启用/测试/推送/拉取/看远端）、重建索引、从零建新池、导入

六个弹层：一键建池向导（三步）、新建项目库、导入（拖拽 + 冲突策略）、导出（勾库打包）、文件夹浏览、命令面板（`Ctrl+K`）。

静态站 `dist\index.html` 双击即用，功能同上但只读，顶栏显示"只读快照"。

调试深链：`?open=wizard|newlib|import|export|palette`。
## 全部命令

| 命令 | 说明 |
|---|---|
| `serve <池> [--port 8765] [--no-browser]` | 本地服务 |
| `check <池>` | 规范体检（骨架/必备/元信息头/溯源/偏差声明/空目录） |
| `export <池> [--libs a,b] [-o x.poolpkg]` | 按项目打包导出 |
| `import <池> <包> [--strategy incoming\|skip\|versioned] [--dry-run]` | 导入项目包 |
| `site <池> [-o dist]` | 导出静态站 |
| `newlib <池> <项目名>` | 在池内新建标准项目库骨架（每节带“写什么”提示） |
| `init <目录> [--name 池名] [--owner 维护者] [--demo\|--no-demo] [--yes]` | 从零铺一个标准池（交互向导，见下节） |
| `doctor` | 环境自检（Python / SQLite FTS5 / 模板 / 依赖 / rclone），给“就绪 / 有阻塞项”结论 |
| `kit-snapshot <池>` | 把当前池机制区固化为模板包 |
| `backup <池> init\|push\|pull\|ls\|check` | 云备份（rclone / Cloudflare R2） |

## 从零建一个标准池（给没用过这套东西的人）

```powershell
python pool.py doctor                        # 先自检：全 ✓ 再往下
python pool.py init D:\AI信息共享池           # 交互问三句：池名 / 维护者 / 带不带示例库
python pool.py serve D:\AI信息共享池          # 浏览器打开就能看
python pool.py newlib D:\AI信息共享池 "第一个项目"
```

铺出来的东西：`README.md`（池入口）、`开始使用.md`（新手三步）、`信息共享池规则.md`、两张提示词模板、`_AI助手信息\`（结构规范 + 自检脚本 + 留痕机制 + 能力清单）、`示例项目\`（17 篇虚构样板库，演示每节写到什么程度算合格）。

- 不加 `--yes` 就逐项问答；非交互环境自动取默认值。
- 目标目录必须为空或不存在，避免覆盖已有内容。
- 铺完会写 `_AI助手信息\pool.json`（池名 / 维护者 / 时间），网页顶栏按它显示池名；并自动体检、打印“接下来三步”。
- `templates\` = 通用匿名模板（可以发给任何人）；`kit\` = 我自己的池快照（只用于自己迁移）。`init` 优先用 `templates\`。

## 目录

```
D:\!Project\项目\AI信息共享池工具\
├── pool.py            # CLI 入口
├── app\               # scan / md2html / check / pack / search / server / site / backup
├── web\               # 前端（index.html / style.css / app.js），服务与静态共用
├── templates\         # 通用匿名模板包（init 默认用它，任何人可用）
├── kit\               # 我的池快照（自己迁移用，含个人路径）
├── data\              # config.json、pool.db（索引缓存，可删）
├── dist\              # site 导出的静态站（可删）
└── 启动.bat
```

## 三条设计约束

1. **对池只读**：只有 `import/newlib/init/site/export` 会写盘，且都是显式命令。
2. **索引可重建**：`data\pool.db` 是缓存，删了会自动重建（229 篇约 0.3 秒）。
3. **只绑本机**：服务固定 `127.0.0.1`，池里有内部资料，不要改成 `0.0.0.0`。

## 项目内文档

工具的完整说明、决策、踩坑、实测与换机 SOP 都在池里：
`D:\Desktop\AI信息共享池\信息池工具\`（从 `README.md` 或 `00_索引与导读\00-5_接手快速上手指南.md` 进）。
