# 库结构自检（只读，不修改任何文件）
# 用法：pwsh -File "D:\Desktop\AI信息共享池\_AI助手信息\规范\库结构自检.ps1"
# 依据：同目录《信息库结构规范.md》v1.0

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not (Test-Path -LiteralPath $root)) { $root = 'D:\Desktop\AI信息共享池' }

$libs = @('SOP', 'portal', '华能数据库', '设备管理', '推送助手', '天智云软件', '追溯码')
$stdDirs = @('01_整体架构', '02_模块关系', '03_实施过程', '04_关键决策', '05_问题与踩坑', '06_解决方案', '07_优化调整', '08_效果与验证', '09_运维SOP', '10_原始资料', '11_项目成果')
$metaKeys = @('同步目标', '标注规则', '编造禁令', '入口')
$reqFiles = @('00-1_', '00-2_', '00-3_', '00-4_', '00-5_')

function Get-MdFiles([string]$p) {
    Get-ChildItem -LiteralPath $p -Recurse -File -Filter *.md -Force -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch '\\\.git\\' }
}

$rows = foreach ($lib in $libs) {
    $p = Join-Path $root $lib
    if (-not (Test-Path -LiteralPath $p)) {
        [pscustomobject]@{ 库 = $lib; 文档数 = 0; 骨架 = '库不存在'; 索引层 = '-'; 必备文件 = '-'; 元信息头 = '-'; 溯源覆盖率 = '-'; 偏差声明 = '-'; 空目录 = '-'; 评级 = '缺库' }
        continue
    }
    $dirs = Get-ChildItem -LiteralPath $p -Directory -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne '.git' }
    $md = Get-MdFiles $p
    $dirNames = $dirs.Name

    # 骨架：标准目录命中数（00 单独判）
    $hit = ($stdDirs | Where-Object { $dirNames -contains $_ }).Count
    $hasIndex = ($dirNames | Where-Object { $_ -like '00*' }).Count -gt 0
    $skeleton = "$hit/11" + $(if ($hasIndex) { ' +00' } else { ' 缺00' })

    # 索引层必备文件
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

    # 元信息头
    $readme = Join-Path $p 'README.md'
    $metaHit = 0
    if (Test-Path -LiteralPath $readme) {
        $head = (Get-Content -LiteralPath $readme -TotalCount 20 -Encoding utf8) -join "`n"
        $metaHit = ($metaKeys | Where-Object { $head -like "*$_*" }).Count
    } else { $head = '' }
    $meta = if (-not (Test-Path -LiteralPath $readme)) { '无README' } else { "$metaHit/4" }

    # 溯源覆盖
    if ($md.Count -gt 0) {
        $withS = ($md | Select-String -Pattern '\[S\d' -List -ErrorAction SilentlyContinue).Count
        $cov = '{0}% ({1}/{2})' -f [math]::Round(100 * $withS / $md.Count), $withS, $md.Count
    } else { $cov = '-' }

    # 偏差声明（全库任意层级，文件名含"编号映射与规范偏差"）
    $dev = if ($md | Where-Object { $_.Name -like '*编号映射与规范偏差*' }) { '有' } else { '无' }

    # 空目录
    $empty = ($dirs | Where-Object { (Get-ChildItem -LiteralPath $_.FullName -Recurse -File -Force -ErrorAction SilentlyContinue | Measure-Object).Count -eq 0 }).Count

    # 评级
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
"根目录：$root"
''
$rows | Format-Table -AutoSize
''
"标准差项：01..09 主题目录 + 10_原始资料 + 11_项目成果；00-1..00-5 必备；README 元信息头 4 项；偏差声明 00-0。"
"评级口径：合规 = 骨架齐 + 必备齐 + 元信息头 4/4 + 有 00-0；声明式合规 = 有 00-0 且元信息头 >=3；其余待整改。"
