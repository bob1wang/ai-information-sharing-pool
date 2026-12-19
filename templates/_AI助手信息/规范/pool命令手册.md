# pool 命令手册（给 AI 用，勿读源码找用法）

> **版本**：v1.0 ｜ **最后核对**：2026-12-19 ｜ 与 pool.py 21 个子命令同步
> **铁律**：查命令用法先看本手册，再跑 `pool.py <命令> --help`。**禁止读 pool.py 或 app\*.py 源码找用法**——只有任务本身是改工具、或手册与实际输出不符时才许读源码，并把不符处登记为缺口（db gap）报给用户。
> 下文 `<池>` = `D:\Desktop\AI信息共享池`，`<工具>` = `D:\!Project\项目\AI信息共享池工具\pool.py`，命令一律 `python "<工具>" <命令> ...`。路径含空格和 `!`，必须加引号。退出码：0 成功，1 核查不合格/门禁未过，2 参数错误。

## 一、开工与收口（每次任务必走）

### gate 领访问码（门禁库小改/大改必走，只读豁免）
```
python "<工具>" gate "<池>" --lib SOP --ai 你的名字
```
输出：一次性访问码（绑定库+执行者，4 小时过期）+ 必读外链清单 + 3 道探针（逐字抄原句）。读完外链后把答案交给 begin。

### begin 会话登记
```
python "<工具>" begin "<池>" --lib SOP --ai 你的名字 --task "任务一句话" --tier 小改 --gate G-XXXXXX --answer "第1题原句" --answer "第2题原句" --answer "第3题原句"
```
- `--tier`：只读 / 小改（≤3 文件且不改口径）/ 大改（>3 文件或改口径或动代码）。
- 门禁库不带 `--gate/--answer` 会被拒绝；答错 3 次访问码作废，重新 gate。
- 成功输出结果码 R-XXXXXX 并登记会话基线。非门禁库省略 --gate/--answer。

### finish 交付收口
```
python "<工具>" finish "<池>" --lib SOP --title "交付标题" --summary "分级：小改；做了什么一句话" --ai 你的名字
```
自动做：sync 投影 → 留痕+台账 → event → db check → 断链 → CSV 导出 → README 统计 → git 提交 → 交付凭证。**没有 begin 登记、或门禁配对对不上、或 db check 不合格，凭证判「禁止报完成」退出码 1**（留痕和提交照常，历史不抹除）。报完成必须贴凭证。`--no-commit` 只核查不提交（测试用）。

### log 留痕（finish 已自动做，单独补记时用）
```
python "<工具>" log "<池>" "标题" "做了什么" --lib SOP
```
注意：标题和正文是**位置参数**，没有 --title/--body。

## 二、查库（只读）

### db brief 开工自检
```
python "<工具>" db brief "<池>" --lib SOP
```
输出体量行（开工回执原样贴）+ 最近 fact + 照做清单。

### db ask 提问检索（查信息第一步）
```
python "<工具>" db ask "<池>" --lib SOP --q "题库一共多少题"
```
命中后必须回原文核对再转述；未命中会给原文兜底或 L0 判定。换同义词可二次检索。

### db query 精确查询
```
python "<工具>" db query "<池>" --lib SOP --table fact --grep 题库 --limit 20
python "<工具>" db query "<池>" --lib SOP --sql "select id,statement from fact where status='有效'"
```
`--table`：fact/metric/todo/event/artifact/contradiction/alias。聚合统计用 --sql，不要用 ask 数数。

### db peek 按出处看原文段
```
python "<工具>" db peek "<池>" --lib SOP --id 194
python "<工具>" db peek "<池>" --lib SOP --from "13_前端搭建/12-07_SOP考题解析导入与组卷.md" --anchor "六、待办与已知差异"
```

### impact 锚点影响面（改动前预搜、改完查旧值残留）
```
python "<工具>" impact "<池>" --lib SOP --anchor 554
```
列出记载该词的全部文档位置 + DB 条目。省略 --lib 查全池。

## 三、写库（只能走这些入口，禁直改 sqlite，禁删改条目）

### db add 新增一条
```
python "<工具>" db add "<池>" --lib SOP --table fact --topic 题库 --statement "截至2026-12-19，库内题库共540题" --from "13_前端搭建/12-07_SOP考题解析导入与组卷.md" --anchor "六、待办与已知差异" --claim-type 事实 --trust T1
```
- `--statement` 必须是出处 MD 里**逐字存在**的一句话（D8，抄错一个标点写不进去）；`--from` 是出处文件相对路径，`--anchor` 是节号标题。
- `--claim-type`：事实/判断/预测/直引；预测必须带 `--target-date`。`--trust`：T1 实测/T2 文档/T3 自拟。
- `--table metric` 时改用 `--value 数值 --unit 单位 --method 怎么测的`（method 必填）。
- 其他表：todo（--summary/--code/--priority）、event（--summary）、artifact（--name/--path）、contradiction（--left/--right/--kind/--severity/--arbiter）。

### db batch 批量写入（上限 12 条/批）
```
python "<工具>" db batch "<池>" --lib SOP --file 清单.tsv --dry-run
python "<工具>" db batch "<池>" --lib SOP --file 清单.tsv
```
先 dry-run 看 D8 校验，修好再真跑。

### db sync 标记块投影
MD 里写标记块后投影进 DB；finish 会自动跑。单独跑：
```
python "<工具>" db sync "<池>" --lib SOP
```

### db supersede 推翻旧 fact（结论变更唯一正道）
```
python "<工具>" db supersede "<池>" --lib SOP --old 160 --new 194 --note "口径已更新为540题"
```
先 db add 新 fact，再 supersede 旧的。旧条置「已推翻」保留，不删除。**注意参数是 --old/--new 编号，不是语句。**

### db touch 重复验证加证据
```
python "<工具>" db touch "<池>" --lib SOP --id 194
```

### db gap 登记查不到的缺口
```
python "<工具>" db gap "<池>" --lib SOP --q "验收结论是什么" --note "08-02全待补充" --priority B
```
`--note` 写为什么查不到，`--from` 写应查哪份文档。

### db metric-supersede 作废旧指标值
```
python "<工具>" db metric-supersede "<池>" --lib SOP --old 1 --new 3 --note "题目总数554→540"
```
成功输出：`✓ metric#1 已置「已推翻」，superseded_by → metric#3`。不删行；`db query --table metric` 默认只查现行值，旧快照加 `--status 已推翻` 查。先 add 新 metric 再作废旧的，与 fact supersede 同规矩。

### db resolve 关闭 contradiction
```
python "<工具>" db resolve "<池>" --lib 双载体验证 --id 1 --note "以fact#20为准" --arbiter 池主
```

### db alias 别名
```
python "<工具>" db alias "<池>" --lib SOP --list
python "<工具>" db alias "<池>" --lib SOP --spoken 考题 --canon 题库
```

### db check 双载体核查
```
python "<工具>" db check "<池>" --lib SOP
python "<工具>" db check "<池>" --all
```
判定：合格可报完成 / 需补正 24h 内补齐 / 不合格禁止报完成。注意顺序：`db check <池> --lib 库`，子命令在池路径前面。

### db export / db index / db init（维护用，日常不用）
```
python "<工具>" db export "<池>" --lib SOP
python "<工具>" db index "<池>" --lib SOP
python "<工具>" db init "<池>" --lib 新库名
```

## 四、全池维护（巡检自动跑，手动排查时用）

```
python "<工具>" check "<池>"        # 结构体检：合规/合规（溯源红）/不合规，溯源<30% 标红
python "<工具>" links "<池>"        # 断链：硬断链才要修，软提示可忽略
python "<工具>" stale "<池>"        # 过期漂移扫描（30天）：核对超期/预测到期/todo超龄
python "<工具>" sample "<池>" --n 5 # 语义抽检单，落 _AI助手信息\抽检\
python "<工具>" stats "<池>" --write# 刷新根 README 自动统计块（finish 自动做）
python "<工具>" doctor              # 环境自检（不带池参数）
python "<工具>" aientry "<池>" --libs SOP   # 重生成某库 00-7（门禁库自动瘦身版）
```

## 五、建池建库与服务（用户明确要求时才用）

```
python "<工具>" serve "<池>"                    # 本地服务 127.0.0.1:8765，启动会刷新各库00-7
python "<工具>" newlib "<池>" "新项目名"         # 新建项目库骨架
python "<工具>" init "D:\新池" --name "池名" --owner 池主
python "<工具>" export "<池>" --libs SOP,portal -o x.poolpkg
python "<工具>" import "<池>" x.poolpkg --strategy incoming
python "<工具>" site "<池>" -o dist             # 只读静态站
python "<工具>" normalize "<池>" --dry-run      # 不合规库升级，先看计划
python "<工具>" kit-snapshot "<池>"             # 固化机制区为模板包
```

## 六、常见坑

- 参数顺序：`db <子命令> <池> --lib 库`；其他命令 `<命令> <池> ...`。写反会报参数错误。
- log 的标题正文是位置参数；finish 的 --title/--summary 是命名参数，别混。
- statement 逐字命中：先在 MD 里写好原句，再 db add 抄同一句；不要先编语句再去 MD 里凑。
- 改结论：add 新 + supersede 旧；没有 edit/delete 命令，也不要直改 sqlite 或 MD 原文凑答案。
- metric 旧值没有作废机制：新值另加一条，旧快照保留，查询时以最新日期为准并注明。
- 报错先看报错信息和本手册对应节，再跑 `--help`；仍解决不了登记 db gap 并报用户，不要翻源码。
