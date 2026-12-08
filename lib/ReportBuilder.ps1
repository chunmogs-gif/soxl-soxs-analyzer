#requires -Version 5.1
Set-StrictMode -Version Latest

function HtmlEnc {
    param([string]$Text)
    if ($null -eq $Text) { return '' }
    return [System.Net.WebUtility]::HtmlEncode($Text)
}

function Format-SignedPct {
    param([double]$Val)
    $sign = if ($Val -gt 0) { '+' } else { '' }
    return "$sign$([Math]::Round($Val, 2))%"
}

function Format-PriceUsd {
    param([double]$Val, [string]$Symbol = '')
    if ($Symbol -eq 'KRW=X') {
        return ($Val.ToString('N2', [System.Globalization.CultureInfo]::InvariantCulture) + '원')
    }
    if ($Symbol -match '\.KS$|\.KQ$') {
        return ('₩' + [Math]::Round($Val, 0).ToString('N0', [System.Globalization.CultureInfo]::InvariantCulture))
    }
    $pFormatted = $Val.ToString('0.00', [System.Globalization.CultureInfo]::InvariantCulture)
    if ($Symbol -eq '^TNX' -or $Symbol -eq '^IRX') { return "$pFormatted%" }
    if ($Symbol -match '^\^|=F$|DX-Y') { return $Val.ToString('N2', [System.Globalization.CultureInfo]::InvariantCulture) }
    return "`$$pFormatted"
}

function Get-StockStatusBadge {
    param([bool]$Ok, [double]$Change1dPct)
    if (-not $Ok) { return @{ Label = '조회실패'; Class = 'st-fail' } }
    if ($Change1dPct -ge 3.0) { return @{ Label = '강세'; Class = 'st-strong-up' } }
    if ($Change1dPct -gt 0) { return @{ Label = '상승'; Class = 'st-up' } }
    if ($Change1dPct -le -3.0) { return @{ Label = '급락'; Class = 'st-strong-down' } }
    if ($Change1dPct -lt 0) { return @{ Label = '하락'; Class = 'st-down' } }
    return @{ Label = '보합'; Class = 'st-flat' }
}

function Build-HtmlReport {
    param(
        [Parameter(Mandatory = $true)]$Analysis,
        [Parameter(Mandatory = $true)][AllowEmptyCollection()][object[]]$History
    )

    $badgeClass = switch ($Analysis.VerdictCode) {
        'SOXL'    { 'badge-bull' }
        'SOXS'    { 'badge-bear' }
        default   { 'badge-neutral' }
    }

    # Gauge marker position: map [-100, +100] -> [0%, 100%]
    $gaugePct = [Math]::Round((($Analysis.FinalScore + 100.0) / 200.0) * 100.0, 1)
    $tsStr = $Analysis.GeneratedAtKst.ToString('yyyy-MM-dd HH:mm:ss') + ' KST'

    # Benchmark & Leading cards HTML
    $allBenchAndLead = @()
    if ($Analysis.Market) { $allBenchAndLead += @($Analysis.Market) }
    if ($Analysis.PSObject.Properties['Leading'] -and $Analysis.Leading) { $allBenchAndLead += @($Analysis.Leading) }

    $tickerCards = ($allBenchAndLead | ForEach-Object {
        $cls1d = if ($_.Change1dPct -gt 0) { 'up' } elseif ($_.Change1dPct -lt 0) { 'down' } else { 'flat' }
        $cls5d = if ($_.Change5dPct -gt 0) { 'up' } elseif ($_.Change5dPct -lt 0) { 'down' } else { 'flat' }
        $priceTxt = if ($_.Ok) { Format-PriceUsd -Val $_.Price -Symbol $_.Symbol } else { '조회실패' }
        $c1Txt = if ($_.Ok) { Format-SignedPct $_.Change1dPct } else { '-' }
        $c5Txt = if ($_.Ok) { Format-SignedPct $_.Change5dPct } else { '-' }
        $rsiTxt = if ($_.Ok -and $_.PSObject.Properties['Rsi14']) { "RSI $($_.Rsi14)" } else { '' }
        @"
        <div class="ticker-card">
          <div class="t-head">
            <span class="t-sym">$(HtmlEnc $_.Symbol)</span>
            <span class="t-name">$(HtmlEnc $_.Name)</span>
          </div>
          <div class="t-price">$priceTxt</div>
          <div class="t-meta">
            <span class="$cls1d">1일 $c1Txt</span>
            <span class="$cls5d">5일 $c5Txt</span>
            $(if ($rsiTxt) { "<span class='muted'>$rsiTxt</span>" } else { '' })
          </div>
        </div>
"@
    }) -join "`n"

    $extHoursHtml = ''
    if ($Analysis.PSObject.Properties['ExtendedHours'] -and $Analysis.ExtendedHours) {
        $extPills = @($Analysis.ExtendedHours | Where-Object { $_.Ok } | ForEach-Object {
            $eCls = if ($_.ExtVsRegularPct -gt 0) { 'up' } elseif ($_.ExtVsRegularPct -lt 0) { 'down' } else { 'flat' }
            $ePct = Format-SignedPct $_.ExtVsRegularPct
            "<span class='mover-pill $eCls'>시간외 $(HtmlEnc $_.Symbol): `$$($_.ExtPrice) (정규장 대비 $ePct)</span>"
        })
        if ($extPills.Count -gt 0) {
            $extHoursHtml = "<div class='movers-bar' style='margin-top:10px;'>$($extPills -join ' ')</div>"
        }
    }

    # SOX 30 summary & sector cards & table rows
    $soxList = if ($Analysis.PSObject.Properties['Sox30'] -and $Analysis.Sox30) { @($Analysis.Sox30) } else { @() }
    $soxStats = if ($Analysis.PSObject.Properties['Sox30Stats'] -and $Analysis.Sox30Stats) { $Analysis.Sox30Stats } else { $null }
    $breadthPctWeight = if ($Analysis.Weights.PSObject.Properties['breadth']) { [int]([double]$Analysis.Weights.breadth * 100) } else { 0 }
    $breadthScoreVal = if ($Analysis.PSObject.Properties['BreadthScore']) { $Analysis.BreadthScore } else { 0 }

    $soxSectorCardsHtml = ''
    $sectorFilterButtonsHtml = ''
    if ($soxStats -and $soxStats.SectorSummary) {
        $soxSectorCardsHtml = ($soxStats.SectorSummary | ForEach-Object {
            $sCls1d = if ($_.Avg1dPct -gt 0) { 'up' } elseif ($_.Avg1dPct -lt 0) { 'down' } else { 'flat' }
            $sCls5d = if ($_.Avg5dPct -gt 0) { 'up' } elseif ($_.Avg5dPct -lt 0) { 'down' } else { 'flat' }
            $s1Txt = Format-SignedPct $_.Avg1dPct
            $s5Txt = Format-SignedPct $_.Avg5dPct
            @"
            <div class="sector-card">
              <div class="sec-top">
                <span class="sec-name">$(HtmlEnc $_.Sector)</span>
                <span class="sec-cnt">$($_.TotalCount)종목</span>
              </div>
              <div class="sec-avg $sCls1d">1일 $s1Txt</div>
              <div class="sec-sub">
                <span class="up">▲ $($_.Advancers)</span> · <span class="down">▼ $($_.Decliners)</span>
                <span class="$sCls5d" style="margin-left:auto;">5일 $s5Txt</span>
              </div>
            </div>
"@
        }) -join "`n"

        $sectorFilterButtonsHtml = ($soxStats.SectorSummary | ForEach-Object {
            $encSec = HtmlEnc $_.Sector
            "<button type='button' class='filter-btn' data-filter-type='sector' data-filter-val='$encSec'>$encSec ($($_.TotalCount))</button>"
        }) -join "`n"
    }

    $topGainersHtml = ''
    $topLosersHtml = ''
    if ($soxStats) {
        if ($soxStats.TopGainers -and $soxStats.TopGainers.Count -gt 0) {
            $topGainersHtml = ($soxStats.TopGainers | ForEach-Object {
                "<span class='mover-pill up'>▲ $(HtmlEnc $_.Symbol) $(HtmlEnc $_.Name) $(Format-SignedPct $_.Change1dPct)</span>"
            }) -join ' '
        }
        if ($soxStats.TopLosers -and $soxStats.TopLosers.Count -gt 0) {
            $topLosersHtml = ($soxStats.TopLosers | ForEach-Object {
                "<span class='mover-pill down'>▼ $(HtmlEnc $_.Symbol) $(HtmlEnc $_.Name) $(Format-SignedPct $_.Change1dPct)</span>"
            }) -join ' '
        }
    }

    $soxSorted = @($soxList | Sort-Object -Property @{ Expression = { if ($_.Ok) { 0 } else { 1 } } }, @{ Expression = { $_.Change1dPct }; Descending = $true })
    $maxAbsMove = 3.0
    foreach ($sItem in $soxSorted) {
        if ($sItem.Ok -and [Math]::Abs($sItem.Change1dPct) -gt $maxAbsMove) {
            $maxAbsMove = [Math]::Abs($sItem.Change1dPct)
        }
    }

    $rankIdx = 0
    $soxRowsHtml = ($soxSorted | ForEach-Object {
        $rankIdx++
        $cls1d = if (-not $_.Ok) { 'flat' } elseif ($_.Change1dPct -gt 0) { 'up' } elseif ($_.Change1dPct -lt 0) { 'down' } else { 'flat' }
        $cls5d = if (-not $_.Ok) { 'flat' } elseif ($_.Change5dPct -gt 0) { 'up' } elseif ($_.Change5dPct -lt 0) { 'down' } else { 'flat' }
        $badge = Get-StockStatusBadge -Ok $_.Ok -Change1dPct $_.Change1dPct
        $priceTxt = if ($_.Ok) { Format-PriceUsd -Val $_.Price -Symbol $_.Symbol } else { '조회실패' }
        $prevTxt = if ($_.Ok) { Format-PriceUsd -Val $_.PrevClose -Symbol $_.Symbol } else { '-' }
        $c1Txt = if ($_.Ok) { Format-SignedPct $_.Change1dPct } else { '-' }
        $c5Txt = if ($_.Ok) { Format-SignedPct $_.Change5dPct } else { '-' }
        $avgMoveTxt = if ($_.Ok) { "$($_.AvgDailyMove)%" } else { '-' }
        $distMa20Val = if ($_.Ok -and $_.PSObject.Properties['DistMa20Pct']) { [double]$_.DistMa20Pct } else { 0.0 }
        $distMa20Txt = if ($_.Ok -and $_.PSObject.Properties['DistMa20Pct']) { Format-SignedPct $distMa20Val } else { '-' }
        $distMa20Cls = if (-not $_.Ok) { 'muted' } elseif ($distMa20Val -ge 0) { 'up' } else { 'down' }
        $rsiVal = if ($_.Ok -and $_.PSObject.Properties['Rsi14']) { [double]$_.Rsi14 } else { 50.0 }
        $rsiTxt = if ($_.Ok -and $_.PSObject.Properties['Rsi14']) { "$rsiVal" } else { '-' }
        $rsiCls = if (-not $_.Ok) { 'muted' } elseif ($rsiVal -le 30) { 'up' } elseif ($rsiVal -ge 70) { 'down' } else { '' }
        $weightPctTxt = "$([Math]::Round($_.Weight * 100, 1))%"
        $dirTag = if (-not $_.Ok) { 'fail' } elseif ($_.Change1dPct -gt 0) { 'up' } elseif ($_.Change1dPct -lt 0) { 'down' } else { 'flat' }
        $barWidth = if ($_.Ok) { [Math]::Min(100, [Math]::Round(([Math]::Abs($_.Change1dPct) / $maxAbsMove) * 100.0, 1)) } else { 0 }
        $barCls = if ($_.Change1dPct -ge 0) { 'bar-up' } else { 'bar-down' }
        $quoteUrl = "https://finance.yahoo.com/quote/$([Uri]::EscapeDataString($_.Symbol))"
        $secLabel = if ($_.PSObject.Properties['Sector'] -and $_.Sector) { $_.Sector } else { '기타' }

        @"
        <tr class="sox-row" data-symbol="$(HtmlEnc $_.Symbol)" data-name="$(HtmlEnc $_.Name)" data-sector="$(HtmlEnc $secLabel)" data-dir="$dirTag" data-c1="$($_.Change1dPct)" data-c5="$($_.Change5dPct)" data-rsi="$rsiVal" data-wt="$($_.Weight)" data-orig-rank="$rankIdx">
          <td class="num-col sox-rank">$rankIdx</td>
          <td><a class="sym-link" href="$(HtmlEnc $quoteUrl)" target="_blank" rel="noopener noreferrer">$(HtmlEnc $_.Symbol)</a></td>
          <td>$(HtmlEnc $_.Name)</td>
          <td><span class="sec-chip">$(HtmlEnc $secLabel)</span></td>
          <td class="num-col muted">$weightPctTxt</td>
          <td class="num-col"><strong>$priceTxt</strong></td>
          <td class="num-col $cls1d">
            <div class="chg-cell">
              <span><strong>$c1Txt</strong></span>
              <span class="mini-bar-track"><span class="mini-bar-fill $barCls" style="width:${barWidth}%;"></span></span>
            </div>
          </td>
          <td class="num-col $cls5d">$c5Txt</td>
          <td class="num-col $distMa20Cls">$distMa20Txt</td>
          <td class="num-col $rsiCls">$rsiTxt</td>
          <td class="num-col muted">$avgMoveTxt</td>
          <td><span class="status-badge $($badge.Class)">$($badge.Label)</span></td>
        </tr>
"@
    }) -join "`n"

    $bullNews = @($Analysis.News | Where-Object { $_.Signal -eq 'SOXL 우호' } | Sort-Object -Property WeightedScore -Descending | Select-Object -First 12)
    $bearNews = @($Analysis.News | Where-Object { $_.Signal -eq 'SOXS 우호' } | Sort-Object -Property WeightedScore | Select-Object -First 12)
    $neutralNews = @($Analysis.News | Where-Object { $_.Signal -eq '중립' } | Sort-Object -Property AgeHours | Select-Object -First 10)

    $renderNewsList = {
        param([object[]]$List, [string]$EmptyMsg)
        if (-not $List -or $List.Count -eq 0) {
            return "<p class='empty-note'>$(HtmlEnc $EmptyMsg)</p>"
        }
        return ($List | ForEach-Object {
            $tagHtml = ($_.Tags | ForEach-Object { "<span class='tag'>$(HtmlEnc $_)</span>" }) -join ''
            $safeLink = if ($_.Link) { HtmlEnc $_.Link } else { '#' }
            $titleEl = if ($_.Link) {
                "<a href='$safeLink' target='_blank' rel='noopener noreferrer'>$(HtmlEnc $_.Title)</a>"
            } else {
                HtmlEnc $_.Title
            }
            $scorePrefix = if ($_.RawScore -gt 0) { '+' } else { '' }
            @"
            <article class="news-item">
              <div class="news-title">$titleEl</div>
              <div class="news-meta">
                <span>$(HtmlEnc $_.Source)</span>
                <span>· $($_.PublishedAt.ToString('MM-dd HH:mm')) KST ($($_.AgeHours)시간 전)</span>
                <span>· 점수 $scorePrefix$($_.RawScore)</span>
              </div>
              $(if ($tagHtml) { "<div class='news-tags'>$tagHtml</div>" } else { '' })
            </article>
"@
        }) -join "`n"
    }

    $bullHtml = & $renderNewsList $bullNews '강한 SOXL 우호(호재) 뉴스가 아직 집계되지 않았습니다.'
    $bearHtml = & $renderNewsList $bearNews '강한 SOXS 우호(악재) 뉴스가 아직 집계되지 않았습니다.'
    $neutralHtml = & $renderNewsList $neutralNews '중립 뉴스가 없습니다.'

    $volAlertHtml = ''
    if ($Analysis.HighVolatilityWarning) {
        $reasonsTxt = HtmlEnc ($Analysis.VolatilityReasons -join ' / ')
        $volAlertHtml = @"
        <div class="alert-box">
          <strong>⚠️ 고변동성 · 3배 레버리지 끌림(Decay) 주의:</strong>
          <span>$reasonsTxt — 일간 등락이 클수록 SOXL·SOXS 모두 횡보 시 복리 손실이 커질 수 있으니 분할·단기 대응을 권장합니다.</span>
        </div>
"@
    }

    $historyRows = (@($History) | Select-Object -Last 14 | Sort-Object -Property timestamp -Descending | ForEach-Object {
        $vCls = if ($_.verdictCode -eq 'SOXL') { 'up' } elseif ($_.verdictCode -eq 'SOXS') { 'down' } else { 'flat' }
        $histBreadth = if ($_.PSObject.Properties['breadthScore']) { $_.breadthScore } else { '-' }
        $histLeading = if ($_.PSObject.Properties['leadingScore']) { $_.leadingScore } else { '-' }
        $evalSt = if ($_.PSObject.Properties['evalStatus']) { [string]$_.evalStatus } else { 'PENDING' }
        $evalRetVal = if ($_.PSObject.Properties['evalReturnPct'] -and $null -ne $_.evalReturnPct) { [double]$_.evalReturnPct } else { 0.0 }
        $evalTxt = switch ($evalSt) {
            'HIT'  { "<span class='up'>적중 ($(Format-SignedPct $evalRetVal))</span>" }
            'MISS' { "<span class='down'>빗나감 ($(Format-SignedPct $evalRetVal))</span>" }
            'FLAT' { "<span class='flat'>보합 (0.00%)</span>" }
            default { "<span class='muted'>검증 대기</span>" }
        }
        @"
        <tr>
          <td>$(HtmlEnc $_.dateKst)</td>
          <td class="$vCls"><strong>$(HtmlEnc $_.preferredEtf)</strong></td>
          <td>$($_.finalScore)</td>
          <td>$($_.newsScore)</td>
          <td>$($_.momentumScore)</td>
          <td>$histBreadth</td>
          <td>$histLeading</td>
          <td>$($_.soxlPrice)</td>
          <td>$($_.soxsPrice)</td>
          <td>$($_.soxPrice)</td>
          <td>$evalTxt</td>
        </tr>
"@
    }) -join "`n"

    $backtestBarHtml = ''
    if ($Analysis.PSObject.Properties['BacktestSummary'] -and $Analysis.BacktestSummary) {
        $bt = $Analysis.BacktestSummary
        if ($bt.GradedCount -gt 0) {
            $btCls = if ($bt.HitRatePct -ge 55) { 'up' } elseif ($bt.HitRatePct -lt 45) { 'down' } else { 'flat' }
            $compPills = @()
            foreach ($ck in @(@{k='news';n='뉴스'},@{k='momentum';n='모멘텀'},@{k='breadth';n='확산도'},@{k='leading';n='선행'},@{k='macro';n='거시'})) {
                if ($bt.ComponentStats.ContainsKey($ck.k) -and $bt.ComponentStats[$ck.k].Total -gt 0) {
                    $st = $bt.ComponentStats[$ck.k]
                    $hr = [Math]::Round(($st.Hits / [double]$st.Total) * 100.0, 0)
                    $compPills += "<span class='feed-pill'>$($ck.n) 방향 적중: $hr% ($($st.Hits)/$($st.Total))</span>"
                }
            }
            $backtestBarHtml = "<div class='feed-bar'><span class='feed-pill $btCls'><strong>누적 예측 적중률: $($bt.HitRatePct)% ($($bt.HitCount)/$($bt.GradedCount)건) · 평균 수익률 $(Format-SignedPct $bt.AvgReturnPct)</strong></span> $($compPills -join ' ')</div>"
        } else {
            $backtestBarHtml = "<div class='feed-bar'><span class='feed-pill'>📌 익일 미국 거래일 종가 데이터 수집 시 이전 판정의 적중률·수익률이 자동 채점됩니다.</span></div>"
        }
    }

    $feedStatusHtml = ($Analysis.FeedStats | ForEach-Object {
        $errTxt = if ($_.Error) { " (오류: $(HtmlEnc $_.Error))" } else { '' }
        "<span class='feed-pill'>$(HtmlEnc $_.Label): $($_.Count)건$errTxt</span>"
    }) -join ' '

    $soxSummarySub = if ($soxStats) {
        "상승 $($soxStats.Advancers) · 하락 $($soxStats.Decliners) · 보합 $($soxStats.Flat) (평균 1일 $(Format-SignedPct $soxStats.Avg1dPct) / 5일 $(Format-SignedPct $soxStats.Avg5dPct))"
    } else {
        'SOX 30종목 상승·하락 확산 비율'
    }

    $soxTotalCount = if ($soxStats) { $soxStats.Total } else { $soxList.Count }
    $soxValidCount = if ($soxStats) { $soxStats.ValidCount } else { 0 }
    $soxAdvCount = if ($soxStats) { $soxStats.Advancers } else { 0 }
    $soxDecCount = if ($soxStats) { $soxStats.Decliners } else { 0 }
    $soxFlatCount = if ($soxStats) { $soxStats.Flat } else { 0 }
    $soxAvg1dTxt = if ($soxStats) { Format-SignedPct $soxStats.Avg1dPct } else { '-' }
    $soxWAvg1dTxt = if ($soxStats) { Format-SignedPct $soxStats.WeightedAvg1dPct } else { '-' }
    $soxAvg5dTxt = if ($soxStats) { Format-SignedPct $soxStats.Avg5dPct } else { '-' }

    $sessionLabel = if ($Analysis.PSObject.Properties['SessionProfile'] -and $Analysis.SessionProfile) {
        "$($Analysis.SessionProfile.Label) ($($Analysis.SessionProfile.EtTime))"
    } else { '표준 모드' }
    $leadPctWeight = if ($Analysis.Weights.PSObject.Properties['leading']) { [int]([double]$Analysis.Weights.leading * 100) } else { 0 }
    $leadScoreVal = if ($Analysis.PSObject.Properties['LeadingScore']) { $Analysis.LeadingScore } else { 0 }
    $techRsiNote = if ($Analysis.PSObject.Properties['Technicals'] -and $Analysis.Technicals) { $Analysis.Technicals.RsiNote } else { '-' }
    $techMa20 = if ($Analysis.PSObject.Properties['Technicals'] -and $Analysis.Technicals) { Format-SignedPct $Analysis.Technicals.IndexDistMa20Pct } else { '-' }
    $techVolRatio = if ($Analysis.PSObject.Properties['Technicals'] -and $Analysis.Technicals) { "$($Analysis.Technicals.SoxxVolumeRatio)x" } else { '-' }
    $techRel1d = if ($Analysis.PSObject.Properties['Technicals'] -and $Analysis.Technicals) { Format-SignedPct $Analysis.Technicals.RelStrength1dPct } else { '-' }
    $techRel5d = if ($Analysis.PSObject.Properties['Technicals'] -and $Analysis.Technicals) { Format-SignedPct $Analysis.Technicals.RelStrength5dPct } else { '-' }
    $divSub = if ($soxStats -and $soxStats.PSObject.Properties['Big5Avg1dPct']) {
        "빅5 평균 $(Format-SignedPct $soxStats.Big5Avg1dPct) vs 나머지25 $(Format-SignedPct $soxStats.Rest25Avg1dPct)"
    } else { '' }

    $soxIdxBench = $Analysis.Market | Where-Object { $_.Symbol -eq '^SOX' -and $_.Ok } | Select-Object -First 1
    $soxDrawdownTxt = if ($null -ne $soxIdxBench -and $soxIdxBench.PSObject.Properties['Drawdown3mPct']) {
        " · 3개월 고점 대비 $(Format-SignedPct $soxIdxBench.Drawdown3mPct)"
    } else { '' }

    $nqBench = if ($Analysis.PSObject.Properties['Leading'] -and $Analysis.Leading) {
        $Analysis.Leading | Where-Object { $_.Symbol -eq 'NQ=F' -and $_.Ok } | Select-Object -First 1
    } else { $null }
    $nqTxt = if ($null -ne $nqBench) { "나스닥 선물 $(Format-SignedPct $nqBench.Change1dPct)" } else { "선행 점수 $leadScoreVal" }

    $fgHtml = ''
    if ($Analysis.PSObject.Properties['SemiFearGreed'] -and $Analysis.SemiFearGreed) {
        $fg = $Analysis.SemiFearGreed
        $fgCls = if ($fg.Score -le 35) { 'down' } elseif ($fg.Score -ge 65) { 'up' } else { 'flat' }
        $fgHtml = "<span class='mover-pill $fgCls'>🌡️ 반도체 공포·탐욕 지수: <strong>$($fg.Score) / 100 ($($fg.Label))</strong></span>"
    }

    $forecastHtml = ''
    if ($Analysis.PSObject.Properties['Forecast'] -and $Analysis.Forecast) {
        $f = $Analysis.Forecast
        $soxlF = "$(Format-SignedPct $f.Soxl.Low) ~ $(Format-SignedPct $f.Soxl.High) (중심 $(Format-SignedPct $f.Soxl.Center))"
        $soxsF = "$(Format-SignedPct $f.Soxs.Low) ~ $(Format-SignedPct $f.Soxs.High) (중심 $(Format-SignedPct $f.Soxs.Center))"
        $soxF = "$(Format-SignedPct $f.Sox.Low) ~ $(Format-SignedPct $f.Sox.High) (중심 $(Format-SignedPct $f.Sox.Center))"
        $forecastHtml = @"
    <div class="movers-bar" style="margin-top:10px;">
      $fgHtml
      <span class="mover-pill">🎯 예상 등락범위(참고): <strong>SOXL</strong> $soxlF</span>
      <span class="mover-pill"><strong>SOXS</strong> $soxsF</span>
      <span class="mover-pill"><strong>^SOX</strong> $soxF</span>
    </div>
"@
    }

    $tradePlanHtml = ''
    if ($Analysis.PSObject.Properties['TradePlan'] -and $Analysis.TradePlan) {
        $tp = $Analysis.TradePlan
        $tpPrices = if ($tp.TargetPrice -gt 0) {
            "매수 참고가: <strong>`$$($tp.EntryLow) ~ `$$($tp.EntryHigh)</strong> · 1차 익절 목표가: <strong class='up'>`$$($tp.TargetPrice)</strong> · 손절 기준가: <strong class='down'>`$$($tp.StopPrice)</strong>"
        } else {
            "포지션: <strong>현금 보유 · 관망</strong>"
        }
        $tradePlanHtml = @"
        <div class="card" style="margin-bottom:18px; border-color: rgba(16,185,129,.45);">
          <h2>🎯 오늘의 본장 전 매매 전략 (참고용): $(HtmlEnc $tp.ActionLabel)</h2>
          <div style="font-size:14px; margin-bottom:6px;">$tpPrices</div>
          <div class="sub">$(HtmlEnc $tp.HoldGuide)</div>
        </div>
"@
    }

    $aiSummaryHtml = ''
    if ($Analysis.PSObject.Properties['AiSummary'] -and $Analysis.AiSummary -and $Analysis.AiSummary.Enabled -and $Analysis.AiSummary.Summary) {
        $aiTextEnc = (HtmlEnc $Analysis.AiSummary.Summary) -replace "`r?`n", '<br>'
        $aiSummaryHtml = @"
        <div class="card" style="margin-bottom:18px; border-color: rgba(56,189,248,.45);">
          <h2>🤖 Gemini AI 뉴스 심층 요약</h2>
          <div style="font-size:13.5px; color:#e2e8f0; line-height:1.6;">$aiTextEnc</div>
        </div>
"@
    }

    $krSemiSectionHtml = ''
    $krList = if ($Analysis.PSObject.Properties['KrSemis'] -and $Analysis.KrSemis) { @($Analysis.KrSemis) } else { @() }
    $krStats = if ($Analysis.PSObject.Properties['KrSemiStats'] -and $Analysis.KrSemiStats) { $Analysis.KrSemiStats } else { $null }
    if ($krList.Count -gt 0) {
        $krSorted = @($krList | Sort-Object -Property @{ Expression = { if ($_.Ok) { 0 } else { 1 } } }, @{ Expression = { $_.Change1dPct }; Descending = $true })
        $krRank = 0
        $krRows = ($krSorted | ForEach-Object {
            $krRank++
            $kCls1 = if (-not $_.Ok) { 'flat' } elseif ($_.Change1dPct -gt 0) { 'up' } elseif ($_.Change1dPct -lt 0) { 'down' } else { 'flat' }
            $kCls5 = if (-not $_.Ok) { 'flat' } elseif ($_.Change5dPct -gt 0) { 'up' } elseif ($_.Change5dPct -lt 0) { 'down' } else { 'flat' }
            $kBadge = Get-StockStatusBadge -Ok $_.Ok -Change1dPct $_.Change1dPct
            $kPrice = if ($_.Ok) { Format-PriceUsd -Val $_.Price -Symbol $_.Symbol } else { '조회실패' }
            $kC1 = if ($_.Ok) { Format-SignedPct $_.Change1dPct } else { '-' }
            $kC5 = if ($_.Ok) { Format-SignedPct $_.Change5dPct } else { '-' }
            $kMa20 = if ($_.Ok -and $_.PSObject.Properties['DistMa20Pct']) { Format-SignedPct $_.DistMa20Pct } else { '-' }
            $kRsi = if ($_.Ok -and $_.PSObject.Properties['Rsi14']) { "$($_.Rsi14)" } else { '-' }
            $kSec = if ($_.PSObject.Properties['Sector'] -and $_.Sector) { $_.Sector } else { '기타' }
            $kWt = "$([Math]::Round($_.Weight * 100, 1))%"
            $kUrl = "https://finance.yahoo.com/quote/$([Uri]::EscapeDataString($_.Symbol))"
            @"
            <tr>
              <td class="num-col">$krRank</td>
              <td><a class="sym-link" href="$(HtmlEnc $kUrl)" target="_blank" rel="noopener noreferrer">$(HtmlEnc $_.Symbol)</a></td>
              <td>$(HtmlEnc $_.Name)</td>
              <td><span class="sec-chip">$(HtmlEnc $kSec)</span></td>
              <td class="num-col muted">$kWt</td>
              <td class="num-col"><strong>$kPrice</strong></td>
              <td class="num-col $kCls1"><strong>$kC1</strong></td>
              <td class="num-col $kCls5">$kC5</td>
              <td class="num-col muted">$kMa20</td>
              <td class="num-col muted">$kRsi</td>
              <td><span class="status-badge $($kBadge.Class)">$($kBadge.Label)</span></td>
            </tr>
"@
        }) -join "`n"

        $krSub = if ($krStats) {
            "조회 $($krStats.ValidCount)/$($krStats.Total) · 상승 $($krStats.Advancers) · 하락 $($krStats.Decliners) · 보합 $($krStats.Flat) · 1일평균 $(Format-SignedPct $krStats.Avg1dPct) (비중가중 $(Format-SignedPct $krStats.WeightedAvg1dPct)) · 5일평균 $(Format-SignedPct $krStats.Avg5dPct)"
        } else { '' }
        $krCoupling = if ($krStats -and $krStats.CouplingNote) {
            "<div class='feed-bar'><span class='feed-pill'>🔗 $(HtmlEnc $krStats.CouplingNote)</span></div>"
        } else { '' }

        $krSemiSectionHtml = @"
  <h2 class="section-title">
    <span>🇰🇷 한국 반도체 핵심 종목 · 소부장 · ETF 현황</span>
    <span class="section-sub">$krSub</span>
  </h2>
  $krCoupling
  <section class="card" style="overflow-x:auto;">
    <table>
      <thead>
        <tr>
          <th class="num-col">#</th>
          <th>티커</th>
          <th>종목명</th>
          <th>분류</th>
          <th class="num-col">비중</th>
          <th class="num-col">현재가</th>
          <th class="num-col">1일 등락</th>
          <th class="num-col">5일 등락</th>
          <th class="num-col">20일선</th>
          <th class="num-col">RSI(14)</th>
          <th>상태</th>
        </tr>
      </thead>
      <tbody>
        $krRows
      </tbody>
    </table>
  </section>
"@
    }

    $keyReasonsHtml = @"
    <div class="movers-bar" style="margin-top:12px;">
      <span class="mover-pill">① 뉴스: SOXL 우호 $($Analysis.NewsCounts.Bullish)건 vs SOXS 우호 $($Analysis.NewsCounts.Bearish)건 (점수 $($Analysis.NewsScore))</span>
      <span class="mover-pill">② SOX 30: 상승 $soxAdvCount / 하락 $soxDecCount (평균 $soxAvg1dTxt$soxDrawdownTxt)</span>
      <span class="mover-pill">③ 선행·기술: $nqTxt · $techRsiNote · 20일선 $techMa20</span>
    </div>
"@

    return @"
<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>SOXL vs SOXS 오늘의 뉴스·시장 분석 ($tsStr)</title>
<style>
  :root {
    --bg: #0f172a;
    --panel: #1e293b;
    --panel-2: #162032;
    --border: #334155;
    --text: #f1f5f9;
    --muted: #94a3b8;
    --bull: #10b981;
    --bear: #f43f5e;
    --neutral: #f59e0b;
    --accent: #38bdf8;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    padding: 24px 16px 48px;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Malgun Gothic", "Noto Sans KR", system-ui, sans-serif;
    line-height: 1.5;
  }
  .wrap { max-width: 1180px; margin: 0 auto; }
  .hero {
    background: linear-gradient(135deg, #1e293b 0%, #0f172a 100%);
    border: 1px solid var(--border);
    border-radius: 16px;
    padding: 24px;
    margin-bottom: 18px;
  }
  .hero-top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; }
  h1 { margin: 0; font-size: 22px; letter-spacing: -0.5px; }
  .ts { color: var(--muted); font-size: 13px; }
  .verdict-row { display: flex; flex-wrap: wrap; align-items: center; gap: 16px; margin-top: 16px; }
  .badge {
    display: inline-block;
    padding: 8px 16px;
    border-radius: 999px;
    font-weight: 800;
    font-size: 17px;
  }
  .badge-bull { background: rgba(16,185,129,.18); color: #34d399; border: 1px solid rgba(16,185,129,.5); }
  .badge-bear { background: rgba(244,63,94,.18); color: #fb7185; border: 1px solid rgba(244,63,94,.5); }
  .badge-neutral { background: rgba(245,158,11,.18); color: #fbbf24; border: 1px solid rgba(245,158,11,.5); }
  .score-big { font-size: 28px; font-weight: 800; }
  .verdict-desc { margin: 10px 0 0; color: #cbd5e1; font-size: 14px; }
  .gauge-wrap { margin-top: 18px; }
  .gauge-labels { display: flex; justify-content: space-between; font-size: 12px; color: var(--muted); margin-bottom: 6px; }
  .gauge-track {
    position: relative;
    height: 12px;
    border-radius: 999px;
    background: linear-gradient(90deg, var(--bear) 0%, #475569 50%, var(--bull) 100%);
  }
  .gauge-pin {
    position: absolute;
    top: -4px;
    width: 6px;
    height: 20px;
    border-radius: 3px;
    background: #fff;
    box-shadow: 0 0 8px rgba(255,255,255,.8);
    transform: translateX(-50%);
  }
  .alert-box {
    margin-bottom: 18px;
    padding: 14px 16px;
    border-radius: 12px;
    background: rgba(245,158,11,.12);
    border: 1px solid rgba(245,158,11,.45);
    color: #fde68a;
    font-size: 13.5px;
  }
  .breakdown {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 12px;
    margin-bottom: 18px;
  }
  .card {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 16px;
  }
  .card h2 { margin: 0 0 8px; font-size: 14.5px; color: var(--muted); font-weight: 600; }
  .card .val { font-size: 24px; font-weight: 800; }
  .card .sub { font-size: 12.5px; color: var(--muted); margin-top: 4px; }
  .section-title { margin: 26px 0 10px; font-size: 17px; font-weight: 700; display: flex; flex-wrap: wrap; align-items: baseline; gap: 10px; }
  .section-sub { font-size: 12.5px; font-weight: 400; color: var(--muted); }
  .ticker-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(175px, 1fr));
    gap: 10px;
  }
  .ticker-card {
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px;
  }
  .t-head { display: flex; justify-content: space-between; align-items: baseline; gap: 6px; }
  .t-sym { font-weight: 800; font-size: 14px; color: var(--accent); }
  .t-name { font-size: 11px; color: var(--muted); text-align: right; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .t-price { font-size: 19px; font-weight: 700; margin: 6px 0 4px; }
  .t-meta { display: flex; justify-content: space-between; font-size: 12px; }
  .up { color: #34d399; }
  .down { color: #fb7185; }
  .flat { color: #fbbf24; }
  .muted { color: var(--muted); }

  /* SOX 30 Dashboard */
  .sox-overview {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 10px;
    margin-bottom: 12px;
  }
  .sector-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
    gap: 10px;
    margin-bottom: 14px;
  }
  .sector-card {
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px 14px;
  }
  .sec-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 4px; }
  .sec-name { font-size: 13px; font-weight: 700; color: var(--text); }
  .sec-cnt { font-size: 11.5px; color: var(--muted); }
  .sec-avg { font-size: 18px; font-weight: 800; margin-bottom: 4px; }
  .sec-sub { display: flex; gap: 6px; font-size: 11.5px; color: var(--muted); }

  .movers-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 14px;
    align-items: center;
  }
  .mover-pill {
    font-size: 12px;
    font-weight: 600;
    padding: 4px 10px;
    border-radius: 999px;
    background: var(--panel-2);
    border: 1px solid var(--border);
  }
  .sox-controls {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 10px;
    margin-bottom: 12px;
  }
  .filter-group { display: flex; flex-wrap: wrap; gap: 6px; }
  .filter-btn {
    cursor: pointer;
    background: var(--panel-2);
    color: var(--muted);
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 5px 11px;
    font-size: 12px;
    font-weight: 600;
  }
  .filter-btn:hover { color: var(--text); border-color: var(--accent); }
  .filter-btn.active { background: rgba(56,189,248,.16); color: #7dd3fc; border-color: var(--accent); }
  .search-sort { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .sox-input, .sox-select {
    background: var(--panel-2);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 12.5px;
  }
  .sym-link { color: var(--accent); font-weight: 800; text-decoration: none; }
  .sym-link:hover { text-decoration: underline; }
  .sec-chip {
    display: inline-block;
    font-size: 11px;
    padding: 2px 8px;
    border-radius: 999px;
    background: rgba(148,163,184,.12);
    color: #cbd5e1;
    white-space: nowrap;
  }
  .num-col { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
  .chg-cell { display: inline-flex; flex-direction: column; align-items: flex-end; gap: 3px; min-width: 72px; }
  .mini-bar-track { width: 68px; height: 4px; border-radius: 999px; background: rgba(148,163,184,.18); overflow: hidden; }
  .mini-bar-fill { display: block; height: 100%; border-radius: 999px; }
  .bar-up { background: var(--bull); }
  .bar-down { background: var(--bear); }
  .status-badge {
    display: inline-block;
    font-size: 11px;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 6px;
    white-space: nowrap;
  }
  .st-strong-up { background: rgba(16,185,129,.22); color: #34d399; }
  .st-up { background: rgba(16,185,129,.12); color: #6ee7b7; }
  .st-strong-down { background: rgba(244,63,94,.22); color: #fb7185; }
  .st-down { background: rgba(244,63,94,.12); color: #fda4af; }
  .st-flat { background: rgba(245,158,11,.15); color: #fcd34d; }
  .st-fail { background: rgba(148,163,184,.18); color: #cbd5e1; }

  .news-cols {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
    gap: 14px;
  }
  .news-col {
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 16px;
  }
  .news-col h3 { margin: 0 0 12px; font-size: 15px; display: flex; justify-content: space-between; }
  .news-item { padding: 10px 0; border-top: 1px solid rgba(51,65,85,.6); }
  .news-item:first-of-type { border-top: 0; padding-top: 0; }
  .news-title a { color: var(--text); text-decoration: none; font-size: 13.5px; font-weight: 600; }
  .news-title a:hover { color: var(--accent); text-decoration: underline; }
  .news-meta { font-size: 11.5px; color: var(--muted); margin-top: 4px; }
  .news-tags { margin-top: 5px; display: flex; flex-wrap: wrap; gap: 4px; }
  .tag {
    font-size: 11px;
    padding: 2px 7px;
    border-radius: 6px;
    background: rgba(56,189,248,.12);
    color: #7dd3fc;
  }
  .feed-bar { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
  .feed-pill {
    font-size: 11.5px;
    padding: 4px 9px;
    border-radius: 999px;
    background: var(--panel);
    border: 1px solid var(--border);
    color: var(--muted);
  }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th, td { padding: 8px 10px; border-bottom: 1px solid var(--border); text-align: left; }
  th { color: var(--muted); font-weight: 600; white-space: nowrap; }
  th.num-col { text-align: right; }
  tbody tr:hover { background: rgba(56,189,248,.04); }
  .empty-note { color: var(--muted); font-size: 13px; }
  .disclaimer {
    margin-top: 28px;
    padding: 14px 16px;
    border-radius: 12px;
    background: rgba(15,23,42,.7);
    border: 1px solid var(--border);
    color: var(--muted);
    font-size: 12px;
  }
</style>
</head>
<body>
<div class="wrap">
  <section class="hero">
    <div class="hero-top">
      <h1>📊 SOXL vs SOXS 오늘의 뉴스·시장 종합 분석</h1>
      <span class="ts">생성: $(HtmlEnc $tsStr) · 세션: $(HtmlEnc $sessionLabel)</span>
    </div>
    <div class="verdict-row">
      <span class="badge $badgeClass">$(HtmlEnc $Analysis.VerdictLabel)</span>
      <span class="score-big">종합 점수: $($Analysis.FinalScore) / 100</span>
    </div>
    <p class="verdict-desc">$(HtmlEnc $Analysis.VerdictSummary)</p>
    $keyReasonsHtml
    $forecastHtml
    <div class="gauge-wrap">
      <div class="gauge-labels">
        <span>-100 (SOXS 극강세)</span>
        <span>0 (중립 / 관망)</span>
        <span>+100 (SOXL 극강세)</span>
      </div>
      <div class="gauge-track">
        <div class="gauge-pin" style="left: $gaugePct%;"></div>
      </div>
    </div>
  </section>

  $volAlertHtml
  $tradePlanHtml
  $aiSummaryHtml

  <section class="breakdown">
    <div class="card">
      <h2>📰 오늘의 뉴스 감성 (가중치 $([int]([double]$Analysis.Weights.news * 100))%)</h2>
      <div class="val">$($Analysis.NewsScore)</div>
      <div class="sub">총 $($Analysis.NewsCounts.Total)건 (SOXL 우호 $($Analysis.NewsCounts.Bullish) · SOXS 우호 $($Analysis.NewsCounts.Bearish) · 중립 $($Analysis.NewsCounts.Neutral) · 양보절/이벤트 가중)</div>
    </div>
    <div class="card">
      <h2>📈 지수·SOX 30 모멘텀·기술 (가중치 $([int]([double]$Analysis.Weights.momentum * 100))%)</h2>
      <div class="val">$($Analysis.MomentumScore)</div>
      <div class="sub">$(HtmlEnc $techRsiNote) · 20일선 이격 $techMa20 · SOXX 거래량 $techVolRatio</div>
    </div>
    <div class="card">
      <h2>🧭 SOX 30 상승 확산도 (가중치 $breadthPctWeight%)</h2>
      <div class="val">$breadthScoreVal</div>
      <div class="sub">$soxSummarySub · $divSub</div>
    </div>
    <div class="card">
      <h2>⚡ 선행 선물·시간외·상대강도 (가중치 $leadPctWeight%)</h2>
      <div class="val">$leadScoreVal</div>
      <div class="sub">나스닥/S&amp;P 선물·시간외·아시아 반도체 · SOXX/QQQ 상대강도(1일 $techRel1d / 5일 $techRel5d)</div>
    </div>
    <div class="card">
      <h2>🌐 거시·금리·달러 환경 (가중치 $([int]([double]$Analysis.Weights.macro * 100))%)</h2>
      <div class="val">$($Analysis.MacroScore)</div>
      <div class="sub">VIX 공포지수 · 미국 10년물/단기금리 · 달러인덱스(DXY) 반영</div>
    </div>
  </section>

  <h2 class="section-title">💹 주요 벤치마크 · 선행 선물 · 아시아 반도체 · 시간외 시세</h2>
  <section class="ticker-grid">
    $tickerCards
  </section>
  $extHoursHtml

  <h2 class="section-title">
    <span>🏭 필라델피아 반도체 지수(SOX) 30개 구성 종목 현황</span>
    <span class="section-sub">조회 성공 $soxValidCount / $soxTotalCount 종목 · 상승 $soxAdvCount · 하락 $soxDecCount · 보합 $soxFlatCount · 단순평균 1일 $soxAvg1dTxt (비중가중 $soxWAvg1dTxt) · 5일평균 $soxAvg5dTxt</span>
  </h2>

  <section class="sector-grid">
    $soxSectorCardsHtml
  </section>

  <div class="movers-bar">
    $topGainersHtml
    $topLosersHtml
  </div>

  <section class="card" style="overflow-x:auto;">
    <div class="sox-controls">
      <div class="filter-group" id="soxFilterGroup">
        <button type="button" class="filter-btn active" data-filter-type="all" data-filter-val="all">전체 ($soxTotalCount)</button>
        <button type="button" class="filter-btn" data-filter-type="dir" data-filter-val="up">상승 ($soxAdvCount)</button>
        <button type="button" class="filter-btn" data-filter-type="dir" data-filter-val="down">하락 ($soxDecCount)</button>
        $sectorFilterButtonsHtml
      </div>
      <div class="search-sort">
        <input type="text" id="soxSearch" class="sox-input" placeholder="티커·종목명 검색 (예: NVDA, 엔비디아)">
        <select id="soxSort" class="sox-select">
          <option value="c1_desc">1일 등락률 높은순</option>
          <option value="c1_asc">1일 등락률 낮은순</option>
          <option value="c5_desc">5일 등락률 높은순</option>
          <option value="rsi_asc">RSI 낮은순 (과매도)</option>
          <option value="rsi_desc">RSI 높은순 (과열)</option>
          <option value="wt_desc">지수 비중 높은순</option>
          <option value="sym_asc">티커 알파벳순</option>
        </select>
      </div>
    </div>

    <table id="soxTable">
      <thead>
        <tr>
          <th class="num-col">#</th>
          <th>티커</th>
          <th>종목명</th>
          <th>섹터</th>
          <th class="num-col">비중</th>
          <th class="num-col">현재가</th>
          <th class="num-col">1일 등락</th>
          <th class="num-col">5일 등락</th>
          <th class="num-col">20일선</th>
          <th class="num-col">RSI(14)</th>
          <th class="num-col">일간변동폭</th>
          <th>상태</th>
        </tr>
      </thead>
      <tbody id="soxTbody">
        $soxRowsHtml
      </tbody>
    </table>
  </section>

  $krSemiSectionHtml

  <h2 class="section-title">🗞️ 오늘의 뉴스 분석 (최근 $($Analysis.NewsCounts.Total)건)</h2>
  <div class="feed-bar">$feedStatusHtml</div>
  <section class="news-cols">
    <div class="news-col">
      <h3><span class="up">▲ SOXL 우호 뉴스 (반도체 호재)</span><span>$($Analysis.NewsCounts.Bullish)건</span></h3>
      $bullHtml
    </div>
    <div class="news-col">
      <h3><span class="down">▼ SOXS 우호 뉴스 (악재·리스크)</span><span>$($Analysis.NewsCounts.Bearish)건</span></h3>
      $bearHtml
    </div>
    <div class="news-col">
      <h3><span class="flat">● 기타 주요 뉴스 (중립)</span><span>$($Analysis.NewsCounts.Neutral)건</span></h3>
      $neutralHtml
    </div>
  </section>

  <h2 class="section-title">🗂️ 누적 실행 기록 및 적중률 검증 (최근 14회)</h2>
  $backtestBarHtml
  <section class="card" style="overflow-x:auto;">
    <table>
      <thead>
        <tr>
          <th>분석 일시 (KST)</th>
          <th>판정</th>
          <th>종합점수</th>
          <th>뉴스</th>
          <th>모멘텀</th>
          <th>확산도</th>
          <th>선행</th>
          <th>SOXL</th>
          <th>SOXS</th>
          <th>^SOX</th>
          <th>익일 검증</th>
        </tr>
      </thead>
      <tbody>
        $historyRows
      </tbody>
    </table>
  </section>

  <footer class="disclaimer">
    <strong>투자 유의 및 면책 안내:</strong> 본 리포트는 공개 RSS 뉴스 헤드라인의 키워드·문맥 점수화와 Yahoo Finance 시세(벤치마크 + 필라델피아 반도체 30개 종목) 지표를 조합한 학습·참고용 프로그램 결과입니다.
    뉴스는 이미 주가에 선반영되었을 수 있으며, SOXL·SOXS는 일일 변동폭의 3배를 추종하므로 단기 예측 실패 및 횡보장 변동성 끌림(Leverage Decay)으로 큰 손실이 발생할 수 있습니다. 모든 매매 판단과 책임은 투자자 본인에게 있습니다.
  </footer>
</div>

<script>
(function () {
  var tbody = document.getElementById('soxTbody');
  if (!tbody) return;
  var rows = Array.prototype.slice.call(tbody.querySelectorAll('tr.sox-row'));
  var filterBtns = document.querySelectorAll('#soxFilterGroup .filter-btn');
  var searchInput = document.getElementById('soxSearch');
  var sortSelect = document.getElementById('soxSort');

  var activeType = 'all';
  var activeVal = 'all';

  function applyFilterAndSort() {
    var query = (searchInput.value || '').trim().toLowerCase();
    var sortMode = sortSelect.value || 'c1_desc';

    rows.sort(function (a, b) {
      var ac1 = parseFloat(a.getAttribute('data-c1')) || 0;
      var bc1 = parseFloat(b.getAttribute('data-c1')) || 0;
      var ac5 = parseFloat(a.getAttribute('data-c5')) || 0;
      var bc5 = parseFloat(b.getAttribute('data-c5')) || 0;
      var arsi = parseFloat(a.getAttribute('data-rsi')) || 50;
      var brsi = parseFloat(b.getAttribute('data-rsi')) || 50;
      var awt = parseFloat(a.getAttribute('data-wt')) || 0;
      var bwt = parseFloat(b.getAttribute('data-wt')) || 0;
      var asym = a.getAttribute('data-symbol') || '';
      var bsym = b.getAttribute('data-symbol') || '';

      if (sortMode === 'c1_desc') return bc1 - ac1;
      if (sortMode === 'c1_asc') return ac1 - bc1;
      if (sortMode === 'c5_desc') return bc5 - ac5;
      if (sortMode === 'rsi_asc') return arsi - brsi;
      if (sortMode === 'rsi_desc') return brsi - arsi;
      if (sortMode === 'wt_desc') return bwt - awt;
      if (sortMode === 'sym_asc') return asym.localeCompare(bsym);
      return 0;
    });

    var visibleIdx = 0;
    rows.forEach(function (row) {
      tbody.appendChild(row);
      var sym = (row.getAttribute('data-symbol') || '').toLowerCase();
      var name = (row.getAttribute('data-name') || '').toLowerCase();
      var sector = row.getAttribute('data-sector') || '';
      var dir = row.getAttribute('data-dir') || '';

      var matchFilter = true;
      if (activeType === 'dir') {
        matchFilter = (dir === activeVal);
      } else if (activeType === 'sector') {
        matchFilter = (sector === activeVal);
      }

      var matchQuery = !query || sym.indexOf(query) !== -1 || name.indexOf(query) !== -1;
      if (matchFilter && matchQuery) {
        row.style.display = '';
        visibleIdx++;
        var rankCell = row.querySelector('.sox-rank');
        if (rankCell) rankCell.textContent = String(visibleIdx);
      } else {
        row.style.display = 'none';
      }
    });
  }

  Array.prototype.forEach.call(filterBtns, function (btn) {
    btn.addEventListener('click', function () {
      Array.prototype.forEach.call(filterBtns, function (b) { b.classList.remove('active'); });
      btn.classList.add('active');
      activeType = btn.getAttribute('data-filter-type') || 'all';
      activeVal = btn.getAttribute('data-filter-val') || 'all';
      applyFilterAndSort();
    });
  });

  if (searchInput) searchInput.addEventListener('input', applyFilterAndSort);
  if (sortSelect) sortSelect.addEventListener('change', applyFilterAndSort);
})();
</script>
</body>
</html>
"@
}
