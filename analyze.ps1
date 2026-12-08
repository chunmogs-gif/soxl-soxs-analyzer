#requires -Version 5.1
param(
    [switch]$OpenReport
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ConfigPath = Join-Path $RootDir 'config.json'
$OutputDir = Join-Path $RootDir 'output'
$HistoryPath = Join-Path $OutputDir 'history.json'
$ReportPath = Join-Path $OutputDir 'latest-report.html'

. (Join-Path $RootDir 'lib\SentimentEngine.ps1')
. (Join-Path $RootDir 'lib\ReportBuilder.ps1')

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

$configRaw = [System.IO.File]::ReadAllText($ConfigPath, [System.Text.Encoding]::UTF8)
$config = $configRaw | ConvertFrom-Json

Write-Host '[1/3] 오늘의 반도체·거시 뉴스, 선물·시간외, SOX 30개 종목 시세를 수집하는 중...' -ForegroundColor Cyan

# Load existing history before analysis so past predictions can be auto-graded
$historyList = New-Object 'System.Collections.Generic.List[object]'
if (Test-Path $HistoryPath) {
    try {
        $prevJson = [System.IO.File]::ReadAllText($HistoryPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
        foreach ($item in @($prevJson)) {
            if ($null -ne $item) { $historyList.Add($item) }
        }
    }
    catch {
        # Reset corrupt history safely without blocking report
    }
}

$analysis = Invoke-SoxlSoxsAnalysis -Config $config -History $historyList.ToArray()

if ($analysis.PSObject.Properties['UpdatedHistory'] -and $null -ne $analysis.UpdatedHistory) {
    $historyList = New-Object 'System.Collections.Generic.List[object]'
    foreach ($uItem in @($analysis.UpdatedHistory)) {
        if ($null -ne $uItem) { $historyList.Add($uItem) }
    }
}

$soxlTick = $analysis.Market | Where-Object { $_.Symbol -eq 'SOXL' } | Select-Object -First 1
$soxsTick = $analysis.Market | Where-Object { $_.Symbol -eq 'SOXS' } | Select-Object -First 1
$soxTick = $analysis.Market | Where-Object { $_.Symbol -eq '^SOX' } | Select-Object -First 1

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$hasAnyData = ($analysis.NewsCounts.Total -gt 0) -or ($analysis.Sox30Stats.ValidCount -gt 0) -or ($null -ne $soxlTick -and $soxlTick.Ok)
if ($hasAnyData) {
    $entry = [PSCustomObject]@{
        timestamp         = $analysis.GeneratedAtKst.ToString('o')
        dateKst           = $analysis.GeneratedAtKst.ToString('yyyy-MM-dd HH:mm')
        sessionCode       = $analysis.SessionProfile.Code
        verdictCode       = $analysis.VerdictCode
        preferredEtf      = $analysis.PreferredEtf
        finalScore        = $analysis.FinalScore
        newsScore         = $analysis.NewsScore
        momentumScore     = $analysis.MomentumScore
        breadthScore      = $analysis.BreadthScore
        leadingScore      = $analysis.LeadingScore
        macroScore        = $analysis.MacroScore
        soxlPrice         = if ($soxlTick -and $soxlTick.Ok) { $soxlTick.Price } else { '-' }
        soxsPrice         = if ($soxsTick -and $soxsTick.Ok) { $soxsTick.Price } else { '-' }
        soxPrice          = if ($soxTick -and $soxTick.Ok) { $soxTick.Price } else { '-' }
        evalStatus        = 'PENDING'
        evalReturnPct     = 0.0
        evalTargetDate    = ''
        soxlNextReturnPct = $null
    }
    $historyList.Add($entry)
    if ($historyList.Count -gt 90) {
        $historyList = New-Object 'System.Collections.Generic.List[object]' (,($historyList | Select-Object -Last 90))
    }

    $historyArr = $historyList.ToArray()
    $historyJson = if ($historyArr.Count -eq 1) {
        '[' + (ConvertTo-Json -InputObject $historyArr[0] -Depth 4) + ']'
    } else {
        ConvertTo-Json -InputObject $historyArr -Depth 4
    }
    [System.IO.File]::WriteAllText($HistoryPath, $historyJson, $utf8NoBom)
}

Write-Host '[2/3] HTML 리포트를 생성하는 중...' -ForegroundColor Cyan
$html = Build-HtmlReport -Analysis $analysis -History $historyList.ToArray()
[System.IO.File]::WriteAllText($ReportPath, $html, $utf8NoBom)

Write-Host ''
Write-Host '============================================================' -ForegroundColor DarkCyan
Write-Host "  SOXL vs SOXS 오늘의 종합 판정: $($analysis.VerdictLabel)" -ForegroundColor Yellow
Write-Host "  실행 구간: $($analysis.SessionProfile.Label) ($($analysis.SessionProfile.EtTime))"
Write-Host "  종합 점수: $($analysis.FinalScore) / 100  |  뉴스:$($analysis.NewsScore)  모멘텀:$($analysis.MomentumScore)  확산도:$($analysis.BreadthScore)  선행:$($analysis.LeadingScore)  거시:$($analysis.MacroScore)"
if ($analysis.PSObject.Properties['Forecast'] -and $analysis.Forecast) {
    $f = $analysis.Forecast
    Write-Host "  예상 등락범위(참고): SOXL $($f.Soxl.Low)%~$($f.Soxl.High)% (중심 $($f.Soxl.Center)%) | SOXS $($f.Soxs.Low)%~$($f.Soxs.High)% | ^SOX $($f.Sox.Low)%~$($f.Sox.High)%" -ForegroundColor Cyan
}
Write-Host "  기술적 지표: $($analysis.Technicals.RsiNote) | ^SOX 20일선 이격: $($analysis.Technicals.IndexDistMa20Pct)% | SOXX/QQQ 1일 상대강도: $($analysis.Technicals.RelStrength1dPct)%p"
Write-Host "  분석 기사: 총 $($analysis.NewsCounts.Total)건 (SOXL 우호 $($analysis.NewsCounts.Bullish) / SOXS 우호 $($analysis.NewsCounts.Bearish) / 중립 $($analysis.NewsCounts.Neutral))"
Write-Host "  SOX 30종목: 조회 $($analysis.Sox30Stats.ValidCount)/$($analysis.Sox30Stats.Total) (상승 $($analysis.Sox30Stats.Advancers) / 하락 $($analysis.Sox30Stats.Decliners) / 보합 $($analysis.Sox30Stats.Flat) | 1일평균 $($analysis.Sox30Stats.Avg1dPct)%)"
if ($analysis.BacktestSummary -and $analysis.BacktestSummary.GradedCount -gt 0) {
    Write-Host "  누적 예측 적중률: $($analysis.BacktestSummary.HitRatePct)% ($($analysis.BacktestSummary.HitCount)/$($analysis.BacktestSummary.GradedCount)건, 평균 수익률 $($analysis.BacktestSummary.AvgReturnPct)%)" -ForegroundColor Cyan
}
if ($analysis.PSObject.Properties['TradePlan'] -and $analysis.TradePlan) {
    $tp = $analysis.TradePlan
    if ($tp.TargetPrice -gt 0) {
        Write-Host "  [오늘의 전략] $($tp.ActionLabel) | 매수: `$$($tp.EntryLow)~`$$($tp.EntryHigh) | 목표(익절): `$$($tp.TargetPrice) | 손절: `$$($tp.StopPrice)" -ForegroundColor Yellow
    } else {
        Write-Host "  [오늘의 전략] $($tp.ActionLabel) - $($tp.HoldGuide)" -ForegroundColor Yellow
    }
}
if ($analysis.HighVolatilityWarning) {
    Write-Host "  [주의] $($analysis.VolatilityReasons -join ' / ')" -ForegroundColor Red
}
Write-Host '============================================================' -ForegroundColor DarkCyan
Write-Host ''

Write-Host '[주요 벤치마크 · 선물 · 시간외 요약]' -ForegroundColor Cyan
$analysis.Market | ForEach-Object {
    $statusTxt = if ($_.Ok) { "$($_.Price)  (1일: $($_.Change1dPct)% | 5일: $($_.Change5dPct)% | RSI: $($_.Rsi14))" } else { "조회실패 ($($_.Error))" }
    Write-Host ("  {0,-8} {1,-26} {2}" -f $_.Symbol, $_.Name, $statusTxt)
}
if ($analysis.Leading) {
    $analysis.Leading | ForEach-Object {
        $statusTxt = if ($_.Ok) { "$($_.Price)  (1일: $($_.Change1dPct)% | 5일: $($_.Change5dPct)%)" } else { "조회실패" }
        Write-Host ("  {0,-8} {1,-26} {2}" -f $_.Symbol, $_.Name, $statusTxt)
    }
}
if ($analysis.ExtendedHours) {
    $extParts = ($analysis.ExtendedHours | Where-Object { $_.Ok } | ForEach-Object { "$($_.Symbol) $($_.ExtPrice) ($($_.ExtVsRegularPct)%)" }) -join ' | '
    if ($extParts) { Write-Host "  [시간외] $extParts" -ForegroundColor DarkCyan }
}

Write-Host ''
Write-Host '[필라델피아 반도체 지수(SOX) 30개 종목 내역]' -ForegroundColor Cyan
$analysis.Sox30 | Sort-Object -Property @{ Expression = { if ($_.Ok) { 0 } else { 1 } } }, @{ Expression = { $_.Change1dPct }; Descending = $true } | ForEach-Object {
    if ($_.Ok) {
        $c1 = if ($_.Change1dPct -gt 0) { "+$($_.Change1dPct)%" } else { "$($_.Change1dPct)%" }
        $c5 = if ($_.Change5dPct -gt 0) { "+$($_.Change5dPct)%" } else { "$($_.Change5dPct)%" }
        $color = if ($_.Change1dPct -gt 0) { 'Green' } elseif ($_.Change1dPct -lt 0) { 'Red' } else { 'Yellow' }
        Write-Host ("  {0,-6} {1,-16} [{2,-9}] `${3,7:0.00}  (1일: {4,7} | 5일: {5,7} | RSI: {6,4:0.0})" -f $_.Symbol, $_.Name, $_.Sector, $_.Price, $c1, $c5, $_.Rsi14) -ForegroundColor $color
    } else {
        Write-Host ("  {0,-6} {1,-16} [{2,-9}] 조회실패 ({3})" -f $_.Symbol, $_.Name, $_.Sector, $_.Error) -ForegroundColor DarkGray
    }
}

if ($analysis.PSObject.Properties['KrSemis'] -and $analysis.KrSemis) {
    Write-Host ''
    Write-Host "[한국 반도체 핵심 종목 (KRX $($analysis.KrSemiStats.ValidCount)/$($analysis.KrSemiStats.Total) | $($analysis.KrSemiStats.CouplingNote))]" -ForegroundColor Cyan
    $analysis.KrSemis | Sort-Object -Property @{ Expression = { if ($_.Ok) { 0 } else { 1 } } }, @{ Expression = { $_.Change1dPct }; Descending = $true } | ForEach-Object {
        if ($_.Ok) {
            $c1 = if ($_.Change1dPct -gt 0) { "+$($_.Change1dPct)%" } else { "$($_.Change1dPct)%" }
            $c5 = if ($_.Change5dPct -gt 0) { "+$($_.Change5dPct)%" } else { "$($_.Change5dPct)%" }
            $color = if ($_.Change1dPct -gt 0) { 'Green' } elseif ($_.Change1dPct -lt 0) { 'Red' } else { 'Yellow' }
            Write-Host ("  {0,-10} {1,-12} [{2,-10}] ₩{3,9:N0}  (1일: {4,7} | 5일: {5,7} | RSI: {6,4:0.0})" -f $_.Symbol, $_.Name, $_.Sector, $_.Price, $c1, $c5, $_.Rsi14) -ForegroundColor $color
        }
    }
}

Write-Host ''
Write-Host '[핵심 SOXL 우호 뉴스 Top 3]' -ForegroundColor Green
$analysis.News | Where-Object { $_.Signal -eq 'SOXL 우호' } | Sort-Object -Property WeightedScore -Descending | Select-Object -First 3 | ForEach-Object {
    Write-Host "  + [$($_.Source)] $($_.Title) (점수: $($_.RawScore))"
}

Write-Host ''
Write-Host '[핵심 SOXS 우호 뉴스 Top 3]' -ForegroundColor Red
$analysis.News | Where-Object { $_.Signal -eq 'SOXS 우호' } | Sort-Object -Property WeightedScore | Select-Object -First 3 | ForEach-Object {
    Write-Host "  - [$($_.Source)] $($_.Title) (점수: $($_.RawScore))"
}

Write-Host ''
Write-Host "[3/3] 리포트 저장 완료: $ReportPath" -ForegroundColor Cyan
Write-Host '※ 본 결과는 뉴스 감성·지표 기반 학습 참고용이며 투자 권유가 아닙니다.' -ForegroundColor DarkGray

$alertRes = Send-TelegramAlert -Analysis $analysis -ThresholdScore 40.0
if ($alertRes.Sent) {
    Write-Host "  [알림] $($alertRes.Status)" -ForegroundColor Green
}

if ($OpenReport) {
    Start-Process $ReportPath
}
