#requires -Version 5.1
Set-StrictMode -Version Latest

function Get-Utf8ContentFromUrl {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [int]$TimeoutSec = 15
    )
    $req = [System.Net.HttpWebRequest]::Create($Url)
    $req.Method = 'GET'
    $req.UserAgent = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
    $req.Timeout = $TimeoutSec * 1000
    $req.ReadWriteTimeout = $TimeoutSec * 1000
    $req.AutomaticDecompression = [System.Net.DecompressionMethods]::GZip -bor [System.Net.DecompressionMethods]::Deflate

    $resp = $null
    $stream = $null
    $reader = $null
    try {
        $resp = $req.GetResponse()
        $stream = $resp.GetResponseStream()
        $reader = New-Object System.IO.StreamReader($stream, [System.Text.Encoding]::UTF8, $true)
        return $reader.ReadToEnd()
    }
    finally {
        if ($reader) { $reader.Dispose() }
        if ($stream) { $stream.Dispose() }
        if ($resp) { $resp.Close() }
    }
}

function ConvertTo-SafeHttpUrl {
    param([string]$Url)
    if ([string]::IsNullOrWhiteSpace($Url)) { return '' }
    $trimmed = $Url.Trim()
    if ($trimmed -match '^https?://') { return $trimmed }
    return ''
}

function Get-NormalizedHeadline {
    param([string]$Title)
    if ([string]::IsNullOrWhiteSpace($Title)) { return '' }
    $s = $Title.ToLowerInvariant()
    $s = [regex]::Replace($s, '\s+-\s+[^-]+$', '')
    $s = [regex]::Replace($s, '[^a-z0-9가-힣\s]', ' ')
    $s = [regex]::Replace($s, '\s+', ' ').Trim()
    return $s
}

function Strip-PublisherSuffix {
    param([string]$Title)
    if ([string]::IsNullOrWhiteSpace($Title)) { return '' }
    return [regex]::Replace($Title.Trim(), '\s+-\s+[^-]+$', '').Trim()
}

function Get-XmlChildText {
    param(
        [System.Xml.XmlElement]$Element,
        [string]$ChildName
    )
    if ($null -eq $Element) { return '' }
    $child = $Element.SelectSingleNode($ChildName)
    if ($null -ne $child -and $null -ne $child.InnerText) {
        return $child.InnerText.Trim()
    }
    return ''
}

function Get-GoogleNewsItems {
    param(
        [Parameter(Mandatory = $true)][object[]]$Feeds,
        [int]$LookbackHours = 48,
        [int]$MaxItemsPerFeed = 25
    )

    $nowUtc = [DateTimeOffset]::UtcNow
    $cutoffUtc = $nowUtc.AddHours(-$LookbackHours)
    $seenKeys = New-Object 'System.Collections.Generic.HashSet[string]'
    $items = New-Object 'System.Collections.Generic.List[object]'
    $feedStats = New-Object 'System.Collections.Generic.List[object]'

    foreach ($feed in $Feeds) {
        $countLoaded = 0
        $feedError = ''
        try {
            $xmlText = Get-Utf8ContentFromUrl -Url $feed.url -TimeoutSec 15
            [xml]$doc = $xmlText
            $nodes = @($doc.rss.channel.item)
            $taken = 0
            foreach ($node in $nodes) {
                if ($taken -ge $MaxItemsPerFeed) { break }
                if (-not ($node -is [System.Xml.XmlElement])) { continue }
                $rawTitle = Get-XmlChildText -Element $node -ChildName 'title'
                $cleanTitle = Strip-PublisherSuffix -Title $rawTitle
                if ([string]::IsNullOrWhiteSpace($cleanTitle)) { continue }

                $pubDto = $nowUtc
                $hasValidDate = $false
                $pubRaw = Get-XmlChildText -Element $node -ChildName 'pubDate'
                if ($pubRaw) {
                    try {
                        $pubDto = [DateTimeOffset]::Parse($pubRaw, [System.Globalization.CultureInfo]::InvariantCulture)
                        $hasValidDate = $true
                    }
                    catch {
                        $hasValidDate = $false
                    }
                }
                if ($hasValidDate -and $pubDto.ToUniversalTime() -lt $cutoffUtc) {
                    continue
                }

                $normKey = Get-NormalizedHeadline -Title $cleanTitle
                if ([string]::IsNullOrWhiteSpace($normKey)) { continue }
                if (-not $seenKeys.Add($normKey)) { continue }

                $sourceName = Get-XmlChildText -Element $node -ChildName 'source'
                if (-not $sourceName -and $rawTitle -match '\s+-\s+([^-]+)$') {
                    $sourceName = $Matches[1].Trim()
                }
                $linkUrl = Get-XmlChildText -Element $node -ChildName 'link'

                $ageHours = [Math]::Max(0.1, ($nowUtc - $pubDto.ToUniversalTime()).TotalHours)
                $kstTime = $pubDto.ToOffset([TimeSpan]::FromHours(9))

                $items.Add([PSCustomObject]@{
                    FeedId      = [string]$feed.id
                    FeedLabel   = [string]$feed.label
                    FeedWeight  = [double]$feed.weight
                    Lang        = [string]$feed.lang
                    Title       = $cleanTitle
                    RawTitle    = $rawTitle
                    Source      = $sourceName
                    Link        = ConvertTo-SafeHttpUrl -Url $linkUrl
                    PublishedAt = $kstTime
                    AgeHours    = [Math]::Round($ageHours, 1)
                })
                $taken++
                $countLoaded++
            }
        }
        catch {
            $feedError = $_.Exception.Message
        }

        $feedStats.Add([PSCustomObject]@{
            Id     = [string]$feed.id
            Label  = [string]$feed.label
            Count  = $countLoaded
            Error  = $feedError
        })
    }

    return [PSCustomObject]@{
        Items     = $items.ToArray()
        FeedStats = $feedStats.ToArray()
    }
}

function Get-SourceWeight {
    param([string]$SourceName)
    if ([string]::IsNullOrWhiteSpace($SourceName)) { return 1.0 }
    if ($SourceName -match 'Reuters|Bloomberg|Wall Street Journal|WSJ|Financial Times|CNBC|Barron|MarketWatch|Nasdaq|Yahoo Finance|Investing\.com|Investor''s Business Daily|연합|한국경제|매일경제|서울경제|이데일리|조선비즈') {
        return 1.25
    }
    if ($SourceName -match 'Motley Fool|24/7 Wall St|Seeking Alpha|TipRanks|Zacks|Barchart') {
        return 0.95
    }
    return 1.0
}

function Get-RecencyWeight {
    param([double]$AgeHours)
    if ($AgeHours -le 6) { return 1.40 }
    if ($AgeHours -le 18) { return 1.15 }
    if ($AgeHours -le 36) { return 0.90 }
    return 0.70
}

function Score-HeadlineText {
    param(
        [Parameter(Mandatory = $true)][string]$Text,
        [bool]$IsInverseSubject = $false
    )

    $phrases = @(
        # Bullish semiconductor / SOXL phrases
        @{ Pattern = '\brate\s+cut(s)?\b'; Score = 2.4; Tag = '금리 인하 기대' }
        @{ Pattern = '\bdovish\b'; Score = 2.0; Tag = '연준 완화적 기조' }
        @{ Pattern = '\b(earnings|revenue|profit|eps)\s+beat(s)?\b'; Score = 2.8; Tag = '실적 서프라이즈' }
        @{ Pattern = '\bbeat(s|ing)?\s+(estimates|expectations|forecasts)\b'; Score = 2.6; Tag = '예상치 상회' }
        @{ Pattern = '\braise(s|d)?\s+(guidance|outlook|forecast|price\s+target)\b'; Score = 2.6; Tag = '가이던스/목표가 상향' }
        @{ Pattern = '\bprice\s+target\s+(raised|hiked|boosted|lifted)\b'; Score = 2.4; Tag = '목표주가 상향' }
        @{ Pattern = '\b(ai|chip|semiconductor|hbm|foundry)\s+(boom|surge|demand|rally|growth)\b'; Score = 2.5; Tag = 'AI·반도체 수요 강세' }
        @{ Pattern = '\bbuy\s+soxl\b|\bsoxl\s+(?:\w+\s+){0,2}(?:rally|rallies|rallied|surge[sd]?|soar(?:s|ed|ing)?|jump(?:s|ed|ing)?|gain(?:s|ed|ing)?|breakout)\b'; Score = 3.0; Tag = 'SOXL 강세 신호' }
        @{ Pattern = '\bsoxs\s+(?:\w+\s+){0,2}(?:drop(?:s|ped|ping)?|fall(?:s|ing)?|fell|plunge[sd]?|tumble[sd]?|sinks?|slid(?:e|es|ing)?|decline[sd]?)\b'; Score = 2.6; Tag = 'SOXS 약세(반도체 강세)' }
        @{ Pattern = '\b(capex|capital\s+spending|ai\s+spending)\s+(surge|boom|increase|expansion|rise)\b'; Score = 2.4; Tag = 'AI 설비투자 확대' }
        @{ Pattern = '금리\s*인하|실적\s*호조|어닝\s*서프라이즈|목표가\s*상향|수주\s*확대|hbm\s*수요|강세\s*전망|반등\s*기대'; Score = 2.6; Tag = '국문 강세 재료' }

        # Bearish semiconductor / SOXS phrases
        @{ Pattern = '\b(ai|chip|capex|capital)\s+spending\s+(concern\w*|fear\w*|slowdown|cut\w*|risk\w*|bubble)\b'; Score = -2.6; Tag = 'AI 투자 둔화·우려' }
        @{ Pattern = '\brate\s+hike(s)?\b|\bhawkish\b'; Score = -2.4; Tag = '긴축/금리 부담' }
        @{ Pattern = '\b(filing|10-q|10-k)\s+delay(ed|s)?\b|\bdelayed\s+filing\b'; Score = -3.0; Tag = '공시 지연 리스크' }
        @{ Pattern = '\binternal\s+control(s)?\s+(weakness|issue|material)\b|\bmaterial\s+weakness\b'; Score = -3.0; Tag = '내부통제/회계 우려' }
        @{ Pattern = '\b(revenue|earnings|profit|sales|target)\s+miss(es|ed)?\b|\bmissed\s+(target|estimates|expectations)\b'; Score = -2.7; Tag = '실적·매출 미달' }
        @{ Pattern = '\b(cut|slash|lower)(s|ed|ing)?\s+(guidance|outlook|forecast|price\s+target)\b'; Score = -2.6; Tag = '가이던스/목표가 하향' }
        @{ Pattern = '\bexport\s+(ban|curb|control|restriction)(s)?\b|\bchip\s+tariff(s)?\b'; Score = -2.5; Tag = '수출규제/관세 리스크' }
        @{ Pattern = '\bsoxs\s+(?:\w+\s+){0,2}(?:surge[sd]?|rally|rallies|rallied|soar(?:s|ed|ing)?|jump(?:s|ed|ing)?|gain(?:s|ed|ing)?|climb(?:s|ed|ing)?|spike[sd]?)\b|\bbuy\s+soxs\b'; Score = -3.0; Tag = 'SOXS 강세(반도체 약세)' }
        @{ Pattern = '\bsoxl\s+(?:\w+\s+){0,2}(?:drop(?:s|ped|ping)?|fall(?:s|ing)?|fell|plunge[sd]?|tumble[sd]?|sinks?|slid(?:e|es|ing)?|crash(?:es|ed)?|slump(?:s|ed|ing)?)\b'; Score = -2.8; Tag = 'SOXL 약세 압력' }
        @{ Pattern = '\b(sell-?off|pullback|downturn|slowdown|bubble\s+fear|overvalued)\b'; Score = -2.1; Tag = '차익실현·고평가 우려' }
        @{ Pattern = '금리\s*인상|공시\s*지연|수출\s*규제|관세\s*우려|실적\s*부진|목표가\s*하향|투심\s*악화|매출\s*미달|급락\s*충격|버블\s*우려|반도체[^\n]{0,20}(와르르|급락|폭락|하락|약세|부진)'; Score = -2.6; Tag = '국문 약세 리스크' }
    )

    $score = 0.0
    $tags = New-Object 'System.Collections.Generic.List[string]'
    $masked = $Text

    foreach ($p in $phrases) {
        if ([regex]::IsMatch($masked, $p.Pattern)) {
            $score += [double]$p.Score
            if (-not $tags.Contains($p.Tag)) { $tags.Add($p.Tag) }
            $masked = [regex]::Replace($masked, $p.Pattern, ' ')
        }
    }

    $unigrams = @(
        @{ Pattern = '\b(surge[sd]?|surging|soar(?:s|ed|ing)?|rally|rallies|rallied|rallying|skyrocket\w*|breakout|outperform\w*|upgrade[sd]?|bullish|rebound(?:s|ed|ing)?|bounce[sd]?|boom(?:s|ed|ing)?|robust|accelerat\w*|optimis\w*|tailwind\w*)\b'; Score = 1.4; Tag = '상승 모멘텀'; Directional = $true }
        @{ Pattern = '\b(gain(?:s|ed|ing)?|rise[sn]?|rising|jump(?:s|ed|ing)?|climb(?:s|ed|ing)?|beat(?:s|ing)?|strong\w*|record|growth|expand\w*|buy|top\s+pick)\b'; Score = 1.1; Tag = '긍정 신호'; Directional = $true }
        @{ Pattern = '급등|상승|강세|호재|반등|돌파|성장|최고치|매수|확대|견조|낙관'; Score = 1.3; Tag = '국문 긍정'; Directional = $true }
        @{ Pattern = '\b(plunge[sd]?|plunging|crash(?:es|ed|ing)?|tumble[sd]?|tumbling|slump(?:s|ed|ing)?|selloff|downgrade[sd]?|bearish|headwind\w*|warning|threat\w*|risk\w*|probe|investigation|lawsuit|antitrust|tariff\w*|sanction\w*|delay\w*|shortfall|weakness|bubble)\b'; Score = -1.5; Tag = '하락/리스크'; Directional = $true }
        @{ Pattern = '\b(drop(?:s|ped|ping)?|fall(?:s|ing)?|fell|decline[sd]?|declining|sink(?:s|ing)?|sank|slide[sd]?|sliding|dip(?:s|ped|ping)?|loss(?:es)?|miss(?:es|ed|ing)?|cut(?:s|ting)?|fear\w*|concern\w*|jitters|pressure[sd]?|volatile|volatility|uncertainty)\b'; Score = -1.1; Tag = '약세 압력'; Directional = $true }
        @{ Pattern = '급락|폭락|와르르|하락|약세|악재|우려|충격|제재|규제|부진|둔화|악화|감소|위축|하향|경고|불확실|매도|타격|파란불|신저가|경계감|힘들'; Score = -1.3; Tag = '국문 부정'; Directional = $true }
    )

    $negationRegex = '\b(not|no|never|without|avoid(?:s|ed|ing)?|ease[sd]?|easing|fad(?:e|es|ed|ing)|fails?\s+to)\b|완화|해소|아닌|없어'

    foreach ($u in $unigrams) {
        $rxMatches = [regex]::Matches($masked, $u.Pattern)
        if ($rxMatches.Count -gt 0) {
            foreach ($m in $rxMatches) {
                $val = [double]$u.Score
                $winStart = [Math]::Max(0, $m.Index - 24)
                $prefix = $masked.Substring($winStart, $m.Index - $winStart)
                if ([regex]::IsMatch($prefix, $negationRegex)) {
                    $val = -$val * 0.75
                }
                if ($IsInverseSubject -and $u.Directional) {
                    $val = -$val
                }
                $score += $val
            }
            $tagLabel = if ($IsInverseSubject -and $u.Directional) { $u.Tag + '(인버스 반전)' } else { $u.Tag }
            if (-not $tags.Contains($tagLabel)) { $tags.Add($tagLabel) }
        }
    }

    return [PSCustomObject]@{
        Score = $score
        Tags  = $tags.ToArray()
    }
}

function Measure-HeadlineSentiment {
    param([Parameter(Mandatory = $true)][object]$Article)

    $text = $Article.Title
    $lower = $text.ToLowerInvariant()

    # Check inverse ETF subject across the full headline before clause splitting
    $hasChipSubject = $lower -match '\b(chip\w*|semiconductor\w*|soxl|nvidia|nvda|amd|broadcom|avgo|tsmc|tsm|micron|mu|asml|intel|intc|qcom|qualcomm|amat|lrcx|klac|txn|adi|arm|mrvl|nxpi|mpwr|ter|entg|cohr|alab|crdo|rmbs|nvmi|gfs|lscc|swks|qrvo)\b|반도체|엔비디아|브로드컴|마이크론|퀄컴|어플라이드|램리서치|인텔|마벨|텍사스|아날로그|테라다인'
    $isInverseSubject = ($lower -match '\bsoxs\b|\bbear\s+3x\b|\binverse\s+(chip|semiconductor)\b|인버스') -and (-not $hasChipSubject)

    $matchedTags = New-Object 'System.Collections.Generic.List[string]'
    $score = 0.0

    # Split concessive clauses so main clause dominates over "Despite ..." / "~에도 불구하고"
    $enConcessive = [regex]::Match($lower, '\b(?:despite|even\s+as|even\s+though|although|though)\b')
    $koConcessive = [regex]::Match($lower, '(?:에도\s*불구하고|에도\s*불구|불구하고)')

    if ($enConcessive.Success) {
        $mainPart = $lower.Substring(0, $enConcessive.Index)
        $concPart = $lower.Substring($enConcessive.Index + $enConcessive.Length)
        $resMain = Score-HeadlineText -Text $mainPart -IsInverseSubject $isInverseSubject
        $resConc = Score-HeadlineText -Text $concPart -IsInverseSubject $isInverseSubject
        $score = $resMain.Score + ($resConc.Score * 0.25)
        foreach ($tg in $resMain.Tags) { if (-not $matchedTags.Contains($tg)) { $matchedTags.Add($tg) } }
        if ($matchedTags.Count -eq 0) {
            foreach ($tg in $resConc.Tags) { if (-not $matchedTags.Contains($tg)) { $matchedTags.Add($tg) } }
        }
        if (-not $matchedTags.Contains('양보절 보정')) { $matchedTags.Add('양보절 보정') }
    }
    elseif ($koConcessive.Success) {
        $concPart = $lower.Substring(0, $koConcessive.Index)
        $mainPart = $lower.Substring($koConcessive.Index + $koConcessive.Length)
        $resMain = Score-HeadlineText -Text $mainPart -IsInverseSubject $isInverseSubject
        $resConc = Score-HeadlineText -Text $concPart -IsInverseSubject $isInverseSubject
        $score = $resMain.Score + ($resConc.Score * 0.25)
        foreach ($tg in $resMain.Tags) { if (-not $matchedTags.Contains($tg)) { $matchedTags.Add($tg) } }
        if ($matchedTags.Count -eq 0) {
            foreach ($tg in $resConc.Tags) { if (-not $matchedTags.Contains($tg)) { $matchedTags.Add($tg) } }
        }
        if (-not $matchedTags.Contains('양보절 보정')) { $matchedTags.Add('양보절 보정') }
    }
    else {
        $resAll = Score-HeadlineText -Text $lower -IsInverseSubject $isInverseSubject
        $score = $resAll.Score
        foreach ($tg in $resAll.Tags) { if (-not $matchedTags.Contains($tg)) { $matchedTags.Add($tg) } }
    }

    # Clamp single-article raw score to [-5, +5] so one clickbait headline cannot dominate
    if ($score -gt 5.0) { $score = 5.0 }
    if ($score -lt -5.0) { $score = -5.0 }

    # Event impact, listicle dampening, and SOX leader relevance weights
    $eventWeight = 1.0
    if ($lower -match '\b(earnings|guidance|outlook|fomc|federal\s+reserve|cpi|pce|tariff\w*|export\s+(?:ban|curb|control))\b|실적|가이던스|금리|물가|관세|수출\s*규제') {
        $eventWeight = 1.30
        if (-not $matchedTags.Contains('핵심 이벤트')) { $matchedTags.Add('핵심 이벤트') }
    }

    $qualityWeight = 1.0
    if ($lower -match '\b(?:best|top)\s+\d+\b|\bshould\s+you\s+buy\b|\bmillionaire\b|\bwhere\s+will\b|\bprediction\b|지금\s*사야|몇\s*년\s*뒤') {
        $qualityWeight = 0.35
        if (-not $matchedTags.Contains('칼럼 감쇠')) { $matchedTags.Add('칼럼 감쇠') }
    }

    $relevanceWeight = if ($lower -match '\b(nvidia|nvda|broadcom|avgo|tsmc|tsm|asml|amd|micron|mu|soxl|soxs|phlx|sox)\b|엔비디아|브로드컴|마이크론|필라델피아') { 1.15 } else { 1.0 }

    $srcWeight = Get-SourceWeight -SourceName $Article.Source
    $recWeight = Get-RecencyWeight -AgeHours $Article.AgeHours
    $combinedWeight = [Math]::Round($Article.FeedWeight * $srcWeight * $recWeight * $eventWeight * $qualityWeight * $relevanceWeight, 3)
    $weightedScore = $score * $combinedWeight

    $signal = if ($score -ge 0.8) { 'SOXL 우호' }
              elseif ($score -le -0.8) { 'SOXS 우호' }
              else { '중립' }

    $isMacroEventRisk = $lower -match '\b(fomc|cpi|pce|rate\s+decision)\b|\bnvidia\s+earnings\b|연준\s*금리|물가\s*지표|엔비디아\s*실적'

    return [PSCustomObject]@{
        FeedId           = $Article.FeedId
        FeedLabel        = $Article.FeedLabel
        Title            = $Article.Title
        Source           = $Article.Source
        Link             = $Article.Link
        PublishedAt      = $Article.PublishedAt
        AgeHours         = $Article.AgeHours
        RawScore         = [Math]::Round($score, 2)
        Weight           = $combinedWeight
        WeightedScore    = [Math]::Round($weightedScore, 3)
        Signal           = $signal
        IsMacroEventRisk = $isMacroEventRisk
        Tags             = $matchedTags.ToArray()
    }
}

function Get-Rsi14 {
    param([double[]]$Closes)
    if (-not $Closes -or $Closes.Count -lt 15) { return 50.0 }
    $period = 14
    $gainSum = 0.0
    $lossSum = 0.0
    for ($i = 1; $i -le $period; $i++) {
        $diff = $Closes[$i] - $Closes[$i - 1]
        if ($diff -gt 0) { $gainSum += $diff }
        else { $lossSum += [Math]::Abs($diff) }
    }
    $avgGain = $gainSum / $period
    $avgLoss = $lossSum / $period
    for ($i = $period + 1; $i -lt $Closes.Count; $i++) {
        $diff = $Closes[$i] - $Closes[$i - 1]
        $g = if ($diff -gt 0) { $diff } else { 0.0 }
        $l = if ($diff -lt 0) { [Math]::Abs($diff) } else { 0.0 }
        $avgGain = (($avgGain * ($period - 1)) + $g) / $period
        $avgLoss = (($avgLoss * ($period - 1)) + $l) / $period
    }
    if ($avgLoss -le 0.000001) { return 100.0 }
    $rs = $avgGain / $avgLoss
    return [Math]::Round(100.0 - (100.0 / (1.0 + $rs)), 1)
}

function Get-MarketSnapshot {
    param(
        [Parameter(Mandatory = $true)][object[]]$Tickers,
        [switch]$IncludeDailyHistory
    )

    [System.Net.ServicePointManager]::DefaultConnectionLimit = 12
    $headers = @{ 'User-Agent' = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)' }
    $etTz = $null
    try { $etTz = [System.TimeZoneInfo]::FindSystemTimeZoneById('Eastern Standard Time') } catch { $etTz = $null }
    $results = New-Object 'System.Collections.Generic.List[object]'

    foreach ($t in $Tickers) {
        $sym = [string]$t.symbol
        $encodedSym = [Uri]::EscapeDataString($sym)
        $url = "https://query1.finance.yahoo.com/v8/finance/chart/${encodedSym}?range=3mo&interval=1d"
        $roleVal = if ($t.PSObject.Properties['role']) { [string]$t.role } else { '' }
        $sectorVal = if ($t.PSObject.Properties['sector']) { [string]$t.sector } else { '' }
        $weightVal = if ($t.PSObject.Properties['weight']) { [double]$t.weight } else { 0.0 }
        try {
            $json = Invoke-RestMethod -Uri $url -Headers $headers -TimeoutSec 12
            $res = $json.chart.result[0]
            $meta = $res.meta
            $rawTimestamps = if ($res.PSObject.Properties['timestamp'] -and $null -ne $res.timestamp) { @($res.timestamp) } else { @() }
            $quoteObj = $null
            if ($res.PSObject.Properties['indicators'] -and $res.indicators.PSObject.Properties['quote'] -and $null -ne $res.indicators.quote) {
                $quoteArr = @($res.indicators.quote)
                if ($quoteArr.Count -gt 0) { $quoteObj = $quoteArr[0] }
            }
            $rawCloses = if ($quoteObj -and $quoteObj.PSObject.Properties['close'] -and $null -ne $quoteObj.close) {
                @($quoteObj.close)
            } else { @() }
            $rawVolumes = if ($quoteObj -and $quoteObj.PSObject.Properties['volume'] -and $null -ne $quoteObj.volume) {
                @($quoteObj.volume)
            } else { @() }

            $closes = New-Object 'System.Collections.Generic.List[double]'
            $dailyHistory = New-Object 'System.Collections.Generic.List[object]'
            for ($idx = 0; $idx -lt $rawCloses.Count; $idx++) {
                $c = $rawCloses[$idx]
                if ($null -ne $c) {
                    $cVal = [double]$c
                    $closes.Add($cVal)
                    if ($IncludeDailyHistory -and $idx -lt $rawTimestamps.Count -and $null -ne $rawTimestamps[$idx]) {
                        $utcDt = [DateTimeOffset]::FromUnixTimeSeconds([int64]$rawTimestamps[$idx])
                        $etDt = if ($etTz) { [System.TimeZoneInfo]::ConvertTime($utcDt, $etTz) } else { $utcDt.ToOffset([TimeSpan]::FromHours(-5)) }
                        $dailyHistory.Add([PSCustomObject]@{
                            DateEt = $etDt.ToString('yyyy-MM-dd')
                            Close  = [Math]::Round($cVal, 4)
                        })
                    }
                }
            }

            $volumes = New-Object 'System.Collections.Generic.List[double]'
            foreach ($v in $rawVolumes) {
                if ($null -ne $v -and [double]$v -gt 0) { $volumes.Add([double]$v) }
            }

            $price = if ($meta.PSObject.Properties['regularMarketPrice'] -and $null -ne $meta.regularMarketPrice) { [double]$meta.regularMarketPrice }
                     elseif ($closes.Count -gt 0) { $closes[$closes.Count - 1] }
                     else { 0.0 }

            $prevClose = if ($closes.Count -ge 2) { $closes[$closes.Count - 2] }
                         elseif ($meta.PSObject.Properties['chartPreviousClose'] -and $null -ne $meta.chartPreviousClose) { [double]$meta.chartPreviousClose }
                         else { $price }

            $fiveDayBase = if ($closes.Count -ge 5) { $closes[$closes.Count - 5] }
                           elseif ($closes.Count -ge 1) { $closes[0] }
                           else { $prevClose }

            $chg1d = if ($prevClose -gt 0) { (($price - $prevClose) / $prevClose) * 100.0 } else { 0.0 }
            $chg5d = if ($fiveDayBase -gt 0) { (($price - $fiveDayBase) / $fiveDayBase) * 100.0 } else { 0.0 }

            # Technicals: SMA20, SMA50, RSI14, VolumeRatio
            $sma20 = $price
            $distMa20 = 0.0
            if ($closes.Count -ge 20) {
                $last20 = @($closes.ToArray() | Select-Object -Last 20)
                $sma20 = ($last20 | Measure-Object -Average).Average
                if ($sma20 -gt 0) { $distMa20 = (($price - $sma20) / $sma20) * 100.0 }
            }
            $sma50 = $sma20
            $distMa50 = $distMa20
            if ($closes.Count -ge 50) {
                $last50 = @($closes.ToArray() | Select-Object -Last 50)
                $sma50 = ($last50 | Measure-Object -Average).Average
                if ($sma50 -gt 0) { $distMa50 = (($price - $sma50) / $sma50) * 100.0 }
            }
            $high3m = $price
            $drawdown3m = 0.0
            if ($closes.Count -ge 1) {
                $maxClose = ($closes.ToArray() | Measure-Object -Maximum).Maximum
                $high3m = [Math]::Max($price, [double]$maxClose)
                if ($high3m -gt 0) { $drawdown3m = (($price - $high3m) / $high3m) * 100.0 }
            }
            $rsi14 = Get-Rsi14 -Closes ($closes.ToArray())

            $volume = if ($meta.PSObject.Properties['regularMarketVolume'] -and $null -ne $meta.regularMarketVolume) { [int64]$meta.regularMarketVolume } else { [int64]0 }
            $volRatio = 1.0
            if ($volumes.Count -ge 10) {
                $volBaseArr = @($volumes.ToArray() | Select-Object -Last 21)
                $latestVol = if ($volume -gt 0) { [double]$volume } else { $volBaseArr[$volBaseArr.Count - 1] }
                $histCount = [Math]::Max(1, $volBaseArr.Count - 1)
                $avgVol = (@($volBaseArr | Select-Object -First $histCount) | Measure-Object -Average).Average
                if ($avgVol -gt 0) {
                    $volRatio = [Math]::Round($latestVol / $avgVol, 2)
                }
            }

            $dayHigh = if ($meta.PSObject.Properties['regularMarketDayHigh'] -and $null -ne $meta.regularMarketDayHigh) { [Math]::Round([double]$meta.regularMarketDayHigh, 2) } else { 0.0 }
            $dayLow = if ($meta.PSObject.Properties['regularMarketDayLow'] -and $null -ne $meta.regularMarketDayLow) { [Math]::Round([double]$meta.regularMarketDayLow, 2) } else { 0.0 }

            # Average daily absolute return over last 10 closes to measure chop/volatility
            $recentCloses = @($closes.ToArray() | Select-Object -Last 10)
            $dailyAbsMoves = New-Object 'System.Collections.Generic.List[double]'
            for ($i = 1; $i -lt $recentCloses.Count; $i++) {
                if ($recentCloses[$i - 1] -gt 0) {
                    $dailyAbsMoves.Add([Math]::Abs(($recentCloses[$i] - $recentCloses[$i - 1]) / $recentCloses[$i - 1]) * 100.0)
                }
            }
            $avgDailyMove = 0.0
            if ($dailyAbsMoves.Count -gt 0) {
                $avgDailyMove = ($dailyAbsMoves | Measure-Object -Average).Average
            }

            $results.Add([PSCustomObject]@{
                Symbol       = $sym
                Name         = [string]$t.name
                Role         = $roleVal
                Sector       = $sectorVal
                Weight       = $weightVal
                Price        = [Math]::Round($price, 2)
                PrevClose    = [Math]::Round($prevClose, 2)
                DayHigh      = $dayHigh
                DayLow       = $dayLow
                Volume       = $volume
                VolumeRatio  = $volRatio
                Sma20        = [Math]::Round($sma20, 2)
                Sma50        = [Math]::Round($sma50, 2)
                DistMa20Pct  = [Math]::Round($distMa20, 2)
                DistMa50Pct  = [Math]::Round($distMa50, 2)
                Drawdown3mPct = [Math]::Round($drawdown3m, 2)
                Rsi14        = $rsi14
                Change1dPct  = [Math]::Round($chg1d, 2)
                Change5dPct  = [Math]::Round($chg5d, 2)
                AvgDailyMove = [Math]::Round($avgDailyMove, 2)
                DailyHistory = $dailyHistory.ToArray()
                Ok           = $true
                Error        = ''
            })
        }
        catch {
            $results.Add([PSCustomObject]@{
                Symbol       = $sym
                Name         = [string]$t.name
                Role         = $roleVal
                Sector       = $sectorVal
                Weight       = $weightVal
                Price        = 0.0
                PrevClose    = 0.0
                DayHigh      = 0.0
                DayLow       = 0.0
                Volume       = [int64]0
                VolumeRatio  = 1.0
                Sma20        = 0.0
                Sma50        = 0.0
                DistMa20Pct  = 0.0
                DistMa50Pct  = 0.0
                Drawdown3mPct = 0.0
                Rsi14        = 50.0
                Change1dPct  = 0.0
                Change5dPct  = 0.0
                AvgDailyMove = 0.0
                DailyHistory = @()
                Ok           = $false
                Error        = $_.Exception.Message
            })
        }
    }
    return $results.ToArray()
}

function Get-ExtendedHoursSnapshot {
    param([string[]]$Symbols = @('SOXL', 'SOXS', 'NVDA'))

    $headers = @{ 'User-Agent' = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)' }
    $results = New-Object 'System.Collections.Generic.List[object]'
    foreach ($sym in $Symbols) {
        $enc = [Uri]::EscapeDataString($sym)
        $url = "https://query1.finance.yahoo.com/v8/finance/chart/${enc}?range=1d&interval=15m&includePrePost=true"
        try {
            $json = Invoke-RestMethod -Uri $url -Headers $headers -TimeoutSec 8
            $res = $json.chart.result[0]
            $meta = $res.meta
            $regPrice = if ($meta.PSObject.Properties['regularMarketPrice'] -and $null -ne $meta.regularMarketPrice) { [double]$meta.regularMarketPrice } else { 0.0 }
            $quoteObj = $null
            if ($res.PSObject.Properties['indicators'] -and $res.indicators.PSObject.Properties['quote'] -and $null -ne $res.indicators.quote) {
                $quoteArr = @($res.indicators.quote)
                if ($quoteArr.Count -gt 0) { $quoteObj = $quoteArr[0] }
            }
            $rawCloses = if ($quoteObj -and $quoteObj.PSObject.Properties['close'] -and $null -ne $quoteObj.close) { @($quoteObj.close) } else { @() }
            $last15m = $regPrice
            for ($i = $rawCloses.Count - 1; $i -ge 0; $i--) {
                if ($null -ne $rawCloses[$i]) {
                    $last15m = [double]$rawCloses[$i]
                    break
                }
            }
            $extPct = if ($regPrice -gt 0) { (($last15m - $regPrice) / $regPrice) * 100.0 } else { 0.0 }
            $results.Add([PSCustomObject]@{
                Symbol          = $sym
                RegularPrice    = [Math]::Round($regPrice, 2)
                ExtPrice        = [Math]::Round($last15m, 2)
                ExtVsRegularPct = [Math]::Round($extPct, 2)
                Ok              = ($regPrice -gt 0)
            })
        }
        catch {
            $results.Add([PSCustomObject]@{
                Symbol          = $sym
                RegularPrice    = 0.0
                ExtPrice        = 0.0
                ExtVsRegularPct = 0.0
                Ok              = $false
            })
        }
    }
    return $results.ToArray()
}

function Get-MarketSessionProfile {
    param(
        [DateTimeOffset]$NowUtc = [DateTimeOffset]::UtcNow,
        $BaseWeights = $null
    )

    $etDt = $NowUtc.ToOffset([TimeSpan]::FromHours(-5))
    try {
        $etTz = [System.TimeZoneInfo]::FindSystemTimeZoneById('Eastern Standard Time')
        $etDt = [System.TimeZoneInfo]::ConvertTime($NowUtc, $etTz)
    } catch {}

    $isWeekday = ($etDt.DayOfWeek -ne [DayOfWeek]::Saturday) -and ($etDt.DayOfWeek -ne [DayOfWeek]::Sunday)
    $mins = ($etDt.Hour * 60) + $etDt.Minute

    if ($isWeekday -and $mins -ge 570 -and $mins -lt 960) {
        return [PSCustomObject]@{
            Code    = 'REGULAR'
            Label   = '미국 정규장 진행 중'
            EtTime  = $etDt.ToString('yyyy-MM-dd HH:mm') + ' ET'
            Weights = [PSCustomObject]@{ news = 0.30; momentum = 0.30; breadth = 0.20; leading = 0.10; macro = 0.10 }
        }
    }
    elseif ($isWeekday -and $mins -ge 240 -and $mins -lt 570) {
        return [PSCustomObject]@{
            Code    = 'PRE_MARKET'
            Label   = '미국 프리마켓 (개장 준비)'
            EtTime  = $etDt.ToString('yyyy-MM-dd HH:mm') + ' ET'
            Weights = [PSCustomObject]@{ news = 0.35; momentum = 0.20; breadth = 0.10; leading = 0.25; macro = 0.10 }
        }
    }
    else {
        return [PSCustomObject]@{
            Code    = 'POST_MARKET_ASIA'
            Label   = '미국 장 마감 후 · 아시아/시간외 구간'
            EtTime  = $etDt.ToString('yyyy-MM-dd HH:mm') + ' ET'
            Weights = [PSCustomObject]@{ news = 0.35; momentum = 0.20; breadth = 0.15; leading = 0.20; macro = 0.10 }
        }
    }
}

function Get-Sox30Summary {
    param([AllowEmptyCollection()][object[]]$Sox30 = @())

    $all = @($Sox30)
    $valid = @($all | Where-Object { $_.Ok })
    $advancers = @($valid | Where-Object { $_.Change1dPct -gt 0 })
    $decliners = @($valid | Where-Object { $_.Change1dPct -lt 0 })
    $flat = @($valid | Where-Object { $_.Change1dPct -eq 0 })
    $advancers5d = @($valid | Where-Object { $_.Change5dPct -gt 0 })
    $decliners5d = @($valid | Where-Object { $_.Change5dPct -lt 0 })

    $avg1d = 0.0
    $avg5d = 0.0
    $weighted1d = 0.0
    $wSum = 0.0
    if ($valid.Count -gt 0) {
        $avg1d = ($valid | Measure-Object -Property Change1dPct -Average).Average
        $avg5d = ($valid | Measure-Object -Property Change5dPct -Average).Average
        foreach ($item in $valid) {
            $w = if ($item.Weight -gt 0) { [double]$item.Weight } else { 1.0 / $valid.Count }
            $weighted1d += ([double]$item.Change1dPct * $w)
            $wSum += $w
        }
        if ($wSum -gt 0) { $weighted1d = $weighted1d / $wSum }
    }

    # Big 5 (NVDA, AVGO, TSM, AMD, MU) vs remaining 25 divergence check
    $big5Syms = @('NVDA', 'AVGO', 'TSM', 'AMD', 'MU')
    $big5Valid = @($valid | Where-Object { $big5Syms -contains $_.Symbol })
    $restValid = @($valid | Where-Object { $big5Syms -notcontains $_.Symbol })
    $big5Avg = if ($big5Valid.Count -gt 0) { [Math]::Round(($big5Valid | Measure-Object -Property Change1dPct -Average).Average, 2) } else { 0.0 }
    $restAvg = if ($restValid.Count -gt 0) { [Math]::Round(($restValid | Measure-Object -Property Change1dPct -Average).Average, 2) } else { 0.0 }
    $divergenceWarning = $false
    $divergenceNote = ''
    if ($big5Valid.Count -ge 3 -and $restValid.Count -ge 5) {
        $gap = [Math]::Abs($big5Avg - $restAvg)
        if ((($big5Avg -gt 0.2 -and $restAvg -lt -0.2) -or ($big5Avg -lt -0.2 -and $restAvg -gt 0.2)) -and $gap -ge 1.5) {
            $divergenceWarning = $true
            $divergenceNote = "빅5 평균(${big5Avg}%) vs 나머지 25개(${restAvg}%) 방향 괴리 (차이 $([Math]::Round($gap, 2))%p)"
        }
    }

    $topGainers = @($valid | Sort-Object -Property Change1dPct -Descending | Select-Object -First 3)
    $topLosers = @($valid | Sort-Object -Property Change1dPct | Select-Object -First 3)

    $sectorMap = New-Object 'System.Collections.Specialized.OrderedDictionary'
    foreach ($item in $all) {
        $secName = if (-not [string]::IsNullOrWhiteSpace($item.Sector)) { [string]$item.Sector } else { '기타' }
        if (-not $sectorMap.Contains($secName)) {
            $sectorMap[$secName] = New-Object 'System.Collections.Generic.List[object]'
        }
        $sectorMap[$secName].Add($item)
    }

    $sectorSummary = New-Object 'System.Collections.Generic.List[object]'
    foreach ($secKey in $sectorMap.Keys) {
        $secAll = @($sectorMap[$secKey].ToArray())
        $secValid = @($secAll | Where-Object { $_.Ok })
        $secAdv = @($secValid | Where-Object { $_.Change1dPct -gt 0 }).Count
        $secDec = @($secValid | Where-Object { $_.Change1dPct -lt 0 }).Count
        $secAvg1d = if ($secValid.Count -gt 0) { [Math]::Round(($secValid | Measure-Object -Property Change1dPct -Average).Average, 2) } else { 0.0 }
        $secAvg5d = if ($secValid.Count -gt 0) { [Math]::Round(($secValid | Measure-Object -Property Change5dPct -Average).Average, 2) } else { 0.0 }
        $sectorSummary.Add([PSCustomObject]@{
            Sector     = $secKey
            TotalCount = $secAll.Count
            ValidCount = $secValid.Count
            Advancers  = $secAdv
            Decliners  = $secDec
            Avg1dPct   = $secAvg1d
            Avg5dPct   = $secAvg5d
        })
    }

    return [PSCustomObject]@{
        Total             = $all.Count
        ValidCount        = $valid.Count
        FailedCount       = $all.Count - $valid.Count
        Advancers         = $advancers.Count
        Decliners         = $decliners.Count
        Flat              = $flat.Count
        Advancers5d       = $advancers5d.Count
        Decliners5d       = $decliners5d.Count
        Avg1dPct          = [Math]::Round($avg1d, 2)
        WeightedAvg1dPct  = [Math]::Round($weighted1d, 2)
        Avg5dPct          = [Math]::Round($avg5d, 2)
        Big5Avg1dPct      = $big5Avg
        Rest25Avg1dPct    = $restAvg
        DivergenceWarning = $divergenceWarning
        DivergenceNote    = $divergenceNote
        TopGainers        = $topGainers
        TopLosers         = $topLosers
        SectorSummary     = @($sectorSummary.ToArray() | Sort-Object -Property Avg1dPct -Descending)
    }
}

function Update-HistoryWithVerification {
    param(
        [AllowEmptyCollection()][object[]]$History = @(),
        [AllowEmptyCollection()][object[]]$SoxlDaily = @(),
        [AllowEmptyCollection()][object[]]$SoxsDaily = @()
    )

    $etTz = $null
    try { $etTz = [System.TimeZoneInfo]::FindSystemTimeZoneById('Eastern Standard Time') } catch { $etTz = $null }

    $gradedCount = 0
    $hitCount = 0
    $missCount = 0
    $retSum = 0.0
    $compStats = @{
        news     = @{ Hits = 0; Total = 0 }
        momentum = @{ Hits = 0; Total = 0 }
        breadth  = @{ Hits = 0; Total = 0 }
        leading  = @{ Hits = 0; Total = 0 }
        macro    = @{ Hits = 0; Total = 0 }
    }

    $updatedList = New-Object 'System.Collections.Generic.List[object]'
    foreach ($item in $History) {
        if ($null -eq $item) { continue }
        $evalStatus = if ($item.PSObject.Properties['evalStatus'] -and $item.evalStatus) { [string]$item.evalStatus } else { 'PENDING' }
        $evalRet = if ($item.PSObject.Properties['evalReturnPct'] -and $null -ne $item.evalReturnPct) { [double]$item.evalReturnPct } else { 0.0 }
        $evalTargetDate = if ($item.PSObject.Properties['evalTargetDate'] -and $item.evalTargetDate) { [string]$item.evalTargetDate } else { '' }
        $soxlNextRet = if ($item.PSObject.Properties['soxlNextReturnPct'] -and $null -ne $item.soxlNextReturnPct) { [double]$item.soxlNextReturnPct } else { $null }

        if (($item.verdictCode -eq 'SOXL' -or $item.verdictCode -eq 'SOXS') -and $SoxlDaily.Count -ge 2 -and $SoxsDaily.Count -ge 2) {
            try {
                $dto = [DateTimeOffset]::Parse([string]$item.timestamp, [System.Globalization.CultureInfo]::InvariantCulture)
                $etEntry = if ($etTz) { [System.TimeZoneInfo]::ConvertTime($dto, $etTz) } else { $dto.ToOffset([TimeSpan]::FromHours(-5)) }
                $entryDateEt = $etEntry.ToString('yyyy-MM-dd')

                $baseIdx = -1
                for ($i = 0; $i -lt $SoxlDaily.Count; $i++) {
                    if ($SoxlDaily[$i].DateEt -le $entryDateEt) { $baseIdx = $i }
                }
                if ($baseIdx -ge 0 -and ($baseIdx + 1) -lt $SoxlDaily.Count -and ($baseIdx + 1) -lt $SoxsDaily.Count) {
                    $soxlBase = [double]$SoxlDaily[$baseIdx].Close
                    $soxlNext = [double]$SoxlDaily[$baseIdx + 1].Close
                    $soxsBase = [double]$SoxsDaily[$baseIdx].Close
                    $soxsNext = [double]$SoxsDaily[$baseIdx + 1].Close
                    if ($soxlBase -gt 0 -and $soxsBase -gt 0) {
                        $soxlPct = (($soxlNext - $soxlBase) / $soxlBase) * 100.0
                        $soxsPct = (($soxsNext - $soxsBase) / $soxsBase) * 100.0
                        $soxlNextRet = [Math]::Round($soxlPct, 2)
                        $evalRet = if ($item.verdictCode -eq 'SOXL') { [Math]::Round($soxlPct, 2) } else { [Math]::Round($soxsPct, 2) }
                        $evalTargetDate = [string]$SoxlDaily[$baseIdx + 1].DateEt
                        $evalStatus = if ($evalRet -gt 0) { 'HIT' } elseif ($evalRet -lt 0) { 'MISS' } else { 'FLAT' }
                    }
                }
            } catch {}
        }

        if ($evalStatus -eq 'HIT' -or $evalStatus -eq 'MISS') {
            $gradedCount++
            $retSum += $evalRet
            if ($evalStatus -eq 'HIT') { $hitCount++ } else { $missCount++ }

            if ($null -ne $soxlNextRet -and $soxlNextRet -ne 0) {
                $pairs = @(
                    @{ Key = 'news'; Prop = 'newsScore' }
                    @{ Key = 'momentum'; Prop = 'momentumScore' }
                    @{ Key = 'breadth'; Prop = 'breadthScore' }
                    @{ Key = 'leading'; Prop = 'leadingScore' }
                    @{ Key = 'macro'; Prop = 'macroScore' }
                )
                foreach ($pr in $pairs) {
                    if ($item.PSObject.Properties[$pr.Prop] -and $null -ne $item.$($pr.Prop)) {
                        $scVal = [double]$item.$($pr.Prop)
                        if ([Math]::Abs($scVal) -ge 5.0) {
                            $compStats[$pr.Key].Total++
                            if (($scVal -gt 0 -and $soxlNextRet -gt 0) -or ($scVal -lt 0 -and $soxlNextRet -lt 0)) {
                                $compStats[$pr.Key].Hits++
                            }
                        }
                    }
                }
            }
        }

        $cloned = [PSCustomObject]@{
            timestamp         = $item.timestamp
            dateKst           = $item.dateKst
            verdictCode       = $item.verdictCode
            preferredEtf      = $item.preferredEtf
            finalScore        = $item.finalScore
            newsScore         = $item.newsScore
            momentumScore     = $item.momentumScore
            breadthScore      = if ($item.PSObject.Properties['breadthScore']) { $item.breadthScore } else { '-' }
            leadingScore      = if ($item.PSObject.Properties['leadingScore']) { $item.leadingScore } else { '-' }
            macroScore        = $item.macroScore
            soxlPrice         = $item.soxlPrice
            soxsPrice         = $item.soxsPrice
            soxPrice          = $item.soxPrice
            evalStatus        = $evalStatus
            evalReturnPct     = $evalRet
            evalTargetDate    = $evalTargetDate
            soxlNextReturnPct = $soxlNextRet
        }
        $updatedList.Add($cloned)
    }

    $hitRate = if ($gradedCount -gt 0) { [Math]::Round(($hitCount / [double]$gradedCount) * 100.0, 1) } else { $null }
    $avgRet = if ($gradedCount -gt 0) { [Math]::Round($retSum / [double]$gradedCount, 2) } else { $null }

    return [PSCustomObject]@{
        UpdatedHistory = $updatedList.ToArray()
        Summary        = [PSCustomObject]@{
            GradedCount    = $gradedCount
            HitCount       = $hitCount
            MissCount      = $missCount
            HitRatePct     = $hitRate
            AvgReturnPct   = $avgRet
            ComponentStats = $compStats
        }
    }
}

function Get-TradeActionPlan {
    param(
        [Parameter(Mandatory = $true)][string]$VerdictCode,
        [double]$FinalScore,
        $SoxlTicker = $null,
        $SoxsTicker = $null,
        [bool]$HighVolatilityWarning = $false
    )

    $target = if ($VerdictCode -eq 'SOXS') { $SoxsTicker } else { $SoxlTicker }
    $targetSym = if ($VerdictCode -eq 'SOXS') { 'SOXS' } elseif ($VerdictCode -eq 'SOXL') { 'SOXL' } else { '현금(관망)' }

    if ($VerdictCode -eq 'NEUTRAL' -or $null -eq $target -or -not $target.Ok -or $target.Price -le 0) {
        return [PSCustomObject]@{
            ActionLabel = '현금 보유 · 관망'
            TargetSym   = $targetSym
            CurrentPrice = if ($target -and $target.Ok) { $target.Price } else { 0.0 }
            EntryLow    = 0.0
            EntryHigh   = 0.0
            TargetPrice = 0.0
            StopPrice   = 0.0
            HoldGuide   = '방향성이 혼조세이므로 본장 개장 후 추세 확정 전까지 현금 보유 또는 소액 관망을 권장합니다.'
        }
    }

    $p = [double]$target.Price
    $vol = if ($target.AvgDailyMove -gt 0) { [Math]::Max(2.0, [Math]::Min(18.0, [double]$target.AvgDailyMove)) / 100.0 } else { 0.06 }
    $strength = if ([Math]::Abs($FinalScore) -ge 45) { '적극 단기 대응' } else { '소액 분할 대응' }

    $entryLow = [Math]::Round($p * (1.0 - (0.35 * $vol)), 2)
    $entryHigh = [Math]::Round($p, 2)
    $targetPrice = [Math]::Round($p * (1.0 + (0.70 * $vol)), 2)
    $stopPrice = [Math]::Round($p * (1.0 - (0.85 * $vol)), 2)

    $holdGuide = if ($HighVolatilityWarning) {
        "고변동성 구간이므로 오버나잇(장기 보유)보다 당일 목표가 도달 시 분할 익절·손절가 준수를 권장합니다."
    } else {
        "추세가 유지되는 동안 보유하되, 손절 기준가 이탈 시 비중 축소를 권장합니다."
    }

    return [PSCustomObject]@{
        ActionLabel  = "$targetSym 매수·보유 ($strength)"
        TargetSym    = $targetSym
        CurrentPrice = [Math]::Round($p, 2)
        EntryLow     = $entryLow
        EntryHigh    = $entryHigh
        TargetPrice  = $targetPrice
        StopPrice    = $stopPrice
        HoldGuide    = $holdGuide
    }
}

function Get-ExpectedReturnForecast {
    param(
        [double]$FinalScore,
        $SoxIndexTicker = $null,
        $SoxlTicker = $null,
        $SoxsTicker = $null
    )

    $soxVol = if ($SoxIndexTicker -and $SoxIndexTicker.Ok -and $SoxIndexTicker.AvgDailyMove -gt 0) {
        [Math]::Max(0.8, [Math]::Min(8.0, [double]$SoxIndexTicker.AvgDailyMove))
    } else { 1.8 }

    $soxlVol = if ($SoxlTicker -and $SoxlTicker.Ok -and $SoxlTicker.AvgDailyMove -gt 0) {
        [Math]::Max(2.4, [Math]::Min(24.0, [double]$SoxlTicker.AvgDailyMove))
    } else { $soxVol * 3.0 }

    $soxsVol = if ($SoxsTicker -and $SoxsTicker.Ok -and $SoxsTicker.AvgDailyMove -gt 0) {
        [Math]::Max(2.4, [Math]::Min(24.0, [double]$SoxsTicker.AvgDailyMove))
    } else { $soxlVol }

    $dirRatio = $FinalScore / 100.0
    $soxCenter = [Math]::Round($dirRatio * $soxVol * 0.85, 2)
    $soxLow = [Math]::Round($soxCenter - (0.65 * $soxVol), 2)
    $soxHigh = [Math]::Round($soxCenter + (0.65 * $soxVol), 2)

    $soxlCenter = [Math]::Round($dirRatio * $soxlVol * 0.85, 2)
    $soxlLow = [Math]::Round($soxlCenter - (0.65 * $soxlVol), 2)
    $soxlHigh = [Math]::Round($soxlCenter + (0.65 * $soxlVol), 2)

    $soxsCenter = [Math]::Round(-$dirRatio * $soxsVol * 0.85, 2)
    $soxsLow = [Math]::Round($soxsCenter - (0.65 * $soxsVol), 2)
    $soxsHigh = [Math]::Round($soxsCenter + (0.65 * $soxsVol), 2)

    return [PSCustomObject]@{
        Sox  = [PSCustomObject]@{ Center = $soxCenter; Low = $soxLow; High = $soxHigh }
        Soxl = [PSCustomObject]@{ Center = $soxlCenter; Low = $soxlLow; High = $soxlHigh }
        Soxs = [PSCustomObject]@{ Center = $soxsCenter; Low = $soxsLow; High = $soxsHigh }
    }
}

function Invoke-GeminiNewsEnhancement {
    param([AllowEmptyCollection()][object[]]$ScoredNews = @())

    $apiKey = $env:GEMINI_API_KEY
    if ([string]::IsNullOrWhiteSpace($apiKey)) {
        return [PSCustomObject]@{ Enabled = $false; Status = '미설정 (GEMINI_API_KEY 없음 - 로컬 규칙 엔진 단독 동작)'; Summary = '' }
    }
    if (-not $ScoredNews -or $ScoredNews.Count -eq 0) {
        return [PSCustomObject]@{ Enabled = $true; Status = '기사 없음'; Summary = '' }
    }

    $topHeadlines = @($ScoredNews | Sort-Object -Property AgeHours | Select-Object -First 15 | ForEach-Object { "- [$($_.Source)] $($_.Title)" }) -join "`n"
    $prompt = "다음은 오늘의 반도체/거시경제 뉴스 헤드라인입니다. SOXL(반도체 3배 불) vs SOXS(반도체 3배 인버스) 관점에서 핵심 시장 분위기와 리스크를 한국어 3줄로 간결하게 요약해 주세요.`n`n$topHeadlines"

    try {
        $uri = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=$apiKey"
        $body = @{ contents = @(@{ parts = @(@{ text = $prompt }) }) } | ConvertTo-Json -Depth 5
        $resp = Invoke-RestMethod -Uri $uri -Method Post -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($body)) -TimeoutSec 15
        $aiText = $resp.candidates[0].content.parts[0].text
        return [PSCustomObject]@{ Enabled = $true; Status = 'Gemini AI 요약 완료'; Summary = [string]$aiText }
    }
    catch {
        return [PSCustomObject]@{ Enabled = $true; Status = "호출 실패 ($($_.Exception.Message))"; Summary = '' }
    }
}

function Send-TelegramAlert {
    param(
        [Parameter(Mandatory = $true)]$Analysis,
        [double]$ThresholdScore = 40.0
    )

    $token = $env:TELEGRAM_BOT_TOKEN
    $chatId = $env:TELEGRAM_CHAT_ID
    if ([string]::IsNullOrWhiteSpace($token) -or [string]::IsNullOrWhiteSpace($chatId)) {
        return [PSCustomObject]@{ Sent = $false; Status = '미설정 (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID 없음)' }
    }
    if ([Math]::Abs($Analysis.FinalScore) -lt $ThresholdScore) {
        return [PSCustomObject]@{ Sent = $false; Status = "점수 임계치($ThresholdScore) 미달로 알림 생략" }
    }

    $msg = "📊 SOXL vs SOXS 오늘의 판정: $($Analysis.VerdictLabel)`n" +
           "종합점수: $($Analysis.FinalScore)/100 | 예상 SOXL: $($Analysis.Forecast.Soxl.Low)%~$($Analysis.Forecast.Soxl.High)% | 예상 SOXS: $($Analysis.Forecast.Soxs.Low)%~$($Analysis.Forecast.Soxs.High)%`n" +
           "SOX30: 상승 $($Analysis.Sox30Stats.Advancers) / 하락 $($Analysis.Sox30Stats.Decliners)"
    try {
        $uri = "https://api.telegram.org/bot$token/sendMessage"
        $body = @{ chat_id = $chatId; text = $msg } | ConvertTo-Json -Depth 3
        Invoke-RestMethod -Uri $uri -Method Post -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($body)) -TimeoutSec 10 | Out-Null
        return [PSCustomObject]@{ Sent = $true; Status = '텔레그램 알림 전송 완료' }
    }
    catch {
        return [PSCustomObject]@{ Sent = $false; Status = "전송 실패 ($($_.Exception.Message))" }
    }
}

function Get-KrSemiSummary {
    param(
        [AllowEmptyCollection()][object[]]$KrSemis = @(),
        [double]$UsSoxAvg1d = 0.0
    )

    $all = @($KrSemis)
    $valid = @($all | Where-Object { $_.Ok })
    $advancers = @($valid | Where-Object { $_.Change1dPct -gt 0 })
    $decliners = @($valid | Where-Object { $_.Change1dPct -lt 0 })
    $flat = @($valid | Where-Object { $_.Change1dPct -eq 0 })

    $avg1d = 0.0
    $avg5d = 0.0
    $weighted1d = 0.0
    $wSum = 0.0
    if ($valid.Count -gt 0) {
        $avg1d = ($valid | Measure-Object -Property Change1dPct -Average).Average
        $avg5d = ($valid | Measure-Object -Property Change5dPct -Average).Average
        foreach ($item in $valid) {
            $w = if ($item.Weight -gt 0) { [double]$item.Weight } else { 1.0 / $valid.Count }
            $weighted1d += ([double]$item.Change1dPct * $w)
            $wSum += $w
        }
        if ($wSum -gt 0) { $weighted1d = $weighted1d / $wSum }
    }

    $krScore = if ($valid.Count -gt 0) { [Math]::Round(100.0 * [Math]::Tanh($weighted1d / 2.2), 1) } else { 0.0 }

    $couplingNote = '한·미 반도체 데이터 대기'
    if ($valid.Count -gt 0) {
        $gap = $weighted1d - $UsSoxAvg1d
        if ($UsSoxAvg1d -le -1.5 -and $weighted1d -ge -0.5) {
            $couplingNote = "미국 급락($([Math]::Round($UsSoxAvg1d,2))%) 대비 한국 반도체 강한 방어력 (+$([Math]::Round($gap,2))%p 선방)"
        }
        elseif ($UsSoxAvg1d -ge 1.5 -and $weighted1d -le 0.0) {
            $couplingNote = "미국 강세($([Math]::Round($UsSoxAvg1d,2))%) 대비 한국 반도체 소외/차익실현 ($([Math]::Round($gap,2))%p)"
        }
        elseif (($UsSoxAvg1d -gt 0 -and $weighted1d -gt 0) -or ($UsSoxAvg1d -lt 0 -and $weighted1d -lt 0)) {
            $couplingNote = "한·미 반도체 동조화 흐름 (한국 비중가중 $([Math]::Round($weighted1d,2))% / 미국 SOX $([Math]::Round($UsSoxAvg1d,2))%)"
        }
        else {
            $couplingNote = "한·미 반도체 혼조 (한국 비중가중 $([Math]::Round($weighted1d,2))% / 미국 SOX $([Math]::Round($UsSoxAvg1d,2))%)"
        }
    }

    return [PSCustomObject]@{
        Total            = $all.Count
        ValidCount       = $valid.Count
        Advancers        = $advancers.Count
        Decliners        = $decliners.Count
        Flat             = $flat.Count
        Avg1dPct         = [Math]::Round($avg1d, 2)
        WeightedAvg1dPct = [Math]::Round($weighted1d, 2)
        Avg5dPct         = [Math]::Round($avg5d, 2)
        KrSemiScore      = $krScore
        CouplingNote     = $couplingNote
        TopGainers       = @($valid | Sort-Object -Property Change1dPct -Descending | Select-Object -First 3)
        TopLosers        = @($valid | Sort-Object -Property Change1dPct | Select-Object -First 3)
    }
}

function Build-SoxlSoxsAnalysisResult {
    param(
        [AllowEmptyCollection()][object[]]$ScoredNews = @(),
        [AllowEmptyCollection()][object[]]$FeedStats = @(),
        [AllowEmptyCollection()][object[]]$Benchmarks = @(),
        [AllowEmptyCollection()][object[]]$Leading = @(),
        [AllowEmptyCollection()][object[]]$ExtendedHours = @(),
        [AllowEmptyCollection()][object[]]$Sox30 = @(),
        [AllowEmptyCollection()][object[]]$KrSemis = @(),
        [Parameter(Mandatory = $true)]$Config,
        $SessionProfile = $null,
        $BacktestSummary = $null,
        [DateTimeOffset]$GeneratedAtKst = ([DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(9)))
    )

    if ($null -eq $SessionProfile) {
        $SessionProfile = Get-MarketSessionProfile -NowUtc ($GeneratedAtKst.ToUniversalTime()) -BaseWeights $Config.weights
    }

    $sumWeighted = 0.0
    $sumAbsWeight = 0.0
    $bullCount = 0
    $bearCount = 0
    $neutralCount = 0
    $macroEventHeadlineCount = 0

    foreach ($n in $ScoredNews) {
        $sumWeighted += $n.WeightedScore
        if ([Math]::Abs($n.RawScore) -ge 0.2) {
            $sumAbsWeight += $n.Weight
        }
        if ($n.Signal -eq 'SOXL 우호') { $bullCount++ }
        elseif ($n.Signal -eq 'SOXS 우호') { $bearCount++ }
        else { $neutralCount++ }
        if ($n.PSObject.Properties['IsMacroEventRisk'] -and $n.IsMacroEventRisk -and $n.AgeHours -le 24) {
            $macroEventHeadlineCount++
        }
    }

    # Bounded saturation to [-100, +100]
    $normScale = [Math]::Max(12.0, $sumAbsWeight * 1.15)
    $newsScore = 0.0
    if ($sumAbsWeight -gt 0) {
        $newsScore = 100.0 * ($sumWeighted / ([Math]::Abs($sumWeighted) + $normScale))
    }
    $newsScore = [Math]::Round($newsScore, 1)

    $bySym = @{}
    foreach ($m in $Benchmarks) { $bySym[$m.Symbol] = $m }
    foreach ($m in $Leading) { if (-not $bySym.ContainsKey($m.Symbol)) { $bySym[$m.Symbol] = $m } }

    # 1. Momentum + Technicals (Index + SOX30 weighted + MA20 + Volume + RSI guard)
    $indexTicker = if ($bySym.ContainsKey('^SOX') -and $bySym['^SOX'].Ok) { $bySym['^SOX'] }
                   elseif ($bySym.ContainsKey('SOXX') -and $bySym['SOXX'].Ok) { $bySym['SOXX'] }
                   else { $null }
    $soxxTicker = if ($bySym.ContainsKey('SOXX') -and $bySym['SOXX'].Ok) { $bySym['SOXX'] } else { $null }
    $soxl = if ($bySym.ContainsKey('SOXL') -and $bySym['SOXL'].Ok) { $bySym['SOXL'] } else { $null }

    $indexReturnSignal = 0.0
    if ($indexTicker) {
        $indexReturnSignal = (0.65 * $indexTicker.Change1dPct) + (0.35 * ($indexTicker.Change5dPct / 2.5))
    }

    $sox30Valid = @($Sox30 | Where-Object { $_.Ok })
    $soxWeightSum = 0.0
    $soxReturnSignal = 0.0
    foreach ($m in $sox30Valid) {
        $w = if ($m.Weight -gt 0) { [double]$m.Weight } else { 1.0 / [Math]::Max(1, $sox30Valid.Count) }
        $sig = (0.65 * $m.Change1dPct) + (0.35 * ($m.Change5dPct / 2.5))
        $soxReturnSignal += ($sig * $w)
        $soxWeightSum += $w
    }
    if ($soxWeightSum -gt 0) { $soxReturnSignal = $soxReturnSignal / $soxWeightSum }

    $combinedChipSignal = if ($indexTicker -and $soxWeightSum -gt 0) {
        (0.45 * $indexReturnSignal) + (0.55 * $soxReturnSignal)
    }
    elseif ($indexTicker) { $indexReturnSignal }
    else { $soxReturnSignal }

    $volBoost = 1.0
    if ($soxxTicker -and $soxxTicker.PSObject.Properties['VolumeRatio'] -and $soxxTicker.VolumeRatio -ge 1.3) {
        $volBoost = [Math]::Min(1.20, 1.0 + (($soxxTicker.VolumeRatio - 1.3) * 0.2))
    }

    $ma20Signal = 0.0
    if ($indexTicker -and $indexTicker.PSObject.Properties['DistMa20Pct']) {
        $ma20Signal = 18.0 * [Math]::Tanh($indexTicker.DistMa20Pct / 5.0)
    }

    $rawMomentum = (85.0 * [Math]::Tanh(($combinedChipSignal * $volBoost) / 3.0)) + $ma20Signal

    $rsiVal = if ($indexTicker -and $indexTicker.PSObject.Properties['Rsi14']) { [double]$indexTicker.Rsi14 }
              elseif ($soxl -and $soxl.PSObject.Properties['Rsi14']) { [double]$soxl.Rsi14 }
              else { 50.0 }
    $rsiNote = '중립 구간'
    $oversoldWarning = $false
    $overboughtWarning = $false
    if ($rsiVal -lt 28.0) {
        $oversoldWarning = $true
        $rsiNote = "과매도 구간 (RSI $rsiVal - 단기 반등 주의)"
        if ($rawMomentum -lt 0) { $rawMomentum = $rawMomentum * 0.85 }
    }
    elseif ($rsiVal -gt 75.0) {
        $overboughtWarning = $true
        $rsiNote = "단기 과열 구간 (RSI $rsiVal - 차익실현 주의)"
        if ($rawMomentum -gt 0) { $rawMomentum = $rawMomentum * 0.85 }
    }
    elseif ($rsiVal -ge 55.0) { $rsiNote = "상승 탄력 (RSI $rsiVal)" }
    elseif ($rsiVal -le 45.0) { $rsiNote = "약세 흐름 (RSI $rsiVal)" }
    else { $rsiNote = "중립 (RSI $rsiVal)" }

    $momentumScore = [Math]::Round([Math]::Max(-100.0, [Math]::Min(100.0, $rawMomentum)), 1)

    # 2. SOX 30 Breadth score
    $sox30Stats = Get-Sox30Summary -Sox30 $Sox30
    $krSemiStats = Get-KrSemiSummary -KrSemis $KrSemis -UsSoxAvg1d $sox30Stats.Avg1dPct
    $breadthScore = 0.0
    if ($sox30Stats.ValidCount -gt 0) {
        $net1d = ($sox30Stats.Advancers - $sox30Stats.Decliners) / [double]$sox30Stats.ValidCount
        $net5d = ($sox30Stats.Advancers5d - $sox30Stats.Decliners5d) / [double]$sox30Stats.ValidCount
        $breadthScore = [Math]::Round(((0.70 * $net1d) + (0.30 * $net5d)) * 100.0, 1)
    }

    # 3. Leading / Extended / Relative Strength score
    $nqFut = if ($bySym.ContainsKey('NQ=F') -and $bySym['NQ=F'].Ok) { $bySym['NQ=F'] } else { $null }
    $esFut = if ($bySym.ContainsKey('ES=F') -and $bySym['ES=F'].Ok) { $bySym['ES=F'] } else { $null }
    $qqq = if ($bySym.ContainsKey('QQQ') -and $bySym['QQQ'].Ok) { $bySym['QQQ'] } else { $null }
    $secKr = if ($bySym.ContainsKey('005930.KS') -and $bySym['005930.KS'].Ok) { $bySym['005930.KS'] } else { $null }
    $hynixKr = if ($bySym.ContainsKey('000660.KS') -and $bySym['000660.KS'].Ok) { $bySym['000660.KS'] } else { $null }

    $leadingWeighted = 0.0
    $leadingWeightSum = 0.0

    if ($nqFut) { $leadingWeighted += ($nqFut.Change1dPct * 0.35); $leadingWeightSum += 0.35 }
    if ($esFut) { $leadingWeighted += ($esFut.Change1dPct * 0.15); $leadingWeightSum += 0.15 }

    # Relative strength: SOXX vs QQQ
    $relStrength1d = 0.0
    $relStrength5d = 0.0
    if ($soxxTicker -and $qqq) {
        $relStrength1d = [Math]::Round($soxxTicker.Change1dPct - $qqq.Change1dPct, 2)
        $relStrength5d = [Math]::Round($soxxTicker.Change5dPct - $qqq.Change5dPct, 2)
        $relSig = (0.65 * $relStrength1d) + (0.35 * ($relStrength5d / 2.5))
        $leadingWeighted += ($relSig * 0.25); $leadingWeightSum += 0.25
    }

    # Extended hours (SOXL & NVDA)
    $extBySym = @{}
    foreach ($ex in $ExtendedHours) { $extBySym[$ex.Symbol] = $ex }
    $extSoxl = if ($extBySym.ContainsKey('SOXL') -and $extBySym['SOXL'].Ok) { $extBySym['SOXL'] } else { $null }
    $extNvda = if ($extBySym.ContainsKey('NVDA') -and $extBySym['NVDA'].Ok) { $extBySym['NVDA'] } else { $null }
    if ($extSoxl) {
        # SOXL is 3x, divide by 3 to put on 1x scale
        $leadingWeighted += (($extSoxl.ExtVsRegularPct / 3.0) * 0.15); $leadingWeightSum += 0.15
    }
    if ($extNvda) {
        $leadingWeighted += ($extNvda.ExtVsRegularPct * 0.10); $leadingWeightSum += 0.10
    }

    # Asia KRX semiconductor leaders
    if ($secKr) { $leadingWeighted += ($secKr.Change1dPct * 0.10); $leadingWeightSum += 0.10 }
    if ($hynixKr) { $leadingWeighted += ($hynixKr.Change1dPct * 0.10); $leadingWeightSum += 0.10 }

    $leadingScore = 0.0
    if ($leadingWeightSum -gt 0) {
        $normLead = $leadingWeighted / $leadingWeightSum
        $leadingScore = [Math]::Round(100.0 * [Math]::Tanh($normLead / 2.2), 1)
    }

    # 4. Macro score: VIX, 10Y yield (^TNX), Short yield (^IRX), Dollar Index (DX-Y.NYB)
    $macroRaw = 0.0
    $vix = if ($bySym.ContainsKey('^VIX') -and $bySym['^VIX'].Ok) { $bySym['^VIX'] } else { $null }
    $tnx = if ($bySym.ContainsKey('^TNX') -and $bySym['^TNX'].Ok) { $bySym['^TNX'] } else { $null }
    $irx = if ($bySym.ContainsKey('^IRX') -and $bySym['^IRX'].Ok) { $bySym['^IRX'] } else { $null }
    $dxy = if ($bySym.ContainsKey('DX-Y.NYB') -and $bySym['DX-Y.NYB'].Ok) { $bySym['DX-Y.NYB'] } else { $null }

    if ($vix) {
        if ($vix.Price -lt 16) { $macroRaw += 25.0 }
        elseif ($vix.Price -gt 22) { $macroRaw -= [Math]::Min(55.0, ($vix.Price - 20.0) * 6.0) }
        $macroRaw -= [Math]::Max(-35.0, [Math]::Min(35.0, $vix.Change1dPct * 3.0))
    }
    if ($tnx) { $macroRaw -= [Math]::Max(-30.0, [Math]::Min(30.0, $tnx.Change1dPct * 5.0)) }
    if ($irx) { $macroRaw -= [Math]::Max(-15.0, [Math]::Min(15.0, $irx.Change1dPct * 4.0)) }
    if ($dxy) { $macroRaw -= [Math]::Max(-20.0, [Math]::Min(20.0, $dxy.Change1dPct * 12.0)) }
    $macroScore = [Math]::Round([Math]::Max(-100.0, [Math]::Min(100.0, $macroRaw)), 1)

    $weightsUsed = $SessionProfile.Weights
    $wNews = [double]$weightsUsed.news
    $wMom = [double]$weightsUsed.momentum
    $wBreadth = [double]$weightsUsed.breadth
    $wLead = [double]$weightsUsed.leading
    $wMacro = [double]$weightsUsed.macro
    $wTotal = $wNews + $wMom + $wBreadth + $wLead + $wMacro

    $rawFinal = ($newsScore * $wNews) + ($momentumScore * $wMom) + ($breadthScore * $wBreadth) + ($leadingScore * $wLead) + ($macroScore * $wMacro)
    if ($wTotal -gt 0) { $rawFinal = $rawFinal / $wTotal }
    $finalScore = [Math]::Round($rawFinal, 1)
    $finalScore = [Math]::Max(-100.0, [Math]::Min(100.0, $finalScore))

    $threshold = [double]$Config.neutralThreshold
    $verdictCode = 'NEUTRAL'
    $verdictLabel = '관망 (방향성 혼조)'
    $preferredEtf = if ($finalScore -ge 0) { 'SOXL 소폭 우위 (관망)' } else { 'SOXS 소폭 우위 (관망)' }
    $verdictSummary = '뉴스·기술적 추세·SOX 30종목 확산·선물/거시 신호가 혼재되어 3배 레버리지 방향 베팅보다 관망 또는 소액 분할 대응이 유리합니다.'

    if ($finalScore -ge $threshold) {
        $verdictCode = 'SOXL'
        $verdictLabel = 'SOXL 우세 (반도체 상승 우위)'
        $preferredEtf = 'SOXL'
        $verdictSummary = '뉴스 감성, SOX 30종목 상승 확산, 선행 선물·상대강도가 반도체 상승 방향(SOXL) 쪽으로 기울어 있습니다.'
    }
    elseif ($finalScore -le -$threshold) {
        $verdictCode = 'SOXS'
        $verdictLabel = 'SOXS 우세 (반도체 하락·헤지 우위)'
        $preferredEtf = 'SOXS'
        $verdictSummary = '악재 뉴스, SOX 30종목 하락 확산, 선행·리스크 지표가 겹쳐 인버스(SOXS) 방향이 상대적으로 우세합니다.'
    }

    # Risk & Volatility Warnings
    $highVolatilityWarning = $false
    $volReasons = New-Object 'System.Collections.Generic.List[string]'
    if ($vix -and $vix.Price -ge 20) {
        $highVolatilityWarning = $true
        $volReasons.Add("VIX $($vix.Price)로 공포·변동성 구간")
    }
    if ($soxl -and $soxl.AvgDailyMove -ge 6.0) {
        $highVolatilityWarning = $true
        $volReasons.Add("SOXL 최근 평균 일간 변동폭 $($soxl.AvgDailyMove)%")
    }
    if ($indexTicker -and $indexTicker.AvgDailyMove -ge 2.2) {
        $highVolatilityWarning = $true
        $volReasons.Add("$($indexTicker.Symbol) 일간 변동폭 $($indexTicker.AvgDailyMove)%")
    }
    if ($oversoldWarning -or $overboughtWarning) {
        $highVolatilityWarning = $true
        $volReasons.Add($rsiNote)
    }
    if ($sox30Stats.DivergenceWarning) {
        $highVolatilityWarning = $true
        $volReasons.Add($sox30Stats.DivergenceNote)
    }
    if ($macroEventHeadlineCount -ge 2) {
        $highVolatilityWarning = $true
        $volReasons.Add("주요 거시·실적 이벤트 기사 ${macroEventHeadlineCount}건 감지 (이벤트 변동성 유의)")
    }

    $soxs = if ($bySym.ContainsKey('SOXS') -and $bySym['SOXS'].Ok) { $bySym['SOXS'] } else { $null }
    $forecast = Get-ExpectedReturnForecast -FinalScore $finalScore -SoxIndexTicker $indexTicker -SoxlTicker $soxl -SoxsTicker $soxs
    $tradePlan = Get-TradeActionPlan -VerdictCode $verdictCode -FinalScore $finalScore -SoxlTicker $soxl -SoxsTicker $soxs -HighVolatilityWarning $highVolatilityWarning

    # Semiconductor Fear & Greed Index (0 = Extreme Fear, 50 = Neutral, 100 = Extreme Greed)
    $fgScore = 50.0 + ($finalScore * 0.35) + (($rsiVal - 50.0) * 0.5)
    $fgScore = [Math]::Round([Math]::Max(0.0, [Math]::Min(100.0, $fgScore)), 1)
    $fgLabel = if ($fgScore -le 20) { '극단적 공포' }
               elseif ($fgScore -le 40) { '공포' }
               elseif ($fgScore -lt 60) { '중립' }
               elseif ($fgScore -lt 80) { '탐욕' }
               else { '극단적 탐욕' }

    return [PSCustomObject]@{
        GeneratedAtKst        = $GeneratedAtKst
        SessionProfile        = $SessionProfile
        FinalScore            = $finalScore
        VerdictCode           = $verdictCode
        VerdictLabel          = $verdictLabel
        PreferredEtf          = $preferredEtf
        VerdictSummary        = $verdictSummary
        Forecast              = $forecast
        TradePlan             = $tradePlan
        SemiFearGreed         = [PSCustomObject]@{ Score = $fgScore; Label = $fgLabel }
        NewsScore             = $newsScore
        MomentumScore         = $momentumScore
        BreadthScore          = $breadthScore
        LeadingScore          = $leadingScore
        MacroScore            = $macroScore
        Weights               = $weightsUsed
        Technicals            = [PSCustomObject]@{
            IndexRsi14        = $rsiVal
            RsiNote           = $rsiNote
            IndexDistMa20Pct  = if ($indexTicker -and $indexTicker.PSObject.Properties['DistMa20Pct']) { $indexTicker.DistMa20Pct } else { 0.0 }
            IndexDistMa50Pct  = if ($indexTicker -and $indexTicker.PSObject.Properties['DistMa50Pct']) { $indexTicker.DistMa50Pct } else { 0.0 }
            SoxxVolumeRatio   = if ($soxxTicker -and $soxxTicker.PSObject.Properties['VolumeRatio']) { $soxxTicker.VolumeRatio } else { 1.0 }
            RelStrength1dPct  = $relStrength1d
            RelStrength5dPct  = $relStrength5d
            OversoldWarning   = $oversoldWarning
            OverboughtWarning = $overboughtWarning
            MacroEventCount   = $macroEventHeadlineCount
        }
        NewsCounts            = [PSCustomObject]@{
            Total   = $ScoredNews.Count
            Bullish = $bullCount
            Bearish = $bearCount
            Neutral = $neutralCount
        }
        FeedStats             = $FeedStats
        HighVolatilityWarning = $highVolatilityWarning
        VolatilityReasons     = $volReasons.ToArray()
        Market                = $Benchmarks
        Leading               = $Leading
        ExtendedHours         = $ExtendedHours
        Sox30                 = $Sox30
        Sox30Stats            = $sox30Stats
        KrSemis               = $KrSemis
        KrSemiStats           = $krSemiStats
        BacktestSummary       = $BacktestSummary
        News                  = $ScoredNews
    }
}

function Invoke-SoxlSoxsAnalysis {
    param(
        [Parameter(Mandatory = $true)]$Config,
        [AllowEmptyCollection()][object[]]$History = @()
    )

    $newsBundle = Get-GoogleNewsItems -Feeds $Config.feeds -LookbackHours ([int]$Config.lookbackHours) -MaxItemsPerFeed ([int]$Config.maxItemsPerFeed)
    $scoredNews = @($newsBundle.Items | ForEach-Object { Measure-HeadlineSentiment -Article $_ })

    $benchmarkTickers = if ($Config.PSObject.Properties['benchmarks']) {
        @($Config.benchmarks)
    } elseif ($Config.PSObject.Properties['tickers']) {
        @($Config.tickers | Where-Object { -not $_.PSObject.Properties['role'] -or $_.role -ne 'leader' })
    } else { @() }

    $leadingTickers = if ($Config.PSObject.Properties['leadingTickers']) {
        @($Config.leadingTickers)
    } else { @() }

    $sox30Tickers = if ($Config.PSObject.Properties['sox30']) {
        @($Config.sox30)
    } elseif ($Config.PSObject.Properties['tickers']) {
        @($Config.tickers | Where-Object { $_.PSObject.Properties['role'] -and $_.role -eq 'leader' })
    } else { @() }

    $krSemiTickers = if ($Config.PSObject.Properties['krSemis']) {
        @($Config.krSemis)
    } else { @() }

    $benchmarks = if ($benchmarkTickers.Count -gt 0) { Get-MarketSnapshot -Tickers $benchmarkTickers -IncludeDailyHistory } else { @() }
    $leading = if ($leadingTickers.Count -gt 0) { Get-MarketSnapshot -Tickers $leadingTickers } else { @() }
    $extendedHours = Get-ExtendedHoursSnapshot -Symbols @('SOXL', 'SOXS', 'NVDA')
    $sox30 = if ($sox30Tickers.Count -gt 0) { Get-MarketSnapshot -Tickers $sox30Tickers } else { @() }
    $krSemis = if ($krSemiTickers.Count -gt 0) { Get-MarketSnapshot -Tickers $krSemiTickers } else { @() }

    $soxlBench = @($benchmarks | Where-Object { $_.Symbol -eq 'SOXL' -and $_.Ok } | Select-Object -First 1)
    $soxsBench = @($benchmarks | Where-Object { $_.Symbol -eq 'SOXS' -and $_.Ok } | Select-Object -First 1)
    $soxlDaily = if ($soxlBench.Count -gt 0) { @($soxlBench[0].DailyHistory) } else { @() }
    $soxsDaily = if ($soxsBench.Count -gt 0) { @($soxsBench[0].DailyHistory) } else { @() }

    $verification = Update-HistoryWithVerification -History $History -SoxlDaily $soxlDaily -SoxsDaily $soxsDaily

    $result = Build-SoxlSoxsAnalysisResult `
        -ScoredNews $scoredNews `
        -FeedStats $newsBundle.FeedStats `
        -Benchmarks $benchmarks `
        -Leading $leading `
        -ExtendedHours $extendedHours `
        -Sox30 $sox30 `
        -KrSemis $krSemis `
        -BacktestSummary $verification.Summary `
        -Config $Config

    $aiSummary = Invoke-GeminiNewsEnhancement -ScoredNews $scoredNews
    $result | Add-Member -NotePropertyName 'UpdatedHistory' -NotePropertyValue $verification.UpdatedHistory
    $result | Add-Member -NotePropertyName 'AiSummary' -NotePropertyValue $aiSummary
    return $result
}
