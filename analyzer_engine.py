import concurrent.futures
import datetime
import html
import json
import math
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
CONFIG_PATH = ROOT_DIR / "config.json"
OUTPUT_DIR = ROOT_DIR / "output"
REPORT_PATH = OUTPUT_DIR / "latest-report.html"
HISTORY_PATH = OUTPUT_DIR / "history.json"

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def fetch_text(url: str, timeout: int = 12) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_json(url: str, timeout: int = 12) -> dict:
    return json.loads(fetch_text(url, timeout=timeout))


def rsi14(closes: list[float]) -> float:
    if len(closes) < 15:
        return 50.0
    gains, losses = 0.0, 0.0
    for i in range(1, 15):
        diff = closes[i] - closes[i - 1]
        if diff > 0:
            gains += diff
        else:
            losses += abs(diff)
    avg_g, avg_l = gains / 14.0, losses / 14.0
    for i in range(15, len(closes)):
        diff = closes[i] - closes[i - 1]
        g = diff if diff > 0 else 0.0
        l = abs(diff) if diff < 0 else 0.0
        avg_g = ((avg_g * 13.0) + g) / 14.0
        avg_l = ((avg_l * 13.0) + l) / 14.0
    if avg_l <= 1e-6:
        return 100.0
    return round(100.0 - (100.0 / (1.0 + (avg_g / avg_l))), 1)


def fetch_ticker(t: dict) -> dict:
    sym = t["symbol"]
    enc = urllib.parse.quote(sym, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?range=3mo&interval=1d"
    base = {
        "Symbol": sym,
        "Name": t.get("name", sym),
        "Role": t.get("role", ""),
        "Sector": t.get("sector", "기타"),
        "Weight": float(t.get("weight", 0.0)),
        "Price": 0.0,
        "PrevClose": 0.0,
        "Change1dPct": 0.0,
        "Change5dPct": 0.0,
        "DistMa20Pct": 0.0,
        "Drawdown3mPct": 0.0,
        "Rsi14": 50.0,
        "AvgDailyMove": 0.0,
        "VolumeRatio": 1.0,
        "Ok": False,
        "Error": "",
    }
    try:
        data = fetch_json(url, timeout=10)
        res = data["chart"]["result"][0]
        meta = res.get("meta", {})
        quote = (res.get("indicators", {}).get("quote") or [{}])[0]
        raw_closes = quote.get("close") or []
        closes = [float(c) for c in raw_closes if c is not None]
        raw_vols = quote.get("volume") or []
        vols = [float(v) for v in raw_vols if v is not None and v > 0]

        price = float(meta.get("regularMarketPrice") or (closes[-1] if closes else 0.0))
        prev = float(closes[-2]) if len(closes) >= 2 else float(meta.get("chartPreviousClose") or price)
        base5 = float(closes[-5]) if len(closes) >= 5 else (float(closes[0]) if closes else prev)
        c1 = ((price - prev) / prev) * 100.0 if prev > 0 else 0.0
        c5 = ((price - base5) / base5) * 100.0 if base5 > 0 else 0.0

        sma20 = sum(closes[-20:]) / 20.0 if len(closes) >= 20 else price
        dist20 = ((price - sma20) / sma20) * 100.0 if sma20 > 0 else 0.0
        max3m = max([price] + closes) if closes else price
        dd3m = ((price - max3m) / max3m) * 100.0 if max3m > 0 else 0.0

        recent = closes[-10:]
        abs_moves = [abs((recent[i] - recent[i - 1]) / recent[i - 1]) * 100.0 for i in range(1, len(recent)) if recent[i - 1] > 0]
        avg_move = sum(abs_moves) / len(abs_moves) if abs_moves else 0.0

        vol_ratio = 1.0
        if len(vols) >= 10:
            v_slice = vols[-21:]
            latest_v = float(meta.get("regularMarketVolume") or v_slice[-1])
            avg_v = sum(v_slice[:-1]) / max(1, len(v_slice) - 1)
            if avg_v > 0:
                vol_ratio = round(latest_v / avg_v, 2)

        base.update({
            "Price": round(price, 2),
            "PrevClose": round(prev, 2),
            "Change1dPct": round(c1, 2),
            "Change5dPct": round(c5, 2),
            "DistMa20Pct": round(dist20, 2),
            "Drawdown3mPct": round(dd3m, 2),
            "Rsi14": rsi14(closes),
            "AvgDailyMove": round(avg_move, 2),
            "VolumeRatio": vol_ratio,
            "Ok": price > 0,
        })
    except Exception as exc:
        base["Error"] = str(exc)[:120]
    return base


def get_us_session_elapsed_ratio() -> float:
    """Return fraction of US regular session (09:30-16:00 ET = 390m) elapsed so intraday volume ratios work right at open."""
    now_et = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=-5)))
    if now_et.weekday() >= 5:
        return 1.0
    mins = now_et.hour * 60 + now_et.minute
    # 09:30 ET = 570, 16:00 ET = 960
    if 570 <= mins < 960:
        return max(0.05, min(1.0, (mins - 570) / 390.0))
    return 1.0


def fetch_us_quality_gainers(limit: int = 10) -> list[dict]:
    """Fetch US day_gainers and filter out illiquid/penny/micro-cap fake spikes."""
    url = "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?scrIds=day_gainers&count=50"
    out = []
    try:
        data = fetch_json(url, timeout=10)
        quotes = (data.get("finance", {}).get("result") or [{}])[0].get("quotes") or []
        for q in quotes:
            price = float(q.get("regularMarketPrice") or 0.0)
            chg = float(q.get("regularMarketChangePercent") or 0.0)
            mcap = float(q.get("marketCap") or 0.0)
            vol = float(q.get("regularMarketVolume") or 0.0)
            avg_vol = float(q.get("averageDailyVolume3Month") or 0.0)
            if price < 5.0 or chg < 4.0 or mcap < 300_000_000 or avg_vol < 200_000:
                continue
            vol_ratio = vol / (avg_vol * get_us_session_elapsed_ratio())
            if vol_ratio < 1.8:
                continue
            out.append({
                "Symbol": q.get("symbol", ""),
                "Name": q.get("shortName") or q.get("longName") or q.get("symbol", ""),
                "Price": round(price, 2),
                "ChangePct": round(chg, 2),
                "VolRatio": round(vol_ratio, 2),
                "MarketCapB": round(mcap / 1e9, 2),
            })
            if len(out) >= limit:
                break
    except Exception:
        pass
    return out


def _enrich_premarket_price(q: dict) -> dict:
    """Fetch live 1d/5m includePrePost price so pre-market/after-hours moves are reflected."""
    sym = q.get("symbol", "")
    reg_p = float(q.get("regularMarketPrice") or 0.0)
    prev_c = float(q.get("regularMarketPreviousClose") or reg_p)
    live_p = reg_p
    pre_chg = float(q.get("preMarketChangePercent") or 0.0)
    try:
        enc = urllib.parse.quote(sym, safe="")
        d = fetch_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?range=1d&interval=5m&includePrePost=true", timeout=6)
        res = d["chart"]["result"][0]
        meta = res.get("meta", {})
        prev_c = float(meta.get("chartPreviousClose") or prev_c or reg_p)
        closes = ((res.get("indicators", {}).get("quote") or [{}])[0].get("close") or [])
        for c in reversed(closes):
            if c is not None:
                live_p = float(c)
                break
        if reg_p > 0 and live_p != reg_p:
            pre_chg = ((live_p - reg_p) / reg_p) * 100.0
    except Exception:
        pass
    q["_live_price"] = live_p if live_p > 0 else reg_p
    q["_live_chg"] = (((q["_live_price"] - prev_c) / prev_c) * 100.0) if prev_c > 0 else float(q.get("regularMarketChangePercent") or 0.0)
    q["_pre_chg"] = pre_chg
    return q


def fetch_us_prebreakout_candidates(limit: int = 10) -> list[dict]:
    """Find US stocks showing early breakout signs (with live pre-market/extended-hours prices)."""
    urls = [
        "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?scrIds=most_actives&count=30",
        "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?scrIds=growth_technology_stocks&count=30",
    ]
    seen = set()
    raw_quotes = []
    for url in urls:
        try:
            data = fetch_json(url, timeout=10)
            quotes = (data.get("finance", {}).get("result") or [{}])[0].get("quotes") or []
            for q in quotes:
                sym = q.get("symbol", "")
                if not sym or sym in seen:
                    continue
                seen.add(sym)
                price = float(q.get("regularMarketPrice") or 0.0)
                mcap = float(q.get("marketCap") or 0.0)
                avg_vol = float(q.get("averageDailyVolume3Month") or 0.0)
                if price >= 5.0 and mcap >= 300_000_000 and avg_vol >= 300_000:
                    raw_quotes.append(q)
        except Exception:
            continue

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
        enriched = list(ex.map(_enrich_premarket_price, raw_quotes[:30]))

    candidates = []
    for q in enriched:
        sym = q.get("symbol", "")
        price = float(q["_live_price"])
        chg = float(q["_live_chg"])
        pre_chg = float(q["_pre_chg"])
        mcap = float(q.get("marketCap") or 0.0)
        vol = float(q.get("regularMarketVolume") or 0.0)
        avg_vol = float(q.get("averageDailyVolume3Month") or 0.0)
        vol_ratio = vol / (avg_vol * get_us_session_elapsed_ratio())
        if vol_ratio >= 1.3 and 2.0 <= chg <= 15.0:
            day_h = float(q.get("regularMarketDayHigh") or price)
            day_l = float(q.get("regularMarketDayLow") or price)
            wick_pos = ((price - day_l) / (day_h - day_l)) if day_h > day_l else 1.0
            if wick_pos < 0.65:
                continue
            high52 = float(q.get("fiftyTwoWeekHigh") or 0.0)
            ma50 = float(q.get("fiftyDayAverage") or 0.0)
            near52_bonus = 12.0 if (high52 > 0 and (price / high52) >= 0.90) else 0.0
            ma50_bonus = 8.0 if (ma50 > 0 and price > ma50) else 0.0
            pre_bonus = max(0.0, pre_chg * 3.0) if pre_chg >= 1.0 else 0.0
            midcap_bonus = 8.0 if (300_000_000 <= mcap <= 20_000_000_000) else 0.0
            score = round((vol_ratio * 20.0) + (chg * 4.0) + near52_bonus + ma50_bonus + pre_bonus + midcap_bonus, 1)
            day_range_pct = (((day_h - day_l) / price) * 100.0) if (day_h > day_l and price > 0) else 5.0
            v = max(3.5, min(15.0, day_range_pct)) / 100.0
            buy_low = round(price * (1.0 - 0.30 * v), 2)
            target_p = round(price * (1.0 + 1.80 * v), 2)
            target_pct = round(1.80 * v * 100.0, 1)
            stop_p = round(price * (1.0 - 0.75 * v), 2)
            candidates.append({
                "Symbol": sym,
                "Name": q.get("shortName") or q.get("longName") or sym,
                "Price": round(price, 2),
                "ChangePct": round(chg, 2),
                "VolRatio": round(vol_ratio, 2),
                "MarketCapB": round(mcap / 1e9, 2),
                "Score": score,
                "BuyLow": buy_low,
                "TargetPrice": target_p,
                "TargetPct": target_pct,
                "StopPrice": stop_p,
                "PreChg": round(pre_chg, 2),
                "AboveMa50": (ma50 > 0 and price > ma50),
            })
    candidates.sort(key=lambda x: x["Score"], reverse=True)
    return candidates[:limit]


def fetch_us_explosive_smallcaps(limit: int = 10) -> list[dict]:
    """Find explosive small-cap / low-priced runners like JLHL (volume >= 3x, vol >= 500k, chg >= +10%, price >= $1)."""
    urls = [
        "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?scrIds=small_cap_gainers&count=40",
        "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?scrIds=day_gainers&count=50",
    ]
    seen = set()
    out = []
    for url in urls:
        try:
            data = fetch_json(url, timeout=10)
            quotes = (data.get("finance", {}).get("result") or [{}])[0].get("quotes") or []
            for q in quotes:
                sym = q.get("symbol", "")
                if not sym or sym in seen:
                    continue
                seen.add(sym)
                price = float(q.get("regularMarketPrice") or 0.0)
                chg = float(q.get("regularMarketChangePercent") or 0.0)
                mcap = float(q.get("marketCap") or 0.0)
                vol = float(q.get("regularMarketVolume") or 0.0)
                avg_vol = float(q.get("averageDailyVolume3Month") or 0.0)
                if price < 1.0 or chg < 10.0 or vol < 200_000:
                    continue
                vol_ratio = (vol / (avg_vol * get_us_session_elapsed_ratio())) if avg_vol > 0 else 10.0
                if vol_ratio < 3.0:
                    continue
                out.append({
                    "Symbol": sym,
                    "Name": q.get("shortName") or q.get("longName") or sym,
                    "Price": round(price, 2),
                    "ChangePct": round(chg, 2),
                    "VolRatio": round(vol_ratio, 1),
                    "VolumeM": round(vol / 1e6, 2),
                    "MarketCapM": round(mcap / 1e6, 1),
                })
        except Exception:
            continue
    out.sort(key=lambda x: x["ChangePct"], reverse=True)
    return out[:limit]


def fetch_us_short_squeeze_candidates(limit: int = 5) -> list[dict]:
    """Multi-factor short-squeeze candidate screener: deep drawdown from 52w high + volume spike + strong green candle."""
    urls = [
        "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?scrIds=small_cap_gainers&count=40",
        "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?scrIds=day_gainers&count=50",
        "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved?scrIds=most_actives&count=40",
    ]
    seen = set()
    out = []
    for url in urls:
        try:
            data = fetch_json(url, timeout=10)
            quotes = (data.get("finance", {}).get("result") or [{}])[0].get("quotes") or []
            for q in quotes:
                sym = q.get("symbol", "")
                if not sym or sym in seen:
                    continue
                seen.add(sym)
                price = float(q.get("regularMarketPrice") or 0.0)
                chg = float(q.get("regularMarketChangePercent") or 0.0)
                mcap = float(q.get("marketCap") or 0.0)
                vol = float(q.get("regularMarketVolume") or 0.0)
                avg_vol = float(q.get("averageDailyVolume3Month") or 0.0)
                high52 = float(q.get("fiftyTwoWeekHigh") or 0.0)
                day_h = float(q.get("regularMarketDayHigh") or price)
                day_l = float(q.get("regularMarketDayLow") or price)
                if price < 2.0 or chg < 4.0 or vol < 300_000 or mcap < 100_000_000 or mcap > 10_000_000_000 or high52 <= 0:
                    continue
                dd52 = ((price - high52) / high52) * 100.0
                if dd52 > -25.0:
                    continue
                vol_ratio = (vol / (avg_vol * get_us_session_elapsed_ratio())) if avg_vol > 0 else 5.0
                if vol_ratio < 2.0:
                    continue
                wick_pos = ((price - day_l) / (day_h - day_l)) if day_h > day_l else 1.0
                if wick_pos < 0.65:
                    continue
                sq_score = round((vol_ratio * 15.0) + (chg * 3.0) + (abs(dd52) * 0.6), 1)
                out.append({
                    "Symbol": sym,
                    "Name": q.get("shortName") or q.get("longName") or sym,
                    "Price": round(price, 2),
                    "ChangePct": round(chg, 2),
                    "VolRatio": round(vol_ratio, 1),
                    "Drawdown52w": round(dd52, 1),
                    "MarketCapM": round(mcap / 1e6, 1),
                    "SqueezeScore": sq_score,
                })
        except Exception:
            continue
    out.sort(key=lambda x: x["SqueezeScore"], reverse=True)
    return out[:limit]


KR_STOCK_NAMES = {
    "CMCSA": "컴캐스트", "MOD": "모딘 매뉴팩처링", "XTND": "익스텐드",
    "AAPL": "애플", "MSFT": "마이크로소프트", "GOOGL": "알파벳(구글)", "GOOG": "알파벳(구글)",
    "AMZN": "아마존", "META": "메타", "TSLA": "테슬라", "NFLX": "넷플릭스",
    "PLTR": "팔란티어", "IONQ": "아이온큐", "RKLB": "로켓랩", "SOUN": "사운드하운드AI",
    "SMCI": "슈퍼마이크로", "TQQQ": "나스닥 3배(TQQQ)", "SQQQ": "나스닥 3배인버스(SQQQ)",
    "SPY": "S&P500 ETF", "QQQ": "나스닥100 ETF", "SOXL": "반도체 3배(SOXL)", "SOXS": "반도체 3배인버스(SOXS)",
    "NVDA": "엔비디아", "AVGO": "브로드컴", "TSM": "TSMC", "AMD": "AMD", "MU": "마이크론",
    "INTC": "인텔", "ARM": "ARM 홀딩스", "QCOM": "퀄컴", "ASML": "ASML", "AMAT": "어플라이드머티리얼즈",
    "LRCX": "램리서치", "KLAC": "KLA", "TXN": "텍사스인스트루먼트", "ADI": "아날로그디바이시스",
    "MRVL": "마벨테크놀로지", "NXPI": "NXP 반도체", "ON": "온세미컨덕터", "MCHP": "마이크로칩",
}


def get_korean_stock_name(sym: str, fallback: str) -> str:
    if sym in KR_STOCK_NAMES:
        return KR_STOCK_NAMES[sym]
    try:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        for grp in ("benchmarks", "leadingTickers", "sox30", "krSemis"):
            for it in cfg.get(grp, []):
                if it.get("symbol") == sym and it.get("name"):
                    return it["name"]
    except Exception:
        pass
    return fallback


def fetch_5m_watch(symbols: list[str] | None = None) -> list[dict]:
    """Fetch 5-minute intraday/extended-hours price bars for watched tickers."""
    if not symbols:
        symbols = ["CMCSA", "MOD"]
    kst_tz = datetime.timezone(datetime.timedelta(hours=9))
    out = []
    for sym in symbols:
        enc = urllib.parse.quote(sym, safe="")
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?range=5d&interval=5m&includePrePost=true"
        item = {"Symbol": sym, "Price": 0.0, "PrevClose": 0.0, "ChangePct": 0.0, "Bars": [], "Ok": False}
        try:
            data = fetch_json(url, timeout=10)
            res = data["chart"]["result"][0]
            meta = res.get("meta", {})
            ts_list = res.get("timestamp") or []
            q = (res.get("indicators", {}).get("quote") or [{}])[0]
            closes = q.get("close") or []
            vols = q.get("volume") or []
            et_tz = datetime.timezone(datetime.timedelta(hours=-5))
            now_et = datetime.datetime.now(et_tz)
            # US trading day starts at 04:00 ET (pre-market)
            active_et_date = (now_et - datetime.timedelta(days=1)).strftime("%Y-%m-%d") if now_et.hour < 4 else now_et.strftime("%Y-%m-%d")
            prev = float(meta.get("previousClose") or meta.get("regularMarketPreviousClose") or 0.0)
            bars = []
            prev_bar_c = None
            prev_day_close = 0.0
            for i, ts in enumerate(ts_list):
                c = closes[i] if i < len(closes) else None
                if c is None:
                    continue
                c_val = float(c)
                v_val = int(vols[i]) if i < len(vols) and vols[i] is not None else 0
                dt_utc = datetime.datetime.fromtimestamp(int(ts), tz=datetime.timezone.utc)
                dt_kst = dt_utc.astimezone(kst_tz).strftime("%m-%d %H:%M")
                dt_et_str = dt_utc.astimezone(et_tz).strftime("%Y-%m-%d")
                if dt_et_str < active_et_date:
                    prev_day_close = c_val
                diff_p = (c_val - prev_bar_c) if prev_bar_c is not None else 0.0
                diff_pct = ((diff_p / prev_bar_c) * 100.0) if (prev_bar_c and prev_bar_c > 0) else 0.0
                bars.append({
                    "TimeKst": dt_kst,
                    "Price": round(c_val, 2),
                    "DiffPrice": round(diff_p, 2),
                    "DiffPct": round(diff_pct, 2),
                    "Volume": v_val,
                })
                prev_bar_c = c_val
            if prev <= 0:
                prev = prev_day_close if prev_day_close > 0 else float(meta.get("chartPreviousClose") or meta.get("regularMarketPrice") or 0.0)
            latest_p = bars[-1]["Price"] if bars else float(meta.get("regularMarketPrice") or 0.0)
            chg_pct = ((latest_p - prev) / prev * 100.0) if prev > 0 else 0.0
            day_low = min(b["Price"] for b in bars) if bars else latest_p
            day_high = max(b["Price"] for b in bars) if bars else latest_p
            day_range_pct = (((day_high - day_low) / day_low) * 100.0) if day_low > 0 else 0.0
            item.update({
                "Name": get_korean_stock_name(sym, meta.get("shortName") or meta.get("longName") or sym),
                "Price": round(latest_p, 2),
                "PrevClose": round(prev, 2),
                "ChangePct": round(chg_pct, 2),
                "DayLow": round(day_low, 2),
                "DayHigh": round(day_high, 2),
                "DayRangePct": round(day_range_pct, 2),
                "Bars": list(reversed(bars)),
                "Ok": True,
            })
        except Exception:
            pass
        out.append(item)
    return out


def fetch_news(feeds: list[dict], lookback_hours: int = 48, max_per_feed: int = 25) -> list[dict]:
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    cutoff = now_utc - datetime.timedelta(hours=lookback_hours)
    seen = set()
    articles = []

    bull_rx = re.compile(r"\b(surge[sd]?|soar\w*|rally|rallied|breakout|beat\w*|upgrade\w*|bullish|rebound\w*|rate\s+cut)\b|급등|상승|강세|호재|반등|실적\s*호조|금리\s*인하", re.I)
    bear_rx = re.compile(r"\b(plunge[sd]?|crash\w*|tumble[sd]?|slump\w*|selloff|downgrade\w*|bearish|tariff\w*|export\s+(?:ban|curb)|delay\w*|miss\w*|concern\w*|fear\w*)\b|급락|폭락|하락|약세|악재|우려|관세|수출\s*규제", re.I)

    for f in feeds:
        try:
            xml_text = fetch_text(f["url"], timeout=12)
            root = ET.fromstring(xml_text)
            count = 0
            for item in root.findall("./channel/item"):
                if count >= max_per_feed:
                    break
                raw_title = (item.findtext("title") or "").strip()
                title = re.sub(r"\s+-\s+[^-]+$", "", raw_title).strip()
                if not title:
                    continue
                key = re.sub(r"[^a-z0-9가-힣]", "", title.lower())
                if not key or key in seen:
                    continue
                seen.add(key)

                pub_raw = (item.findtext("pubDate") or "").strip()
                age_h = 6.0
                if pub_raw:
                    try:
                        dt = datetime.datetime.strptime(pub_raw, "%a, %d %b %Y %H:%M:%S %Z").replace(tzinfo=datetime.timezone.utc)
                        if dt < cutoff:
                            continue
                        age_h = max(0.2, (now_utc - dt).total_seconds() / 3600.0)
                    except Exception:
                        pass

                b_hits = len(bull_rx.findall(title))
                r_hits = len(bear_rx.findall(title))
                raw_score = max(-5.0, min(5.0, (b_hits * 1.3) - (r_hits * 1.4)))
                if "soxs" in title.lower() and "soxl" not in title.lower() and "chip" not in title.lower():
                    raw_score = -raw_score
                signal = "SOXL 우호" if raw_score >= 0.8 else ("SOXS 우호" if raw_score <= -0.8 else "중립")
                rec_w = 1.4 if age_h <= 6 else (1.15 if age_h <= 18 else 0.9)
                w = float(f.get("weight", 1.0)) * rec_w
                articles.append({
                    "Title": title,
                    "Source": (item.findtext("source") or "").strip(),
                    "Link": (item.findtext("link") or "").strip(),
                    "AgeHours": round(age_h, 1),
                    "RawScore": round(raw_score, 2),
                    "Weight": round(w, 2),
                    "WeightedScore": round(raw_score * w, 3),
                    "Signal": signal,
                })
                count += 1
        except Exception:
            continue
    return articles


def run_analysis() -> dict:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    all_tickers = cfg.get("benchmarks", []) + cfg.get("leadingTickers", []) + cfg.get("sox30", []) + cfg.get("krSemis", [])
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
        results = list(ex.map(fetch_ticker, all_tickers))

    n_bench = len(cfg.get("benchmarks", []))
    n_lead = len(cfg.get("leadingTickers", []))
    n_sox = len(cfg.get("sox30", []))

    benchmarks = results[:n_bench]
    leading = results[n_bench:n_bench + n_lead]
    sox30 = results[n_bench + n_lead:n_bench + n_lead + n_sox]
    kr_semis = results[n_bench + n_lead + n_sox:]

    by_sym = {m["Symbol"]: m for m in benchmarks + leading}
    articles = fetch_news(cfg.get("feeds", []), int(cfg.get("lookbackHours", 48)), int(cfg.get("maxItemsPerFeed", 25)))
    us_gainers = fetch_us_quality_gainers(limit=10)
    us_prebreakout = fetch_us_prebreakout_candidates(limit=10)

    sum_w = sum(a["WeightedScore"] for a in articles)
    sum_abs = sum(a["Weight"] for a in articles if abs(a["RawScore"]) >= 0.2)
    news_score = round(100.0 * (sum_w / (abs(sum_w) + max(12.0, sum_abs * 1.15))), 1) if sum_abs > 0 else 0.0

    sox_valid = [s for s in sox30 if s["Ok"]]
    adv = sum(1 for s in sox_valid if s["Change1dPct"] > 0)
    dec = sum(1 for s in sox_valid if s["Change1dPct"] < 0)
    breadth_score = round(((adv - dec) / len(sox_valid)) * 100.0, 1) if sox_valid else 0.0

    idx_t = by_sym.get("^SOX") if by_sym.get("^SOX", {}).get("Ok") else by_sym.get("SOXX")
    idx_sig = (0.65 * idx_t["Change1dPct"] + 0.35 * (idx_t["Change5dPct"] / 2.5)) if idx_t and idx_t.get("Ok") else 0.0
    w_sum = sum(s["Weight"] for s in sox_valid) or 1.0
    sox_sig = sum(((0.65 * s["Change1dPct"] + 0.35 * (s["Change5dPct"] / 2.5)) * s["Weight"]) for s in sox_valid) / w_sum
    mom_score = round(100.0 * math.tanh((0.45 * idx_sig + 0.55 * sox_sig) / 3.0), 1)

    nq = by_sym.get("NQ=F", {})
    lead_sig = nq.get("Change1dPct", 0.0) if nq.get("Ok") else 0.0
    lead_score = round(100.0 * math.tanh(lead_sig / 2.2), 1)

    # Intraday 15m slope check for SOXL (extended/pre-market direction)
    intraday_note = ""
    try:
        j15 = fetch_json("https://query1.finance.yahoo.com/v8/finance/chart/SOXL?range=1d&interval=15m&includePrePost=true", timeout=8)
        q15 = (j15["chart"]["result"][0].get("indicators", {}).get("quote") or [{}])[0].get("close") or []
        c15 = [float(x) for x in q15 if x is not None]
        if len(c15) >= 8:
            slope_pct = ((c15[-1] - c15[-8]) / c15[-8]) * 100.0 if c15[-8] > 0 else 0.0
            dir_lbl = "상승 전환" if slope_pct >= 0.5 else ("하락 압력" if slope_pct <= -0.5 else "횡보")
            intraday_note = f"SOXL 최근 2시간(15분봉) 흐름: {dir_lbl} ({slope_pct:+.2f}%)"
    except Exception:
        pass

    vix = by_sym.get("^VIX", {})
    macro_raw = 0.0
    if vix.get("Ok"):
        if vix["Price"] < 16:
            macro_raw += 25.0
        elif vix["Price"] > 22:
            macro_raw -= min(55.0, (vix["Price"] - 20.0) * 6.0)
        macro_raw -= max(-35.0, min(35.0, vix["Change1dPct"] * 3.0))
    macro_score = round(max(-100.0, min(100.0, macro_raw)), 1)

    final_score = round((news_score * 0.35) + (mom_score * 0.25) + (breadth_score * 0.15) + (lead_score * 0.15) + (macro_score * 0.10), 1)

    # Contrarian / Mean-reversion check ("Buy the rumor, sell the news" / oversold bounce)
    soxl = by_sym.get("SOXL", {})
    soxs = by_sym.get("SOXS", {})
    bear_ratio = (sum(1 for a in articles if a["Signal"] == "SOXS 우호") / max(1, len(articles)))
    bull_ratio = (sum(1 for a in articles if a["Signal"] == "SOXL 우호") / max(1, len(articles)))
    contrarian_note = ""
    if soxl.get("Ok") and soxl.get("Change5dPct", 0) <= -12.0 and bear_ratio >= 0.40:
        contrarian_note = f"⚠️ 악재 선반영 · 과매도 반발 매수 주의: SOXL 5일 {soxl['Change5dPct']:+.1f}% 급락 + 악재 기사 {bear_ratio*100:.0f}% 쏠림 → 단기 숏커버링(SOXL 반등) 가능성"
        final_score = round(final_score * 0.85, 1)
    elif soxl.get("Ok") and soxl.get("Change5dPct", 0) >= 15.0 and bull_ratio >= 0.45:
        contrarian_note = f"⚠️ 호재 선반영 · 단기 과열 주의: SOXL 5일 {soxl['Change5dPct']:+.1f}% 급등 + 호재 기사 {bull_ratio*100:.0f}% 쏠림 → 차익실현 매물 주의"
        final_score = round(final_score * 0.85, 1)

    verdict = "SOXL 우세 (반도체 상승 우위)" if final_score >= 12 else ("SOXS 우세 (반도체 하락·헤지 우위)" if final_score <= -12 else "관망 (방향성 혼조)")
    v_code = "SOXL" if final_score >= 12 else ("SOXS" if final_score <= -12 else "NEUTRAL")

    # Breakout / Surge stock screener across SOX 30 + KRX 12
    all_pool = sox_valid + [k for k in kr_semis if k["Ok"]]
    vol_surge = sorted([x for x in all_pool if x["VolumeRatio"] >= 1.3 and x["Change1dPct"] > 0], key=lambda x: x["VolumeRatio"], reverse=True)[:5]
    mom_leaders = sorted(all_pool, key=lambda x: x["Change5dPct"], reverse=True)[:5]
    oversold_bounce = sorted([x for x in all_pool if x["Rsi14"] <= 40.0], key=lambda x: x["Rsi14"])[:5]
    target = soxs if v_code == "SOXS" else soxl
    p = float(target.get("Price", 0.0))
    vol = max(2.0, min(18.0, float(target.get("AvgDailyMove", 6.0)))) / 100.0
    plan_txt = (
        f"{v_code} 매수·보유 | 매수: ${round(p*(1-0.35*vol),2)}~${round(p,2)} | 목표: ${round(p*(1+0.70*vol),2)} | 손절: ${round(p*(1-0.85*vol),2)}"
        if v_code in ("SOXL", "SOXS") and p > 0
        else "현금 보유 · 관망"
    )

    kst_now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M:%S KST")
    sox_rows = "\n".join(
        f"<tr><td>{html.escape(s['Symbol'])}</td><td>{html.escape(s['Name'])}</td><td>{html.escape(s['Sector'])}</td>"
        f"<td style='text-align:right'>${s['Price']:.2f}</td>"
        f"<td style='text-align:right;color:{'#34d399' if s['Change1dPct']>0 else '#fb7185'}'>{s['Change1dPct']:+.2f}%</td>"
        f"<td style='text-align:right'>{s['Change5dPct']:+.2f}%</td><td style='text-align:right'>{s['Rsi14']}</td></tr>"
        for s in sorted(sox30, key=lambda x: x["Change1dPct"], reverse=True)
    )
    kr_rows = "\n".join(
        f"<tr><td>{html.escape(k['Symbol'])}</td><td>{html.escape(k['Name'])}</td><td>{html.escape(k['Sector'])}</td>"
        f"<td style='text-align:right'>₩{k['Price']:,.0f}</td>"
        f"<td style='text-align:right;color:{'#34d399' if k['Change1dPct']>0 else '#fb7185'}'>{k['Change1dPct']:+.2f}%</td>"
        f"<td style='text-align:right'>{k['Change5dPct']:+.2f}%</td><td style='text-align:right'>{k['Rsi14']}</td></tr>"
        for k in sorted(kr_semis, key=lambda x: x["Change1dPct"], reverse=True)
    )
    news_rows = "\n".join(
        f"<li><a href='{html.escape(a['Link'])}' target='_blank' style='color:#e2e8f0'>{html.escape(a['Title'])}</a> "
        f"<span style='color:#94a3b8;font-size:12px'>({html.escape(a['Source'])} · {a['Signal']} {a['RawScore']:+.1f})</span></li>"
        for a in articles[:25]
    )

    contrarian_html = f"<p style='color:#fbbf24;background:rgba(245,158,11,0.12);padding:10px;border-radius:8px;border:1px solid rgba(245,158,11,0.4)'>{html.escape(contrarian_note)}</p>" if contrarian_note else ""
    intraday_html = f"<p style='color:#7dd3fc;font-size:13px'>{html.escape(intraday_note)}</p>" if intraday_note else ""

    def fmt_pills(items, mode="mom"):
        if not items:
            return "<span style='color:#94a3b8'>해당 종목 없음</span>"
        out = []
        for x in items:
            extra = f"거래량 {x['VolumeRatio']}x" if mode == "vol" else (f"RSI {x['Rsi14']}" if mode == "rsi" else f"5일 {x['Change5dPct']:+.1f}%")
            out.append(f"<span style='display:inline-block;margin:3px 6px 3px 0;padding:4px 10px;border-radius:999px;background:#0f172a;border:1px solid #334155;font-size:12.5px'><strong>{html.escape(x['Symbol'])}</strong> {html.escape(x['Name'])} ({x['Change1dPct']:+.2f}% · {extra})</span>")
        return "".join(out)

    screener_html = f"""<div class="card"><h3>🔥 급등주 · 반등 후보 스캐너 (SOX 30 + 한국 반도체 12)</h3>
<p style="margin:6px 0"><strong>① 거래량 급증 + 상승:</strong> {fmt_pills(vol_surge, 'vol')}</p>
<p style="margin:6px 0"><strong>② 5일 모멘텀 주도주:</strong> {fmt_pills(mom_leaders, 'mom')}</p>
<p style="margin:6px 0"><strong>③ 과매도 반등 후보 (RSI≤40):</strong> {fmt_pills(oversold_bounce, 'rsi')}</p></div>"""

    us_gainer_rows = "\n".join(
        f"<tr><td><a href='https://finance.yahoo.com/quote/{urllib.parse.quote(g['Symbol'])}' target='_blank' style='color:#38bdf8;font-weight:700;text-decoration:none'>{html.escape(g['Symbol'])}</a></td>"
        f"<td>{html.escape(g['Name'])}</td><td style='text-align:right'>${g['Price']:.2f}</td>"
        f"<td style='text-align:right;color:#34d399;font-weight:700'>{g['ChangePct']:+.2f}%</td>"
        f"<td style='text-align:right'>{g['VolRatio']:.2f}x</td><td style='text-align:right'>${g['MarketCapB']:.2f}B</td></tr>"
        for g in us_gainers
    ) or "<tr><td colspan='6' style='color:#94a3b8'>현재 필터 조건(주가≥$5, 시총≥$300M, 평균거래량≥20만, 거래량비≥1.8x)을 통과한 종목이 없습니다.</td></tr>"
    us_gainers_html = f"""<div class="card"><h3>🇺🇸 미국 전체 시장 진짜 급등주 TOP 10 (가짜 급등 필터링)</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">필터: 주가 ≥ $5 · 시가총액 ≥ $300M · 3개월 평균거래량 ≥ 20만주 · 당일 거래량 ≥ 1.8배 · 상승률 ≥ +4%</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">거래량비</th><th style="text-align:right">시총</th></tr></thead>
<tbody>{us_gainer_rows}</tbody></table></div></div>"""

    pre_rows = "\n".join(
        f"<tr><td><a href='https://finance.yahoo.com/quote/{urllib.parse.quote(g['Symbol'])}' target='_blank' style='color:#38bdf8;font-weight:700;text-decoration:none'>{html.escape(g['Symbol'])}</a></td>"
        f"<td>{html.escape(g['Name'])}</td><td style='text-align:right'>${g['Price']:.2f}</td>"
        f"<td style='text-align:right;color:#34d399;font-weight:700'>{g['ChangePct']:+.2f}%</td>"
        f"<td style='text-align:right'>{g['VolRatio']:.2f}x</td><td style='text-align:right'>${g['MarketCapB']:.2f}B</td>"
        f"<td style='text-align:right;color:#fbbf24'>{g['Score']}</td></tr>"
        for g in us_prebreakout
    ) or "<tr><td colspan='7' style='color:#94a3b8'>현재 사전 급등 징후(거래량비≥1.3x & +0.5%~+7.5% 초입)에 부합하는 종목이 없습니다.</td></tr>"
    us_pre_html = f"""<div class="card"><h3>🚀 오늘 급등 유망주(사전 포착) TOP 10</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">조건: 거래량 선행 유입(≥1.3배) + 상승 초입(+0.5%~+7.5%) + 주가≥$5 · 시총≥$300M · 평균거래량≥30만주</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">거래량비</th><th style="text-align:right">시총</th><th style="text-align:right">유망점수</th></tr></thead>
<tbody>{pre_rows}</tbody></table></div></div>"""

    out_html = f"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SOXL vs SOXS 실시간 분석 ({kst_now})</title>
<style>
body{{margin:0;padding:20px;background:#0f172a;color:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Malgun Gothic',sans-serif}}
.wrap{{max-width:1100px;margin:0 auto}}.card{{background:#1e293b;border:1px solid #334155;border-radius:14px;padding:18px;margin-bottom:16px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}th,td{{padding:8px;border-bottom:1px solid #334155;text-align:left}}th{{color:#94a3b8}}
</style></head><body><div class="wrap">
<div class="card"><h1>📊 SOXL vs SOXS 실시간 분석</h1><p style="color:#94a3b8">생성: {kst_now}</p>
<h2>{html.escape(verdict)} (종합 점수: {final_score} / 100)</h2>
<p>뉴스: {news_score} | 모멘텀: {mom_score} | 확산도(SOX30): {breadth_score} | 선행: {lead_score} | 거시: {macro_score}</p>
{intraday_html}
{contrarian_html}
<p style="color:#38bdf8"><strong>🎯 매매 전략(참고):</strong> {html.escape(plan_txt)}</p></div>
{screener_html}
{us_gainers_html}
{us_pre_html}
<div class="card"><h3>🏭 필라델피아 반도체(SOX) 30종목 (상승 {adv} / 하락 {dec})</h3>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th>섹터</th><th style="text-align:right">현재가</th><th style="text-align:right">1일</th><th style="text-align:right">5일</th><th style="text-align:right">RSI(14)</th></tr></thead>
<tbody>{sox_rows}</tbody></table></div></div>
<div class="card"><h3>🇰🇷 한국 반도체 12종목</h3>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th>분류</th><th style="text-align:right">현재가</th><th style="text-align:right">1일</th><th style="text-align:right">5일</th><th style="text-align:right">RSI(14)</th></tr></thead>
<tbody>{kr_rows}</tbody></table></div></div>
<div class="card"><h3>🗞️ 주요 뉴스 ({len(articles)}건)</h3><ul>{news_rows}</ul></div>
</div></body></html>"""

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(out_html, encoding="utf-8")
    return {"ok": True, "finalScore": final_score, "verdict": verdict, "soxCount": len(sox_valid)}


if __name__ == "__main__":
    print(json.dumps(run_analysis(), ensure_ascii=False))
