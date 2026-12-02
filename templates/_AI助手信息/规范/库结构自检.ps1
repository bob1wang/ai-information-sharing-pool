# 库结构自检（只读，不修改任何文件）
# 用法：pwsh -File "<池根>\_AI助手信息\规范\库结构自检.ps1"
# 依据：同目录《信息库结构规范.md》
# 特点：自动发现项目库（根目录下不含 README 的机制目录与非库目录会被跳过），无需维护库名清单

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path -LiteralPath $root)) { throw "定位不到池根目录：$root" }

$stdDirs = @('01_整体架构', '02_模块关系', '03_实施过程', '04_关键决策', '05_问题与踩坑', '06_解决方案', '07_优化调整', '08_效果与验证', '09_运维SOP', '10_原始资料', '11_项目成果')
$metaKeys = @('同步目标', '标注规则', '编造禁令', '入口')
$reqFiles = @('00-1_', '00-2_', '00-3_', '00-4_', '00-5_')

function Get-MdFiles([string]$p) {
    Get-ChildItem -LiteralPath $p -Recurse -File -Filter *.md -Force -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch '\\\.git\\' }
}

# 自动发现项目库：直属子目录，排除 _/. 开头；含 README.md 或 00* 目录才算项目库
$libDirs = Get-ChildItem -LiteralPath $root -Directory -Force -ErrorAction SilentlyContinue |
    Where-Object {
        $_.Name -notmatch '^[_.]' -and
        ((Test-Path -LiteralPath (Join-Path $_.FullName 'README.md')) -or
         (Get-ChildItem -LiteralPath $_.FullName -Directory -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -like '00*' }))
    } | Sort-Object Name

if (-not $libDirs) {
    "AI信息共享池 · 库结构自检   $(Get-Date -Format 'yyyy-MM-dd HH:mm')"
    "根目录：$root"
    ''
    '未发现任何项目库。用 `python pool.py newlib "<池>" "<项目名>"` 建第一个库。'
    return
}

$rows = foreach ($d in $libDirs) {
    $lib = $d.Name
    $p = $d.FullName
    $dirs = Get-ChildItem -LiteralPath $p -Directory -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne '.git' }
    $md = Get-MdFiles $p
    $dirNames = $dirs.Name

    $hit = ($stdDirs | Where-Object { $dirNames -contains $_ }).Count
    $hasIndex = ($dirNames | Where-Object { $_ -like '00*' }).Count -gt 0
    $skeleton = "$hit/11" + $(if ($hasIndex) { ' +00' } else { ' 缺00' })

    $idxDir = $dirs | Where-Object { $_.Name -like '00*' } | Select-Object -First 1
    if ($idxDir) {
        $idxFiles = @(Get-ChildItem -LiteralPath $idxDir.FullName -File -Force -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name)
    } else { $idxFiles = @() }
    $missing = @(); $oldName = @()
    foreach ($f in $reqFiles) {
        $n = $f.TrimEnd('_').Split('-')[1]
        if ($idxFiles | Where-Object { $_ -match "^00-$n[_-]" }) { continue }
        elseif ($idxFiles | Where-Object { $_ -match "^00-0$n[_-]" }) { $oldName += "00-$n" }
        else { $missing += "00-$n" }
    }
    $req = if ($missing.Count -eq 0 -and $oldName.Count -eq 0) { '齐' }
           elseif ($missing.Count -eq 0) { '齐(旧命名 ' + ($oldName -join '/') + ')' }
           else { '缺 ' + ($missing -join '/') + $(if ($oldName.Count) { ' 旧命名 ' + ($oldName -join '/') } else { '' }) }

    $readme = Join-Path $p 'README.md'
    $metaHit = 0
    if (Test-Path -LiteralPath $readme) {
        $head = (Get-Content -LiteralPath $readme -TotalCount 20 -Encoding utf8) -join "`n"
        $metaHit = ($metaKeys | Where-Object { $head -like "*$_*" }).Count
    }
    $meta = if (-not (Test-Path -LiteralPath $readme)) { '无README' } else { "$metaHit/4" }

    if ($md.Count -gt 0) {
        $withS = ($md | Select-String -Pattern '\[S\d' -List -ErrorAction SilentlyContinue).Count
        $cov = '{0}% ({1}/{2})' -f [math]::Round(100 * $withS / $md.Count), $withS, $md.Count
    } else { $cov = '-' }

    $dev = if ($md | Where-Object { $_.Name -like '*编号映射与规范偏差*' }) { '有' } else { '无' }
    $empty = ($dirs | Where-Object { (Get-ChildItem -LiteralPath $_.FullName -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object).Count -eq 0 }).Count

    $skeletonOk = ($hit -eq 11)
    $grade = if ($skeletonOk -and $missing.Count -eq 0 -and $oldName.Count -eq 0 -and $metaHit -eq 4) { '合规' }
             elseif ($dev -eq '有' -and $metaHit -ge 3) { '声明式合规' }
             else { '待整改' }

    [pscustomobject]@{
        库 = $lib; 文档数 = $md.Count; 骨架 = $skeleton; 索引层 = $(if ($hasIndex) { '有' } else { '无' })
        必备文件 = $req; 元信息头 = $meta; 溯源覆盖率 = $cov; 偏差声明 = $dev; 空目录 = $empty; 评级 = $grade
    }
}

"AI信息共享池 · 库结构自检   $(Get-Date -Format 'yyyy-MM-dd HH:mm')"
"根目录：$root    发现项目库：$($rows.Count) 个（自动发现）"
''
$rows | Format-Table -AutoSize
''
$summary = $rows | Group-Object 评级 | ForEach-Object { "$($_.Name) $($_.Count)" }
"汇总：" + ($summary -join ' / ')
''
"标准差项：01..09 主题目录 + 10_原始资料 + 11_项目成果；00-1..00-5 必备；README 元信息头 4 项；偏差声明 00-0。"
"评级口径：合规 = 骨架齐 + 必备齐 + 元信息头 4/4；声明式合规 = 有 00-0 偏差声明 且 元信息头 >=3；其余待整改。"
