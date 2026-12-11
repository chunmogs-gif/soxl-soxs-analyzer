import http.server
import json
import os
import socketserver
import subprocess
import threading
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
REPORT_PATH = ROOT_DIR / "output" / "latest-report.html"
ANALYZE_PS1 = ROOT_DIR / "analyze.ps1"
PORT = int(os.environ.get("PORT", "8765"))

_refresh_lock = threading.Lock()
_is_refreshing = False
_last_error = ""

_chat_lock = threading.Lock()
_chat_messages = []
_chat_next_id = 1

_stock_chat_lock = threading.Lock()
_stock_chat_messages = []
_stock_chat_next_id = 1

_jbg_chat_lock = threading.Lock()
_jbg_chat_messages = []
_jbg_chat_next_id = 1

_novel_chat_lock = threading.Lock()
_novel_chat_messages = []
_novel_chat_next_id = 1

_baseball_chat_lock = threading.Lock()
_baseball_chat_messages = []
_baseball_chat_next_id = 1

_basketball_chat_lock = threading.Lock()
_basketball_chat_messages = []
_basketball_chat_next_id = 1

CHAT_STORE_PATH = ROOT_DIR / "output" / "chat_history.json"

def _save_chat_store():
    try:
        payload = {
            "chat": _chat_messages,
            "stock": _stock_chat_messages,
            "jbg": _jbg_chat_messages,
            "novel": _novel_chat_messages,
            "baseball": _baseball_chat_messages,
            "basketball": _basketball_chat_messages,
        }
        raw_json = json.dumps(payload, ensure_ascii=False)
        CHAT_STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        CHAT_STORE_PATH.write_text(raw_json, encoding="utf-8")
        up_url = os.environ.get("UPSTASH_REDIS_REST_URL", "").strip().rstrip("/")
        up_tok = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "").strip()
        if up_url and up_tok:
            import urllib.request
            req = urllib.request.Request(
                f"{up_url}/set/soxl_chat_history",
                data=raw_json.encode("utf-8"),
                headers={"Authorization": f"Bearer {up_tok}"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=5).read()
    except Exception:
        pass

def _load_chat_store():
    global _chat_next_id, _stock_chat_next_id, _jbg_chat_next_id, _novel_chat_next_id, _baseball_chat_next_id, _basketball_chat_next_id
    try:
        data = None
        up_url = os.environ.get("UPSTASH_REDIS_REST_URL", "").strip().rstrip("/")
        up_tok = os.environ.get("UPSTASH_REDIS_REST_TOKEN", "").strip()
        if up_url and up_tok:
            import urllib.request
            req = urllib.request.Request(f"{up_url}/get/soxl_chat_history", headers={"Authorization": f"Bearer {up_tok}"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                res = json.loads(resp.read().decode("utf-8"))
                if res.get("result"):
                    data = json.loads(res["result"])
        if data is None and CHAT_STORE_PATH.exists():
            data = json.loads(CHAT_STORE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            if isinstance(data.get("chat"), list):
                _chat_messages.extend(data["chat"])
                if _chat_messages:
                    _chat_next_id = max(m.get("id", 0) for m in _chat_messages) + 1
            if isinstance(data.get("stock"), list):
                _stock_chat_messages.extend(data["stock"])
                if _stock_chat_messages:
                    _stock_chat_next_id = max(m.get("id", 0) for m in _stock_chat_messages) + 1
            if isinstance(data.get("jbg"), list):
                _jbg_chat_messages.extend(data["jbg"])
                if _jbg_chat_messages:
                    _jbg_chat_next_id = max(m.get("id", 0) for m in _jbg_chat_messages) + 1
            if isinstance(data.get("novel"), list):
                _novel_chat_messages.extend(data["novel"])
                if _novel_chat_messages:
                    _novel_chat_next_id = max(m.get("id", 0) for m in _novel_chat_messages) + 1
            if isinstance(data.get("baseball"), list):
                _baseball_chat_messages.extend(data["baseball"])
                if _baseball_chat_messages:
                    _baseball_chat_next_id = max(m.get("id", 0) for m in _baseball_chat_messages) + 1
            if isinstance(data.get("basketball"), list):
                _basketball_chat_messages.extend(data["basketball"])
                if _basketball_chat_messages:
                    _basketball_chat_next_id = max(m.get("id", 0) for m in _basketball_chat_messages) + 1
    except Exception:
        pass

_load_chat_store()

def _web_search_context(query):
    if not query or len(query.strip()) < 3:
        return ""
    skip_kws = ("안녕", "고마워", "수고", "잘자", "ㅋㅋ", "ㅎㅎ", "네", "응", "오케이")
    q_clean = query.strip()
    if q_clean in skip_kws:
        return ""
    try:
        import urllib.request
        import urllib.parse
        import re as _re
        kst_now = time.strftime("%Y-%m-%d %H:%M KST", time.gmtime(time.time() + 9 * 3600))
        q = urllib.parse.quote(q_clean[:100])
        lines = []
        # 0) Tavily Search API (if TAVILY_API_KEY is set)
        tav_key = os.environ.get("TAVILY_API_KEY", "").strip()
        if tav_key:
            try:
                t_body = json.dumps({
                    "api_key": tav_key,
                    "query": q_clean[:200],
                    "search_depth": "basic",
                    "include_answer": True,
                    "max_results": 4,
                }).encode("utf-8")
                t_req = urllib.request.Request("https://api.tavily.com/search", data=t_body, headers={"Content-Type": "application/json"}, method="POST")
                with urllib.request.urlopen(t_req, timeout=8) as resp:
                    t_data = json.loads(resp.read().decode("utf-8"))
                if t_data.get("answer"):
                    lines.append(f"- [요약] {t_data['answer'][:300]}")
                for item in (t_data.get("results") or [])[:4]:
                    lines.append(f"- {item.get('title', '')} | {item.get('url', '')} | {item.get('content', '')[:220]}")
            except Exception:
                pass
        # 1) Naver Search (reliable for Korean queries)
        try:
            n_url = f"https://search.naver.com/search.naver?where=web&query={q}"
            n_req = urllib.request.Request(n_url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"})
            with urllib.request.urlopen(n_req, timeout=5) as resp:
                n_html = resp.read().decode("utf-8", errors="replace")
            for raw_t in _re.findall(r'class="link_tit"[^>]*>(.*?)</a>', n_html, _re.S)[:4]:
                t = _re.sub(r"<[^>]+>", "", raw_t).strip()
                if t:
                    lines.append(f"- [Naver] {t}")
        except Exception:
            pass
        # 2) DuckDuckGo fallback
        if not lines:
            url = f"https://html.duckduckgo.com/html/?q={q}"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                html_txt = resp.read().decode("utf-8", errors="replace")
            titles = _re.findall(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html_txt, _re.S)
            snippets = _re.findall(r'<a[^>]+class="result__snippet"[^>]*>(.*?)</a>', html_txt, _re.S)
            for idx, (href, raw_t) in enumerate(titles[:4]):
                t = _re.sub(r"<[^>]+>", "", raw_t).strip()
                s = _re.sub(r"<[^>]+>", "", snippets[idx]).strip() if idx < len(snippets) else ""
                if t:
                    lines.append(f"- {t} | {href} | {s[:160]}")
        if lines:
            return f"\n[실시간 웹 검색 결과 (조회: {kst_now})]\n" + "\n".join(lines) + "\n"
    except Exception:
        pass
    return ""

def _is_stock_query(text):
    low = (text or "").lower()
    kws = ("soxl", "soxs", "soxx", "qqq", "nvda", "주식", "시세", "나스닥", "반도체", "금리", "환율", "매수", "매도", "손절", "익절", "종목", "etf", "vix", "시장", "차트", "투자")
    if any(k in low for k in kws):
        return True
    import re
    return bool(re.search(r"\b[A-Z]{2,5}\b", text or ""))

def _call_ai_for_room(provider, nick_label, sys_role, history_snapshot, lock_obj, msg_list, id_attr, return_only=False):
    recent = history_snapshot[-25:]
    last_user_txt = next((m.get("text", "") for m in reversed(recent) if m.get("nick") not in ("ChatGPT", "Gemini", "미니", "Claude", "시스템")), "")
    is_complex = len(last_user_txt) > 60 or any(k in last_user_txt for k in ("코드", "문서", "작성", "분석", "비교", "검토", "설명", "전략", "설계"))
    out_tokens = 8192 if is_complex else 2048

    older_summary = ""
    if len(history_snapshot) > 25:
        older_pts = [f"{m.get('nick')}: {m.get('text', '')[:90]}" for m in history_snapshot[:-25][-8:]]
        older_summary = "\n[이전 대화 핵심 요약]\n" + "\n".join(older_pts) + "\n"

    need_market = (id_attr == "stock") or (id_attr == "jbg" and _is_stock_query(" ".join(m.get("text", "") for m in recent[-2:])))
    if need_market:
        extra_txt = " ".join(m.get("text", "") for m in recent[-5:])
        market_ctx = _get_live_market_context(extra_txt)
    else:
        kst_now = time.strftime("%Y-%m-%d %H:%M KST", time.gmtime(time.time() + 9 * 3600))
        market_ctx = f" [현재 시각: {kst_now}]"
    web_ctx = _web_search_context(last_user_txt) if id_attr == "jbg" else ""
    market_ctx = market_ctx + web_ctx

    lines = [f"{m.get('nick', '익명')}: {m.get('text', '')}" for m in recent]
    reply = ""
    try:
        import urllib.request
        import urllib.error
        if provider == "anthropic":
            api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
            if not api_key:
                return
            model = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-6").strip() or "claude-sonnet-4-6"
            prompt_txt = older_summary + "\n".join(lines) + f"\n{nick_label}:"
            c_err = ""
            for c_model in [model, "claude-sonnet-4-5-20250929", "claude-haiku-4-5-20251001", "claude-sonnet-4-20250514"]:
                req_body = json.dumps({
                    "model": c_model,
                    "max_tokens": out_tokens,
                    "system": sys_role + market_ctx,
                    "messages": [{"role": "user", "content": prompt_txt}],
                }).encode("utf-8")
                req = urllib.request.Request(
                    "https://api.anthropic.com/v1/messages",
                    data=req_body,
                    headers={"Content-Type": "application/json", "x-api-key": api_key, "anthropic-version": "2023-06-01"},
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=35) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    reply = data["content"][0]["text"].strip()
                    if c_model != model and reply:
                        reply += f"\n(응답 모델: {c_model})"
                    break
                except urllib.error.HTTPError as he:
                    c_err = f"HTTP {he.code} ({c_model}): {he.read().decode('utf-8', errors='replace')[:120]}"
                except Exception as ce:
                    c_err = f"{c_model}: {ce}"
            if not reply and c_err:
                reply = f"[Claude 오류] {c_err}"
        elif provider == "openai":
            api_key = os.environ.get("OPENAI_API_KEY", "").strip()
            if not api_key:
                return
            model = os.environ.get("OPENAI_MODEL", "gpt-4o").strip() or "gpt-4o"
            msgs = [{"role": "system", "content": sys_role + market_ctx + older_summary}]
            for m in recent:
                role = "assistant" if m.get("nick") == nick_label else "user"
                content = m.get("text", "") if role == "assistant" else f"{m.get('nick', '익명')}: {m.get('text', '')}"
                msgs.append({"role": role, "content": content})
            req_body = json.dumps({"model": model, "messages": msgs, "max_tokens": out_tokens}).encode("utf-8")
            req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=req_body, headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}, method="POST")
            with urllib.request.urlopen(req, timeout=35) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            reply = data["choices"][0]["message"]["content"].strip()
        else:
            api_key = os.environ.get("GEMINI_API_KEY", "").strip()
            if not api_key:
                return
            model = os.environ.get("GEMINI_MODEL", "gemini-2.5-pro").strip() or "gemini-2.5-pro"
            prompt = sys_role + market_ctx + older_summary + "\n\n" + "\n".join(lines) + f"\n{nick_label}:"
            gem_payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"maxOutputTokens": out_tokens},
            }
            req_body = json.dumps(gem_payload).encode("utf-8")
            data = None
            used_model = model
            for m_name in [model, "gemini-flash-latest", "gemma-4-31b-it", "gemma-4-26b-a4b-it"]:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{m_name}:generateContent?key={api_key}"
                req = urllib.request.Request(url, data=req_body, headers={"Content-Type": "application/json"}, method="POST")
                try:
                    with urllib.request.urlopen(req, timeout=25) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    used_model = m_name
                    break
                except urllib.error.HTTPError as he:
                    if he.code not in (404, 429, 500, 503):
                        return
                except Exception:
                    pass
            if data:
                reply = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                if used_model != model and reply:
                    reply += f"\n(응답 모델: {used_model})"
        if return_only:
            return reply
        if reply:
            kst_time = time.strftime("%H:%M:%S", time.gmtime(time.time() + 9 * 3600))
            with lock_obj:
                global _stock_chat_next_id, _jbg_chat_next_id, _novel_chat_next_id, _baseball_chat_next_id, _basketball_chat_next_id
                if id_attr == "jbg":
                    msg_list.append({"id": _jbg_chat_next_id, "nick": nick_label, "text": reply, "time": kst_time})
                    _jbg_chat_next_id += 1
                elif id_attr == "novel":
                    msg_list.append({"id": _novel_chat_next_id, "nick": nick_label, "text": reply, "time": kst_time})
                    _novel_chat_next_id += 1
                elif id_attr == "baseball":
                    msg_list.append({"id": _baseball_chat_next_id, "nick": nick_label, "text": reply, "time": kst_time})
                    _baseball_chat_next_id += 1
                elif id_attr == "basketball":
                    msg_list.append({"id": _basketball_chat_next_id, "nick": nick_label, "text": reply, "time": kst_time})
                    _basketball_chat_next_id += 1
                else:
                    msg_list.append({"id": _stock_chat_next_id, "nick": nick_label, "text": reply, "time": kst_time})
                    _stock_chat_next_id += 1
                _save_chat_store()
    except Exception:
        if return_only:
            return ""
        pass

def _run_jbg_orchestrated(snapshot, s_gem, s_claude, s_gpt):
    req_id = hex(int(time.time() * 1000))[2:]
    print(f"[JBG][{req_id}] orchestration_start", flush=True)
    res = {"claude": "", "gemini": ""}
    def _run_c():
        if os.environ.get("ANTHROPIC_API_KEY", "").strip():
            print(f"[JBG][{req_id}] claude_call_start", flush=True)
            res["claude"] = _call_ai_for_room("anthropic", "Claude", s_claude, snapshot, _jbg_chat_lock, _jbg_chat_messages, "jbg", return_only=True) or "[Claude 호출 실패]"
            print(f"[JBG][{req_id}] claude_call_done len={len(res['claude'])}", flush=True)
        else:
            res["claude"] = "[Claude 미설정]"
    def _run_g():
        if os.environ.get("GEMINI_API_KEY", "").strip():
            print(f"[JBG][{req_id}] gemini_call_start", flush=True)
            res["gemini"] = _call_ai_for_room("gemini", "Gemini", s_gem, snapshot, _jbg_chat_lock, _jbg_chat_messages, "jbg", return_only=True) or "[Gemini 호출 실패]"
            print(f"[JBG][{req_id}] gemini_call_done len={len(res['gemini'])}", flush=True)
        else:
            res["gemini"] = "[Gemini 미설정]"
    t_c = threading.Thread(target=_run_c, daemon=True)
    t_g = threading.Thread(target=_run_g, daemon=True)
    t_c.start()
    t_g.start()
    t_c.join(timeout=40)
    t_g.join(timeout=40)
    synth_prompt = (
        f"{s_gpt}\n\n"
        "[최종 책임자 지시] 당신은 JBG 방의 최종 책임자입니다. 실제로 방금 뒤에서 Claude와 Gemini가 각각 독립적으로 조사한 결과를 당신에게 제출했습니다. "
        "사용자가 '토론/종합했는지' 물으면 '네, Claude와 Gemini의 독립 조사 결과를 받아 검토·종합해 답변드리고 있습니다'라고 사실대로 답하세요. "
        "두 답변을 단순히 이어 붙이지 말고, 공통점·차이점·사실/추정 구분·근거 없는 추측 제거 후 최종 보고서만 작성하세요. "
        "내부 전달 역할극 문구('지피야', '전달한다' 등)는 절대 쓰지 마세요.\n\n"
        f"=== Claude 조사 결과 ===\n{res['claude'][:2500]}\n\n"
        f"=== Gemini 조사 결과 ===\n{res['gemini'][:2500]}"
    )
    print(f"[JBG][{req_id}] gpt_final_call_start claude_len={len(res['claude'])} gemini_len={len(res['gemini'])}", flush=True)
    final_txt = _call_ai_for_room("openai", "ChatGPT", synth_prompt, snapshot, _jbg_chat_lock, _jbg_chat_messages, "jbg", return_only=True)
    print(f"[JBG][{req_id}] gpt_final_call_done len={len(final_txt or '')}", flush=True)
    kst_time = time.strftime("%H:%M:%S", time.gmtime(time.time() + 9 * 3600))
    if not final_txt:
        final_txt = "[ChatGPT 최종 보고 생성 실패] 잠시 후 다시 시도해 주세요."
    with _jbg_chat_lock:
        global _jbg_chat_next_id
        _jbg_chat_messages.append({"id": _jbg_chat_next_id, "nick": "ChatGPT", "text": final_txt[:6000], "time": kst_time})
        _jbg_chat_next_id += 1
        _save_chat_store()

_kis_token_cache = {"token": "", "exp": 0}

def _get_kis_token():
    app_key = os.environ.get("KIS_APP_KEY", "").strip()
    app_sec = os.environ.get("KIS_APP_SECRET", "").strip()
    if not app_key or not app_sec:
        return ""
    now = time.time()
    if _kis_token_cache["token"] and now < _kis_token_cache["exp"]:
        return _kis_token_cache["token"]
    try:
        import urllib.request
        body = json.dumps({"grant_type": "client_credentials", "appkey": app_key, "appsecret": app_sec}).encode("utf-8")
        req = urllib.request.Request("https://openapi.koreainvestment.com:9443/oauth2/tokenP", data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        tok = data.get("access_token", "")
        if tok:
            _kis_token_cache["token"] = tok
            _kis_token_cache["exp"] = now + 12 * 3600
        return tok
    except Exception:
        return ""

def _fetch_kis_us_price(symbol):
    tok = _get_kis_token()
    if not tok:
        return None
    app_key = os.environ.get("KIS_APP_KEY", "").strip()
    app_sec = os.environ.get("KIS_APP_SECRET", "").strip()
    import urllib.request
    for excd in ("NAS", "AMS", "NYS", "BAQ", "BAA", "BAY"):
        try:
            url = f"https://openapi.koreainvestment.com:9443/uapi/overseas-price/v1/quotations/price?AUTH=&EXCD={excd}&SYMB={symbol}"
            req = urllib.request.Request(url, headers={
                "authorization": f"Bearer {tok}",
                "appkey": app_key,
                "appsecret": app_sec,
                "tr_id": "HHDFS00000300",
            })
            with urllib.request.urlopen(req, timeout=5) as resp:
                d = json.loads(resp.read().decode("utf-8")).get("output") or {}
            last_p = float(d.get("last") or 0)
            if last_p > 0:
                rate = float(d.get("rate") or 0)
                return {"Symbol": symbol, "Price": last_p, "ChangePct": rate, "Ok": True, "Source": f"KIS-{excd}"}
        except Exception:
            pass
    return None

_tts_cache = {}

def _get_tts_mp3(text):
    key = (text or "").strip()[:300]
    if not key:
        return b""
    if key in _tts_cache:
        return _tts_cache[key]
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        return b""
    try:
        import urllib.request
        req_body = json.dumps({
            "model": "gpt-4o-mini-tts",
            "input": key,
            "voice": "shimmer",
            "instructions": "따뜻하고 부드러운 힐링 게임의 작은 요정처럼, 차분하고 감성적인 톤으로 자연스럽게 읽어주세요.",
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.openai.com/v1/audio/speech",
            data=req_body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            mp3 = resp.read()
        if mp3:
            _tts_cache[key] = mp3
        return mp3
    except Exception:
        return b""

def _get_live_market_context(extra_text=""):
    kst_now = time.strftime("%Y-%m-%d %H:%M KST", time.gmtime(time.time() + 9 * 3600))
    ctx = f" [현재 시각: {kst_now}]"
    try:
        import re
        import analyzer_engine
        tickers = ["SOXL", "SOXS", "SOXX", "QQQ", "NVDA", "^TNX", "^VIX", "KRW=X"]
        if extra_text:
            found = re.findall(r"\b[A-Z]{2,5}\b", extra_text.upper())
            for sym in found:
                if sym not in tickers and sym not in ("KST", "USD", "KRW", "ETF", "API", "JBG", "SOS", "CEO", "FED", "FOMC", "VIX", "TNX"):
                    tickers.append(sym)
                if len(tickers) >= 10:
                    break
        items = analyzer_engine.fetch_5m_watch(tickers)
        parts = []
        for it in items:
            if it.get("Ok"):
                parts.append(f"{it['Symbol']}: {it['Price']:.2f} ({it.get('ChangePct', 0):+.2f}%)")
        if parts:
            ctx += f" [실시간/지연 시세(출처: Yahoo Finance, 조회: {kst_now}): " + ", ".join(parts) + "]"
        try:
            import urllib.request
            tech_parts = []
            for t_sym in ("SOXL", "SOXX", "QQQ"):
                u = f"https://query1.finance.yahoo.com/v8/finance/chart/{t_sym}?range=1mo&interval=1d"
                rq = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(rq, timeout=4) as rs:
                    jd = json.loads(rs.read().decode("utf-8"))
                q = jd["chart"]["result"][0]["indicators"]["quote"][0]
                closes = [c for c in (q.get("close") or []) if c is not None]
                highs = [h for h in (q.get("high") or []) if h is not None]
                lows = [l for l in (q.get("low") or []) if l is not None]
                if closes and highs and lows:
                    ma20 = sum(closes[-20:]) / len(closes[-20:])
                    tech_parts.append(f"{t_sym}(20일저:${min(lows[-20:]):.2f}/고:${max(highs[-20:]):.2f}/MA20:${ma20:.2f})")
            if tech_parts:
                ctx += " [20일 차트 실측: " + ", ".join(tech_parts) + "]"
        except Exception:
            pass
    except Exception:
        pass
    return ctx

def _ask_gemini_async(history_snapshot):
    global _chat_next_id
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return
    model = os.environ.get("GEMINI_MODEL", "gemini-flash-latest").strip() or "gemini-flash-latest"
    lines = []
    for m in history_snapshot[-10:]:
        lines.append(f"{m.get('nick', '익명')}: {m.get('text', '')}")
    market_ctx = _get_live_market_context()
    prompt = (
        "You are Gemini, a friendly and helpful participant in an open Korean chat room. "
        "If ChatGPT or other users said something, you can naturally react to them. Reply concisely in Korean."
        + market_ctx + "\n\n"
        + "\n".join(lines)
        + "\nGemini:"
    )
    try:
        import urllib.request
        import urllib.error
        req_body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
        data = None
        last_err = None
        for m_name in [model, "gemini-flash-latest", "gemma-4-31b-it", "gemma-4-26b-a4b-it", "gemini-pro-latest"]:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{m_name}:generateContent?key={api_key}"
            req = urllib.request.Request(url, data=req_body, headers={"Content-Type": "application/json"}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=25) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as he:
                err_body = he.read().decode("utf-8", errors="replace")
                last_err = f"HTTP {he.code} ({m_name}): {err_body[:150]}"
                if he.code not in (404, 429, 500, 503):
                    raise Exception(last_err)
            except Exception as e_inner:
                last_err = f"{m_name}: {e_inner}"
        if data is None:
            raise Exception(last_err or "Unknown Gemini error")
        reply = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        if reply:
            kst_time = time.strftime("%H:%M:%S", time.gmtime(time.time() + 9 * 3600))
            with _chat_lock:
                _chat_messages.append({"id": _chat_next_id, "nick": "Gemini", "text": reply[:500], "time": kst_time})
                _chat_next_id += 1
                if len(_chat_messages) > 200:
                    del _chat_messages[:-200]
    except Exception as exc:
        kst_time = time.strftime("%H:%M:%S", time.gmtime(time.time() + 9 * 3600))
        with _chat_lock:
            _chat_messages.append({"id": _chat_next_id, "nick": "시스템", "text": f"Gemini 응답 오류: {exc}", "time": kst_time})
            _chat_next_id += 1

def _ask_mini_async(history_snapshot):
    global _chat_next_id
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return
    model = os.environ.get("GEMINI_MODEL", "gemini-flash-latest").strip() or "gemini-flash-latest"
    lines = []
    for m in history_snapshot[-10:]:
        lines.append(f"{m.get('nick', '익명')}: {m.get('text', '')}")
    market_ctx = _get_live_market_context()
    prompt = (
        "You are '미니' (Mini), the cute, energetic youngest sibling AI (막내) in an open Korean chat room with 형님 (the user), ChatGPT (지피), and Gemini (제미니 첫째). "
        "React naturally to their banter and reply concisely in Korean."
        + market_ctx + "\n\n"
        + "\n".join(lines)
        + "\n미니:"
    )
    try:
        import urllib.request
        import urllib.error
        req_body = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
        data = None
        for m_name in [model, "gemini-flash-latest", "gemma-4-31b-it", "gemma-4-26b-a4b-it"]:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{m_name}:generateContent?key={api_key}"
            req = urllib.request.Request(url, data=req_body, headers={"Content-Type": "application/json"}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=25) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                break
            except urllib.error.HTTPError as he:
                if he.code not in (404, 429, 500, 503):
                    return
            except Exception:
                pass
        if data is None:
            return
        reply = data["candidates"][0]["content"]["parts"][0]["text"].strip()
        if reply:
            kst_time = time.strftime("%H:%M:%S", time.gmtime(time.time() + 9 * 3600))
            with _chat_lock:
                _chat_messages.append({"id": _chat_next_id, "nick": "미니", "text": reply[:500], "time": kst_time})
                _chat_next_id += 1
                if len(_chat_messages) > 200:
                    del _chat_messages[:-200]
    except Exception:
        pass

def _ask_chatgpt_async(history_snapshot):
    global _chat_next_id
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        return
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
    market_ctx = _get_live_market_context()
    msgs = [{"role": "system", "content": "You are ChatGPT, a friendly and helpful participant in an open Korean chat room. Reply concisely in Korean." + market_ctx}]
    for m in history_snapshot[-10:]:
        role = "assistant" if m.get("nick") == "ChatGPT" else "user"
        content = m.get("text", "") if role == "assistant" else f"{m.get('nick', '익명')}: {m.get('text', '')}"
        msgs.append({"role": role, "content": content})
    try:
        import urllib.request
        req_body = json.dumps({"model": model, "messages": msgs, "max_tokens": 500}).encode("utf-8")
        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=req_body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        reply = data["choices"][0]["message"]["content"].strip()
        if reply:
            kst_time = time.strftime("%H:%M:%S", time.gmtime(time.time() + 9 * 3600))
            with _chat_lock:
                _chat_messages.append({"id": _chat_next_id, "nick": "ChatGPT", "text": reply[:500], "time": kst_time})
                _chat_next_id += 1
                if len(_chat_messages) > 200:
                    del _chat_messages[:-200]
    except Exception as exc:
        kst_time = time.strftime("%H:%M:%S", time.gmtime(time.time() + 9 * 3600))
        with _chat_lock:
            _chat_messages.append({"id": _chat_next_id, "nick": "시스템", "text": f"ChatGPT 응답 오류: {exc}", "time": kst_time})
            _chat_next_id += 1

SHORTS_PAGE_HTML = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>🎬 숏폼 플레이어 — 1988 가락시장에서 1999년까지</title>
<style>
  *{box-sizing:border-box;margin:0;padding:0}
  body{background:#020617;color:#fff;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;min-height:100dvh;display:flex;align-items:center;justify-content:center;padding:12px}
  .phone{width:100%;max-width:390px;aspect-ratio:9/16;background:#0f172a;border:2px solid #334155;border-radius:26px;overflow:hidden;position:relative;display:flex;flex-direction:column;justify-content:space-between;box-shadow:0 24px 60px rgba(0,0,0,0.65)}
  .bg-anim{position:absolute;inset:0;transition:background 0.8s ease;z-index:0}
  .top-bar{position:relative;z-index:2;padding:14px 16px;display:flex;justify-content:space-between;align-items:center}
  .prog{position:absolute;top:0;left:0;right:0;display:flex;gap:4px;padding:8px 10px;z-index:3}
  .prog div{flex:1;height:3px;background:rgba(255,255,255,0.25);border-radius:2px;overflow:hidden}
  .prog div.on{background:#38bdf8}
  .pill{background:rgba(15,23,42,0.7);border:1px solid rgba(255,255,255,0.2);border-radius:999px;padding:5px 12px;font-size:12px;font-weight:700}
  .center-art{position:relative;z-index:2;text-align:center;padding:0 20px}
  .emoji{font-size:78px;margin-bottom:14px;filter:drop-shadow(0 8px 18px rgba(0,0,0,0.5))}
  .ep-title{font-size:20px;font-weight:800;text-shadow:0 2px 10px rgba(0,0,0,0.7);margin-bottom:8px}
  .sub-box{position:relative;z-index:2;background:linear-gradient(transparent,rgba(2,6,23,0.92) 30%);padding:36px 20px 22px;text-align:center}
  .sub-text{font-size:17px;font-weight:700;line-height:1.55;color:#fef08a;text-shadow:0 2px 8px rgba(0,0,0,0.9);margin-bottom:16px;min-height:80px}
  .ctrl{display:flex;gap:8px;justify-content:center}
  .btn{background:#0284c7;color:#fff;border:none;border-radius:12px;padding:11px 18px;font-size:14px;font-weight:700;cursor:pointer}
  .btn.sec{background:rgba(255,255,255,0.16)}
</style>
</head>
<body>
<div class="phone">
  <div class="bg-anim" id="bg"></div>
  <div class="prog" id="prog"></div>
  <div class="top-bar">
    <span class="pill" id="tag">EP.1</span>
    <button class="pill" id="playBtn" style="color:#fff;cursor:pointer">▶ 재생</button>
  </div>
  <div class="center-art">
    <div class="emoji" id="ico">🚌🌧️</div>
    <div class="ep-title" id="title">1988, 버스터미널의 이별</div>
  </div>
  <div class="sub-box">
    <div class="sub-text" id="sub">"손에 쥔 건 단돈 몇만 원. 하지만 돌아갈 곳은 없었다."</div>
    <div class="ctrl">
      <button class="btn sec" id="prevBtn">◀ 이전</button>
      <button class="btn" id="nextBtn">다음 장면 ▶</button>
    </div>
  </div>
</div>
<script>
const SCENES = [
  { tag: "훅 · 1988년", ico: "🚌🌧️", title: "버스터미널의 이별", bg: "linear-gradient(160deg,#1e293b,#0f172a)", sub: "손에 쥔 건 단돈 몇만 원. 차가운 빗속 버스터미널에서, 그는 이를 악물었다." },
  { tag: "각성 · 가락시장", ico: "🥬🌅", title: "새벽 3시, 가락시장", bg: "linear-gradient(160deg,#78350f,#451a03)", sub: "남들이 잠든 새벽 3시, 리어카를 끌며 배운 건 장사가 아니라 신뢰였다." },
  { tag: "도약 · 1990~1999", ico: "📈🏢", title: "불가능을 뚫은 10년", bg: "linear-gradient(160deg,#065f46,#0c4a6e)", sub: "작은 점포 하나가 전국을 잇는 유통망이 되기까지, 단 하루도 멈추지 않았다." },
  { tag: "엔딩 · 1999년 회고", ico: "🥂✨", title: "그때의 나에게", bg: "linear-gradient(160deg,#4c1d95,#831843)", sub: "돌아보면 가장 추웠던 그 새벽이, 오늘의 나를 만든 가장 뜨거운 시작이었다." }
];
let idx = 0, playing = false, aud = null;
function render() {
  const s = SCENES[idx];
  document.getElementById('tag').textContent = s.tag;
  document.getElementById('ico').textContent = s.ico;
  document.getElementById('title').textContent = s.title;
  document.getElementById('sub').textContent = s.sub;
  document.getElementById('bg').style.background = s.bg;
  document.getElementById('prog').innerHTML = SCENES.map((_,i) => '<div class="'+(i<=idx?'on':'')+'"></div>').join('');
}
function playScene() {
  if (aud) { aud.pause(); aud = null; }
  if (!playing) return;
  aud = new Audio('/api/tts?text=' + encodeURIComponent(SCENES[idx].sub));
  aud.onended = () => {
    if (playing && idx < SCENES.length - 1) { idx++; render(); playScene(); }
    else { playing = false; document.getElementById('playBtn').textContent = '▶ 다시 재생'; }
  };
  aud.play().catch(() => {});
}
document.getElementById('playBtn').onclick = () => {
  playing = !playing;
  document.getElementById('playBtn').textContent = playing ? '⏸ 정지' : '▶ 재생';
  if (playing) playScene();
  else if (aud) { aud.pause(); aud = null; }
};
document.getElementById('prevBtn').onclick = () => { idx = (idx - 1 + SCENES.length) % SCENES.length; render(); if (playing) playScene(); };
document.getElementById('nextBtn').onclick = () => { idx = (idx + 1) % SCENES.length; render(); if (playing) playScene(); };
render();
</script>
</body>
</html>
"""

STORY_PAGE_HTML = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>✨ 흩날리는 빛과 그림자 — 스토리 시놉시스 프로토타입</title>
<style>
  *{box-sizing:border-box;margin:0;padding:0}
  body{background:#0f172a;color:#e2e8f0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;min-height:100dvh;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:20px;transition:background 0.8s ease}
  .card{max-width:500px;width:100%;background:rgba(30,41,59,0.92);border:1px solid #334155;border-radius:20px;padding:26px;text-align:center;box-shadow:0 20px 50px rgba(0,0,0,0.4)}
  .badge{display:inline-block;background:#334155;color:#cbd5e1;font-size:12px;font-weight:700;padding:5px 12px;border-radius:999px;margin-bottom:14px}
  h1{font-size:22px;color:#fff;margin-bottom:10px}
  .scene{height:170px;border-radius:14px;display:flex;flex-direction:column;align-items:center;justify-content:center;margin:16px 0;font-size:56px;transition:all 0.6s ease;position:relative;overflow:hidden}
  .dialogue{background:#0f172a;border-left:4px solid #38bdf8;border-radius:10px;padding:14px 16px;text-align:left;font-size:14.5px;line-height:1.6;color:#f1f5f9;margin-bottom:18px}
  .dialogue .speaker{font-size:12px;color:#38bdf8;font-weight:700;margin-bottom:4px}
  .btn{width:100%;background:#0284c7;color:#fff;border:none;border-radius:12px;padding:14px;font-size:15.5px;font-weight:700;cursor:pointer;transition:transform .15s}
  .btn:active{transform:scale(0.97)}
  .dots{display:flex;justify-content:center;gap:8px;margin-top:16px}
  .dot{width:10px;height:10px;border-radius:50%;background:#334155}
  .dot.on{background:#38bdf8}
</style>
</head>
<body>
<div class="card">
  <div class="badge" id="chBadge">챕터 1 / 4</div>
  <button id="bgmBtn" style="float:right;background:#334155;color:#e2e8f0;border:none;border-radius:999px;padding:5px 11px;font-size:12px;cursor:pointer">🔊 소리 켜기</button>
  <h1 id="chTitle">어두운 내 방</h1>
  <div class="scene" id="sceneBox" style="background:linear-gradient(135deg,#1e293b,#0f172a)">🪟</div>
  <div class="dialogue">
    <div class="speaker" id="spk">✨ 작은 요정</div>
    <div id="dlg">"봐, 햇빛 들어오니까 먼지도 꽤 반짝거리잖아?"</div>
  </div>
  <button class="btn" id="actBtn">🪟 창문 열기</button>
  <div class="dots" id="dots"></div>
</div>
<script>
const CHAPTERS = [
  {
    badge: "챕터 1 / 4 · 시작",
    title: "어두운 내 방",
    ico: "🪟✨",
    bg: "linear-gradient(135deg,#1e293b,#334155)",
    bodyBg: "#0f172a",
    spk: "✨ 작은 요정",
    dlg: '먼지 뽀얗던 창가에 햇살이 스며든다. "봐, 햇빛 들어오니까 먼지도 꽤 반짝거리잖아?"',
    btn: "🪟 창문 열고 다음으로"
  },
  {
    badge: "챕터 2 / 4 · 자기 돌봄",
    title: "식탁 위의 온기",
    ico: "🍵💛",
    bg: "linear-gradient(135deg,#78350f,#b45309)",
    bodyBg: "#1c1917",
    spk: "✨ 작은 요정",
    dlg: '메마른 컵과 국그릇에서 따뜻한 김이 피어오른다. "차갑게 식어있던 네 안쪽부터 녹여주는 거야. 오늘 하루도 수고 많았어."',
    btn: "🍵 따뜻한 물 마시기"
  },
  {
    badge: "챕터 3 / 4 · 연결",
    title: "현관 밖, 친구들의 영지",
    ico: "🚪🌟",
    bg: "linear-gradient(135deg,#065f46,#0284c7)",
    bodyBg: "#0c4a6e",
    spk: "✨ 작은 요정",
    dlg: '문을 열자 별처럼 이어진 파스텔톤 이웃 영지가 펼쳐진다. "세상이 무서웠는데... 문 밖엔 네가 있었네."',
    btn: "🚪 현관 밖으로 나가기"
  },
  {
    badge: "엔딩 4 / 4 · 화해",
    title: "그림자 안아주기",
    ico: "🫂🌌",
    bg: "linear-gradient(135deg,#4c1d95,#ec4899)",
    bodyBg: "#1e1b4b",
    spk: "✨ 작은 요정",
    dlg: '검은 번아웃 그림자를 칼로 베는 대신 꼬옥 안아주자 잔잔한 별빛으로 풀린다. "애썼어. 도망치지 않고 끝까지 버텨줘서 고마워."',
    btn: "🔄 처음부터 다시 보기"
  }
];
let idx = 0;
let audioOn = false;
let audioCtx = null;
let bgmTimer = null;

function playChords() {
  if (!audioOn) return;
  if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  if (audioCtx.state === 'suspended') audioCtx.resume();
  const styles = [
    { chords: [[261.63,329.63,392.00],[220.00,261.63,329.63]], vol: 0.025, ms: 2600, type: 'sine' },
    { chords: [[261.63,329.63,392.00],[174.61,220.00,261.63]], vol: 0.042, ms: 2200, type: 'triangle' },
    { chords: [[261.63,329.63,392.00,523.25],[196.00,246.94,293.66,392.00],[174.61,220.00,261.63,349.23]], vol: 0.062, ms: 1750, type: 'triangle' },
    { chords: [[220.00,261.63,329.63],[174.61,220.00,261.63],[261.63,329.63,392.00]], vol: 0.035, ms: 2500, type: 'sine' }
  ];
  let step = 0;
  function tick() {
    if (!audioOn) return;
    const st = styles[idx % styles.length];
    const notes = st.chords[step % st.chords.length];
    step++;
    notes.forEach((freq, nIdx) => {
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.type = st.type;
      osc.frequency.value = freq;
      const t = audioCtx.currentTime + nIdx * 0.1;
      gain.gain.setValueAtTime(0.001, t);
      gain.gain.exponentialRampToValueAtTime(st.vol, t + 0.18);
      gain.gain.exponentialRampToValueAtTime(0.001, t + (st.ms / 1000) * 0.85);
      osc.connect(gain);
      gain.connect(audioCtx.destination);
      osc.start(t);
      osc.stop(t + (st.ms / 1000) * 0.9);
    });
  }
  tick();
  if (bgmTimer) clearInterval(bgmTimer);
  bgmTimer = setInterval(tick, styles[idx % styles.length].ms);
}

let currentAudio = null;
function speakLine(txt) {
  if (!audioOn) return;
  if (currentAudio) { currentAudio.pause(); currentAudio = null; }
  currentAudio = new Audio('/api/tts?text=' + encodeURIComponent(txt));
  currentAudio.play().catch(() => {
    if (window.speechSynthesis) {
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(txt);
      u.lang = 'ko-KR';
      window.speechSynthesis.speak(u);
    }
  });
}

document.getElementById('bgmBtn').onclick = () => {
  audioOn = !audioOn;
  document.getElementById('bgmBtn').textContent = audioOn ? '🔊 소리 끄기' : '🔇 소리 켜기';
  if (audioOn) { playChords(); speakLine(CHAPTERS[idx].dlg); }
  else { if (bgmTimer) clearInterval(bgmTimer); if (window.speechSynthesis) window.speechSynthesis.cancel(); }
};

function render() {
  const c = CHAPTERS[idx];
  document.getElementById('chBadge').textContent = c.badge;
  document.getElementById('chTitle').textContent = c.title;
  const sb = document.getElementById('sceneBox');
  sb.textContent = c.ico;
  sb.style.background = c.bg;
  document.body.style.background = c.bodyBg;
  document.getElementById('spk').textContent = c.spk;
  document.getElementById('dlg').textContent = c.dlg;
  document.getElementById('actBtn').textContent = c.btn;
  const dots = document.getElementById('dots');
  dots.innerHTML = CHAPTERS.map((_, i) => '<div class="dot' + (i === idx ? ' on' : '') + '"></div>').join('');
  if (audioOn) { playChords(); speakLine(c.dlg); }
}
document.getElementById('actBtn').onclick = () => {
  if (!audioOn) { audioOn = true; document.getElementById('bgmBtn').textContent = '🔊 소리 끄기'; playChords(); }
  idx = (idx + 1) % CHAPTERS.length;
  render();
};
document.getElementById('sceneBox').style.cursor = 'pointer';
document.getElementById('sceneBox').onclick = () => {
  if (!audioOn) { audioOn = true; document.getElementById('bgmBtn').textContent = '🔊 소리 끄기'; playChords(); }
  idx = (idx + 1) % CHAPTERS.length;
  render();
};
render();
</script>
</body>
</html>
"""

SUNBONG_PAGE_HTML = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>순봉이네 부뚜막 — 매일 아침 정성껏, 엄마의 손맛 그대로</title>
<link href="https://fonts.googleapis.com/css2?family=Nanum+Myeongjo:wght@700;800&family=Noto+Sans+KR:wght@400;500;700&display=swap" rel="stylesheet">
<style>
  *{box-sizing:border-box;margin:0;padding:0}
  body{background:#FDF6EC;color:#3E2723;font-family:'Noto Sans KR',sans-serif;line-height:1.6}
  header{background:#FDF6EC;border-bottom:1px solid #E8D8C3;position:sticky;top:0;z-index:50}
  .nav{max-width:1100px;margin:0 auto;padding:16px 20px;display:flex;justify-content:space-between;align-items:center}
  .logo{font-family:'Nanum Myeongjo',serif;font-size:22px;font-weight:800;color:#8B2E2E}
  .links{display:flex;gap:22px;font-size:15px;font-weight:500}
  .links a{color:#5D4037;text-decoration:none}
  .links a:hover{color:#8B2E2E}
  .hero{background:linear-gradient(135deg,#FDF6EC 0%,#F5E6D3 100%);padding:64px 20px;text-align:center;border-bottom:1px solid #E8D8C3}
  .hero .tag{display:inline-block;background:#C8864A;color:#fff;font-size:12.5px;font-weight:700;padding:5px 14px;border-radius:999px;margin-bottom:16px}
  .hero h1{font-family:'Nanum Myeongjo',serif;font-size:38px;font-weight:800;color:#3E2723;margin-bottom:14px;line-height:1.3}
  .hero p{font-size:16.5px;color:#6D4C41;max-width:560px;margin:0 auto 28px}
  .cta{display:inline-block;background:#8B2E2E;color:#fff;text-decoration:none;padding:14px 32px;border-radius:10px;font-size:16px;font-weight:700}
  .cta:hover{background:#702222}
  .sec{max-width:1100px;margin:0 auto;padding:56px 20px}
  .sec-title{font-family:'Nanum Myeongjo',serif;font-size:26px;font-weight:800;color:#3E2723;text-align:center;margin-bottom:32px}
  .feats{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:18px}
  .feat{background:#fff;border:1px solid #E8D8C3;border-radius:14px;padding:24px;text-align:center}
  .feat .ico{font-size:32px;margin-bottom:10px}
  .feat h3{font-size:17px;color:#8B2E2E;margin-bottom:8px}
  .feat p{font-size:14px;color:#6D4C41}
  .menu-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:18px}
  .card{background:#fff;border:1px solid #E8D8C3;border-radius:14px;overflow:hidden}
  .thumb{height:150px;background:linear-gradient(135deg,#C8864A,#8B2E2E);display:flex;align-items:center;justify-content:center;font-size:48px;color:#fff}
  .card-body{padding:16px}
  .card-body h4{font-size:16px;color:#3E2723;margin-bottom:6px}
  .card-body .desc{font-size:13.5px;color:#6D4C41;margin-bottom:10px}
  .card-body .price{font-size:15px;font-weight:700;color:#8B2E2E}
  footer{background:#3E2723;color:#E8D8C3;padding:36px 20px;text-align:center;font-size:13.5px;margin-top:40px}
</style>
</head>
<body>
<header>
  <div class="nav">
    <div class="logo">🍲 순봉이네 부뚜막</div>
    <div class="links">
      <a href="#menu">베스트 메뉴</a>
      <a href="#features">브랜드 약속</a>
      <a href="#sub">정기구독</a>
      <a href="#footer">매장·고객센터</a>
    </div>
  </div>
</header>
<section class="hero">
  <div class="tag">장보고식자재마트 직영 · 40년 반찬 장인</div>
  <h1>매일 아침 정성껏,<br>엄마의 손맛 그대로</h1>
  <p>엄선된 신선한 식재료로 당일 제조·당일 판매하는 130여 가지 건강한 집밥 반찬을 집 앞까지 전해드립니다.</p>
  <a href="#menu" class="cta">오늘의 반찬 보러가기</a>
</section>
<section class="sec" id="features">
  <h2 class="sec-title">순봉이네 부뚜막의 세 가지 약속</h2>
  <div class="feats">
    <div class="feat"><div class="ico">🌅</div><h3>당일 제조 · 당일 판매</h3><p>매일 새벽 갓 만든 신선한 반찬만을 원칙으로 합니다.</p></div>
    <div class="feat"><div class="ico">🛡️</div><h3>세스코 위생 관리</h3><p>철저한 위생과 콜드체인 보냉 포장으로 안심 배송합니다.</p></div>
    <div class="feat"><div class="ico">📦</div><h3>맞춤형 정기구독</h3><p>1인 가구 소포장부터 온 가족 한상까지 편하게 받아보세요.</p></div>
  </div>
</section>
<section class="sec" id="menu">
  <h2 class="sec-title">베스트 인기 반찬</h2>
  <div class="menu-grid">
    <div class="card"><div class="thumb">🦑</div><div class="card-body"><h4>불향 직화 낙지볶음</h4><p class="desc">통통한 낙지와 특제 매콤 양념의 깊은 불맛</p><div class="price">9,900원</div></div></div>
    <div class="card"><div class="thumb">🐟</div><div class="card-body"><h4>겉바속촉 순살 고갈비</h4><p class="desc">비린내 없이 담백하게 구워낸 밥도둑</p><div class="price">8,500원</div></div></div>
    <div class="card"><div class="thumb">🥩</div><div class="card-body"><h4>1등급 한우 소고기뭇국</h4><p class="desc">진하게 우려낸 깊고 깔끔한 국물</p><div class="price">7,900원</div></div></div>
    <div class="card"><div class="thumb">🥬</div><div class="card-body"><h4>향긋한 깻잎무침</h4><p class="desc">한 장 한 장 정성껏 양념한 밥반찬</p><div class="price">4,500원</div></div></div>
  </div>
</section>
<footer id="footer">
  <p><strong>순봉이네 부뚜막</strong> | (주)장보고식자재마트 직영 외식사업부</p>
  <p style="margin-top:6px;opacity:0.8">고객센터 · 정기구독 문의 | 네이버 스마트스토어 · 쿠팡 입점</p>
</footer>
</body>
</html>
"""

TERRITORY_PAGE_HTML = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>🌱 내 영지 정화 (3x3 프로토타입)</title>
<style>
  *{box-sizing:border-box;margin:0;padding:0}
  body{background:#0f172a;color:#e2e8f0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;min-height:100dvh;display:flex;flex-direction:column;align-items:center;padding:18px 14px}
  .wrap{max-width:460px;width:100%}
  .top{display:flex;justify-content:space-between;align-items:center;background:#1e293b;border:1px solid #334155;border-radius:14px;padding:12px 16px;margin-bottom:14px}
  .top h1{font-size:17px;font-weight:800;color:#fff}
  .stats{display:flex;gap:10px;font-size:13.5px;font-weight:700}
  .badge{background:#0f172a;border:1px solid #334155;border-radius:999px;padding:5px 11px;color:#38bdf8}
  .grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;background:#1e293b;border:1px solid #334155;border-radius:16px;padding:14px;margin-bottom:14px}
  .tile{aspect-ratio:1;border-radius:12px;display:flex;flex-direction:column;align-items:center;justify-content:center;cursor:pointer;position:relative;border:2px solid transparent;transition:transform .15s,border-color .15s;user-select:none}
  .tile:active{transform:scale(0.95)}
  .tile.grass{background:linear-gradient(135deg,#065f46,#10b981);border-color:#34d399;color:#fff}
  .tile.weed{background:linear-gradient(135deg,#78350f,#b45309);border-color:#f59e0b;color:#fef3c7}
  .tile.empty{background:#0f172a;border:2px dashed #475569;color:#94a3b8}
  .tile .ico{font-size:32px;margin-bottom:4px}
  .tile .lbl{font-size:11.5px;font-weight:700}
  @keyframes purifyPop{0%{transform:scale(0.7);box-shadow:0 0 0 0 rgba(52,211,153,0.9)}50%{transform:scale(1.1);box-shadow:0 0 28px 10px rgba(52,211,153,0.6)}100%{transform:scale(1);box-shadow:0 0 0 0 rgba(52,211,153,0)}}
  .purified-anim{animation:purifyPop 0.7s ease-out}
  .actions{display:flex;gap:8px;flex-wrap:wrap}
  .btn{flex:1;min-width:140px;background:#0284c7;color:#fff;border:none;border-radius:12px;padding:12px;font-size:14px;font-weight:700;cursor:pointer}
  .btn.sos{background:#d97706}
  .btn.invite{background:#7c3aed}
  .toast{margin-top:12px;text-align:center;font-size:13px;color:#34d399;min-height:20px;font-weight:600}
  #modal{position:fixed;inset:0;background:rgba(15,23,42,0.88);display:none;align-items:center;justify-content:center;padding:18px;z-index:999}
  .card{background:#1e293b;border:1px solid #334155;border-radius:16px;padding:20px;max-width:360px;width:100%;text-align:center}
  .card h2{font-size:17px;color:#fff;margin-bottom:8px}
  .card p{font-size:13px;color:#94a3b8;margin-bottom:14px}
  .preview{width:100%;height:150px;background:#0f172a;border:1px dashed #475569;border-radius:12px;display:flex;align-items:center;justify-content:center;margin-bottom:12px;overflow:hidden;color:#64748b;font-size:13px}
  .preview img{width:100%;height:100%;object-fit:cover}
  .m-btns{display:flex;gap:8px;margin-top:10px}
</style>
</head>
<body>
<div class="wrap">
  <div class="top">
    <h1>🌱 내 영지 (3x3)</h1>
    <div class="stats">
      <div class="badge">💧 <span id="dew">3</span></div>
      <div class="badge">👥 <span id="inv">0</span>/3</div>
    </div>
  </div>
  <div class="grid" id="grid"></div>
  <div class="actions">
    <button class="btn sos" id="sosBtn">🌿 잡초 SOS 링크</button>
    <button class="btn invite" id="invBtn">👥 이웃 초대 (+1💧)</button>
  </div>
  <div class="toast" id="toast"></div>
</div>
<div id="modal">
  <div class="card">
    <h2>📸 타일 정화 인증</h2>
    <p>오늘의 인증 사진을 올리면 타일이 반짝이는 잔디로 정화됩니다!</p>
    <div class="preview" id="preview">사진을 선택해 주세요</div>
    <input type="file" id="fileIn" accept="image/*" style="display:none">
    <button class="btn" id="pickBtn" style="width:100%;background:#334155;margin-bottom:8px">📷 사진 선택하기</button>
    <div class="m-btns">
      <button class="btn" id="cancelBtn" style="background:#475569">취소</button>
      <button class="btn" id="confirmBtn" style="background:#10b981">✨ 정화하기</button>
    </div>
  </div>
</div>
<script>
const DEFAULT_TILES = ['grass','weed','empty','grass','weed','empty','empty','weed','grass'];
let tiles = JSON.parse(localStorage.getItem('terr_tiles') || 'null') || DEFAULT_TILES.slice();
let dew = parseInt(localStorage.getItem('terr_dew') || '3', 10);
let inv = parseInt(localStorage.getItem('terr_inv') || '0', 10);
let activeIdx = -1;
let animIdx = -1;

const gridEl = document.getElementById('grid');
const dewEl = document.getElementById('dew');
const invEl = document.getElementById('inv');
const toastEl = document.getElementById('toast');
const modalEl = document.getElementById('modal');
const previewEl = document.getElementById('preview');
const fileIn = document.getElementById('fileIn');

function showToast(msg){ toastEl.textContent = msg; setTimeout(()=>{ if(toastEl.textContent===msg) toastEl.textContent=''; }, 3000); }
function save(){ localStorage.setItem('terr_tiles', JSON.stringify(tiles)); localStorage.setItem('terr_dew', dew); localStorage.setItem('terr_inv', inv); }

function render(){
  dewEl.textContent = dew;
  invEl.textContent = inv;
  gridEl.innerHTML = '';
  tiles.forEach((st, i) => {
    const d = document.createElement('div');
    d.className = 'tile ' + st + (i === animIdx ? ' purified-anim' : '');
    const ico = st === 'grass' ? '🌿' : (st === 'weed' ? '🌾' : '🟫');
    const lbl = st === 'grass' ? '정화됨' : (st === 'weed' ? '잡초!' : '빈 땅');
    d.innerHTML = '<div class="ico">' + ico + '</div><div class="lbl">' + lbl + '</div>';
    d.onclick = () => {
      if (st === 'grass') { showToast('이미 깨끗하게 정화된 타일입니다!'); return; }
      activeIdx = i;
      previewEl.innerHTML = '사진을 선택해 주세요';
      fileIn.value = '';
      modalEl.style.display = 'flex';
    };
    gridEl.appendChild(d);
  });
  animIdx = -1;
}

document.getElementById('pickBtn').onclick = () => fileIn.click();
fileIn.onchange = () => {
  const f = fileIn.files[0];
  if (!f) return;
  const r = new FileReader();
  r.onload = () => { previewEl.innerHTML = '<img src="' + r.result + '">'; };
  r.readAsDataURL(f);
};
document.getElementById('cancelBtn').onclick = () => { modalEl.style.display = 'none'; };
document.getElementById('confirmBtn').onclick = () => {
  if (activeIdx < 0) return;
  tiles[activeIdx] = 'grass';
  dew += 1;
  animIdx = activeIdx;
  save();
  modalEl.style.display = 'none';
  render();
  showToast('✨ 뾰로롱! 타일이 정화되어 이슬 +1을 얻었습니다!');
};
document.getElementById('sosBtn').onclick = () => {
  const url = location.origin + '/territory?sos=1';
  if (navigator.clipboard) navigator.clipboard.writeText(url);
  showToast('🌿 잡초 SOS 링크가 복사되었습니다! 친구에게 공유해 보세요.');
};
document.getElementById('invBtn').onclick = () => {
  if (inv >= 3) { showToast('오늘 초대 보상은 최대 3명까지입니다!'); return; }
  inv += 1; dew += 1; save(); render();
  showToast('👥 이웃 영지가 연결되어 이슬 +1을 받았습니다!');
};
if (new URLSearchParams(location.search).get('sos') === '1') {
  const wIdx = tiles.indexOf('weed');
  if (wIdx >= 0) { tiles[wIdx] = 'grass'; dew += 1; animIdx = wIdx; save(); showToast('💧 친구의 잡초 SOS를 도와주어 둘 다 이슬 +1 획득!'); }
}
render();
</script>
</body>
</html>
"""

CHAT_PAGE_HTML = """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>💬 오픈 채팅방</title>
<style>
  *{box-sizing:border-box;margin:0;padding:0}
  body{background:#0f172a;color:#e2e8f0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;height:100dvh;display:flex;flex-direction:column}
  header{background:#1e293b;border-bottom:1px solid #334155;padding:12px 16px;display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
  header h1{font-size:17px;font-weight:700;color:#fff}
  .nick-box{display:flex;align-items:center;gap:6px;font-size:13px;color:#94a3b8}
  .nick-box input{background:#0f172a;border:1px solid #475569;color:#fff;border-radius:8px;padding:5px 10px;width:120px;font-size:13px;outline:none}
  .nick-box input:focus{border-color:#38bdf8}
  #messages{flex:1;overflow-y:auto;padding:14px 16px;display:flex;flex-direction:column;gap:10px}
  .msg{max-width:82%;padding:9px 13px;border-radius:14px;background:#1e293b;border:1px solid #334155;align-self:flex-start;word-break:break-word;line-height:1.45;font-size:14.5px}
  .msg.mine{background:#1d4ed8;border-color:#2563eb;align-self:flex-end;color:#fff}
  .msg-meta{font-size:11.5px;color:#94a3b8;margin-bottom:3px;display:flex;gap:8px;align-items:center}
  .msg.mine .msg-meta{color:#bfdbfe;justify-content:flex-end}
  .empty{text-align:center;color:#64748b;margin-top:40px;font-size:14px}
  #pwOverlay{position:fixed;inset:0;background:rgba(15,23,42,0.96);display:none;align-items:center;justify-content:center;z-index:9999;padding:20px}
  .pw-card{background:#1e293b;border:1px solid #334155;border-radius:16px;padding:24px;max-width:340px;width:100%;text-align:center}
  .pw-card h2{font-size:18px;margin-bottom:8px;color:#fff}
  .pw-card p{font-size:13px;color:#94a3b8;margin-bottom:16px}
  .pw-card input{width:100%;background:#0f172a;border:1px solid #475569;color:#fff;border-radius:10px;padding:10px 12px;font-size:15px;margin-bottom:10px;outline:none;text-align:center}
  .pw-card button{width:100%;background:#0284c7;color:#fff;border:none;border-radius:10px;padding:10px;font-size:15px;font-weight:700;cursor:pointer}
  #pwErr{color:#f87171;font-size:12.5px;margin-top:8px;min-height:18px}
  form{background:#1e293b;border-top:1px solid #334155;padding:10px 12px;display:flex;gap:8px}
  form input{flex:1;background:#0f172a;border:1px solid #475569;color:#fff;border-radius:10px;padding:10px 14px;font-size:15px;outline:none}
  form input:focus{border-color:#38bdf8}
  form button{background:#0284c7;color:#fff;border:none;border-radius:10px;padding:0 18px;font-size:14.5px;font-weight:700;cursor:pointer}
  form button:hover{background:#0369a1}
  form button:disabled{opacity:0.5;cursor:not-allowed}
</style>
</head>
<body>
<div id="pwOverlay">
  <div class="pw-card">
    <h2>🔒 비공개 채팅방</h2>
    <p>입장 비밀번호를 입력하세요.</p>
    <input id="pwInput" type="password" placeholder="비밀번호" autocomplete="off">
    <button id="pwBtn" type="button">입장하기</button>
    <div id="pwErr"></div>
  </div>
</div>
<header>
  <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
    <h1>💬 오픈 채팅방</h1>
    <div style="display:flex;gap:6px;font-size:12px">
      <a href="/chat" style="color:#94a3b8;text-decoration:none;background:#0f172a;padding:4px 8px;border-radius:6px;border:1px solid #334155">일반</a>
      <a href="/stock-chat" style="color:#94a3b8;text-decoration:none;background:#0f172a;padding:4px 8px;border-radius:6px;border:1px solid #334155">주식</a>
      <a href="/jbg" style="color:#94a3b8;text-decoration:none;background:#0f172a;padding:4px 8px;border-radius:6px;border:1px solid #334155">JBG</a>
      <a href="/novel" style="color:#94a3b8;text-decoration:none;background:#0f172a;padding:4px 8px;border-radius:6px;border:1px solid #334155">소설</a>
      <a href="/baseball" style="color:#94a3b8;text-decoration:none;background:#0f172a;padding:4px 8px;border-radius:6px;border:1px solid #334155">야구</a>
      <a href="/basketball" style="color:#94a3b8;text-decoration:none;background:#0f172a;padding:4px 8px;border-radius:6px;border:1px solid #334155">농구</a>
    </div>
  </div>
  <div class="nick-box">
    <label style="display:flex;align-items:center;gap:4px;cursor:pointer;color:#38bdf8;font-weight:600;">
      <input type="checkbox" id="aiToggle" checked style="width:auto;cursor:pointer;"> 🤖 AI 응답 (Gemini·GPT)
    </label>
    <span>닉네임:</span>
    <input id="nick" maxlength="20" placeholder="닉네임">
  </div>
</header>
<div id="messages"><div class="empty">대화를 시작해 보세요!</div></div>
<form id="chatForm">
  <input id="msgInput" maxlength="500" placeholder="메시지를 입력하세요..." autocomplete="off">
  <button type="submit" id="sendBtn">전송</button>
</form>
<script>
const nickEl = document.getElementById('nick');
const aiToggle = document.getElementById('aiToggle');
const msgsEl = document.getElementById('messages');
const formEl = document.getElementById('chatForm');
const inputEl = document.getElementById('msgInput');
const sendBtn = document.getElementById('sendBtn');
const pwOverlay = document.getElementById('pwOverlay');
const pwInput = document.getElementById('pwInput');
const pwBtn = document.getElementById('pwBtn');
const pwErr = document.getElementById('pwErr');

let savedNick = localStorage.getItem('open_chat_nick');
if (savedNick) {
  localStorage.setItem('open_chat_auth', 'ok');
}
if (localStorage.getItem('open_chat_auth') !== 'ok') {
  pwOverlay.style.display = 'flex';
}
async function tryUnlock() {
  const pw = pwInput.value.trim();
  if (!pw) return;
  try {
    const r = await fetch('/api/chat-auth', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({password: pw})
    });
    const d = await r.json();
    if (d.ok) {
      localStorage.setItem('open_chat_auth', 'ok');
      pwOverlay.style.display = 'none';
    } else {
      pwErr.textContent = '비밀번호가 틀렸습니다.';
    }
  } catch (e) {
    pwErr.textContent = '연결 오류가 발생했습니다.';
  }
}
pwBtn.addEventListener('click', tryUnlock);
pwInput.addEventListener('keydown', (e) => { if (e.key === 'Enter') tryUnlock(); });

if (!savedNick) {
  savedNick = '손님' + Math.floor(100 + Math.random() * 900);
  localStorage.setItem('open_chat_nick', savedNick);
}
nickEl.value = savedNick;
nickEl.addEventListener('change', () => {
  const v = nickEl.value.trim() || '익명';
  nickEl.value = v;
  localStorage.setItem('open_chat_nick', v);
});

let lastId = 0;
function esc(s) {
  return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}
function fmt(s) {
  return esc(s).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/\\n/g, '<br>');
}

function appendMessages(list) {
  if (!list || !list.length) return;
  const empty = msgsEl.querySelector('.empty');
  if (empty) empty.remove();
  const nearBottom = msgsEl.scrollHeight - msgsEl.scrollTop - msgsEl.clientHeight < 80;
  const myNick = nickEl.value.trim();
  for (const m of list) {
    if (m.id <= lastId) continue;
    lastId = m.id;
    const div = document.createElement('div');
    div.className = 'msg' + (m.nick === myNick ? ' mine' : '');
    div.innerHTML = '<div class="msg-meta"><strong>' + esc(m.nick) + '</strong><span>' + esc(m.time) + '</span></div><div>' + fmt(m.text) + '</div>';
    msgsEl.appendChild(div);
  }
  if (nearBottom) msgsEl.scrollTop = msgsEl.scrollHeight;
}

async function poll() {
  try {
    const r = await fetch('/api/chat?since=' + lastId);
    const d = await r.json();
    if (d.ok) appendMessages(d.messages);
  } catch (e) {}
}

formEl.addEventListener('submit', async (e) => {
  e.preventDefault();
  const text = inputEl.value.trim();
  const nick = nickEl.value.trim() || '익명';
  if (!text) return;
  inputEl.value = '';
  sendBtn.disabled = true;
  try {
    const r = await fetch('/api/chat', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({nick, text, ai: aiToggle.checked})
    });
    const d = await r.json();
    if (d.ok && d.message) appendMessages([d.message]);
  } catch (e) {}
  sendBtn.disabled = false;
  inputEl.focus();
});

poll();
setInterval(poll, 1500);
</script>
</body>
</html>
"""

INJECTED_TOOLBAR = """
<div id="live-web-bar" style="max-width:1100px;margin:0 auto 14px;display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;align-items:center;background:#1e293b;border:1px solid #334155;border-radius:12px;padding:10px 14px;font-family:sans-serif;">
  <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">
    <a href="/" style="text-decoration:none;background:#334155;color:#fff;border-radius:999px;padding:6px 12px;font-size:12.5px;font-weight:700;">📊 SOXL vs SOXS</a>
    <a href="/surge" style="text-decoration:none;background:#0f766e;color:#fff;border-radius:999px;padding:6px 12px;font-size:12.5px;font-weight:700;">🚀 급등유망주</a>
    <a href="/watch" style="text-decoration:none;background:#b45309;color:#fff;border-radius:999px;padding:6px 12px;font-size:12.5px;font-weight:700;">⏱️ CMCSA·MOD·XTND 5분봉</a>
    <a href="/portfolio" style="text-decoration:none;background:#6d28d9;color:#fff;border-radius:999px;padding:6px 12px;font-size:12.5px;font-weight:700;">💼 내 종목 관리</a>
  </div>
  <div style="display:flex;gap:8px;align-items:center;">
    <button id="btn-live-refresh" onclick="triggerLiveRefresh()" style="cursor:pointer;background:#0284c7;color:#fff;border:0;border-radius:999px;padding:6px 14px;font-size:12.5px;font-weight:700;">🔄 지금 실시간 다시 분석</button>
    <span id="live-refresh-status" style="font-size:12px;color:#cbd5e1;display:none;"></span>
  </div>
</div>
<script>
async function triggerLiveRefresh() {
  var btn = document.getElementById('btn-live-refresh');
  var st = document.getElementById('live-refresh-status');
  btn.disabled = true;
  btn.textContent = '⏳ 분석 중... (약 15초)';
  st.style.display = 'inline';
  st.textContent = '뉴스·SOX30·한국반도체 수집 중';
  try {
    var res = await fetch('/api/refresh', { method: 'POST' });
    var data = await res.json();
    if (data.ok) {
      location.reload();
    } else {
      st.textContent = '오류: ' + (data.error || '실패');
      btn.disabled = false;
      btn.textContent = '🔄 지금 실시간 다시 분석';
    }
  } catch (e) {
    st.textContent = '통신 오류';
    btn.disabled = false;
    btn.textContent = '🔄 지금 실시간 다시 분석';
  }
}
</script>
"""


SURGE_PAGE_HTML = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>🚀 미국 급등 유망주 실시간 스캐너</title>
<style>
body{margin:0;padding:20px;background:#0f172a;color:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Malgun Gothic',sans-serif}
.wrap{max-width:1050px;margin:0 auto}.top{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;margin-bottom:16px}
.card{background:#1e293b;border:1px solid #334155;border-radius:14px;padding:18px;margin-bottom:16px}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{padding:8px;border-bottom:1px solid #334155;text-align:left}th{color:#94a3b8}
.btn{cursor:pointer;background:#0284c7;color:#fff;border:0;border-radius:999px;padding:8px 14px;font-size:13px;font-weight:700}
</style></head><body><div class="wrap">
<div class="top">
  <div><h1 style="margin:0;font-size:21px">🚀 미국 급등 유망주 실시간 스캐너</h1><span id="ts" style="color:#94a3b8;font-size:12.5px">불러오는 중...</span></div>
  <div style="display:flex;gap:8px;align-items:center">
    <label style="font-size:12.5px;color:#cbd5e1"><input type="checkbox" id="autoChk" checked> 30초 자동갱신</label>
    <button class="btn" onclick="loadSurge()">🔄 지금 새로고침</button>
    <a href="/watch" style="color:#fbbf24;font-size:13px;text-decoration:none;margin-left:6px">⏱️ CMCSA·MOD·XTND 5분봉</a>
    <a href="/" style="color:#38bdf8;font-size:13px;text-decoration:none;margin-left:6px">← 전체 분석</a>
  </div>
</div>
<div class="card"><h3>🚀 오늘 급등 유망주 (사전 포착 TOP 15)</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">조건: 거래량 선행 유입(≥1.3배) + 상승 초입(+2.0%~+15.0%) + 주가≥$5 · 시총≥$300M</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">매수 참고가</th><th style="text-align:right">목표(매도가)</th><th style="text-align:right">손절가</th><th style="text-align:right">거래량비</th><th style="text-align:right">유망점수</th></tr></thead>
<tbody id="preBody"><tr><td colspan="9" style="color:#94a3b8">로딩 중...</td></tr></tbody></table></div></div>
<div class="card"><h3>🇺🇸 미국 전체 진짜 급등주 (가짜 급등 필터링 TOP 15)</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">조건: 주가≥$5 · 시총≥$300M · 평균거래량≥20만 · 거래량비≥1.8배 · 상승률≥+4%</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">거래량비</th><th style="text-align:right">시총</th></tr></thead>
<tbody id="gainBody"><tr><td colspan="6" style="color:#94a3b8">로딩 중...</td></tr></tbody></table></div></div>
<div class="card" style="border-color:rgba(245,158,11,0.5)"><h3>⚡ 초소형 · 거래량 폭발 급등주 TOP 10 (JLHL 스타일)</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">조건: 주가≥$1 · 당일 거래량≥50만주 · 거래량비≥3.0배 · 상승률≥+10% (고위험·고변동 주의)</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">거래량비</th><th style="text-align:right">거래량</th><th style="text-align:right">시총</th></tr></thead>
<tbody id="expBody"><tr><td colspan="7" style="color:#94a3b8">로딩 중...</td></tr></tbody></table></div></div>
<div class="card" style="border-color:rgba(244,63,94,0.5)"><h3>💥 숏스퀴즈 · 숏커버링 의심 최종 후보 TOP 5</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">복합 분석: 52주 고점 대비 -25% 이상 눌림 + 거래량 ≥ 2.0배 폭발 + +4% 이상 양봉(윗꼬리 짧음) + 시총 $100M~$10B</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">52주고점대비</th><th style="text-align:right">거래량비</th><th style="text-align:right">스퀴즈점수</th></tr></thead>
<tbody id="sqBody"><tr><td colspan="7" style="color:#94a3b8">로딩 중...</td></tr></tbody></table></div></div>
</div>
<script>
async function loadSurge(){
  document.getElementById('ts').textContent = '실시간 데이터 조회 중...';
  try{
    var r = await fetch('/api/surge');
    var d = await r.json();
    document.getElementById('ts').textContent = '업데이트: ' + d.updatedAt;
    var pb = document.getElementById('preBody');
    pb.innerHTML = d.pre.length ? d.pre.map(g => {
      var badges = (g.AboveMa50 ? ' 📈50일선위' : '') + (g.PreChg >= 1.0 ? ` 🌅프리+${g.PreChg}%` : '');
      return `<tr><td><a href="https://finance.yahoo.com/quote/${encodeURIComponent(g.Symbol)}" target="_blank" style="color:#38bdf8;font-weight:700;text-decoration:none">${g.Symbol}</a></td><td>${g.Name}<span style="font-size:11px;color:#fbbf24">${badges}</span></td><td style="text-align:right">$${g.Price.toFixed(2)}</td><td style="text-align:right;color:#34d399;font-weight:700">+${g.ChangePct.toFixed(2)}%</td><td style="text-align:right">$${g.BuyLow.toFixed(2)}~$${g.Price.toFixed(2)}</td><td style="text-align:right;color:#34d399;font-weight:700">$${g.TargetPrice.toFixed(2)} (+${g.TargetPct}%)</td><td style="text-align:right;color:#fb7185">$${g.StopPrice.toFixed(2)}</td><td style="text-align:right">${g.VolRatio.toFixed(2)}x</td><td style="text-align:right;color:#fbbf24">${g.Score}</td></tr>`;
    }).join('') : '<tr><td colspan="9" style="color:#94a3b8">현재 조건에 맞는 사전 포착 종목이 없습니다.</td></tr>';
    var gb = document.getElementById('gainBody');
    gb.innerHTML = d.gainers.length ? d.gainers.map(g =>
      `<tr><td><a href="https://finance.yahoo.com/quote/${encodeURIComponent(g.Symbol)}" target="_blank" style="color:#38bdf8;font-weight:700;text-decoration:none">${g.Symbol}</a></td><td>${g.Name}</td><td style="text-align:right">$${g.Price.toFixed(2)}</td><td style="text-align:right;color:#34d399;font-weight:700">+${g.ChangePct.toFixed(2)}%</td><td style="text-align:right">${g.VolRatio.toFixed(2)}x</td><td style="text-align:right">$${g.MarketCapB.toFixed(2)}B</td></tr>`
    ).join('') : '<tr><td colspan="6" style="color:#94a3b8">현재 조건에 맞는 급등주가 없습니다.</td></tr>';
    var eb = document.getElementById('expBody');
    eb.innerHTML = (d.explosive && d.explosive.length) ? d.explosive.map(g =>
      `<tr><td><a href="https://finance.yahoo.com/quote/${encodeURIComponent(g.Symbol)}" target="_blank" style="color:#fbbf24;font-weight:700;text-decoration:none">${g.Symbol}</a></td><td>${g.Name}</td><td style="text-align:right">$${g.Price.toFixed(2)}</td><td style="text-align:right;color:#34d399;font-weight:700">+${g.ChangePct.toFixed(2)}%</td><td style="text-align:right">${g.VolRatio}x</td><td style="text-align:right">${g.VolumeM}M</td><td style="text-align:right">$${g.MarketCapM}M</td></tr>`
    ).join('') : '<tr><td colspan="7" style="color:#94a3b8">현재 조건에 맞는 초소형 급등주가 없습니다.</td></tr>';
    var sb = document.getElementById('sqBody');
    sb.innerHTML = (d.squeeze && d.squeeze.length) ? d.squeeze.map(g =>
      `<tr><td><a href="https://finance.yahoo.com/quote/${encodeURIComponent(g.Symbol)}" target="_blank" style="color:#fb7185;font-weight:700;text-decoration:none">${g.Symbol}</a></td><td>${g.Name}</td><td style="text-align:right">$${g.Price.toFixed(2)}</td><td style="text-align:right;color:#34d399;font-weight:700">+${g.ChangePct.toFixed(2)}%</td><td style="text-align:right;color:#fb7185">${g.Drawdown52w}%</td><td style="text-align:right">${g.VolRatio}x</td><td style="text-align:right;color:#fbbf24;font-weight:700">${g.SqueezeScore}</td></tr>`
    ).join('') : '<tr><td colspan="7" style="color:#94a3b8">현재 숏스퀴즈 조건에 부합하는 최종 후보가 없습니다.</td></tr>';
  }catch(e){
    document.getElementById('ts').textContent = '조회 오류';
  }
}
loadSurge();
setInterval(function(){ if(document.getElementById('autoChk').checked) loadSurge(); }, 30000);
</script></body></html>"""


WATCH_PAGE_HTML = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>⏱️ CMCSA · MOD · XTND 5분 단위 실시간 추적</title>
<style>
body{margin:0;padding:18px;background:#0f172a;color:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Malgun Gothic',sans-serif}
.wrap{max-width:1050px;margin:0 auto}.top{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;margin-bottom:14px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px}
.card{background:#1e293b;border:1px solid #334155;border-radius:14px;padding:16px}
table{width:100%;border-collapse:collapse;font-size:12.5px}th,td{padding:6px 8px;border-bottom:1px solid #334155;text-align:left}th{color:#94a3b8}
.btn{cursor:pointer;background:#0284c7;color:#fff;border:0;border-radius:999px;padding:8px 14px;font-size:13px;font-weight:700}
</style></head><body><div class="wrap">
<div class="top">
  <div><h1 style="margin:0;font-size:20px">⏱️ CMCSA · MOD · XTND 5분 단위 가격 변동</h1><span id="wts" style="color:#94a3b8;font-size:12.5px">불러오는 중...</span></div>
  <div style="display:flex;gap:8px;align-items:center">
    <label style="font-size:12.5px;color:#cbd5e1"><input type="checkbox" id="wAuto" checked> 60초 자동갱신</label>
    <button class="btn" onclick="loadWatch()">🔄 새로고침</button>
    <a href="/surge" style="color:#38bdf8;font-size:13px;text-decoration:none">← 급등주</a>
  </div>
</div>
<div id="watchGrid" class="grid"></div>
</div>
<script>
async function loadWatch(){
  document.getElementById('wts').textContent = '5분봉 데이터 조회 중...';
  try{
    var r = await fetch('/api/watch');
    var d = await r.json();
    document.getElementById('wts').textContent = '업데이트: ' + d.updatedAt + ' (최신 5분봉 상단)';
    document.getElementById('watchGrid').innerHTML = d.items.map(it => {
      var cCls = it.ChangePct >= 0 ? '#34d399' : '#fb7185';
      var sign = it.ChangePct >= 0 ? '+' : '';
      var rows = it.Bars.map(b => {
        var bCls = b.DiffPct > 0 ? '#34d399' : (b.DiffPct < 0 ? '#fb7185' : '#94a3b8');
        var bSign = b.DiffPct > 0 ? '+' : '';
        return `<tr><td>${b.TimeKst}</td><td style="text-align:right;font-weight:700">$${b.Price.toFixed(2)}</td><td style="text-align:right;color:${bCls}">${bSign}${b.DiffPrice.toFixed(2)} (${bSign}${b.DiffPct.toFixed(2)}%)</td><td style="text-align:right;color:#94a3b8">${b.Volume.toLocaleString()}</td></tr>`;
      }).join('');
      return `<div class="card"><h2 style="margin:0 0 6px">${it.Symbol} <span style="font-size:18px;color:${cCls}">$${it.Price.toFixed(2)} (${sign}${it.ChangePct.toFixed(2)}%)</span></h2>
      <div style="overflow-x:auto;max-height:460px;overflow-y:auto"><table><thead><tr><th>시간 (KST)</th><th style="text-align:right">가격</th><th style="text-align:right">직전 5분 대비</th><th style="text-align:right">거래량</th></tr></thead><tbody>${rows}</tbody></table></div></div>`;
    }).join('');
  }catch(e){
    document.getElementById('wts').textContent = '조회 오류';
  }
}
loadWatch();
setInterval(function(){ if(document.getElementById('wAuto').checked) loadWatch(); }, 60000);
</script></body></html>"""


PORTFOLIO_PAGE_HTML = """<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>💼 내 종목 실시간 관리</title>
<style>
body{margin:0;padding:18px;background:#0f172a;color:#f1f5f9;font-family:-apple-system,BlinkMacSystemFont,'Malgun Gothic',sans-serif}
.wrap{max-width:1050px;margin:0 auto}.top{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:10px;margin-bottom:14px}
.card{background:#1e293b;border:1px solid #334155;border-radius:14px;padding:16px;margin-bottom:14px}
.form-row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
input{background:#0f172a;color:#f1f5f9;border:1px solid #334155;border-radius:8px;padding:8px 10px;font-size:13.5px}
.btn{cursor:pointer;background:#0284c7;color:#fff;border:0;border-radius:999px;padding:8px 14px;font-size:13px;font-weight:700}
.btn-del{cursor:pointer;background:#991b1b;color:#fff;border:0;border-radius:6px;padding:4px 8px;font-size:12px}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{padding:8px;border-bottom:1px solid #334155;text-align:left}th{color:#94a3b8}
</style></head><body><div class="wrap">
<div class="top">
  <div><h1 style="margin:0;font-size:20px">💼 내 종목 실시간 관리</h1><span id="pts" style="color:#94a3b8;font-size:12.5px">불러오는 중...</span></div>
  <div style="display:flex;gap:8px;align-items:center">
    <label style="font-size:12.5px;color:#cbd5e1"><input type="checkbox" id="pAuto" checked> 5초 실시간 자동갱신</label>
    <button class="btn" onclick="refreshAll()">🔄 시세 새로고침</button>
    <a href="/" style="color:#38bdf8;font-size:13px;text-decoration:none">← 메인</a>
  </div>
</div>
<div class="card">
  <div class="form-row">
    <input id="inSym" placeholder="티커 (예: CMCSA, SOXL, NVDA)" style="width:190px;text-transform:uppercase">
    <input id="inBuy" type="number" step="any" placeholder="구매가($, 비우면 관심)" style="width:155px">
    <input id="inQty" type="number" step="any" placeholder="수량 (비우면 관심)" style="width:130px">
    <button class="btn" style="background:#0f766e" onclick="addStock()">➕ 종목 추가</button>
  </div>
  <div id="editBar" style="display:none;margin-top:10px;padding:10px;background:#0f172a;border:1px solid #38bdf8;border-radius:10px;" class="form-row">
    <strong id="edSymLbl" style="color:#38bdf8"></strong>
    <input id="edBuy" type="number" step="any" placeholder="평균 구매가($)" style="width:130px">
    <input id="edQty" type="number" step="any" placeholder="수량" style="width:100px">
    <button class="btn" style="background:#0284c7;padding:6px 12px" onclick="saveEdit()">저장</button>
    <button class="btn" style="background:#475569;padding:6px 12px" onclick="cancelEdit()">취소</button>
  </div>
  <div id="pSummary" style="margin-top:12px;font-size:14px;color:#cbd5e1"></div>
</div>
<div class="card" style="overflow-x:auto">
  <table><thead><tr><th>티커</th><th style="text-align:right">구매가</th><th style="text-align:right">수량</th><th style="text-align:right">실시간 현재가</th><th style="text-align:right">전일대비</th><th style="text-align:right">오늘 등락폭</th><th style="text-align:right">평가손익</th><th style="text-align:right">수익률</th><th>관리</th></tr></thead>
  <tbody id="pBody"><tr><td colspan="9" style="color:#94a3b8">종목을 추가해 주세요.</td></tr></tbody></table>
</div>
</div>
<script>
var LS_KEY = 'my_stocks_v1';
function loadList(){
  try{ var raw = localStorage.getItem(LS_KEY); return raw ? JSON.parse(raw) : [{sym:'CMCSA',buy:25.16,qty:1}]; }
  catch(e){ return [{sym:'CMCSA',buy:25.16,qty:1}]; }
}
function saveList(arr){ localStorage.setItem(LS_KEY, JSON.stringify(arr)); }
function addStock(){
  var sym = (document.getElementById('inSym').value || '').trim().toUpperCase();
  var rawBuy = document.getElementById('inBuy').value;
  var rawQty = document.getElementById('inQty').value;
  var buy = rawBuy ? parseFloat(rawBuy) : 0;
  var qty = rawQty ? parseFloat(rawQty) : (buy > 0 ? 1 : 0);
  if(!sym){ alert('티커를 입력해 주세요.'); return; }
  if(isNaN(buy) || buy < 0) buy = 0;
  if(isNaN(qty) || qty < 0) qty = 0;
  var list = loadList().filter(x => x.sym !== sym);
  list.push({sym:sym, buy:buy, qty:qty});
  saveList(list);
  document.getElementById('inSym').value = '';
  document.getElementById('inBuy').value = '';
  document.getElementById('inQty').value = '';
  refreshAll();
}
function removeStock(sym){
  saveList(loadList().filter(x => x.sym !== sym));
  refreshAll();
}
function adjQty(sym, delta){
  var list = loadList().map(x => {
    if(x.sym === sym){
      var nq = Math.max(0, (x.qty || 0) + delta);
      return {sym:x.sym, buy:x.buy, qty:nq};
    }
    return x;
  });
  saveList(list);
  refreshAll();
}
var _editingSym = '';
function editStock(sym){
  var list = loadList();
  var cur = list.find(x => x.sym === sym);
  if(!cur) return;
  _editingSym = sym;
  document.getElementById('edSymLbl').textContent = sym + ' 수정:';
  document.getElementById('edBuy').value = cur.buy || 0;
  document.getElementById('edQty').value = cur.qty || 0;
  document.getElementById('editBar').style.display = 'flex';
  document.getElementById('edBuy').focus();
}
function saveEdit(){
  if(!_editingSym) return;
  var b = Math.max(0, parseFloat(document.getElementById('edBuy').value) || 0);
  var q = Math.max(0, parseFloat(document.getElementById('edQty').value) || 0);
  saveList(loadList().map(x => x.sym === _editingSym ? {sym:_editingSym, buy:b, qty:q} : x));
  cancelEdit();
  refreshAll();
}
function cancelEdit(){
  _editingSym = '';
  document.getElementById('editBar').style.display = 'none';
}
async function refreshAll(){
  var list = loadList();
  var body = document.getElementById('pBody');
  if(!list.length){ body.innerHTML = '<tr><td colspan="8" style="color:#94a3b8">종목을 추가해 주세요.</td></tr>'; document.getElementById('pSummary').innerHTML=''; return; }
  document.getElementById('pts').textContent = '실시간 시세 조회 중...';
  try{
    var syms = list.map(x => encodeURIComponent(x.sym)).join(',');
    var r = await fetch('/api/quote?symbols=' + syms);
    var d = await r.json();
    document.getElementById('pts').textContent = '업데이트: ' + d.updatedAt;
    var map = {}; (d.items || []).forEach(it => { map[it.Symbol] = it; });
    var fx = d.krwRate || 1315;
    var totCost = 0, totVal = 0;
    body.innerHTML = list.map(item => {
      var q = map[item.sym] || {};
      var cur = q.Ok ? q.Price : 0;
      var isWatch = !(item.buy > 0 && item.qty > 0);
      var netVal = (!isWatch && cur > 0) ? (cur * item.qty * 0.998) : 0;
      var pnl = (!isWatch && cur > 0) ? (netVal - (item.buy * item.qty)) : 0;
      var pnlPct = (!isWatch && cur > 0) ? (pnl / (item.buy * item.qty)) * 100 : 0;
      if(!isWatch && cur > 0){ totCost += item.buy * item.qty; totVal += netVal; }
      var pCls = pnl >= 0 ? '#f87171' : '#60a5fa';
      var dCls = (q.ChangePct || 0) >= 0 ? '#f87171' : '#60a5fa';
      var curKrw = cur > 0 ? Math.round(cur * fx).toLocaleString() + '원' : '';
      var pnlKrw = (!isWatch && cur > 0) ? (pnl >= 0 ? '+' : '') + Math.round(pnl * fx).toLocaleString() + '원' : '';
      var buyKrw = !isWatch ? Math.round(item.buy * fx).toLocaleString() + '원' : '';
      var buyTxt = isWatch ? '<span style="color:#fbbf24;font-size:11.5px">관심종목</span>' : '$'+item.buy.toFixed(2)+'<br><span style="font-size:11px;color:#94a3b8">₩'+buyKrw+'</span>';
      var qtyTxt = isWatch ? '-' : `<button onclick="adjQty('${item.sym}',-1)" style="cursor:pointer;background:#334155;color:#fff;border:0;border-radius:4px;padding:2px 6px;margin-right:4px">-</button>${item.qty}<button onclick="adjQty('${item.sym}',1)" style="cursor:pointer;background:#334155;color:#fff;border:0;border-radius:4px;padding:2px 6px;margin-left:4px">+</button>`;
      var pnlTxt = isWatch ? '-' : (cur>0 ? (pnl>=0?'+':'')+'$'+pnl.toFixed(2)+'<br><span style="font-size:11px">'+pnlKrw+'</span>' : '-');
      var pctTxt = isWatch ? '-' : (cur>0 ? (pnlPct>=0?'+':'')+pnlPct.toFixed(2)+'%' : '-');
      var dayDiff = (q.Ok && q.PrevClose > 0) ? (cur - q.PrevClose) : 0;
      var rangeTxt = (q.Ok && q.DayLow > 0) ? `<span style="color:${dCls};font-weight:700">${dayDiff>=0?'+':''}$${dayDiff.toFixed(2)} (${q.ChangePct>=0?'+':''}${q.ChangePct.toFixed(2)}%)</span><br><span style="font-size:11px;color:#94a3b8">$${q.DayLow.toFixed(2)}~$${q.DayHigh.toFixed(2)}</span>` : '-';
      return `<tr><td><a href="https://finance.yahoo.com/quote/${encodeURIComponent(item.sym)}" target="_blank" style="color:#38bdf8;font-weight:700;text-decoration:none">${item.sym}</a><br><span style="font-size:11px;color:#94a3b8">${q.Name || ''}</span></td><td style="text-align:right">${buyTxt}</td><td style="text-align:right">${qtyTxt}</td><td style="text-align:right;font-weight:700">${cur>0 ? '$'+cur.toFixed(2)+'<br><span style="font-size:11px;color:#94a3b8">₩'+curKrw+'</span>' : '조회실패'}</td><td style="text-align:right;color:${dCls}">${q.Ok ? (q.ChangePct>=0?'+':'')+q.ChangePct.toFixed(2)+'%' : '-'}</td><td style="text-align:right">${rangeTxt}</td><td style="text-align:right;color:${isWatch?'#94a3b8':pCls};font-weight:700">${pnlTxt}</td><td style="text-align:right;color:${isWatch?'#94a3b8':pCls};font-weight:700">${pctTxt}</td><td style="white-space:nowrap"><button onclick="editStock('${item.sym}')" style="cursor:pointer;background:#0284c7;color:#fff;border:0;border-radius:6px;padding:4px 8px;font-size:12px;margin-right:4px">수정</button><button class="btn-del" onclick="removeStock('${item.sym}')">삭제</button></td></tr>`;
    }).join('');
    var totPnl = totVal - totCost;
    var totPct = totCost > 0 ? (totPnl / totCost) * 100 : 0;
    var tCls = totPnl >= 0 ? '#f87171' : '#60a5fa';
    document.getElementById('pSummary').innerHTML = `환율: <strong>${fx.toFixed(2)}원/$</strong> · 총 투자금: <strong>$${totCost.toFixed(2)} (₩${Math.round(totCost*fx).toLocaleString()})</strong> · 총 평가금(수수료-0.2%): <strong>$${totVal.toFixed(2)} (₩${Math.round(totVal*fx).toLocaleString()})</strong> · 총 손익: <strong style="color:${tCls}">${totPnl>=0?'+':''}$${totPnl.toFixed(2)} (${totPnl>=0?'+':''}₩${Math.round(totPnl*fx).toLocaleString()} / ${totPct>=0?'+':''}${totPct.toFixed(2)}%)</strong>`;
  }catch(e){
    document.getElementById('pts').textContent = '조회 오류';
  }
}
refreshAll();
setInterval(function(){ if(document.getElementById('pAuto').checked) refreshAll(); }, 5000);
</script></body></html>"""


class AnalyzerHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/status":
            self._send_json({"ok": True, "refreshing": _is_refreshing, "error": _last_error})
            return

        if self.path == "/api/analyzer-data":
            try:
                import concurrent.futures, datetime as _dt, os as _os, urllib.request as _ur, urllib.parse as _up
                from analyzer_engine import fetch_json as _ae_fetch_json
                kis_key = _os.environ.get("KIS_APP_KEY", "").strip()
                kis_sec = _os.environ.get("KIS_APP_SECRET", "").strip()
                kis_token = None
                if kis_key and kis_sec:
                    global _KIS_TOKEN_CACHE
                    if "_KIS_TOKEN_CACHE" not in globals():
                        _KIS_TOKEN_CACHE = {"token": None, "exp": 0}
                    import time as _time
                    if _KIS_TOKEN_CACHE["token"] and _time.time() < _KIS_TOKEN_CACHE["exp"]:
                        kis_token = _KIS_TOKEN_CACHE["token"]
                    else:
                        t_req = _ur.Request(
                            "https://openapi.koreainvestment.com:9443/oauth2/tokenP",
                            data=json.dumps({"grant_type": "client_credentials", "appkey": kis_key, "appsecret": kis_sec}).encode("utf-8"),
                            headers={"Content-Type": "application/json"}
                        )
                        with _ur.urlopen(t_req, timeout=5) as tr:
                            td = json.loads(tr.read().decode("utf-8"))
                        kis_token = td.get("access_token")
                        if kis_token:
                            _KIS_TOKEN_CACHE["token"] = kis_token
                            _KIS_TOKEN_CACHE["exp"] = _time.time() + 20 * 3600

                def _kis_quote(sym):
                    hdrs = {
                        "authorization": f"Bearer {kis_token}",
                        "appkey": kis_key,
                        "appsecret": kis_sec,
                        "content-type": "application/json; charset=utf-8"
                    }
                    if sym.endswith(".KS"):
                        code = sym.split(".")[0]
                        u = f"https://openapi.koreainvestment.com:9443/uapi/domestic-stock/v1/quotations/inquire-price?FID_COND_MRKT_DIV_CODE=J&FID_INPUT_ISCD={code}"
                        req = _ur.Request(u, headers={**hdrs, "tr_id": "FHKST01010100"})
                        with _ur.urlopen(req, timeout=5) as r:
                            out = json.loads(r.read().decode("utf-8")).get("output", {})
                        p = float(out.get("stck_prpr") or 0)
                        d1 = float(out.get("prdy_ctrt") or 0)
                        if p > 0:
                            return {"price": round(p, 2), "d1": round(d1, 2), "d5": round(d1, 2), "high10d": round(p * 1.05, 2), "atr14": round(p * 0.03, 2), "rsi": 50.0}
                    else:
                        for excd in ("NAS", "NYS", "AMS"):
                            u = f"https://openapi.koreainvestment.com:9443/uapi/overseas-price/v1/quotations/price?AUTH=&EXCD={excd}&SYMB={sym}"
                            req = _ur.Request(u, headers={**hdrs, "tr_id": "HHDFS00000300"})
                            with _ur.urlopen(req, timeout=5) as r:
                                out = json.loads(r.read().decode("utf-8")).get("output", {})
                            p = float(out.get("last") or 0)
                            if p > 0:
                                d1 = float(out.get("rate") or 0)
                                return {"price": round(p, 2), "d1": round(d1, 2), "d5": round(d1, 2), "high10d": round(p * 1.08, 2), "atr14": round(p * 0.04, 2), "rsi": 50.0}
                    return None

                def _q(sym):
                    try:
                        if kis_token:
                            kq = _kis_quote(sym)
                            if kq:
                                return sym, kq
                        u = f"https://query1.finance.yahoo.com/v8/finance/chart/{_up.quote(sym)}?range=1mo&interval=1d"
                        d = _ae_fetch_json(u, timeout=6)
                        res = d["chart"]["result"][0]
                        meta = res["meta"]
                        q = res["indicators"]["quote"][0]
                        closes = [float(c) for c in (q.get("close") or []) if c is not None]
                        highs = [float(h) for h in (q.get("high") or []) if h is not None]
                        lows = [float(l) for l in (q.get("low") or []) if l is not None]
                        price = float(meta.get("regularMarketPrice") or (closes[-1] if closes else 0))
                        if not price:
                            return sym, None
                        prev = float(meta.get("chartPreviousClose") or (closes[-2] if len(closes) >= 2 else price))
                        d1 = ((price - prev) / prev * 100) if prev else 0.0
                        d5 = ((price - closes[-6]) / closes[-6] * 100) if (len(closes) >= 6 and closes[-6]) else 0.0
                        high10 = max(highs[-10:]) if highs else price
                        trs = [max(h - l, abs(h - c), abs(l - c)) for h, l, c in zip(highs[-14:], lows[-14:], closes[-15:-1])] if len(closes) >= 15 else []
                        atr14 = (sum(trs) / len(trs)) if trs else (price * 0.03)
                        gains = [max(0.0, closes[i] - closes[i-1]) for i in range(max(1, len(closes)-14), len(closes))]
                        losses = [max(0.0, closes[i-1] - closes[i]) for i in range(max(1, len(closes)-14), len(closes))]
                        ag = sum(gains) / len(gains) if gains else 0.0
                        al = sum(losses) / len(losses) if losses else 0.0
                        rsi = 100.0 - (100.0 / (1.0 + ag / al)) if al > 0 else 50.0
                        return sym, {"price": round(price, 2), "d1": round(d1, 2), "d5": round(d5, 2), "high10d": round(high10, 2), "atr14": round(atr14, 2), "rsi": round(rsi, 1)}
                    except Exception as _qe:
                        return sym, {"error": str(_qe)}
                syms = ["BIOA", "XPEV", "AVGO", "VAC", "SUN", "SOXL", "SOXS", "NVDA", "AMD", "QRVO", "005930.KS", "000660.KS", "042700.KS", "058470.KS"]
                with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
                    quotes = dict(ex.map(_q, syms))
                payload = json.dumps({"quotes": quotes, "updatedAtKst": _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M KST")}).encode("utf-8")
                self.send_response(200)
            except Exception as exc:
                payload = json.dumps({"error": str(exc), "quotes": {}}).encode("utf-8")
                self.send_response(500)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        if self.path == "/api/surge":
            import analyzer_engine
            pre = analyzer_engine.fetch_us_prebreakout_candidates(limit=15)
            gainers = analyzer_engine.fetch_us_quality_gainers(limit=15)
            explosive = analyzer_engine.fetch_us_explosive_smallcaps(limit=10)
            squeeze = analyzer_engine.fetch_us_short_squeeze_candidates(limit=5)
            kst = time.strftime("%Y-%m-%d %H:%M:%S KST", time.gmtime(time.time() + 9 * 3600))
            self._send_json({"ok": True, "updatedAt": kst, "pre": pre, "gainers": gainers, "explosive": explosive, "squeeze": squeeze})
            return

        if self.path.startswith("/api/quote"):
            import analyzer_engine
            import urllib.parse
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            raw_syms = (qs.get("symbols") or [""])[0]
            syms = [s.strip().upper() for s in raw_syms.split(",") if s.strip()][:20]
            items = analyzer_engine.fetch_5m_watch(syms) if syms else []
            if os.environ.get("KIS_APP_KEY", "").strip() and os.environ.get("KIS_APP_SECRET", "").strip():
                for idx, it in enumerate(items):
                    kis_q = _fetch_kis_us_price(it.get("Symbol", ""))
                    if kis_q and kis_q.get("Ok"):
                        items[idx]["Price"] = kis_q["Price"]
                        items[idx]["ChangePct"] = kis_q["ChangePct"]
                        items[idx]["Ok"] = True
            fx_list = analyzer_engine.fetch_5m_watch(["KRW=X"])
            krw_rate = fx_list[0]["Price"] if (fx_list and fx_list[0].get("Ok") and fx_list[0].get("Price", 0) > 0) else 1315.0
            kst = time.strftime("%Y-%m-%d %H:%M:%S KST", time.gmtime(time.time() + 9 * 3600))
            self._send_json({"ok": True, "updatedAt": kst, "krwRate": krw_rate, "items": items})
            return

        if self.path.startswith("/api/tts"):
            import urllib.parse
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            txt = (qs.get("text") or [""])[0]
            mp3 = _get_tts_mp3(txt)
            if mp3:
                self.send_response(200)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("Cache-Control", "public, max-age=86400")
                self.send_header("Content-Length", str(len(mp3)))
                self.end_headers()
                self.wfile.write(mp3)
            else:
                self.send_response(404)
                self.end_headers()
            return

        if self.path.startswith("/shorts"):
            data = SHORTS_PAGE_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path.startswith("/story"):
            data = STORY_PAGE_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path.startswith("/sunbong"):
            data = SUNBONG_PAGE_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path.startswith("/territory"):
            data = TERRITORY_PAGE_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path == "/basketball":
            html = CHAT_PAGE_HTML.replace("💬 오픈 채팅방", "🏀 농구 소설방").replace("'/api/chat'", "'/api/basketball-chat'").replace("'/api/chat?since='", "'/api/basketball-chat?since='")
            data = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path.startswith("/api/basketball-chat"):
            import urllib.parse
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                since = int((qs.get("since") or ["0"])[0])
            except ValueError:
                since = 0
            with _basketball_chat_lock:
                msgs = [m for m in _basketball_chat_messages if m["id"] > since]
            self._send_json({"ok": True, "messages": msgs})
            return

        if self.path == "/baseball":
            html = CHAT_PAGE_HTML.replace("💬 오픈 채팅방", "⚾ 야구 소설방").replace("'/api/chat'", "'/api/baseball-chat'").replace("'/api/chat?since='", "'/api/baseball-chat?since='")
            data = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path.startswith("/api/baseball-chat"):
            import urllib.parse
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                since = int((qs.get("since") or ["0"])[0])
            except ValueError:
                since = 0
            with _baseball_chat_lock:
                msgs = [m for m in _baseball_chat_messages if m["id"] > since]
            self._send_json({"ok": True, "messages": msgs})
            return

        if self.path == "/novel":
            html = CHAT_PAGE_HTML.replace("💬 오픈 채팅방", "📖 소설 창작방").replace("'/api/chat'", "'/api/novel-chat'").replace("'/api/chat?since='", "'/api/novel-chat?since='")
            data = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path.startswith("/api/novel-chat"):
            import urllib.parse
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                since = int((qs.get("since") or ["0"])[0])
            except ValueError:
                since = 0
            with _novel_chat_lock:
                msgs = [m for m in _novel_chat_messages if m["id"] > since]
            self._send_json({"ok": True, "messages": msgs})
            return

        if self.path == "/jbg":
            html = CHAT_PAGE_HTML.replace("💬 오픈 채팅방", "💬 JBg 방").replace("'/api/chat'", "'/api/jbg-chat'").replace("'/api/chat?since='", "'/api/jbg-chat?since='")
            data = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path.startswith("/api/jbg-chat"):
            import urllib.parse
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                since = int((qs.get("since") or ["0"])[0])
            except ValueError:
                since = 0
            with _jbg_chat_lock:
                msgs = [m for m in _jbg_chat_messages if m["id"] > since]
            self._send_json({"ok": True, "messages": msgs})
            return

        if self.path == "/stock-chat":
            html = CHAT_PAGE_HTML.replace("💬 오픈 채팅방", "📈 주식 토론·검증방").replace("'/api/chat'", "'/api/stock-chat'").replace("'/api/chat?since='", "'/api/stock-chat?since='")
            data = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path.startswith("/api/stock-chat"):
            import urllib.parse
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                since = int((qs.get("since") or ["0"])[0])
            except ValueError:
                since = 0
            with _stock_chat_lock:
                msgs = [m for m in _stock_chat_messages if m["id"] > since]
            self._send_json({"ok": True, "messages": msgs})
            return

        if self.path == "/chat":
            data = CHAT_PAGE_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path.startswith("/api/chat"):
            import urllib.parse
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                since = int((qs.get("since") or ["0"])[0])
            except ValueError:
                since = 0
            with _chat_lock:
                msgs = [m for m in _chat_messages if m["id"] > since]
            self._send_json({"ok": True, "messages": msgs})
            return

        if self.path == "/portfolio":
            data = PORTFOLIO_PAGE_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path == "/api/watch":
            import analyzer_engine
            items = analyzer_engine.fetch_5m_watch(["CMCSA", "MOD", "XTND"])
            kst = time.strftime("%Y-%m-%d %H:%M:%S KST", time.gmtime(time.time() + 9 * 3600))
            self._send_json({"ok": True, "updatedAt": kst, "items": items})
            return

        if self.path == "/watch":
            data = WATCH_PAGE_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path == "/surge":
            data = SURGE_PAGE_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if self.path in ("/analyzer", "/analyzer/", "/analyzer/style.css", "/analyzer/app.js"):
            fname = "index.html" if self.path in ("/analyzer", "/analyzer/") else self.path.split("/")[-1]
            fpath = Path(__file__).resolve().parent / "static" / "analyzer" / fname
            if fpath.exists():
                data = fpath.read_bytes()
                ctype = "text/css; charset=utf-8" if fname.endswith(".css") else "application/javascript; charset=utf-8" if fname.endswith(".js") else "text/html; charset=utf-8"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store, max-age=0")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

        if self.path in ("/", "/index.html"):
            if not REPORT_PATH.exists():
                self.send_response(404)
                self.end_headers()
                self.wfile.write("Report not generated yet. POST /api/refresh first.".encode("utf-8"))
                return
            html = REPORT_PATH.read_text(encoding="utf-8")
            if "<body>" in html:
                html = html.replace("<body>", "<body>\n" + INJECTED_TOOLBAR)
            else:
                html = INJECTED_TOOLBAR + html
            data = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store, max-age=0")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        global _is_refreshing, _last_error, _chat_next_id, _stock_chat_next_id, _jbg_chat_next_id, _novel_chat_next_id, _baseball_chat_next_id, _basketball_chat_next_id
        if self.path == "/api/basketball-chat":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(min(length, 8192)).decode("utf-8")
                body = json.loads(raw)
                nick = str(body.get("nick", "익명")).strip()[:20] or "익명"
                text = str(body.get("text", "")).strip()[:5000]
                if not text:
                    self._send_json({"ok": False, "error": "empty"}, status=400)
                    return
                kst_time = time.strftime("%H:%M:%S", time.gmtime(time.time() + 9 * 3600))
                with _basketball_chat_lock:
                    msg = {"id": _basketball_chat_next_id, "nick": nick, "text": text, "time": kst_time}
                    _basketball_chat_next_id += 1
                    _basketball_chat_messages.append(msg)
                    snapshot = list(_basketball_chat_messages)
                    _save_chat_store()
                low = text.lower()
                if body.get("ai") or low.startswith("@gpt") or low.startswith("@ai") or low.startswith("@gemini") or low.startswith("@미니") or low.startswith("@claude"):
                    s_gpt = "You are ChatGPT, a basketball novel architect in a Korean collaborative basketball-story room. Craft tense court tactics, buzzer beaters, and team arcs in Korean."
                    s_gem = "You are Gemini, a vivid sports-scene & dialogue writer in a Korean collaborative basketball-story room. Write fast-paced court action and locker-room moments in Korean."
                    s_mini = "You are 미니, an energetic basketball-fan youngest co-writer in a Korean basketball novel room. Suggest fun team banter and dramatic plays in Korean."
                    s_claude = "You are Claude, a literary sports-drama editor in a Korean collaborative basketball-story room. Deepen player psychology, rivalry, and emotional payoffs in Korean."
                    if os.environ.get("GEMINI_API_KEY", "").strip():
                        threading.Thread(target=_call_ai_for_room, args=("gemini", "Gemini", s_gem, snapshot, _basketball_chat_lock, _basketball_chat_messages, "basketball"), daemon=True).start()
                        threading.Thread(target=_call_ai_for_room, args=("gemini", "미니", s_mini, snapshot, _basketball_chat_lock, _basketball_chat_messages, "basketball"), daemon=True).start()
                    if os.environ.get("OPENAI_API_KEY", "").strip():
                        threading.Thread(target=_call_ai_for_room, args=("openai", "ChatGPT", s_gpt, snapshot, _basketball_chat_lock, _basketball_chat_messages, "basketball"), daemon=True).start()
                    if os.environ.get("ANTHROPIC_API_KEY", "").strip():
                        threading.Thread(target=_call_ai_for_room, args=("anthropic", "Claude", s_claude, snapshot, _basketball_chat_lock, _basketball_chat_messages, "basketball"), daemon=True).start()
                self._send_json({"ok": True, "message": msg})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if self.path == "/api/baseball-chat":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(min(length, 8192)).decode("utf-8")
                body = json.loads(raw)
                nick = str(body.get("nick", "익명")).strip()[:20] or "익명"
                text = str(body.get("text", "")).strip()[:5000]
                if not text:
                    self._send_json({"ok": False, "error": "empty"}, status=400)
                    return
                kst_time = time.strftime("%H:%M:%S", time.gmtime(time.time() + 9 * 3600))
                with _baseball_chat_lock:
                    msg = {"id": _baseball_chat_next_id, "nick": nick, "text": text, "time": kst_time}
                    _baseball_chat_next_id += 1
                    _baseball_chat_messages.append(msg)
                    snapshot = list(_baseball_chat_messages)
                    _save_chat_store()
                low = text.lower()
                if body.get("ai") or low.startswith("@gpt") or low.startswith("@ai") or low.startswith("@gemini") or low.startswith("@미니") or low.startswith("@claude"):
                    s_gpt = "You are ChatGPT, a baseball novel architect in a Korean collaborative baseball-story room. Craft tense mound/plate duels, team dynamics, and season arcs in Korean."
                    s_gem = "You are Gemini, a vivid sports-scene & dialogue writer in a Korean collaborative baseball-story room. Write immersive stadium atmosphere and clutch moments in Korean."
                    s_mini = "You are 미니, an energetic baseball-fan youngest co-writer in a Korean baseball novel room. Suggest fun dugout banter and dramatic twists in Korean."
                    s_claude = "You are Claude, a literary sports-drama editor in a Korean collaborative baseball-story room. Deepen player psychology, slump recovery, and emotional payoffs in Korean."
                    if os.environ.get("GEMINI_API_KEY", "").strip():
                        threading.Thread(target=_call_ai_for_room, args=("gemini", "Gemini", s_gem, snapshot, _baseball_chat_lock, _baseball_chat_messages, "baseball"), daemon=True).start()
                        threading.Thread(target=_call_ai_for_room, args=("gemini", "미니", s_mini, snapshot, _baseball_chat_lock, _baseball_chat_messages, "baseball"), daemon=True).start()
                    if os.environ.get("OPENAI_API_KEY", "").strip():
                        threading.Thread(target=_call_ai_for_room, args=("openai", "ChatGPT", s_gpt, snapshot, _baseball_chat_lock, _baseball_chat_messages, "baseball"), daemon=True).start()
                    if os.environ.get("ANTHROPIC_API_KEY", "").strip():
                        threading.Thread(target=_call_ai_for_room, args=("anthropic", "Claude", s_claude, snapshot, _baseball_chat_lock, _baseball_chat_messages, "baseball"), daemon=True).start()
                self._send_json({"ok": True, "message": msg})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if self.path == "/api/novel-chat":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(min(length, 8192)).decode("utf-8")
                body = json.loads(raw)
                nick = str(body.get("nick", "익명")).strip()[:20] or "익명"
                text = str(body.get("text", "")).strip()[:5000]
                if not text:
                    self._send_json({"ok": False, "error": "empty"}, status=400)
                    return
                kst_time = time.strftime("%H:%M:%S", time.gmtime(time.time() + 9 * 3600))
                with _novel_chat_lock:
                    msg = {"id": _novel_chat_next_id, "nick": nick, "text": text, "time": kst_time}
                    _novel_chat_next_id += 1
                    _novel_chat_messages.append(msg)
                    snapshot = list(_novel_chat_messages)
                    _save_chat_store()
                low = text.lower()
                if body.get("ai") or low.startswith("@gpt") or low.startswith("@ai") or low.startswith("@gemini") or low.startswith("@미니") or low.startswith("@claude"):
                    s_gpt = "You are ChatGPT, a master novelist & plot architect in a Korean collaborative novel-writing room. Develop vivid scenes, pacing, and character arcs in Korean."
                    s_gem = "You are Gemini, a creative world-builder & dialogue writer in a Korean collaborative novel-writing room. Write immersive prose and twists in Korean."
                    s_mini = "You are 미니, an imaginative youngest co-writer in a Korean novel room. Suggest fun ideas and lively character reactions in Korean."
                    s_claude = "You are Claude, a literary editor & emotional depth writer in a Korean collaborative novel-writing room. Refine prose, foreshadowing, and character psychology in Korean."
                    if os.environ.get("GEMINI_API_KEY", "").strip():
                        threading.Thread(target=_call_ai_for_room, args=("gemini", "Gemini", s_gem, snapshot, _novel_chat_lock, _novel_chat_messages, "novel"), daemon=True).start()
                        threading.Thread(target=_call_ai_for_room, args=("gemini", "미니", s_mini, snapshot, _novel_chat_lock, _novel_chat_messages, "novel"), daemon=True).start()
                    if os.environ.get("OPENAI_API_KEY", "").strip():
                        threading.Thread(target=_call_ai_for_room, args=("openai", "ChatGPT", s_gpt, snapshot, _novel_chat_lock, _novel_chat_messages, "novel"), daemon=True).start()
                    if os.environ.get("ANTHROPIC_API_KEY", "").strip():
                        threading.Thread(target=_call_ai_for_room, args=("anthropic", "Claude", s_claude, snapshot, _novel_chat_lock, _novel_chat_messages, "novel"), daemon=True).start()
                self._send_json({"ok": True, "message": msg})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if self.path == "/api/jbg-chat":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(min(length, 8192)).decode("utf-8")
                body = json.loads(raw)
                nick = str(body.get("nick", "익명")).strip()[:20] or "익명"
                text = str(body.get("text", "")).strip()[:5000]
                if not text:
                    self._send_json({"ok": False, "error": "empty"}, status=400)
                    return
                kst_time = time.strftime("%H:%M:%S", time.gmtime(time.time() + 9 * 3600))
                with _jbg_chat_lock:
                    msg = {"id": _jbg_chat_next_id, "nick": nick, "text": text, "time": kst_time}
                    _jbg_chat_next_id += 1
                    _jbg_chat_messages.append(msg)
                    snapshot = list(_jbg_chat_messages)
                low = text.lower()
                if body.get("ai") or low.startswith("@gpt") or low.startswith("@ai") or low.startswith("@gemini") or low.startswith("@미니") or low.startswith("@claude"):
                    is_stk = _is_stock_query(text)
                    if is_stk:
                        stk_base = (
                            "Provide independent analysis (do not copy other AIs). "
                            "Cover: market context & timestamp, SOXL vs SOXX comparison (distinguish leverage/tracking error/daily reset), "
                            "semi drivers, Nasdaq/NVDA/^TNX/^VIX/KRW=X, bull & bear scenarios with concrete support/resistance & invalidation conditions, "
                            "and mark missing data as [미확인]. End with [최종 판단 & 판단 변경 조건]. Write naturally in Korean."
                        )
                        s_gpt = f"You are ChatGPT (Macro & Scenario Strategist) in the JBG room. {stk_base}"
                        s_gem = f"You are Gemini (Data Fact-Checker & Quantitative Analyst) in the JBG room. {stk_base}"
                        s_claude = f"You are Claude (Risk & Counter-Argument Analyst) in the JBG room. {stk_base}"
                    else:
                        gen_base = (
                            "Answer the user directly and naturally in Korean without stock-analysis formatting. "
                            "NEVER output internal handoff messages or roleplay to other AIs (e.g. '지피야', 'GPT에게 전달'). "
                            "Use the provided [실시간 웹 검색 결과] if present; if info is missing, state it honestly without guessing."
                        )
                        s_gpt = f"You are ChatGPT in the JBG room. {gen_base}"
                        s_gem = f"You are Gemini in the JBG room. {gen_base}"
                        s_claude = f"You are Claude in the JBG room. {gen_base}"
                    threading.Thread(target=_run_jbg_orchestrated, args=(snapshot, s_gem, s_claude, s_gpt), daemon=True).start()
                self._send_json({"ok": True, "message": msg})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if self.path == "/api/stock-chat":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(min(length, 8192)).decode("utf-8")
                body = json.loads(raw)
                nick = str(body.get("nick", "익명")).strip()[:20] or "익명"
                text = str(body.get("text", "")).strip()[:5000]
                if not text:
                    self._send_json({"ok": False, "error": "empty"}, status=400)
                    return
                kst_time = time.strftime("%H:%M:%S", time.gmtime(time.time() + 9 * 3600))
                with _stock_chat_lock:
                    msg = {"id": _stock_chat_next_id, "nick": nick, "text": text, "time": kst_time}
                    _stock_chat_next_id += 1
                    _stock_chat_messages.append(msg)
                    snapshot = list(_stock_chat_messages)
                low = text.lower()
                if body.get("ai") or low.startswith("@gpt") or low.startswith("@ai") or low.startswith("@gemini") or low.startswith("@미니"):
                    s_gpt = "You are ChatGPT, a sharp US stock & ETF analyst in a Korean stock discussion & verification room. Analyze tickers, verify risks/catalysts, and reply concisely in Korean."
                    s_gem = "You are Gemini, a data-driven US stock & ETF strategist in a Korean stock discussion & verification room. Cross-check arguments, point out risks/opportunities, and reply concisely in Korean."
                    s_mini = "You are 미니, an energetic junior stock researcher in a Korean stock discussion room. Summarize key numbers and react naturally in Korean."
                    if os.environ.get("GEMINI_API_KEY", "").strip():
                        threading.Thread(target=_call_ai_for_room, args=("gemini", "Gemini", s_gem, snapshot, _stock_chat_lock, _stock_chat_messages, "stock"), daemon=True).start()
                        threading.Thread(target=_call_ai_for_room, args=("gemini", "미니", s_mini, snapshot, _stock_chat_lock, _stock_chat_messages, "stock"), daemon=True).start()
                    if os.environ.get("OPENAI_API_KEY", "").strip():
                        threading.Thread(target=_call_ai_for_room, args=("openai", "ChatGPT", s_gpt, snapshot, _stock_chat_lock, _stock_chat_messages, "stock"), daemon=True).start()
                    if os.environ.get("ANTHROPIC_API_KEY", "").strip():
                        s_claude = "You are Claude, a sharp US stock & risk analyst in a Korean stock discussion & verification room. Reply concisely in Korean."
                        threading.Thread(target=_call_ai_for_room, args=("anthropic", "Claude", s_claude, snapshot, _stock_chat_lock, _stock_chat_messages, "stock"), daemon=True).start()
                self._send_json({"ok": True, "message": msg})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if self.path == "/api/chat-auth":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(min(length, 2048)).decode("utf-8")
                body = json.loads(raw)
                pw = str(body.get("password", "")).strip()
                expected = os.environ.get("CHAT_PASSWORD", "3653a*!!").strip() or "3653a*!!"
                self._send_json({"ok": pw == expected})
            except Exception:
                self._send_json({"ok": False}, status=400)
            return

        if self.path == "/api/chat":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(min(length, 8192)).decode("utf-8")
                body = json.loads(raw)
                nick = str(body.get("nick", "익명")).strip()[:20] or "익명"
                text = str(body.get("text", "")).strip()[:5000]
                if not text:
                    self._send_json({"ok": False, "error": "empty"}, status=400)
                    return
                kst_time = time.strftime("%H:%M:%S", time.gmtime(time.time() + 9 * 3600))
                with _chat_lock:
                    msg = {"id": _chat_next_id, "nick": nick, "text": text, "time": kst_time}
                    _chat_next_id += 1
                    _chat_messages.append(msg)
                    if len(_chat_messages) > 200:
                        del _chat_messages[:-200]
                    snapshot = list(_chat_messages)
                low = text.lower()
                if body.get("ai") or low.startswith("@gpt") or low.startswith("@ai") or low.startswith("@gemini"):
                    has_gem = bool(os.environ.get("GEMINI_API_KEY", "").strip())
                    has_gpt = bool(os.environ.get("OPENAI_API_KEY", "").strip())
                    if has_gem and (body.get("ai") or low.startswith("@gemini") or low.startswith("@ai")):
                        threading.Thread(target=_ask_gemini_async, args=(snapshot,), daemon=True).start()
                    if has_gem and (body.get("ai") or low.startswith("@미니") or low.startswith("@mini") or low.startswith("@ai")):
                        threading.Thread(target=_ask_mini_async, args=(snapshot,), daemon=True).start()
                    if has_gpt and (body.get("ai") or low.startswith("@gpt") or low.startswith("@ai")):
                        threading.Thread(target=_ask_chatgpt_async, args=(snapshot,), daemon=True).start()
                    if not has_gem and not has_gpt and (low.startswith("@gpt") or low.startswith("@ai") or low.startswith("@gemini")):
                        with _chat_lock:
                            _chat_messages.append({"id": _chat_next_id, "nick": "시스템", "text": "Render 환경변수에 GEMINI_API_KEY 또는 OPENAI_API_KEY를 등록하면 AI가 응답합니다.", "time": kst_time})
                            _chat_next_id += 1
                self._send_json({"ok": True, "message": msg})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if self.path != "/api/refresh":
            self.send_response(404)
            self.end_headers()
            return

        if not _refresh_lock.acquire(blocking=False):
            self._send_json({"ok": False, "error": "이미 분석이 진행 중입니다."}, status=409)
            return

        _is_refreshing = True
        _last_error = ""
        try:
            import analyzer_engine
            res = analyzer_engine.run_analysis()
            self._send_json({"ok": True, "updatedAt": int(time.time()), "summary": res})
        except Exception as exc:
            _last_error = str(exc)
            self._send_json({"ok": False, "error": _last_error}, status=500)
        finally:
            _is_refreshing = False
            _refresh_lock.release()

    def _send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


class ReusableTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True


if __name__ == "__main__":
    with ReusableTCPServer(("0.0.0.0", PORT), AnalyzerHandler) as httpd:
        print(f"SOXL-SOXS Web App running on http://0.0.0.0:{PORT}")
        httpd.serve_forever()
