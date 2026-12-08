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
    verdict = "SOXL 우세 (반도체 상승 우위)" if final_score >= 12 else ("SOXS 우세 (반도체 하락·헤지 우위)" if final_score <= -12 else "관망 (방향성 혼조)")
    v_code = "SOXL" if final_score >= 12 else ("SOXS" if final_score <= -12 else "NEUTRAL")

    soxl = by_sym.get("SOXL", {})
    soxs = by_sym.get("SOXS", {})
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
<p style="color:#38bdf8"><strong>🎯 매매 전략(참고):</strong> {html.escape(plan_txt)}</p></div>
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
