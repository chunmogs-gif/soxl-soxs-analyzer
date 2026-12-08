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
  <button id="btn-live-refresh" onclick="triggerLiveRefresh()" style="cursor:pointer;background:#0284c7;color:#fff;border:0;border-radius:999px;padding:6px 14px;font-size:12.5px;font-weight:700;">🔄 지금 실시간 다시 분석</button>
  <span id="live-refresh-status" style="font-size:12px;color:#cbd5e1;display:none;"></span>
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


class AnalyzerHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/status":
            self._send_json({"ok": True, "refreshing": _is_refreshing, "error": _last_error})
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
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ANALYZE_PS1)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                timeout=120,
            )
            if proc.returncode != 0:
                _last_error = (proc.stderr or proc.stdout or "Unknown error")[:300]
                self._send_json({"ok": False, "error": _last_error}, status=500)
            else:
                self._send_json({"ok": True, "updatedAt": int(time.time())})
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
