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

INJECTED_TOOLBAR = """
<div id="live-web-bar" style="position:fixed;top:14px;right:14px;z-index:9999;display:flex;gap:8px;align-items:center;background:rgba(15,23,42,0.92);border:1px solid #38bdf8;border-radius:999px;padding:6px 12px;box-shadow:0 4px 16px rgba(0,0,0,0.45);font-family:sans-serif;">
  <a href="/surge" target="_blank" style="text-decoration:none;background:#0f766e;color:#fff;border-radius:999px;padding:6px 12px;font-size:12.5px;font-weight:700;">🚀 급등유망주 전용창</a>
  <button id="btn-live-refresh" onclick="triggerLiveRefresh()" style="cursor:pointer;background:#0284c7;color:#fff;border:0;border-radius:999px;padding:6px 14px;font-size:12.5px;font-weight:700;">🔄 지금 실시간 다시 분석</button>
  <span id="live-refresh-status" style="font-size:12px;color:#cbd5e1;display:none;"></span>
<div class="card" style="border-color:rgba(244,63,94,0.5)"><h3>💥 숏스퀴즈 · 숏커버링 의심 최종 후보 TOP 5</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">복합 분석: 52주 고점 대비 -25% 이상 눌림 + 거래량 ≥ 2.0배 폭발 + +4% 이상 양봉(윗꼬리 짧음) + 시총 $100M~$10B</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">52주고점대비</th><th style="text-align:right">거래량비</th><th style="text-align:right">스퀴즈점수</th></tr></thead>
<tbody id="sqBody"><tr><td colspan="7" style="color:#94a3b8">로딩 중...</td></tr></tbody></table></div></div>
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
  <div><h1 style="margin:0;font-size:21px">🚀 미국 급등 유망주 실시간 스캐너</h1><span id="ts" style="color:#94a3b8;font-size:12.5px">불러오는 중...</span><div class="card" style="border-color:rgba(244,63,94,0.5)"><h3>💥 숏스퀴즈 · 숏커버링 의심 최종 후보 TOP 5</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">복합 분석: 52주 고점 대비 -25% 이상 눌림 + 거래량 ≥ 2.0배 폭발 + +4% 이상 양봉(윗꼬리 짧음) + 시총 $100M~$10B</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">52주고점대비</th><th style="text-align:right">거래량비</th><th style="text-align:right">스퀴즈점수</th></tr></thead>
<tbody id="sqBody"><tr><td colspan="7" style="color:#94a3b8">로딩 중...</td></tr></tbody></table></div></div>
</div>
  <div style="display:flex;gap:8px;align-items:center">
    <label style="font-size:12.5px;color:#cbd5e1"><input type="checkbox" id="autoChk" checked> 30초 자동갱신</label>
    <button class="btn" onclick="loadSurge()">🔄 지금 새로고침</button>
    <a href="/" style="color:#38bdf8;font-size:13px;text-decoration:none;margin-left:6px">← 전체 분석</a>
  <div class="card" style="border-color:rgba(244,63,94,0.5)"><h3>💥 숏스퀴즈 · 숏커버링 의심 최종 후보 TOP 5</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">복합 분석: 52주 고점 대비 -25% 이상 눌림 + 거래량 ≥ 2.0배 폭발 + +4% 이상 양봉(윗꼬리 짧음) + 시총 $100M~$10B</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">52주고점대비</th><th style="text-align:right">거래량비</th><th style="text-align:right">스퀴즈점수</th></tr></thead>
<tbody id="sqBody"><tr><td colspan="7" style="color:#94a3b8">로딩 중...</td></tr></tbody></table></div></div>
</div>
<div class="card" style="border-color:rgba(244,63,94,0.5)"><h3>💥 숏스퀴즈 · 숏커버링 의심 최종 후보 TOP 5</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">복합 분석: 52주 고점 대비 -25% 이상 눌림 + 거래량 ≥ 2.0배 폭발 + +4% 이상 양봉(윗꼬리 짧음) + 시총 $100M~$10B</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">52주고점대비</th><th style="text-align:right">거래량비</th><th style="text-align:right">스퀴즈점수</th></tr></thead>
<tbody id="sqBody"><tr><td colspan="7" style="color:#94a3b8">로딩 중...</td></tr></tbody></table></div></div>
</div>
<div class="card"><h3>🚀 오늘 급등 유망주 (사전 포착 TOP 15)</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">조건: 거래량 선행 유입(≥1.3배) + 상승 초입(+0.5%~+7.5%) + 주가≥$5 · 시총≥$300M</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">매수 참고가</th><th style="text-align:right">목표(매도가)</th><th style="text-align:right">손절가</th><th style="text-align:right">거래량비</th><th style="text-align:right">유망점수</th></tr></thead>
<tbody id="preBody"><tr><td colspan="9" style="color:#94a3b8">로딩 중...</td></tr></tbody></table><div class="card" style="border-color:rgba(244,63,94,0.5)"><h3>💥 숏스퀴즈 · 숏커버링 의심 최종 후보 TOP 5</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">복합 분석: 52주 고점 대비 -25% 이상 눌림 + 거래량 ≥ 2.0배 폭발 + +4% 이상 양봉(윗꼬리 짧음) + 시총 $100M~$10B</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">52주고점대비</th><th style="text-align:right">거래량비</th><th style="text-align:right">스퀴즈점수</th></tr></thead>
<tbody id="sqBody"><tr><td colspan="7" style="color:#94a3b8">로딩 중...</td></tr></tbody></table></div></div>
</div><div class="card" style="border-color:rgba(244,63,94,0.5)"><h3>💥 숏스퀴즈 · 숏커버링 의심 최종 후보 TOP 5</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">복합 분석: 52주 고점 대비 -25% 이상 눌림 + 거래량 ≥ 2.0배 폭발 + +4% 이상 양봉(윗꼬리 짧음) + 시총 $100M~$10B</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">52주고점대비</th><th style="text-align:right">거래량비</th><th style="text-align:right">스퀴즈점수</th></tr></thead>
<tbody id="sqBody"><tr><td colspan="7" style="color:#94a3b8">로딩 중...</td></tr></tbody></table></div></div>
</div>
<div class="card"><h3>🇺🇸 미국 전체 진짜 급등주 (가짜 급등 필터링 TOP 15)</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">조건: 주가≥$5 · 시총≥$300M · 평균거래량≥20만 · 거래량비≥1.8배 · 상승률≥+4%</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">거래량비</th><th style="text-align:right">시총</th></tr></thead>
<tbody id="gainBody"><tr><td colspan="6" style="color:#94a3b8">로딩 중...</td></tr></tbody></table><div class="card" style="border-color:rgba(244,63,94,0.5)"><h3>💥 숏스퀴즈 · 숏커버링 의심 최종 후보 TOP 5</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">복합 분석: 52주 고점 대비 -25% 이상 눌림 + 거래량 ≥ 2.0배 폭발 + +4% 이상 양봉(윗꼬리 짧음) + 시총 $100M~$10B</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">52주고점대비</th><th style="text-align:right">거래량비</th><th style="text-align:right">스퀴즈점수</th></tr></thead>
<tbody id="sqBody"><tr><td colspan="7" style="color:#94a3b8">로딩 중...</td></tr></tbody></table></div></div>
</div><div class="card" style="border-color:rgba(244,63,94,0.5)"><h3>💥 숏스퀴즈 · 숏커버링 의심 최종 후보 TOP 5</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">복합 분석: 52주 고점 대비 -25% 이상 눌림 + 거래량 ≥ 2.0배 폭발 + +4% 이상 양봉(윗꼬리 짧음) + 시총 $100M~$10B</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">52주고점대비</th><th style="text-align:right">거래량비</th><th style="text-align:right">스퀴즈점수</th></tr></thead>
<tbody id="sqBody"><tr><td colspan="7" style="color:#94a3b8">로딩 중...</td></tr></tbody></table></div></div>
</div>
<div class="card" style="border-color:rgba(245,158,11,0.5)"><h3>⚡ 초소형 · 거래량 폭발 급등주 TOP 10 (JLHL 스타일)</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">조건: 주가≥$1 · 당일 거래량≥50만주 · 거래량비≥3.0배 · 상승률≥+10% (고위험·고변동 주의)</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">거래량비</th><th style="text-align:right">거래량</th><th style="text-align:right">시총</th></tr></thead>
<tbody id="expBody"><tr><td colspan="7" style="color:#94a3b8">로딩 중...</td></tr></tbody></table><div class="card" style="border-color:rgba(244,63,94,0.5)"><h3>💥 숏스퀴즈 · 숏커버링 의심 최종 후보 TOP 5</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">복합 분석: 52주 고점 대비 -25% 이상 눌림 + 거래량 ≥ 2.0배 폭발 + +4% 이상 양봉(윗꼬리 짧음) + 시총 $100M~$10B</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">52주고점대비</th><th style="text-align:right">거래량비</th><th style="text-align:right">스퀴즈점수</th></tr></thead>
<tbody id="sqBody"><tr><td colspan="7" style="color:#94a3b8">로딩 중...</td></tr></tbody></table></div></div>
</div><div class="card" style="border-color:rgba(244,63,94,0.5)"><h3>💥 숏스퀴즈 · 숏커버링 의심 최종 후보 TOP 5</h3>
<p style="color:#94a3b8;font-size:12px;margin-top:0">복합 분석: 52주 고점 대비 -25% 이상 눌림 + 거래량 ≥ 2.0배 폭발 + +4% 이상 양봉(윗꼬리 짧음) + 시총 $100M~$10B</p>
<div style="overflow-x:auto"><table><thead><tr><th>티커</th><th>종목명</th><th style="text-align:right">현재가</th><th style="text-align:right">등락률</th><th style="text-align:right">52주고점대비</th><th style="text-align:right">거래량비</th><th style="text-align:right">스퀴즈점수</th></tr></thead>
<tbody id="sqBody"><tr><td colspan="7" style="color:#94a3b8">로딩 중...</td></tr></tbody></table></div></div>
</div>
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
    pb.innerHTML = d.pre.length ? d.pre.map(g =>
      `<tr><td><a href="https://finance.yahoo.com/quote/${encodeURIComponent(g.Symbol)}" target="_blank" style="color:#38bdf8;font-weight:700;text-decoration:none">${g.Symbol}</a></td><td>${g.Name}</td><td style="text-align:right">$${g.Price.toFixed(2)}</td><td style="text-align:right;color:#34d399;font-weight:700">+${g.ChangePct.toFixed(2)}%</td><td style="text-align:right">$${g.BuyLow.toFixed(2)}~$${g.Price.toFixed(2)}</td><td style="text-align:right;color:#34d399;font-weight:700">$${g.TargetPrice.toFixed(2)} (+${g.TargetPct}%)</td><td style="text-align:right;color:#fb7185">$${g.StopPrice.toFixed(2)}</td><td style="text-align:right">${g.VolRatio.toFixed(2)}x</td><td style="text-align:right;color:#fbbf24">${g.Score}</td></tr>`
    ).join('') : '<tr><td colspan="9" style="color:#94a3b8">현재 조건에 맞는 사전 포착 종목이 없습니다.</td></tr>';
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


class AnalyzerHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/status":
            self._send_json({"ok": True, "refreshing": _is_refreshing, "error": _last_error})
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

        if self.path == "/surge":
            data = SURGE_PAGE_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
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
            if "</body>" in html:
                html = html.replace("</body>", INJECTED_TOOLBAR + "\n</body>")
            else:
                html += INJECTED_TOOLBAR
            data = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        global _is_refreshing, _last_error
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
