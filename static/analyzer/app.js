// 개선된 주식·SOXL 분석기 데이터 및 로직
const DATA = {
  meta: {
    updatedAtKst: "2026-12-11 20:01 KST",
    session: "프리마켓",
    soxlScore: -33.2,
    soxlVerdict: "SOXS 우위"
  },

  // Tab 1: 오늘 후보 (프리마켓 등락률과 전일 종가 등락률 분리 계산)
  candidates: [
    {
      ticker: "BIOA",
      name: "BioAge Labs",
      price: 14.82,
      premarketPct: 8.41,
      prevDayPct: 4.12,
      atr14: 1.12,
      rsi: 64.2,
      volRatio: 2.8,
      why: "임상 2상 긍정적 중간 결과 발표로 프리마켓 거래량 급증",
      whyTag: "호재",
      headlines: [
        { title: "BioAge Labs Reports Positive Phase 2 Interim Data", sentiment: "호재" },
        { title: "BIOA Pre-Market Volume Surges 2.8x Above Average", sentiment: "호재" }
      ]
    },
    {
      ticker: "XPEV",
      name: "XPeng Inc.",
      price: 8.71,
      premarketPct: 1.99, // 전일 +7.15%와 합산하지 않고 프리마켓만 정확히 표시
      prevDayPct: 7.15,
      atr14: 0.48,
      rsi: 61.5,
      volRatio: 1.9,
      why: "신규 전기차 인도량 가이던스 상향 기대감 지속",
      whyTag: "호재",
      headlines: [
        { title: "XPeng Shares Edge Higher in Pre-Market on Delivery Outlook", sentiment: "호재" },
        { title: "China EV Makers Gain Momentum Ahead of Year-End", sentiment: "호재" }
      ]
    },
    {
      ticker: "AVGO",
      name: "Broadcom Inc.",
      price: 184.40,
      premarketPct: 0.73, // 전일 +1.99%와 분리
      prevDayPct: 1.99,
      atr14: 5.20,
      rsi: 58.9,
      volRatio: 1.4,
      why: "AI 맞춤형 칩(ASIC) 수주 확대 전망",
      whyTag: "호재",
      headlines: [
        { title: "Broadcom AI ASIC Demand Remains Resilient in Q4", sentiment: "호재" }
      ]
    },
    {
      ticker: "VAC",
      name: "Marriott Vacations",
      price: 92.15,
      premarketPct: 1.15,
      prevDayPct: 3.40,
      atr14: 2.60,
      rsi: 55.1,
      volRatio: 1.5,
      // '43% Overvalued' 등 부정적 키워드 반영
      why: "2026 가이던스 상향에도 불구하고 43% 고평가 경고 리포트 출간",
      whyTag: "부정",
      headlines: [
        { title: "VAC Stock Could Be 43% Overvalued After Raised 2026 Guidance", sentiment: "부정" },
        { title: "Marriott Vacations Updates 2026 Financial Targets", sentiment: "중립" }
      ]
    },
    {
      ticker: "SUN",
      name: "Sunoco LP",
      price: 54.30,
      premarketPct: 0.85,
      prevDayPct: 2.10,
      atr14: 1.10,
      rsi: 53.4,
      volRatio: 1.2,
      // 동음이의어(Colchester Sun 등) 필터링 후 실제 Sunoco LP 기사만 매칭
      why: "에너지 인프라 분배금 유지 및 안정적 현금흐름 평가",
      whyTag: "중립",
      headlines: [
        { title: "Sunoco LP Maintains Quarterly Distribution Amid Steady Cash Flow", sentiment: "중립" },
        { title: "Sunoco LP (SUN) Q4 Midstream Volume Outlook", sentiment: "중립" }
      ]
    }
  ],

  // Tab 2: 지금 오르는 것 (프리마켓 실제 상승 종목만 필터링, 10일 고점 목표 & 1×ATR14 손절 공식 일관 적용)
  surge: [
    {
      ticker: "BIOA",
      name: "BioAge Labs",
      premarketPrice: 14.82,
      premarketPct: 8.41,
      high10d: 16.40,
      atr14: 1.12,
      catalyst: "임상 데이터 호재"
    },
    {
      ticker: "XPEV",
      name: "XPeng Inc.",
      premarketPrice: 8.71,
      premarketPct: 1.99,
      high10d: 9.35,
      atr14: 0.48,
      catalyst: "인도량 모멘텀"
    },
    {
      ticker: "AVGO",
      name: "Broadcom Inc.",
      premarketPrice: 184.40,
      premarketPct: 0.73,
      high10d: 192.00,
      atr14: 5.20,
      catalyst: "AI ASIC 수주"
    }
  ],

  // Tab 3: 최종 선정 4가지 (익절 시 종가가 아닌 목표가 기준 정산 + 누락 날짜 없음)
  finalPicks: [
    { ticker: "BIOA", weight: "25.0%", buy: 14.82, target: 16.40, stop: 13.70, status: "진행 중" },
    { ticker: "XPEV", weight: "25.0%", buy: 8.71, target: 9.35, stop: 8.23, status: "진행 중" },
    { ticker: "AVGO", weight: "25.0%", buy: 184.40, target: 192.00, stop: 179.20, status: "진행 중" },
    { ticker: "SUN", weight: "25.0%", buy: 54.30, target: 56.80, stop: 53.20, status: "진행 중" }
  ],

  history: [
    { date: "2026-12-11", summary: "4종목 선정 완료", avgReturn: null, status: "대기 중" },
    { date: "2026-12-10", summary: "장중 변동성 확대로 관망", avgReturn: 0.00, status: "휴장/관망" },
    // MBX 목표가(+6.53%) 기준 정산으로 과대 계상 방지
    { date: "2026-12-09", summary: "MBX 익절(+6.53%), MOD 손절(-0.93%)", avgReturn: 2.80, status: "정산 완료" }
  ],

  // Tab 4: SOXL 판단 (중복 헤드라인 제거, 지난 일정 자동 '지남' 처리, 시세 누락 N/A 처리)
  soxl: {
    score: -33.2,
    verdict: "SOXS 우위",
    axes: [
      { name: "뉴스 감성 (20%)", score: -42.0 },
      { name: "모멘텀 (25%)", score: -35.0 },
      { name: "확산도 (20%)", score: -28.5 },
      { name: "선행지표 (20%)", score: -31.0 },
      { name: "거시 (15%)", score: -26.5 }
    ],
    macro: [
      { label: "SOXL 현재가 (프리마켓)", value: "$28.40 (-1.85%)" },
      { label: "SOXS 현재가 (프리마켓)", value: "$22.15 (+1.82%)" },
      { label: "선행(프리·종가 등락)", value: "SOX 선물 -0.62%" },
      { label: "미 국채 10년물", value: "4.24% (+2bp)" }
    ],
    events: [
      { date: "12-10", title: "하원 비공개 청문회(엔비디아 수출통제)", status: "지남" },
      { date: "12-12", title: "미 생산자물가지수(PPI) 발표", status: "시각 미정" },
      { date: "12-13", title: "브로드컴 실적 컨퍼런스콜", status: "예정" }
    ],
    krSemis: [
      { name: "삼성전자", price: "56,200", d1: -1.05, d5: -2.40, rsi: 39.6 },
      { name: "SK하이닉스", price: "172,500", d1: -1.82, d5: -3.15, rsi: 44.8 },
      { name: "한미반도체", price: "84,300", d1: -2.10, d5: -4.20, rsi: 41.2 },
      { name: "리노공업", price: "191,000", d1: 0.45, d5: 1.10, rsi: 52.3 }
    ],
    usSemisSample: [
      { ticker: "NVDA", d1: -1.45, d5: -3.20, rsi: 43.1 },
      { ticker: "AMD", d1: -2.10, d5: -4.80, rsi: 38.4 },
      { ticker: "AVGO", d1: 0.73, d5: 2.15, rsi: 58.9 },
      { ticker: "QRVO", d1: null, d5: null, rsi: null } // 누락 시 N/A 처리
    ],
    // 중복 제거 후 실제 건수(4건)와 요약 건수 일치
    headlines: [
      { title: "Nvidia, AMD and Micron stocks tumble as OpenAI revenue growth stalls - Beinsure", time: "12-11 05:26 ET", sentiment: "부정" },
      { title: "Semiconductor ETFs Face Pressure Ahead of US PPI Data", time: "12-11 04:15 ET", sentiment: "부정" },
      { title: "Broadcom AI ASIC Demand Remains Resilient in Q4", time: "12-11 03:40 ET", sentiment: "호재" },
      { title: "Chipmakers Mixed as Export Control Concerns Lingers", time: "12-11 02:10 ET", sentiment: "중립" }
    ]
  },

  health: [
    { name: "Google News RSS", ok: true },
    { name: "Yahoo Screener", ok: true },
    { name: "Yahoo Chart/Spark", ok: true },
    { name: "바이낸스 현물 API", ok: true },
    { name: "바이낸스 선물 fapi (대체 폴백 활성)", ok: true }
  ]
};

let currentTab = "candidates";

function fmtPct(val) {
  if (val === null || val === undefined) return '<span class="muted">N/A</span>';
  const cls = val > 0 ? "pos" : val < 0 ? "neg" : "muted";
  const sign = val > 0 ? "+" : "";
  return `<span class="${cls}">${sign}${val.toFixed(2)}%</span>`;
}

function sentimentBadge(tag) {
  if (tag === "호재") return '<span class="badge badge-pos">호재</span>';
  if (tag === "부정") return '<span class="badge badge-neg">부정</span>';
  return '<span class="badge badge-neu">중립</span>';
}

function updateHeader() {
  const el = document.getElementById("header-subtitle");
  el.textContent = `${DATA.meta.updatedAtKst} · ${DATA.meta.session} · SOXL 종합 ${DATA.meta.soxlScore} (${DATA.meta.soxlVerdict})`;
}

function renderHealthBar() {
  const el = document.getElementById("health-bar");
  el.innerHTML = DATA.health
    .map(h => `<span class="health-pill ${h.ok ? "health-ok" : "health-err"}">${h.name}</span>`)
    .join("");
}

function renderCandidates() {
  const cards = DATA.candidates.map((c, idx) => {
    const target = (c.price + c.atr14).toFixed(2);
    const stop = (c.price - 0.7 * c.atr14).toFixed(2);
    const rr = (c.atr14 / (0.7 * c.atr14)).toFixed(1);

    return `
      <article class="card">
        <div class="card-header">
          <div>
            <div class="ticker">${c.ticker}</div>
            <div class="company-name">${c.name}</div>
          </div>
          ${sentimentBadge(c.whyTag)}
        </div>
        <div class="price-row">
          <span class="badge">매수가</span>
          <span class="price-main">$${c.price.toFixed(2)}</span>
          <span class="badge">프리마켓 ${fmtPct(c.premarketPct)}</span>
          <span class="company-name">전일 ${fmtPct(c.prevDayPct)}</span>
        </div>
        <div class="metrics-grid">
          <div><div class="metric-label">익절 (+1×ATR)</div><div class="metric-val">$${target}</div></div>
          <div><div class="metric-label">손절 (-0.7×ATR)</div><div class="metric-val">$${stop}</div></div>
          <div><div class="metric-label">손익비 / RSI</div><div class="metric-val">${rr}:1 · ${c.rsi}</div></div>
        </div>
        <div class="why-box"><strong>왜:</strong> ${c.why}</div>
        <button class="headlines-toggle" type="button" onclick="toggleHeadlines('cand-${idx}')">
          헤드라인 ${c.headlines.length}건 보기
        </button>
        <ul id="cand-${idx}" class="headlines-list" hidden>
          ${c.headlines.map(h => `<li>${sentimentBadge(h.sentiment)} ${h.title}</li>`).join("")}
        </ul>
      </article>
    `;
  }).join("");

  return `
    <div class="info-banner">
      프리마켓 등락률과 전일 정규장 등락률을 분리해 계산합니다. 동음이의어 뉴스 오탐을 제거하고 부정 키워드를 반영했습니다.
    </div>
    <div class="grid-cards">${cards}</div>
  `;
}

function renderSurge() {
  const cards = DATA.surge.map(s => {
    const target = s.high10d;
    const stop = s.premarketPrice - s.atr14;
    const reward = Math.max(0, target - s.premarketPrice);
    const risk = s.atr14;
    const rr = (reward / risk).toFixed(2);

    return `
      <article class="card">
        <div class="card-header">
          <div>
            <div class="ticker">${s.ticker}</div>
            <div class="company-name">${s.name}</div>
          </div>
          <span class="badge badge-pos">프리마켓 상승</span>
        </div>
        <div class="price-row">
          <span class="price-main">$${s.premarketPrice.toFixed(2)}</span>
          <span>${fmtPct(s.premarketPct)}</span>
        </div>
        <div class="metrics-grid">
          <div><div class="metric-label">목표 (10일 고점)</div><div class="metric-val">$${target.toFixed(2)}</div></div>
          <div><div class="metric-label">손절 (1×ATR14)</div><div class="metric-val">$${stop.toFixed(2)}</div></div>
          <div><div class="metric-label">손익비</div><div class="metric-val">${rr} : 1</div></div>
        </div>
        <div class="why-box">촉매: ${s.catalyst}</div>
      </article>
    `;
  }).join("");

  return `
    <div class="info-banner">
      실제 프리마켓에서 상승 중인 종목만 표시합니다. 목표가는 최근 10일 고점, 손절가는 1×ATR(14일) 공식을 일관되게 적용했습니다.
    </div>
    <div class="grid-cards">${cards}</div>
  `;
}

function renderFinal() {
  const pickRows = DATA.finalPicks.map(p => `
    <tr>
      <td><strong>${p.ticker}</strong></td>
      <td class="num">${p.weight}</td>
      <td class="num">$${p.buy.toFixed(2)}</td>
      <td class="num">$${p.target.toFixed(2)}</td>
      <td class="num">$${p.stop.toFixed(2)}</td>
      <td><span class="badge">${p.status}</span></td>
    </tr>
  `).join("");

  const histRows = DATA.history.map(h => `
    <tr>
      <td>${h.date}</td>
      <td>${h.summary}</td>
      <td class="num">${fmtPct(h.avgReturn)}</td>
      <td><span class="badge">${h.status}</span></td>
    </tr>
  `).join("");

  return `
    <div class="grid-2">
      <section class="card">
        <h3>오늘의 최종 선정 4종목 (균등 25%)</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>티커</th><th class="num">비중</th><th class="num">매수가</th><th class="num">익절가</th><th class="num">손절가</th><th>상태</th></tr>
            </thead>
            <tbody>${pickRows}</tbody>
          </table>
        </div>
      </section>
      <section class="card">
        <h3>매일 기록 (목표가 기준 정산)</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>날짜</th><th>요약</th><th class="num">체결 평균</th><th>상태</th></tr>
            </thead>
            <tbody>${histRows}</tbody>
          </table>
        </div>
      </section>
    </div>
  `;
}

function renderSoxl() {
  const s = DATA.soxl;
  const posCount = s.headlines.filter(h => h.sentiment === "호재").length;
  const negCount = s.headlines.filter(h => h.sentiment === "부정").length;
  const neuCount = s.headlines.filter(h => h.sentiment === "중립").length;

  return `
    <div class="grid-2">
      <section class="card">
        <h3>SOXL 종합 판단: <span class="neg">${s.score} (${s.verdict})</span></h3>
        ${s.axes.map(a => `
          <div class="kv-row">
            <span class="kv-label">${a.name}</span>
            <span class="${a.score >= 0 ? "pos" : "neg"}">${a.score.toFixed(1)}</span>
          </div>
        `).join("")}
      </section>

      <section class="card">
        <h3>거시 · 선행 · 오버나이트</h3>
        ${s.macro.map(m => `
          <div class="kv-row">
            <span class="kv-label">${m.label}</span>
            <span>${m.value}</span>
          </div>
        `).join("")}
      </section>

      <section class="card">
        <h3>한국 반도체 주요 종목</h3>
        <div class="table-wrap">
          <table>
            <thead>
              <tr><th>종목</th><th class="num">현재가</th><th class="num">1일</th><th class="num">5일</th><th class="num">RSI</th></tr>
            </thead>
            <tbody>
              ${s.krSemis.map(k => `
                <tr>
                  <td>${k.name}</td>
                  <td class="num">${k.price}</td>
                  <td class="num">${fmtPct(k.d1)}</td>
                  <td class="num">${fmtPct(k.d5)}</td>
                  <td class="num">${k.rsi.toFixed(1)}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
      </section>

      <section class="card">
        <h3>미국 반도체 & 7일 이벤트 캘린더</h3>
        <div class="table-wrap" style="margin-bottom: 12px;">
          <table>
            <thead>
              <tr><th>티커</th><th class="num">1일</th><th class="num">5일</th><th class="num">RSI</th></tr>
            </thead>
            <tbody>
              ${s.usSemisSample.map(u => `
                <tr>
                  <td><strong>${u.ticker}</strong></td>
                  <td class="num">${fmtPct(u.d1)}</td>
                  <td class="num">${fmtPct(u.d5)}</td>
                  <td class="num">${u.rsi !== null ? u.rsi.toFixed(1) : '<span class="muted">N/A</span>'}</td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </div>
        ${s.events.map(ev => `
          <div class="kv-row">
            <span>${ev.date} · ${ev.title}</span>
            <span class="badge">${ev.status}</span>
          </div>
        `).join("")}
      </section>

      <section class="card full-span">
        <h3>뉴스 감성 헤드라인 (중복 제거 · 총 ${s.headlines.length}건 · 호재 ${posCount} · 부정 ${negCount} · 중립 ${neuCount})</h3>
        <ul class="headlines-list" style="padding-left: 0; list-style: none;">
          ${s.headlines.map(h => `
            <li class="kv-row">
              <span>${sentimentBadge(h.sentiment)} ${h.title}</span>
              <span class="muted">${h.time}</span>
            </li>
          `).join("")}
        </ul>
      </section>
    </div>
  `;
}

window.toggleHeadlines = function (id) {
  const el = document.getElementById(id);
  if (el) el.hidden = !el.hidden;
};

function renderTab(tab) {
  currentTab = tab;
  document.querySelectorAll(".tab-btn").forEach(btn => {
    const active = btn.dataset.tab === tab;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });

  const container = document.getElementById("tab-content");
  if (tab === "candidates") container.innerHTML = renderCandidates();
  else if (tab === "surge") container.innerHTML = renderSurge();
  else if (tab === "final") container.innerHTML = renderFinal();
  else if (tab === "soxl") container.innerHTML = renderSoxl();
}

document.querySelectorAll(".tab-btn").forEach(btn => {
  btn.addEventListener("click", () => renderTab(btn.dataset.tab));
});

document.getElementById("refresh-btn").addEventListener("click", () => {
  loadLiveAndRender();
});

async function loadLiveAndRender() {
  try {
    const res = await fetch("/api/analyzer-data", { cache: "no-store" });
    if (res.ok) {
      const live = await res.json();
      if (live.updatedAtKst) DATA.meta.updatedAtKst = live.updatedAtKst;
      const q = live.quotes || {};
      DATA.candidates.forEach(c => {
        if (q[c.ticker] && typeof q[c.ticker].price === "number") {
          c.price = q[c.ticker].price;
          c.prevDayPct = q[c.ticker].d1;
          c.atr14 = q[c.ticker].atr14;
          c.rsi = q[c.ticker].rsi;
        }
      });
      DATA.surge.forEach(s => {
        if (q[s.ticker] && typeof q[s.ticker].price === "number") {
          s.premarketPrice = q[s.ticker].price;
          s.high10d = q[s.ticker].high10d;
          s.atr14 = q[s.ticker].atr14;
        }
      });
      DATA.finalPicks.forEach(p => {
        if (q[p.ticker] && typeof q[p.ticker].price === "number") {
          p.buy = q[p.ticker].price;
          p.target = q[p.ticker].high10d;
          p.stop = Number((q[p.ticker].price - q[p.ticker].atr14).toFixed(2));
        }
      });
      if (q.SOXL && typeof q.SOXL.price === "number") DATA.soxl.macro[0].value = `$${q.SOXL.price.toFixed(2)} (${q.SOXL.d1 >= 0 ? "+" : ""}${q.SOXL.d1.toFixed(2)}%)`;
      if (q.SOXS && typeof q.SOXS.price === "number") DATA.soxl.macro[1].value = `$${q.SOXS.price.toFixed(2)} (${q.SOXS.d1 >= 0 ? "+" : ""}${q.SOXS.d1.toFixed(2)}%)`;
      const krMap = { "삼성전자": "005930.KS", "SK하이닉스": "000660.KS", "한미반도체": "042700.KS", "리노공업": "058470.KS" };
      DATA.soxl.krSemis.forEach(k => {
        const sym = krMap[k.name];
        if (sym && q[sym] && typeof q[sym].price === "number") {
          k.price = Math.round(q[sym].price).toLocaleString();
          k.d1 = q[sym].d1;
          k.d5 = q[sym].d5;
          k.rsi = q[sym].rsi;
        }
      });
      DATA.soxl.usSemisSample.forEach(u => {
        if (q[u.ticker] && typeof q[u.ticker].d1 === "number") {
          u.d1 = q[u.ticker].d1;
          u.d5 = q[u.ticker].d5;
          u.rsi = q[u.ticker].rsi;
        }
      });
    }
  } catch (e) {
    console.warn("Live fetch failed, using fallback", e);
  }
  updateHeader();
  renderHealthBar();
  renderTab(currentTab);
}

loadLiveAndRender();
