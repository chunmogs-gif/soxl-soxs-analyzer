"""
Real-time Korea Investment & Securities (KIS) Production Open API Engine
for /api/analyzer-data.

Focus:
- Technical Breakout (10-day high breakout / proximity)
- Volume Explosion (volume ratio vs 20d avg)
- Short Squeeze candidates (high short-interest momentum stocks)
- Strict $5+ price filter, TP capped at <= +5%, Surge filtered to R:R >= 1.0
- Automatic KIS API rate-limit retry (EGW00201 / HTTP 429 / 500) + AMS/NAS/NYS fallback
- Daily 19:00 KST fixed snapshot for '최종 선정 4가지' + next-day TP/SL settlement
"""

import concurrent.futures
import datetime
import json
import os
import pathlib
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

KIS_BASE_REAL = "https://openapi.koreainvestment.com:9443"

_TOKEN_CACHE = {"token": None, "exp": 0.0, "appkey": ""}
_DATA_CACHE = {"payload": None, "ts": 0.0}
_HIST_CACHE = {}  # key -> {"rows": [(date_str, c, h, l, v), ...], "ts": float}
CACHE_TTL_SEC = 60
HIST_TTL_SEC = 6 * 3600

HISTORY_PATH = pathlib.Path(__file__).resolve().parent / "output" / "final_picks_history.json"

SHORT_SQUEEZE_SET = {
    "GME", "CVNA", "UPST", "RIVN", "MARA", "RIOT", "CLSK",
    "HIMS", "SMCI", "MSTR", "COIN", "IONQ", "RKLB", "LUNR",
    "ASTS", "AFRM", "SOFI", "VKTX", "BIOA", "XPEV",
}

US_UNIVERSE = [
    # US Semiconductors
    ("NVDA", "NAS", "NVIDIA", "semi"),
    ("AMD", "NAS", "AMD", "semi"),
    ("AVGO", "NAS", "Broadcom", "semi"),
    ("TSM", "NYS", "TSMC", "semi"),
    ("MU", "NAS", "Micron", "semi"),
    ("QCOM", "NAS", "Qualcomm", "semi"),
    ("AMAT", "NAS", "Applied Materials", "semi"),
    ("LRCX", "NAS", "Lam Research", "semi"),
    ("MRVL", "NAS", "Marvell Tech", "semi"),
    ("ARM", "NAS", "Arm Holdings", "semi"),
    # Leveraged Semiconductor ETFs (explicitly AMS)
    ("SOXL", "AMS", "Direxion 3x Semi Bull", "etf"),
    ("SOXS", "AMS", "Direxion 3x Semi Bear", "etf"),
    # Breakout / Volume / Short-Squeeze Swing Candidates
    ("PLTR", "NAS", "Palantir", "swing"),
    ("TSLA", "NAS", "Tesla", "swing"),
    ("MSTR", "NAS", "Strategy", "swing"),
    ("COIN", "NAS", "Coinbase", "swing"),
    ("SMCI", "NAS", "Super Micro", "swing"),
    ("CVNA", "NYS", "Carvana", "swing"),
    ("UPST", "NAS", "Upstart", "swing"),
    ("HIMS", "NYS", "Hims & Hers", "swing"),
    ("MARA", "NAS", "MARA Holdings", "swing"),
    ("RIOT", "NAS", "Riot Platforms", "swing"),
    ("CLSK", "NAS", "CleanSpark", "swing"),
    ("GME", "NYS", "GameStop", "swing"),
    ("RIVN", "NAS", "Rivian", "swing"),
    ("AFRM", "NAS", "Affirm", "swing"),
    ("ASTS", "NAS", "AST SpaceMobile", "swing"),
    ("LUNR", "NAS", "Intuitive Machines", "swing"),
    ("XPEV", "NYS", "XPeng", "swing"),
    ("BIOA", "NAS", "BioAge Labs", "swing"),
    ("VKTX", "NAS", "Viking Therapeutics", "swing"),
    ("RKLB", "NAS", "Rocket Lab", "swing"),
    ("IONQ", "NYS", "IonQ", "swing"),
    ("SOFI", "NAS", "SoFi Tech", "swing"),
    ("HOOD", "NAS", "Robinhood", "swing"),
    ("APP", "NAS", "AppLovin", "swing"),
]

KR_SEMIS = [
    ("005930", "삼성전자"),
    ("000660", "SK하이닉스"),
    ("042700", "한미반도체"),
    ("058470", "리노공업"),
    ("000990", "DB하이텍"),
    ("039030", "이오테크닉스"),
]


def _kst_now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9)))


def _kst_now_str():
    return _kst_now().strftime("%Y-%m-%d %H:%M KST")


def _us_session_label():
    now = _kst_now()
    wd = now.weekday()
    h = now.hour + now.minute / 60.0
    if wd == 5 and h >= 9.0:
        return "주말 휴장"
    if wd == 6:
        return "주말 휴장"
    if wd == 0 and h < 17.0:
        return "주말 휴장"
    if 17.0 <= h < 22.5:
        return "프리마켓"
    if h >= 22.5 or h < 6.0:
        return "정규장"
    if 6.0 <= h < 9.5:
        return "애프터마켓"
    return "장 마감"


def _http_json(url, headers=None, data=None, timeout=8, retries=3):
    last_err = None
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers=headers or {})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                parsed = json.loads(resp.read().decode("utf-8"))
            if isinstance(parsed, dict) and parsed.get("msg_cd") == "EGW00201":
                last_err = RuntimeError("KIS 초당 거래건수 초과 (EGW00201)")
                time.sleep(0.35 * (attempt + 1))
                continue
            return parsed
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="ignore")
            except Exception:
                pass
            last_err = RuntimeError(f"HTTP {e.code}: {body[:200] or e.reason}")
            if e.code in (429, 500, 502, 503) and "EGW02004" not in body:
                time.sleep(0.35 * (attempt + 1))
                continue
            raise last_err
        except Exception as e:
            last_err = e
            time.sleep(0.3 * (attempt + 1))
    raise last_err or RuntimeError("HTTP 요청 실패")


def _get_kis_token(appkey, appsecret):
    now = time.time()
    if (
        _TOKEN_CACHE["token"]
        and _TOKEN_CACHE["appkey"] == appkey
        and now < _TOKEN_CACHE["exp"]
    ):
        return _TOKEN_CACHE["token"]

    url = f"{KIS_BASE_REAL}/oauth2/tokenP"
    body = json.dumps(
        {
            "grant_type": "client_credentials",
            "appkey": appkey,
            "appsecret": appsecret,
        }
    ).encode("utf-8")
    res = _http_json(url, headers={"Content-Type": "application/json"}, data=body, timeout=8, retries=2)
    token = res.get("access_token")
    if not token:
        msg = res.get("error_description") or res.get("msg1") or str(res)
        raise RuntimeError(f"KIS 토큰 발급 실패: {msg}")
    _TOKEN_CACHE["token"] = token
    _TOKEN_CACHE["appkey"] = appkey
    _TOKEN_CACHE["exp"] = now + 20 * 3600
    return token


def _compute_indicators(rows_valid, live_price=None):
    if not rows_valid:
        return None
    closes = [x[1] for x in rows_valid]
    highs = [x[2] for x in rows_valid]
    lows = [x[3] for x in rows_valid]
    vols = [x[4] for x in rows_valid]

    price = float(live_price) if (live_price and live_price > 0) else float(closes[-1])
    prev_close = float(closes[-2]) if len(closes) >= 2 else price
    d1 = ((price - prev_close) / prev_close * 100.0) if prev_close > 0 else 0.0
    d5 = (
        ((price - closes[-6]) / closes[-6] * 100.0)
        if (len(closes) >= 6 and closes[-6] > 0)
        else 0.0
    )

    prior_high10d = max(highs[-10:]) if highs else price
    high10d = max(prior_high10d, price)
    breakout_pct = ((price - prior_high10d) / prior_high10d * 100.0) if prior_high10d > 0 else 0.0

    trs = []
    for i in range(1, len(closes)):
        h, l, pc = highs[i], lows[i], closes[i - 1]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    recent_trs = trs[-14:]
    atr14 = (sum(recent_trs) / len(recent_trs)) if recent_trs else (price * 0.03)

    gains, losses = [], []
    start = max(1, len(closes) - 14)
    for i in range(start, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(0.0, diff))
        losses.append(max(0.0, -diff))
    avg_g = (sum(gains) / len(gains)) if gains else 0.0
    avg_l = (sum(losses) / len(losses)) if losses else 0.0
    if avg_l == 0.0:
        rsi = 100.0 if avg_g > 0 else 50.0
    else:
        rs = avg_g / avg_l
        rsi = 100.0 - (100.0 / (1.0 + rs))

    vol_ratio = 1.0
    if len(vols) >= 2 and vols[-1] > 0:
        prior = [v for v in vols[-20:-1] if v > 0]
        if prior:
            avg_v = sum(prior) / len(prior)
            if avg_v > 0:
                vol_ratio = vols[-1] / avg_v

    return {
        "price": round(price, 2),
        "prevClose": round(prev_close, 2),
        "d1": round(d1, 2),
        "d5": round(d5, 2),
        "high10d": round(high10d, 2),
        "priorHigh10d": round(prior_high10d, 2),
        "breakoutPct": round(breakout_pct, 2),
        "atr14": round(atr14, 2),
        "rsi": round(rsi, 1),
        "volRatio": round(vol_ratio, 2),
        "lastBar": {
            "date": rows_valid[-1][0],
            "close": round(closes[-1], 2),
            "high": round(highs[-1], 2),
            "low": round(lows[-1], 2),
        },
    }


def _fetch_us_stock(sym, excd, token, appkey, appsecret):
    base_hdrs = {
        "authorization": f"Bearer {token}",
        "appkey": appkey,
        "appsecret": appsecret,
        "content-type": "application/json; charset=utf-8",
    }

    exchanges = [excd] + [e for e in ("AMS", "NAS", "NYS") if e != excd]
    live_price = 0.0
    live_rate = None
    live_base = 0.0
    used_excd = excd

    for ex in exchanges:
        cur_url = (
            f"{KIS_BASE_REAL}/uapi/overseas-price/v1/quotations/price"
            f"?AUTH=&EXCD={ex}&SYMB={urllib.parse.quote(sym)}"
        )
        try:
            cur_res = _http_json(cur_url, headers={**base_hdrs, "tr_id": "HHDFS00000300"}, timeout=7)
            out = cur_res.get("output") or {}
            p = float(out.get("last") or 0)
            if p > 0:
                live_price = p
                live_rate = float(out.get("rate") or 0) if out.get("rate") not in (None, "") else None
                live_base = float(out.get("base") or 0)
                used_excd = ex
                break
        except Exception:
            continue

    hkey = f"US:{sym}"
    cached_h = _HIST_CACHE.get(hkey)
    if cached_h and (time.time() - cached_h["ts"]) < HIST_TTL_SEC:
        rows_valid = cached_h["rows"]
    else:
        day_url = (
            f"{KIS_BASE_REAL}/uapi/overseas-price/v1/quotations/dailyprice"
            f"?AUTH=&EXCD={used_excd}&SYMB={urllib.parse.quote(sym)}&GUBN=0&BYMD=&MODP=1"
        )
        day_res = _http_json(day_url, headers={**base_hdrs, "tr_id": "HHDFS76240000"}, timeout=7)
        rows = day_res.get("output2") or []
        rows_valid = []
        for r in reversed(rows[:30]):
            try:
                dt = str(r.get("xymd") or "")
                c = float(r.get("clos") or 0)
                h = float(r.get("high") or c)
                l = float(r.get("low") or c)
                v = float(r.get("tvol") or 0)
                if c > 0:
                    rows_valid.append((dt, c, h, l, v))
            except Exception:
                continue
        if rows_valid:
            _HIST_CACHE[hkey] = {"rows": rows_valid, "ts": time.time()}

    if not rows_valid and live_price <= 0:
        return None

    ind = _compute_indicators(rows_valid, live_price=live_price or None)
    if not ind:
        return None

    if live_rate is not None:
        ind["d1"] = round(live_rate, 2)
    if live_base > 0:
        ind["prevClose"] = round(live_base, 2)
    ind["exchange"] = used_excd
    return ind


def _fetch_kr_stock(code, token, appkey, appsecret):
    base_hdrs = {
        "authorization": f"Bearer {token}",
        "appkey": appkey,
        "appsecret": appsecret,
        "content-type": "application/json; charset=utf-8",
    }
    cur_url = (
        f"{KIS_BASE_REAL}/uapi/domestic-stock/v1/quotations/inquire-price"
        f"?FID_COND_MRKT_DIV_CODE=J&FID_INPUT_ISCD={code}"
    )
    cur_res = _http_json(cur_url, headers={**base_hdrs, "tr_id": "FHKST01010100"}, timeout=7)
    out = cur_res.get("output") or {}
    live_price = float(out.get("stck_prpr") or 0)
    live_rate = float(out.get("prdy_ctrt") or 0) if out.get("prdy_ctrt") not in (None, "") else None

    hkey = f"KR:{code}"
    cached_h = _HIST_CACHE.get(hkey)
    if cached_h and (time.time() - cached_h["ts"]) < HIST_TTL_SEC:
        rows_valid = cached_h["rows"]
    else:
        day_url = (
            f"{KIS_BASE_REAL}/uapi/domestic-stock/v1/quotations/inquire-daily-price"
            f"?FID_COND_MRKT_DIV_CODE=J&FID_INPUT_ISCD={code}&FID_PERIOD_DIV_CODE=D&FID_ORG_ADJ_PRC=0"
        )
        day_res = _http_json(day_url, headers={**base_hdrs, "tr_id": "FHKST01010400"}, timeout=7)
        rows = day_res.get("output") or []
        rows_valid = []
        for r in reversed(rows[:30]):
            try:
                dt = str(r.get("stck_bsop_date") or "")
                c = float(r.get("stck_clpr") or 0)
                h = float(r.get("stck_hgpr") or c)
                l = float(r.get("stck_lwpr") or c)
                v = float(r.get("acml_vol") or 0)
                if c > 0:
                    rows_valid.append((dt, c, h, l, v))
            except Exception:
                continue
        if rows_valid:
            _HIST_CACHE[hkey] = {"rows": rows_valid, "ts": time.time()}

    if not rows_valid and live_price <= 0:
        return None

    ind = _compute_indicators(rows_valid, live_price=live_price or None)
    if not ind:
        return None
    if live_rate is not None:
        ind["d1"] = round(live_rate, 2)
    return ind


def _fetch_semi_news():
    url = "https://news.google.com/rss/search?q=NVIDIA+OR+semiconductor+OR+SOXL+stock&hl=en-US&gl=US&ceid=US:en"
    pos_kw = ("surge", "rally", "jump", "beat", "upgrade", "record", "gain", "boom", "soar", "strong", "rise")
    neg_kw = ("tumble", "drop", "fall", "plunge", "stall", "cut", "downgrade", "overvalued", "ban", "tariff", "slump", "fear", "warning", "weak")

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            xml_bytes = resp.read()
        root = ET.fromstring(xml_bytes)
        seen = set()
        items = []
        for item in root.findall("./channel/item"):
            title = (item.findtext("title") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            link = (item.findtext("link") or "").strip()
            if not title:
                continue
            norm = re.sub(r"\W+", "", re.sub(r"\s+[-–—|]\s+[^-–—|]{2,40}$", "", title).lower())
            if norm in seen:
                continue
            seen.add(norm)
            low = title.lower()
            p_hits = sum(1 for k in pos_kw if k in low)
            n_hits = sum(1 for k in neg_kw if k in low)
            sent = "부정" if n_hits > p_hits else ("호재" if p_hits > n_hits else "중립")
            items.append({"title": title, "time": pub[:22], "sentiment": sent, "link": link})
            if len(items) >= 10:
                break
        return items, True
    except Exception:
        return [], False


def _load_history():
    try:
        if HISTORY_PATH.exists():
            return json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    except Exception:
        pass
    return []


def _save_history(days):
    try:
        HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
        HISTORY_PATH.write_text(json.dumps(days[:30], ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _sync_daily_final_picks(top4_candidates, us_results):
    now = _kst_now()
    today_str = now.strftime("%Y-%m-%d")
    is_weekday = now.weekday() < 5
    after_19 = now.hour >= 19

    days = _load_history()
    changed = False

    # Settle prior unsettled days against real high/low/close bars
    for day in days:
        if day.get("date", "") < today_str and not day.get("settled"):
            settled_items = []
            realized_list = []
            hits_tp = 0
            hits_sl = 0
            for p in day.get("picks", []):
                sym = p["ticker"]
                q = us_results.get(sym)
                if not q:
                    settled_items.append({"ticker": sym, "result": "미확인", "realizedPct": None, "closePct": None})
                    continue
                bar = q.get("lastBar") or {}
                hi = float(bar.get("high") or q["price"])
                lo = float(bar.get("low") or q["price"])
                cl = float(bar.get("close") or q["price"])
                buy = float(p["buy"])
                tp = float(p["target"])
                sl = float(p["stop"])
                close_pct = round(((cl - buy) / buy) * 100.0, 2) if buy > 0 else 0.0

                if hi >= tp:
                    rp = round(((tp - buy) / buy) * 100.0, 2)
                    res = "익절"
                    hits_tp += 1
                elif lo <= sl:
                    rp = round(((sl - buy) / buy) * 100.0, 2)
                    res = "손절"
                    hits_sl += 1
                else:
                    rp = close_pct
                    res = "종가"
                realized_list.append(rp)
                settled_items.append({"ticker": sym, "result": res, "realizedPct": rp, "closePct": close_pct})

            avg_realized = round(sum(realized_list) / len(realized_list), 2) if realized_list else 0.0
            day["settled"] = True
            day["settledAtKst"] = _kst_now_str()
            day["settlement"] = {
                "targetHits": hits_tp,
                "stopHits": hits_sl,
                "avgRealizedPct": avg_realized,
                "items": settled_items,
            }
            changed = True

    # Lock today's 4 picks at >= 19:00 KST on weekdays
    today_entry = next((d for d in days if d.get("date") == today_str), None)
    if is_weekday and after_19 and not today_entry and top4_candidates:
        today_entry = {
            "date": today_str,
            "selectedAtKst": _kst_now_str(),
            "session": _us_session_label(),
            "settled": False,
            "picks": [
                {
                    "ticker": c["ticker"],
                    "name": c["name"],
                    "weight": "25.0%",
                    "buy": c["price"],
                    "target": c["target"],
                    "stop": c["stop"],
                    "rr": c["rr"],
                    "d1": c["d1"],
                    "signals": c.get("signals", []),
                    "status": "19:00 고정 선정",
                }
                for c in top4_candidates
            ],
        }
        days.insert(0, today_entry)
        changed = True

    if changed:
        _save_history(days)

    if today_entry:
        active_picks = today_entry["picks"]
        locked_info = f"{today_entry['selectedAtKst']} 고정 선정 완료"
    elif days:
        active_picks = days[0]["picks"]
        locked_info = f"직전 고정 선정 ({days[0]['date']}) · 다음 고정 평일 19:00 KST"
    else:
        active_picks = [
            {
                "ticker": c["ticker"],
                "name": c["name"],
                "weight": "25.0%",
                "buy": c["price"],
                "target": c["target"],
                "stop": c["stop"],
                "rr": c["rr"],
                "d1": c["d1"],
                "signals": c.get("signals", []),
                "status": "19:00 전 실시간 기준",
            }
            for c in top4_candidates
        ]
        locked_info = "평일 19:00 KST에 자동 고정 저장 · 다음 날 장 마감 후 결산"

    return active_picks, locked_info, days


def build_analyzer_payload(force_refresh=False):
    now = time.time()
    if (
        not force_refresh
        and _DATA_CACHE["payload"] is not None
        and (now - _DATA_CACHE["ts"]) < CACHE_TTL_SEC
    ):
        return _DATA_CACHE["payload"]

    appkey = os.environ.get("KIS_APP_KEY", "").strip()
    appsecret = os.environ.get("KIS_APP_SECRET", "").strip()

    if not appkey or not appsecret:
        return {
            "ok": False,
            "error": "Render 환경변수에 KIS_APP_KEY / KIS_APP_SECRET이 설정되지 않았습니다.",
            "updatedAtKst": _kst_now_str(),
            "session": _us_session_label(),
        }

    try:
        token = _get_kis_token(appkey, appsecret)
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc),
            "updatedAtKst": _kst_now_str(),
            "session": _us_session_label(),
        }

    us_results = {}
    us_errors = {}
    kr_results = []
    kr_errors = {}

    def _run_us(item):
        sym, excd, name, cat = item
        try:
            res = _fetch_us_stock(sym, excd, token, appkey, appsecret)
            if res:
                res["ticker"] = sym
                res["name"] = name
                res["category"] = cat
                return sym, res, None
            return sym, None, "시세 없음"
        except Exception as e:
            return sym, None, str(e)

    def _run_kr(item):
        code, name = item
        try:
            res = _fetch_kr_stock(code, token, appkey, appsecret)
            if res:
                res["code"] = code
                res["name"] = name
                return code, res, None
            return code, None, "시세 없음"
        except Exception as e:
            return code, None, str(e)

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        news_fut = ex.submit(_fetch_semi_news)
        us_futs = [ex.submit(_run_us, item) for item in US_UNIVERSE]
        kr_futs = [ex.submit(_run_kr, item) for item in KR_SEMIS]

        for fut in us_futs:
            sym, res, err = fut.result()
            if res:
                us_results[sym] = res
            elif err:
                us_errors[sym] = err

        for fut in kr_futs:
            code, res, err = fut.result()
            if res:
                kr_results.append(res)
            elif err:
                kr_errors[code] = err

        news_items, news_ok = news_fut.result()

    if not us_results and not kr_results:
        first_err = next(iter(us_errors.values()), None) or next(iter(kr_errors.values()), "시세 조회 실패")
        return {
            "ok": False,
            "error": f"KIS 실전 API 시세 조회 실패: {first_err}",
            "updatedAtKst": _kst_now_str(),
            "session": _us_session_label(),
        }

    # --- Tab 1: 오늘 후보 ($5+, Breakout + Volume Explosion + Short Squeeze, TP <= +5%) ---
    cand_pool = [
        v for v in us_results.values()
        if v["category"] != "etf" and v["price"] >= 5.0
    ]
    for c in cand_pool:
        signals = []
        is_squeeze = c["ticker"] in SHORT_SQUEEZE_SET
        is_breakout = c["breakoutPct"] >= -2.5
        is_vol_burst = c["volRatio"] >= 1.5

        if is_breakout:
            signals.append("📈 10일 돌파" if c["breakoutPct"] >= 0 else "📈 돌파 임박")
        if is_vol_burst:
            signals.append(f"⚡ 거래량 폭발 {c['volRatio']}x")
        if is_squeeze and c["d1"] > 0:
            signals.append("🔥 숏스퀴즈 후보")
        if not signals:
            signals.append("모멘텀 관찰")
        c["signals"] = signals

        breakout_pts = 8.0 if c["breakoutPct"] >= 0 else (4.0 if c["breakoutPct"] >= -2.5 else 0.0)
        vol_pts = min(15.0, max(0.0, (c["volRatio"] - 1.0) * 6.0))
        squeeze_pts = 5.0 if (is_squeeze and c["d1"] >= 1.0) else 0.0
        rsi_penalty = max(0.0, (c["rsi"] - 78.0) * 0.5)
        c["score"] = round(c["d1"] * 1.8 + c["d5"] * 0.4 + breakout_pts + vol_pts + squeeze_pts - rsi_penalty, 2)

        raw_tp = c["price"] + 0.6 * c["atr14"]
        target = min(c["price"] * 1.05, max(c["price"] * 1.02, raw_tp))
        raw_sl = c["price"] - 0.5 * c["atr14"]
        stop = max(c["price"] * 0.95, min(c["price"] * 0.98, raw_sl))

        c["target"] = round(target, 2)
        c["stop"] = round(stop, 2)
        c["targetPct"] = round(((target - c["price"]) / c["price"]) * 100.0, 2)
        c["stopPct"] = round(((stop - c["price"]) / c["price"]) * 100.0, 2)
        risk = max(0.01, c["price"] - c["stop"])
        c["rr"] = round((c["target"] - c["price"]) / risk, 2)

    candidates = sorted(cand_pool, key=lambda x: x["score"], reverse=True)[:8]

    # --- Tab 2: 지금 오르는 것 (d1 > 0 AND R:R >= 1.0 strictly) ---
    surge = []
    for c in sorted([x for x in cand_pool if x["d1"] > 0], key=lambda x: x["d1"], reverse=True):
        raw_target = c["high10d"] if c["high10d"] > c["price"] * 1.01 else c["price"] * 1.05
        target_s = round(min(raw_target, c["price"] * 1.05), 2)
        stop_s = round(max(c["price"] * 0.95, min(c["price"] * 0.98, c["price"] - 0.5 * c["atr14"])), 2)
        reward = max(0.0, target_s - c["price"])
        risk = max(0.01, c["price"] - stop_s)
        rr = round(reward / risk, 2)
        if rr < 1.0:
            continue
        surge.append(
            {
                "ticker": c["ticker"],
                "name": c["name"],
                "price": c["price"],
                "d1": c["d1"],
                "d5": c["d5"],
                "high10d": target_s,
                "atr14": c["atr14"],
                "stop": stop_s,
                "rr": rr,
                "rsi": c["rsi"],
                "volRatio": c["volRatio"],
                "signals": c["signals"],
            }
        )
        if len(surge) >= 8:
            break

    # --- Tab 3: 최종 선정 4가지 (19:00 KST fixed + next-day settlement) ---
    top4 = [c for c in candidates if c["rr"] >= 1.0][:4] or candidates[:4]
    final_picks, locked_info, history_days = _sync_daily_final_picks(top4, us_results)

    # --- Tab 4: SOXL 판단 ---
    us_semis = [v for v in us_results.values() if v["category"] == "semi"]
    all_semi_d1 = [x["d1"] for x in us_semis] + [x["d1"] for x in kr_results]
    up_cnt = sum(1 for x in all_semi_d1 if x > 0)
    down_cnt = sum(1 for x in all_semi_d1 if x < 0)
    breadth_score = round(((up_cnt - down_cnt) / len(all_semi_d1)) * 100.0, 1) if all_semi_d1 else 0.0

    if us_semis:
        avg_d1 = sum(x["d1"] for x in us_semis) / len(us_semis)
        avg_d5 = sum(x["d5"] for x in us_semis) / len(us_semis)
        momentum_score = round(max(-100.0, min(100.0, avg_d1 * 18.0 + avg_d5 * 6.0)), 1)
    else:
        momentum_score = 0.0

    if kr_results:
        kr_avg_d1 = sum(x["d1"] for x in kr_results) / len(kr_results)
        kr_score = round(max(-100.0, min(100.0, kr_avg_d1 * 25.0)), 1)
    else:
        kr_score = 0.0

    pos_n = sum(1 for n in news_items if n["sentiment"] == "호재")
    neg_n = sum(1 for n in news_items if n["sentiment"] == "부정")
    news_score = round(((pos_n - neg_n) / len(news_items)) * 100.0, 1) if news_items else 0.0

    composite = round(
        momentum_score * 0.35 + breadth_score * 0.30 + kr_score * 0.20 + news_score * 0.15,
        1,
    )
    verdict = "SOXL 우위" if composite >= 15 else ("SOXS 우위" if composite <= -15 else "중립 / 관망")

    payload = {
        "ok": True,
        "source": "한국투자증권(KIS) 실전 Open API",
        "updatedAtKst": _kst_now_str(),
        "session": _us_session_label(),
        "soxlScore": composite,
        "soxlVerdict": verdict,
        "candidates": candidates,
        "surge": surge,
        "finalPicks": final_picks,
        "finalLockedInfo": locked_info,
        "finalHistory": history_days,
        "soxl": {
            "score": composite,
            "verdict": verdict,
            "axes": [
                {"name": "미국 반도체 모멘텀 (35%)", "score": momentum_score},
                {"name": "한·미 반도체 확산도 (30%)", "score": breadth_score},
                {"name": "한국 반도체 선행 (20%)", "score": kr_score},
                {"name": "반도체 뉴스 감성 (15%)", "score": news_score},
            ],
            "etfs": {
                "SOXL": us_results.get("SOXL"),
                "SOXS": us_results.get("SOXS"),
            },
            "usSemis": sorted(us_semis, key=lambda x: x["d1"], reverse=True),
            "krSemis": kr_results,
            "headlines": news_items,
        },
        "health": [
            {"name": "KIS 실전 API (미국주식)", "ok": len(us_results) > 0, "detail": f"{len(us_results)}/{len(US_UNIVERSE)}종목"},
            {"name": "KIS 실전 API (국내주식)", "ok": len(kr_results) > 0, "detail": f"{len(kr_results)}/{len(KR_SEMIS)}종목"},
            {"name": "Google News RSS", "ok": news_ok, "detail": f"{len(news_items)}건"},
        ],
    }

    _DATA_CACHE["payload"] = payload
    _DATA_CACHE["ts"] = now
    return payload
