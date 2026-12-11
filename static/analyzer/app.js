// 한국투자증권(KIS) 실전 Open API 기반 실시간 분석 대시보드
// 예시/가짜 데이터 없이 실제 API 응답만 렌더링합니다.

let LIVE_DATA = null;
let currentTab = "candidates";

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtPct(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) {
    return '<span class="muted">N/A</span>';
  }
  const n = Number(val);
  const cls = n > 0 ? "pos" : n < 0 ? "neg" : "muted";
  const sign = n > 0 ? "+" : "";
  return `<span class="${cls}">${sign}${n.toFixed(2)}%</span>`;
}

function fmtUsd(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "N/A";
  return `$${Number(val).toFixed(2)}`;
}

function fmtKrw(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "N/A";
  return `${Math.round(Number(val)).toLocaleString()}원`;
}

function sentimentBadge(tag) {
  if (tag === "호재") return '<span class="badge badge-pos">호재</span>';
  if (tag === "부정") return '<span class="badge badge-neg">부정</span>';
  return '<span class="badge badge-neu">중립</span>';
}

function updateHeader() {
  const el = document.getElementById("header-subtitle");
  if (!LIVE_DATA) {
    el.textContent = "한국투자증권 실전 API에서 실시간 시세를 불러오는 중...";
    return;
  }
  if (!LIVE_DATA.ok) {
    el.textContent = `${LIVE_DATA.updatedAtKst || ""} · 데이터 연동 오류`;
    return;
  }
  el.textContent = `${LIVE_DATA.updatedAtKst} · ${LIVE_DATA.session} · SOXL 종합 ${LIVE_DATA.soxlScore} (${LIVE_DATA.soxlVerdict}) · ${LIVE_DATA.source}`;
}

function renderHealthBar() {
  const el = document.getElementById("health-bar");
  if (!LIVE_DATA || !LIVE_DATA.health) {
    el.innerHTML = '<span class="health-pill health-err">KIS 실전 API 연결 대기/오류</span>';
    return;
  }
  el.innerHTML = LIVE_DATA.health
    .map(
      h =>
        `<span class="health-pill ${h.ok ? "health-ok" : "health-err"}">${esc(h.name)}${
          h.detail ? ` (${esc(h.detail)})` : ""
        }</span>`
    )
    .join("");
}

function renderErrorState(msg) {
  return `
    <div class="card" style="border-color: rgba(239, 68, 68, 0.5); background: rgba(239, 68, 68, 0.08);">
      <h3 style="margin-top:0; color:#ef4444;">실시간 시세 조회 실패 (가짜 데이터 표시 안 함)</h3>
      <p style="margin:8px 0; font-size:0.9rem;">${esc(msg)}</p>
      <p class="muted" style="margin:0; font-size:0.82rem;">
        Render 환경변수(<code>KIS_APP_KEY</code>, <code>KIS_APP_SECRET</code>)가 <strong>한국투자증권 실전투자용 Open API 키</strong>로 등록되어 있는지 확인한 뒤 새로고침해 주세요.
      </p>
    </div>
  `;
}

function renderCandidates() {
  const list = LIVE_DATA.candidates || [];
  if (!list.length) {
    return `<div class="info-banner">조건(주가 $5 이상)에 맞는 실시간 후보 종목이 없습니다.</div>`;
  }

  const cards = list
    .map(c => {
      const momentumBadge =
        c.d1 > 0
          ? '<span class="badge badge-pos">상승</span>'
          : c.d1 < 0
          ? '<span class="badge badge-neg">하락</span>'
          : '<span class="badge badge-neu">보합</span>';

      return `
        <article class="card">
          <div class="card-header">
            <div>
              <div class="ticker">${esc(c.ticker)}</div>
              <div class="company-name">${esc(c.name)}</div>
            </div>
            ${momentumBadge}
          </div>
          <div class="price-row">
            <span class="badge">매수가</span>
            <span class="price-main">${fmtUsd(c.price)}</span>
            <span class="badge">등락 ${fmtPct(c.d1)}</span>
            <span class="company-name">5일 ${fmtPct(c.d5)}</span>
          </div>
          <div class="metrics-grid">
            <div><div class="metric-label">익절 (+1×ATR14)</div><div class="metric-val">${fmtUsd(c.target)}</div></div>
            <div><div class="metric-label">손절 (-0.7×ATR14)</div><div class="metric-val">${fmtUsd(c.stop)}</div></div>
            <div><div class="metric-label">손익비 / RSI14</div><div class="metric-val">${c.rr}:1 · ${c.rsi}</div></div>
          </div>
          <div class="why-box">
            ATR(14): ${fmtUsd(c.atr14)} · 거래량 배수: ${c.volRatio}x · 종합점수: ${c.score}
          </div>
        </article>
      `;
    })
    .join("");

  return `
    <div class="info-banner">
      한국투자증권(KIS) 실전 API의 현재가 및 30일 일봉으로 <strong>실제 ATR(14)·RSI(14)·거래량 배수</strong>를 계산해 주가 $5 이상 종목을 정렬합니다.
    </div>
    <div class="grid-cards">${cards}</div>
  `;
}

function renderSurge() {
  const list = LIVE_DATA.surge || [];
  if (!list.length) {
    return `<div class="info-banner">현재 상승 중(등락률 &gt; 0%)인 종목이 없습니다. 하락 종목은 제외됩니다.</div>`;
  }

  const cards = list
    .map(
      s => `
        <article class="card">
          <div class="card-header">
            <div>
              <div class="ticker">${esc(s.ticker)}</div>
              <div class="company-name">${esc(s.name)}</div>
            </div>
            <span class="badge badge-pos">상승 중</span>
          </div>
          <div class="price-row">
            <span class="badge">매수가</span>
            <span class="price-main">${fmtUsd(s.price)}</span>
            <span>${fmtPct(s.d1)}</span>
          </div>
          <div class="metrics-grid">
            <div><div class="metric-label">목표 (10일 고점)</div><div class="metric-val">${fmtUsd(s.high10d)}</div></div>
            <div><div class="metric-label">손절 (1×ATR14)</div><div class="metric-val">${fmtUsd(s.stop)}</div></div>
            <div><div class="metric-label">손익비 / RSI</div><div class="metric-val">${s.rr}:1 · ${s.rsi}</div></div>
          </div>
        </article>
      `
    )
    .join("");

  return `
    <div class="info-banner">
      실제 등락률이 <strong>0% 초과(상승)</strong>인 종목만 필터링합니다. 목표가는 실제 최근 10일 고점, 손절가는 실제 1×ATR(14일)을 적용합니다.
    </div>
    <div class="grid-cards">${cards}</div>
  `;
}

function renderFinal() {
  const picks = LIVE_DATA.finalPicks || [];
  const pickRows = picks
    .map(
      p => `
        <tr>
          <td><strong>${esc(p.ticker)}</strong> <span class="company-name">${esc(p.name)}</span></td>
          <td class="num">${esc(p.weight)}</td>
          <td class="num"><span class="badge">매수가</span> <strong>${fmtUsd(p.buy)}</strong></td>
          <td class="num">${fmtUsd(p.target)}</td>
          <td class="num">${fmtUsd(p.stop)}</td>
          <td class="num">${fmtPct(p.d1)}</td>
        </tr>
      `
    )
    .join("");

  return `
    <div class="grid-2">
      <section class="card full-span">
        <h3>오늘의 최종 선정 4종목 (균등 25% · 실시간 매수가 기준)</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>종목</th>
                <th class="num">비중</th>
                <th class="num">매수가</th>
                <th class="num">익절가 (+1×ATR)</th>
                <th class="num">손절가 (-0.7×ATR)</th>
                <th class="num">현재 등락</th>
              </tr>
            </thead>
            <tbody>${pickRows || '<tr><td colspan="6" class="muted">선정된 종목이 없습니다.</td></tr>'}</tbody>
          </table>
        </div>
      </section>
    </div>
  `;
}

function renderSoxl() {
  const s = LIVE_DATA.soxl;
  const soxl = s.etfs?.SOXL;
  const soxs = s.etfs?.SOXS;
  const headlines = s.headlines || [];
  const posCount = headlines.filter(h => h.sentiment === "호재").length;
  const negCount = headlines.filter(h => h.sentiment === "부정").length;
  const neuCount = headlines.filter(h => h.sentiment === "중립").length;
  const scoreCls = s.score > 0 ? "pos" : s.score < 0 ? "neg" : "muted";

  return `
    <div class="grid-2">
      <section class="card">
        <h3>SOXL 종합 판단: <span class="${scoreCls}">${s.score} (${esc(s.verdict)})</span></h3>
        ${(s.axes || [])
          .map(
            a => `
              <div class="kv-row">
                <span class="kv-label">${esc(a.name)}</span>
                <span class="${a.score > 0 ? "pos" : a.score < 0 ? "neg" : "muted"}">${a.score.toFixed(1)}</span>
              </div>
            `
          )
          .join("")}
      </section>

      <section class="card">
        <h3>SOXL / SOXS 실시간 시세 (KIS)</h3>
        <div class="kv-row">
          <span class="kv-label">SOXL 현재가</span>
          <span>${soxl ? `${fmtUsd(soxl.price)} (${fmtPct(soxl.d1)}) · RSI ${soxl.rsi}` : '<span class="muted">N/A</span>'}</span>
        </div>
        <div class="kv-row">
          <span class="kv-label">SOXS 현재가</span>
          <span>${soxs ? `${fmtUsd(soxs.price)} (${fmtPct(soxs.d1)}) · RSI ${soxs.rsi}` : '<span class="muted">N/A</span>'}</span>
        </div>
        <div class="kv-row">
          <span class="kv-label">SOXL 10일 고점 / ATR14</span>
          <span>${soxl ? `${fmtUsd(soxl.high10d)} / ${fmtUsd(soxl.atr14)}` : '<span class="muted">N/A</span>'}</span>
        </div>
        <div class="kv-row">
          <span class="kv-label">SOXS 10일 고점 / ATR14</span>
          <span>${soxs ? `${fmtUsd(soxs.high10d)} / ${fmtUsd(soxs.atr14)}` : '<span class="muted">N/A</span>'}</span>
        </div>
      </section>

      <section class="card">
        <h3>한국 반도체 주요 종목 (KIS 국내)</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>종목</th><th class="num">현재가</th><th class="num">1일</th><th class="num">5일</th><th class="num">RSI14</th></tr>
            </thead>
            <tbody>
              ${(s.krSemis || [])
                .map(
                  k => `
                    <tr>
                      <td>${esc(k.name)}</td>
                      <td class="num">${fmtKrw(k.price)}</td>
                      <td class="num">${fmtPct(k.d1)}</td>
                      <td class="num">${fmtPct(k.d5)}</td>
                      <td class="num">${k.rsi.toFixed(1)}</td>
                    </tr>
                  `
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </section>

      <section class="card">
        <h3>미국 반도체 주요 종목 (KIS 해외)</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>티커</th><th class="num">현재가</th><th class="num">1일</th><th class="num">5일</th><th class="num">RSI14</th></tr>
            </thead>
            <tbody>
              ${(s.usSemis || [])
                .map(
                  u => `
                    <tr>
                      <td><strong>${esc(u.ticker)}</strong></td>
                      <td class="num">${fmtUsd(u.price)}</td>
                      <td class="num">${fmtPct(u.d1)}</td>
                      <td class="num">${fmtPct(u.d5)}</td>
                      <td class="num">${u.rsi.toFixed(1)}</td>
                    </tr>
                  `
                )
                .join("")}
            </tbody>
          </table>
        </div>
      </section>

      <section class="card full-span">
        <h3>반도체 뉴스 감성 헤드라인 (중복 제거 · 총 ${headlines.length}건 · 호재 ${posCount} · 부정 ${negCount} · 중립 ${neuCount})</h3>
        ${
          headlines.length
            ? `<ul class="headlines-list" style="padding-left:0; list-style:none;">
                ${headlines
                  .map(
                    h => `
                      <li class="kv-row">
                        <span>${sentimentBadge(h.sentiment)} <a href="${esc(h.link)}" target="_blank" rel="noopener" style="color:inherit; text-decoration:none;">${esc(h.title)}</a></span>
                        <span class="muted">${esc(h.time)}</span>
                      </li>
                    `
                  )
                  .join("")}
              </ul>`
            : '<p class="muted" style="margin:8px 0 0;">현재 불러온 뉴스 헤드라인이 없습니다.</p>'
        }
      </section>
    </div>
  `;
}

function renderTab(tab) {
  currentTab = tab;
  document.querySelectorAll(".tab-btn").forEach(btn => {
    const active = btn.dataset.tab === tab;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });

  const container = document.getElementById("tab-content");
  if (!LIVE_DATA) {
    container.innerHTML = `<div class="info-banner">한국투자증권(KIS) 실전 API에서 실시간 시세와 30일 일봉 지표를 계산하고 있습니다... (약 3~5초 소요)</div>`;
    return;
  }
  if (!LIVE_DATA.ok) {
    container.innerHTML = renderErrorState(LIVE_DATA.error || "알 수 없는 오류");
    return;
  }

  if (tab === "candidates") container.innerHTML = renderCandidates();
  else if (tab === "surge") container.innerHTML = renderSurge();
  else if (tab === "final") container.innerHTML = renderFinal();
  else if (tab === "soxl") container.innerHTML = renderSoxl();
}

async function loadLiveAndRender(forceRefresh = false) {
  const btn = document.getElementById("refresh-btn");
  btn.disabled = true;
  btn.textContent = "불러오는 중...";
  if (!LIVE_DATA) {
    updateHeader();
    renderTab(currentTab);
  }
  try {
    const url = forceRefresh ? "/api/analyzer-data?refresh=1" : "/api/analyzer-data";
    const res = await fetch(url, { cache: "no-store" });
    const data = await res.json();
    LIVE_DATA = data;
  } catch (e) {
    LIVE_DATA = { ok: false, error: `네트워크 오류: ${e.message}` };
  } finally {
    btn.disabled = false;
    btn.textContent = "새로고침";
  }
  updateHeader();
  renderHealthBar();
  renderTab(currentTab);
}

document.querySelectorAll(".tab-btn").forEach(btn => {
  btn.addEventListener("click", () => renderTab(btn.dataset.tab));
});

document.getElementById("refresh-btn").addEventListener("click", () => {
  loadLiveAndRender(true);
});

loadLiveAndRender(false);
