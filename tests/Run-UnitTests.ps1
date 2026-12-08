#requires -Version 5.1
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$RootDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
. (Join-Path $RootDir 'lib\SentimentEngine.ps1')
. (Join-Path $RootDir 'lib\ReportBuilder.ps1')

function Assert-True {
    param([bool]$Cond, [string]$Msg)
    if (-not $Cond) { throw "ASSERTION FAILED: $Msg" }
}

function New-MockArticle {
    param([string]$Title, [string]$Source = 'Reuters', [double]$AgeHours = 2.0)
    return [PSCustomObject]@{
        FeedId      = 'test'
        FeedLabel   = 'test'
        FeedWeight  = 1.0
        Lang        = 'en'
        Title       = $Title
        RawTitle    = $Title
        Source      = $Source
        Link        = 'https://example.com/news'
        PublishedAt = [DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(9))
        AgeHours    = $AgeHours
    }
}

# 1. Bullish semiconductor headline -> positive (SOXL)
$a1 = Measure-HeadlineSentiment (New-MockArticle 'Nvidia earnings beat expectations on surging AI demand')
Assert-True ($a1.RawScore -gt 1.5) "Expected positive score for Nvidia earnings beat, got $($a1.RawScore)"
Assert-True ($a1.Signal -eq 'SOXL 우호') "Expected SOXL 우호, got $($a1.Signal)"

# 2. Inverse ETF headline -> SOXS surge must score NEGATIVE (SOXS 우호)
$a2 = Measure-HeadlineSentiment (New-MockArticle 'SOXS surges 14% as chipmakers tumble on export ban fears')
Assert-True ($a2.RawScore -lt -1.5) "Expected negative score for SOXS surge, got $($a2.RawScore)"
Assert-True ($a2.Signal -eq 'SOXS 우호') "Expected SOXS 우호, got $($a2.Signal)"

# 3. Inverse ETF context flip for unigram -> SOXS rally flips positive verb to negative
$a3 = Measure-HeadlineSentiment (New-MockArticle 'SOXS sees strong gains into close')
Assert-True ($a3.RawScore -lt 0) "Expected negative score for SOXS strong gains, got $($a3.RawScore)"

# 4. Negation flip -> "not a bubble" or "avoids drop"
$a4 = Measure-HeadlineSentiment (New-MockArticle 'Chipmakers avoid slump as demand holds')
Assert-True ($a4.RawScore -gt 0) "Expected positive score when 'avoid slump' is negated, got $($a4.RawScore)"

# 5. Korean bearish & bullish headlines
$a5 = Measure-HeadlineSentiment (New-MockArticle '필라델피아 반도체 급락, 수출 규제 우려 확산')
Assert-True ($a5.RawScore -lt -1.0) "Expected negative score for Korean chip slump, got $($a5.RawScore)"

$a6 = Measure-HeadlineSentiment (New-MockArticle '엔비디아 실적 호조 및 HBM 수요 확대로 반도체 강세')
Assert-True ($a6.RawScore -gt 1.5) "Expected positive score for Korean bullish news, got $($a6.RawScore)"

$a7 = Measure-HeadlineSentiment (New-MockArticle "[ETF 시황] AI 반도체 ETF '와르르'…철강·귀금속 '급등'")
Assert-True ($a7.RawScore -lt -1.0) "Expected negative score when AI semiconductor ETF plunges while metals rise, got $($a7.RawScore)"

# 6. Safe URL check
Assert-True ((ConvertTo-SafeHttpUrl 'javascript:alert(1)') -eq '') 'javascript: URL must be rejected'
Assert-True ((ConvertTo-SafeHttpUrl 'https://finance.yahoo.com/news/test') -eq 'https://finance.yahoo.com/news/test') 'https URL must pass'

# 7. Concessive clause handling (Despite / ~에도 불구하고) & listicle dampening
$a8 = Measure-HeadlineSentiment (New-MockArticle 'Intel Stock Falls 7% as AI Spending Concerns Hit Chipmakers Despite 78% Growth in Data Centre Revenue')
Assert-True ($a8.RawScore -lt -0.8 -and $a8.Signal -eq 'SOXS 우호') "Expected negative score for Despite headline, got $($a8.RawScore) ($($a8.Signal))"

$a9 = Measure-HeadlineSentiment (New-MockArticle '엔비디아 실적 호조에도 불구하고 필라델피아 반도체 급락')
Assert-True ($a9.RawScore -lt -0.8 -and $a9.Signal -eq 'SOXS 우호') "Expected negative score for Korean concessive headline, got $($a9.RawScore)"

$aListicle = Measure-HeadlineSentiment (New-MockArticle 'The Best 3 AI Chip Stocks to Buy Heading Into 2027' 'The Motley Fool')
$aEvent = Measure-HeadlineSentiment (New-MockArticle 'Nvidia earnings beat expectations on surging AI demand' 'Reuters')
Assert-True ($aListicle.Weight -lt $aEvent.Weight) "Expected listicle weight ($($aListicle.Weight)) < Reuters earnings event weight ($($aEvent.Weight))"

# 8. RSI(14) & Session Profile checks
$risingCloses = @(100,101,102,103,104,105,106,107,108,109,110,111,112,113,114,115)
Assert-True ((Get-Rsi14 -Closes $risingCloses) -gt 90) 'Monotonically rising closes must yield RSI > 90'
$sessReg = Get-MarketSessionProfile -NowUtc ([DateTimeOffset]::Parse('2026-12-08T15:00:00Z'))
Assert-True ($sessReg.Code -eq 'REGULAR') "Expected REGULAR session at 15:00Z (10:00 EST), got $($sessReg.Code)"
$sessAsia = Get-MarketSessionProfile -NowUtc ([DateTimeOffset]::Parse('2026-12-08T00:30:00Z'))
Assert-True ($sessAsia.Code -eq 'POST_MARKET_ASIA') "Expected POST_MARKET_ASIA at 00:30Z (09:30 KST), got $($sessAsia.Code)"

# 9. SOX 30 summary & divergence & 5-pillar scoring & HTML report build check
$mockConfig = [System.IO.File]::ReadAllText((Join-Path $RootDir 'config.json'), [System.Text.Encoding]::UTF8) | ConvertFrom-Json
Assert-True (@($mockConfig.sox30).Count -eq 30) "Expected 30 SOX constituents in config.json, got $(@($mockConfig.sox30).Count)"

$mockBenchmarks = @(
    [PSCustomObject]@{ Symbol='SOXL'; Name='Direxion 반도체 3배 레버리지'; Role='etf_bull'; Sector='레버리지 ETF'; Weight=0; Price=35.0; PrevClose=33.0; DayHigh=35.5; DayLow=33.2; Volume=1000; VolumeRatio=1.2; Sma20=33.5; Sma50=32.0; DistMa20Pct=4.5; DistMa50Pct=9.4; Rsi14=60.0; Change1dPct=6.06; Change5dPct=9.0; AvgDailyMove=4.2; DailyHistory=@(); Ok=$true; Error='' }
    [PSCustomObject]@{ Symbol='SOXS'; Name='Direxion 반도체 3배 인버스'; Role='etf_bear'; Sector='인버스 ETF'; Weight=0; Price=49.0; PrevClose=52.0; DayHigh=52.0; DayLow=48.5; Volume=1000; VolumeRatio=1.1; Sma20=51.0; Sma50=52.0; DistMa20Pct=-3.9; DistMa50Pct=-5.8; Rsi14=40.0; Change1dPct=-5.77; Change5dPct=-8.5; AvgDailyMove=4.0; DailyHistory=@(); Ok=$true; Error='' }
    [PSCustomObject]@{ Symbol='^SOX'; Name='필라델피아 반도체 지수'; Role='index'; Sector='벤치마크 지수'; Weight=0; Price=9200.0; PrevClose=9000.0; DayHigh=9220.0; DayLow=8990.0; Volume=0; VolumeRatio=1.0; Sma20=8950.0; Sma50=8800.0; DistMa20Pct=2.8; DistMa50Pct=4.5; Rsi14=58.0; Change1dPct=2.22; Change5dPct=3.5; AvgDailyMove=1.6; DailyHistory=@(); Ok=$true; Error='' }
    [PSCustomObject]@{ Symbol='SOXX'; Name='iShares 반도체 ETF'; Role='index_etf'; Sector='섹터 ETF'; Weight=0; Price=140.0; PrevClose=137.0; DayHigh=141.0; DayLow=137.0; Volume=50000; VolumeRatio=1.45; Sma20=136.0; Sma50=134.0; DistMa20Pct=2.9; DistMa50Pct=4.5; Rsi14=58.0; Change1dPct=2.19; Change5dPct=3.4; AvgDailyMove=1.6; DailyHistory=@(); Ok=$true; Error='' }
    [PSCustomObject]@{ Symbol='^VIX'; Name='변동성 지수 (VIX)'; Role='macro_vix'; Sector='거시/변동성'; Weight=0; Price=15.2; PrevClose=16.0; DayHigh=16.1; DayLow=15.0; Volume=0; VolumeRatio=1.0; Sma20=16.5; Sma50=17.0; DistMa20Pct=-7.9; DistMa50Pct=-10.6; Rsi14=40.0; Change1dPct=-5.0; Change5dPct=-7.0; AvgDailyMove=2.0; DailyHistory=@(); Ok=$true; Error='' }
    [PSCustomObject]@{ Symbol='^TNX'; Name='미국 10년물 국채금리'; Role='macro_yield'; Sector='거시/금리'; Weight=0; Price=4.1; PrevClose=4.15; DayHigh=4.16; DayLow=4.08; Volume=0; VolumeRatio=1.0; Sma20=4.18; Sma50=4.20; DistMa20Pct=-1.9; DistMa50Pct=-2.4; Rsi14=45.0; Change1dPct=-1.2; Change5dPct=-2.0; AvgDailyMove=0.8; DailyHistory=@(); Ok=$true; Error='' }
)

$mockLeading = @(
    [PSCustomObject]@{ Symbol='NQ=F'; Name='나스닥 100 선물'; Role='future'; Sector='선행 선물'; Weight=0; Price=26800.0; PrevClose=26500.0; VolumeRatio=1.0; DistMa20Pct=1.5; Rsi14=58.0; Change1dPct=1.13; Change5dPct=2.1; AvgDailyMove=1.1; Ok=$true; Error='' }
    [PSCustomObject]@{ Symbol='QQQ'; Name='나스닥 100 ETF'; Role='rel_base'; Sector='비교 벤치마크'; Weight=0; Price=650.0; PrevClose=645.0; VolumeRatio=1.0; DistMa20Pct=1.2; Rsi14=57.0; Change1dPct=0.78; Change5dPct=1.5; AvgDailyMove=1.0; Ok=$true; Error='' }
    [PSCustomObject]@{ Symbol='DX-Y.NYB'; Name='달러 인덱스 (DXY)'; Role='macro_dxy'; Sector='거시/환율'; Weight=0; Price=104.0; PrevClose=104.5; VolumeRatio=1.0; DistMa20Pct=-0.5; Rsi14=45.0; Change1dPct=-0.48; Change5dPct=-0.8; AvgDailyMove=0.4; Ok=$true; Error='' }
)
$mockExt = @(
    [PSCustomObject]@{ Symbol='SOXL'; RegularPrice=35.0; ExtPrice=35.6; ExtVsRegularPct=1.71; Ok=$true }
    [PSCustomObject]@{ Symbol='NVDA'; RegularPrice=135.0; ExtPrice=136.2; ExtVsRegularPct=0.89; Ok=$true }
)

$mockSox30 = New-Object 'System.Collections.Generic.List[object]'
$idx = 0
foreach ($s in $mockConfig.sox30) {
    $idx++
    $c1 = if ($idx -le 24) { 2.1 } elseif ($idx -le 27) { 0.0 } else { -1.2 }
    $c5 = if ($idx -le 24) { 3.2 } else { -1.0 }
    $mockSox30.Add([PSCustomObject]@{
        Symbol=[string]$s.symbol; Name=[string]$s.name; Role=''; Sector=[string]$s.sector; Weight=[double]$s.weight;
        Price=100.0; PrevClose=98.0; DayHigh=101.0; DayLow=97.5; Volume=10000; VolumeRatio=1.1;
        Sma20=98.0; Sma50=96.0; DistMa20Pct=2.0; DistMa50Pct=4.1; Rsi14=58.0;
        Change1dPct=$c1; Change5dPct=$c5; AvgDailyMove=1.8; DailyHistory=@(); Ok=$true; Error=''
    })
}

# 10. Auto-verification test on mock history
$mockHist = @(
    [PSCustomObject]@{ timestamp='2026-12-04T00:00:00+09:00'; dateKst='2026-12-04 00:00'; verdictCode='SOXS'; preferredEtf='SOXS'; finalScore=-45.0; newsScore=-30.0; momentumScore=-50.0; breadthScore=-60.0; leadingScore=-40.0; macroScore=-20.0; soxlPrice=40.0; soxsPrice=45.0; soxPrice=9500.0 }
)
$mockSoxlDaily = @(
    [PSCustomObject]@{ DateEt='2026-12-03'; Close=40.0 }
    [PSCustomObject]@{ DateEt='2026-12-04'; Close=36.0 }
)
$mockSoxsDaily = @(
    [PSCustomObject]@{ DateEt='2026-12-03'; Close=45.0 }
    [PSCustomObject]@{ DateEt='2026-12-04'; Close=49.5 }
)
$verif = Update-HistoryWithVerification -History $mockHist -SoxlDaily $mockSoxlDaily -SoxsDaily $mockSoxsDaily
Assert-True ($verif.Summary.GradedCount -eq 1 -and $verif.Summary.HitCount -eq 1 -and $verif.Summary.HitRatePct -eq 100.0) "Expected 100% hit on SOXS prediction, got $($verif.Summary.HitRatePct)"

$mockAnalysis = Build-SoxlSoxsAnalysisResult `
    -ScoredNews @($a1, $a6) `
    -FeedStats @([PSCustomObject]@{ Id='test'; Label='테스트 피드'; Count=2; Error='' }) `
    -Benchmarks $mockBenchmarks `
    -Leading $mockLeading `
    -ExtendedHours $mockExt `
    -Sox30 $mockSox30.ToArray() `
    -BacktestSummary $verif.Summary `
    -Config $mockConfig

Assert-True ($mockAnalysis.Sox30Stats.Total -eq 30) "Expected Sox30Stats.Total=30, got $($mockAnalysis.Sox30Stats.Total)"
Assert-True ($mockAnalysis.Sox30Stats.Advancers -eq 24) "Expected Advancers=24, got $($mockAnalysis.Sox30Stats.Advancers)"
Assert-True ($mockAnalysis.Sox30Stats.Decliners -eq 3) "Expected Decliners=3, got $($mockAnalysis.Sox30Stats.Decliners)"
Assert-True ($mockAnalysis.BreadthScore -gt 60) "Expected positive BreadthScore > 60, got $($mockAnalysis.BreadthScore)"
Assert-True ($mockAnalysis.LeadingScore -gt 30) "Expected positive LeadingScore > 30, got $($mockAnalysis.LeadingScore)"
Assert-True ($mockAnalysis.VerdictCode -eq 'SOXL') "Expected VerdictCode SOXL, got $($mockAnalysis.VerdictCode)"

$mockHtml = Build-HtmlReport -Analysis $mockAnalysis -History $verif.UpdatedHistory
Assert-True ($mockHtml -match 'NVDA' -and $mockHtml -match 'QRVO') 'HTML report must contain SOX 30 constituents'
Assert-True ($mockHtml -match '필라델피아 반도체 지수\(SOX\) 30개 구성 종목 현황') 'HTML report must contain SOX 30 section heading'
Assert-True ($mockHtml -match '누적 예측 적중률: 100%') 'HTML report must contain backtest hit rate'

Assert-True (@($mockConfig.krSemis).Count -eq 12) "Expected 12 KRX semiconductor items in config.json, got $(@($mockConfig.krSemis).Count)"

Write-Output 'ALL_UNIT_TESTS_PASSED (23/23)'
