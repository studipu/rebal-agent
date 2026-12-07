/* 결재 데스크 화면. 빌드 도구 없이 동작하는 바닐라 JS.
   데이터는 모두 서버(/api)에서 받고, 숫자는 서버가 계산한 값을 표시만 한다. */

"use strict";

const TOKEN = document.querySelector('meta[name="rebal-token"]').content;
const main = document.getElementById("main");

// ---------------- 공통 ----------------

const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const won = (n) => (n === null || n === undefined || n === "" ? "-" : Number(n).toLocaleString("ko-KR"));
const pct = (x, d = 2) => (x === null || x === undefined || x === "" ? "-" : (Number(x) * 100).toFixed(d) + "%");
const time = (iso) => (iso ? iso.replace("T", " ").slice(5, 16) : "");

const KIND = { disclosure: "공시 브리핑", rebalancing: "리밸런싱 주문" };
const STATE = {
  pending_review: "결재 대기", approved: "승인", rejected: "반려", invalidated: "무효 (파일 변경)",
  blocked: "차단 (한도·검증)", in_progress: "작성 중",
};

async function api(path, opts = {}) {
  const init = { headers: { "Content-Type": "application/json" }, ...opts };
  if (init.method && init.method !== "GET") init.headers["X-Rebal-Token"] = TOKEN;
  const res = await fetch(path, init);
  let body = null;
  try { body = await res.json(); } catch { /* 본문 없음 */ }
  if (!res.ok) {
    const msg = body?.detail || body?.error || `요청 실패 (${res.status})`;
    const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    err.status = res.status;
    throw err;
  }
  return body;
}
const post = (path, data) => api(path, { method: "POST", body: JSON.stringify(data ?? {}) });

let toastTimer;
function toast(msg) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove("show"), 4000);
}

function busy(btn, on) {
  if (!btn) return;
  btn.setAttribute("aria-busy", on ? "true" : "false");
  btn.disabled = on;
}

function stateTag(s) {
  return `<span class="state ${esc(s)}">${esc(STATE[s] || s)}</span>`;
}

// ---------------- 라우터 ----------------

const routes = [
  [/^#?\/?$/, viewInbox, "inbox"],
  [/^#\/disclosure$/, viewDisclosure, "disclosure"],
  [/^#\/rebalancing$/, viewRebalancing, "rebalancing"],
  [/^#\/log(?:\/(\d{4}-\d{2}-\d{2}))?$/, viewLog, "log"],
  [/^#\/run\/([0-9A-Z_-]+)$/, viewRun, "inbox"],
];

async function route() {
  const hash = location.hash || "#/";
  for (const [re, view, nav] of routes) {
    const m = hash.match(re);
    if (m) {
      document.querySelectorAll("[data-nav]").forEach((a) => {
        if (a.dataset.nav === nav) a.setAttribute("aria-current", "page");
        else a.removeAttribute("aria-current");
      });
      main.innerHTML = `<p class="loading">불러오는 중</p>`;
      try {
        await view(...m.slice(1));
      } catch (e) {
        main.innerHTML = `<div class="error-box"><strong>화면을 불러오지 못했습니다.</strong><p>${esc(e.message)}</p>
          <button class="btn secondary" onclick="route()">다시 불러오기</button></div>`;
      }
      main.focus({ preventScroll: true });
      refreshChrome();
      return;
    }
  }
  location.hash = "#/";
}
window.addEventListener("hashchange", () => { window.scrollTo(0, 0); route(); });

async function refreshChrome() {
  try {
    const [{ runs }, st] = await Promise.all([api("/api/runs"), api("/api/status")]);
    const n = runs.filter((r) => r.status === "pending_review").length;
    const c = document.getElementById("pending-count");
    c.textContent = n;
    c.hidden = n === 0;
    c.setAttribute("aria-label", `결재 대기 ${n}건`);
    document.getElementById("conn").innerHTML = `
      <div><dt>DART</dt><dd class="${st.dart_key ? "" : "off"}">${st.dart_key ? "키 연결됨" : "키 없음 (.env)"}</dd></div>
      <div><dt>문장 작성</dt><dd class="${st.llm ? "" : "off"}">${st.llm ? `키 있음 (${esc(st.model)})` : "키 없음, 템플릿 사용"}</dd></div>`;
  } catch { /* 보조 정보라 실패해도 화면은 유지 */ }
}

// ---------------- 결재함 ----------------

function ledgerRow(r) {
  const facts = Object.entries(r.facts || {}).filter(([, v]) => v !== null && v !== undefined && v !== false)
    .map(([k, v]) => `<span>${esc(k)} <b>${esc(v === true ? "있음" : v)}</b></span>`).join("");
  const who = r.reviewer ? ` <span class="muted">${esc(r.reviewer)}</span>` : "";
  return `<a class="ledger-row" href="#/run/${esc(r.run_id)}">
      <span class="kind">${esc(KIND[r.kind] || r.kind)}</span>
      <span><span class="title">${esc(r.title)}</span><span class="facts">${facts}<span>작성 ${esc(time(r.created_at))}</span></span></span>
      <span>${stateTag(r.status)}${who}</span>
    </a>`;
}

async function viewInbox() {
  const { runs } = await api("/api/runs");
  const pending = runs.filter((r) => r.status === "pending_review");
  const rest = runs.filter((r) => r.status !== "pending_review").slice(0, 20);
  main.innerHTML = `
    <h1 class="page-title">${pending.length ? `결재할 문서 ${pending.length}건` : "결재할 문서가 없습니다"}</h1>
    <p class="lede">에이전트가 만든 초안입니다. 원문을 확인하고 승인하거나 반려하세요. 승인한 문서만 보관함(outbox)으로 내보낼 수 있습니다.</p>
    <section aria-labelledby="h-pending">
      <h2 class="section" id="h-pending">결재 대기</h2>
      <div class="ledger">${pending.map(ledgerRow).join("") || `<div class="ledger-empty">
        <p>대기 중인 초안이 없습니다.</p>
        <a class="btn secondary" href="#/disclosure">오늘 공시 브리핑 만들기</a>
        <a class="btn secondary" href="#/rebalancing">리밸런싱 주문 만들기</a></div>`}</div>
    </section>
    <section aria-labelledby="h-recent">
      <h2 class="section" id="h-recent">최근 처리</h2>
      <div class="ledger">${rest.map(ledgerRow).join("") || `<div class="ledger-empty"><p>아직 처리한 문서가 없습니다.</p></div>`}</div>
    </section>`;
}

// ---------------- 실행 단계 표시 ----------------

function stepsHTML(names) {
  return `<ol class="steps">${names.map((n, i) => `<li data-s="idle" data-i="${i}">
      <span><span class="step-name">${esc(n)}</span><div class="step-out"></div></span></li>`).join("")}</ol>`;
}
function setStep(root, i, s, out) {
  const li = root.querySelector(`.steps li[data-i="${i}"]`);
  li.dataset.s = s;
  if (out !== undefined) li.querySelector(".step-out").innerHTML = out;
}
function resetSteps(root) {
  root.querySelectorAll(".steps li").forEach((li) => { li.dataset.s = "idle"; li.querySelector(".step-out").innerHTML = ""; });
  root.querySelector(".runner-end").innerHTML = "";
}

// ---------------- 공시 브리핑 ----------------

async function viewDisclosure() {
  const [{ runs }, st] = await Promise.all([api("/api/runs"), api("/api/status")]);
  const past = runs.filter((r) => r.kind === "disclosure");
  const today = new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);
  main.innerHTML = `
    <h1 class="page-title">관심 종목 공시 브리핑</h1>
    <p class="lede">DART에서 관심 종목의 새 공시를 모아 중요한 것만 골라 브리핑 초안을 만듭니다. 중요도는 분류 규칙이 정하고, 유상증자·전환사채는 신주 수와 희석률 같은 수치를 함께 붙입니다.</p>
    ${st.dart_key ? "" : `<div class="banner note"><strong>DART 키가 없습니다.</strong>opendart.fss.or.kr에서 무료로 받아 프로젝트의 .env 파일에 DART_API_KEY=로 넣은 뒤 서버를 다시 켜세요.</div>`}
    <section class="runner" id="runner" aria-labelledby="h-run">
      <h2 class="section" id="h-run">브리핑 만들기</h2>
      <form class="form-row" id="f">
        <div class="field"><label for="d">기준일</label><input type="date" id="d" value="${today}" required></div>
        <div class="field"><label for="lb">수집 범위</label>
          <select id="lb"><option value="1">하루 전부터</option><option value="3">3일 전부터 (월요일)</option><option value="7">7일 전부터</option></select></div>
        <button class="btn" id="go" ${st.dart_key ? "" : "disabled"}>공시 모아서 브리핑 만들기</button>
      </form>
      ${stepsHTML(["DART에서 공시 수집", "분류하고 핵심 수치 추출", "브리핑 초안 작성"])}
      <div class="runner-end" aria-live="polite"></div>
    </section>
    <section aria-labelledby="h-past">
      <h2 class="section" id="h-past">지난 브리핑</h2>
      <div class="ledger">${past.map(ledgerRow).join("") || `<div class="ledger-empty"><p>아직 만든 브리핑이 없습니다.</p></div>`}</div>
    </section>`;

  const root = document.getElementById("runner");
  document.getElementById("f").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("go");
    busy(btn, true);
    resetSteps(root);
    const end = root.querySelector(".runner-end");
    let i = 0;
    try {
      setStep(root, 0, "running", "관심 종목마다 DART를 조회하고 있습니다");
      const f = await post("/api/disclosure/fetch", { date: document.getElementById("d").value, lookback_days: Number(document.getElementById("lb").value) });
      if (f.refused) { setStep(root, 0, "stopped", esc(f.reason)); return; }
      const miss = f.missing_companies.length ? ` · 고유번호 없음: ${esc(f.missing_companies.join(", "))}` : "";
      setStep(root, 0, "done", `${esc(f.range)} · 전체 ${f.n_disclosures}건 중 새 공시 ${f.n_new}건${miss}`);
      if (f.n_new === 0) { end.innerHTML = `<span class="muted">새 공시가 없어 브리핑을 만들지 않았습니다.</span>`; return; }
      i = 1;
      setStep(root, 1, "running", "제목을 규칙으로 분류하고 있습니다");
      const a = await post(`/api/disclosure/${f.run_id}/analyze`);
      if (a.refused) { setStep(root, 1, "stopped", esc(a.reason)); return; }
      setStep(root, 1, "done", `중요 ${a.counts.high}건, 참고 ${a.counts.medium}건, 그 외 ${a.counts.low}건 (규칙 ${a.classify.n_rule}, LLM ${a.classify.n_llm}, 미분류 ${a.classify.n_unclassified})`);
      i = 2;
      setStep(root, 2, "running", "중요 공시마다 설명 문장을 쓰고 숫자를 대조하고 있습니다");
      const b = await post(`/api/disclosure/${f.run_id}/draft`);
      if (b.refused) { setStep(root, 2, "stopped", esc(b.reason)); return; }
      setStep(root, 2, "done", `문장 출처 ${b.source === "llm" ? "Claude" : b.source === "template_fallback" ? "템플릿 (Claude 사용 불가)" : esc(b.source)}, 반려 ${b.rejections}회`);
      end.innerHTML = `<a class="btn" href="#/run/${esc(f.run_id)}">브리핑 검토하기</a><span class="muted">결재 대기로 올라갔습니다.</span>`;
    } catch (err) {
      setStep(root, i, "stopped", esc(err.message));
    } finally {
      busy(btn, false);
      refreshChrome();
    }
  });
}

// ---------------- 리밸런싱 ----------------

async function viewRebalancing() {
  const [pf, { runs }] = await Promise.all([api("/api/funds"), api("/api/runs")]);
  const past = runs.filter((r) => r.kind === "rebalancing");
  main.innerHTML = `
    <h1 class="page-title">리밸런싱 주문</h1>
    <p class="lede">기준일 ${esc(pf.asof)} 보유내역과 목표 비중을 비교해 주문을 계산합니다. 한도 점검이나 검증에 걸리면 주문지를 만들지 않고 사유를 보여 줍니다. 펀드 데이터는 시연용 가상 데이터입니다.</p>
    <section aria-labelledby="h-funds">
      <h2 class="section" id="h-funds">펀드</h2>
      <div class="table-wrap"><table>
        <thead><tr><th>펀드</th><th class="num">순자산(원)</th><th class="num">현금(원)</th><th class="num">현금 비중</th><th>목표에서 벗어난 종목 (기준 ±${pct(pf.drift_threshold, 0)})</th><th><span class="sr-only">실행</span></th></tr></thead>
        <tbody>${pf.funds.map((f) => `<tr>
          <th scope="row">${esc(f.fund_id)}</th>
          <td class="num">${won(f.nav_krw)}</td><td class="num">${won(f.cash_krw)}</td><td class="num">${pct(f.cash_weight)}</td>
          <td>${f.n_off_target}개 <span class="muted">${f.off_target.map((o) => `${esc(o.name)} ${pct(o.weight, 1)}→${pct(o.target_weight, 1)}`).join(", ")}</span></td>
          <td><button class="btn secondary" data-fund="${esc(f.fund_id)}">주문 만들기</button></td></tr>`).join("")}</tbody>
      </table></div>
    </section>
    <section class="runner" id="runner" aria-labelledby="h-run" hidden>
      <h2 class="section" id="h-run">주문 만들기</h2>
      ${stepsHTML(["주문 계산", "한도 점검", "독립 재계산 검증", "주문지 작성", "증권사 메일 초안"])}
      <div class="runner-end" aria-live="polite"></div>
    </section>
    <section aria-labelledby="h-past">
      <h2 class="section" id="h-past">지난 주문</h2>
      <div class="ledger">${past.map(ledgerRow).join("") || `<div class="ledger-empty"><p>아직 만든 주문이 없습니다.</p></div>`}</div>
    </section>`;

  const root = document.getElementById("runner");
  main.querySelectorAll("[data-fund]").forEach((btn) => btn.addEventListener("click", async () => {
    const fund = btn.dataset.fund;
    main.querySelectorAll("[data-fund]").forEach((b) => (b.disabled = true));
    busy(btn, true);
    root.hidden = false;
    root.querySelector("#h-run").textContent = `${fund} 주문 만들기`;
    resetSteps(root);
    root.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
    const end = root.querySelector(".runner-end");
    let i = 0, runId = null;
    try {
      setStep(root, 0, "running");
      const c = await post(`/api/rebalancing/compute/${fund}`);
      runId = c.run_id;
      setStep(root, 0, "done", `주문 ${c.n_orders}건 (매도 ${won(c.total_sell_krw)}원, 매수 ${won(c.total_buy_krw)}원)${c.scaled ? " · 현금 부족으로 매수 축소" : ""}`);
      i = 1; setStep(root, 1, "running");
      const k = await post(`/api/rebalancing/${runId}/compliance`);
      setStep(root, 1, k.passed ? "done" : "stopped", k.passed ? `통과${k.warnings.length ? " · 경고 " + esc(k.warnings.join(", ")) : ""}` : `위반 ${esc(k.blocked_by.join(", "))}`);
      i = 2; setStep(root, 2, "running");
      const v = await post(`/api/rebalancing/${runId}/validate`);
      setStep(root, 2, v.passed ? "done" : "stopped", v.passed ? `통과 · 목표 이탈 종목 ${v.metrics.M1_off_target_before} → ${v.metrics.M1_off_target_after}` : `실패 ${esc(v.failed.join(", "))}`);
      i = 3; setStep(root, 3, "running");
      const s = await post(`/api/rebalancing/${runId}/sheet`);
      if (s.refused) {
        setStep(root, 3, "stopped", "만들지 않음: 위 점검을 통과하지 못했습니다");
        end.innerHTML = `<a class="btn secondary" href="#/run/${esc(runId)}">차단 사유 보기</a><span class="muted">한도·검증 실패는 화면에서 우회할 수 없습니다. 목표 비중이나 설정을 확인하세요.</span>`;
        return;
      }
      setStep(root, 3, "done", "order_sheet.xlsx");
      i = 4; setStep(root, 4, "running", "메일 문장을 쓰고 숫자를 대조하고 있습니다");
      const m = await post(`/api/rebalancing/${runId}/email`);
      if (m.refused) { setStep(root, 4, "stopped", esc(m.reason)); return; }
      setStep(root, 4, "done", `문장 출처 ${m.source === "llm" ? "Claude" : "템플릿 (Claude 사용 불가)"}, 반려 ${m.rejections}회`);
      end.innerHTML = `<a class="btn" href="#/run/${esc(runId)}">주문 검토하기</a><span class="muted">결재 대기로 올라갔습니다.</span>`;
    } catch (err) {
      setStep(root, i, "stopped", esc(err.message));
    } finally {
      busy(btn, false);
      main.querySelectorAll("[data-fund]").forEach((b) => (b.disabled = false));
      refreshChrome();
    }
  }));
}

// ---------------- 문서 상세 ----------------

/* 브리핑 markdown 을 안전하게 그린다: 모든 글자를 escape 한 뒤, 정해진 형식만 태그로 바꾼다.
   링크는 DART 원문 주소만 살린다. 결재할 문서를 고쳐 보여 주지 않고 원문 그대로 보여 주는 것이 목적. */
function renderBriefing(md) {
  const link = (s) => esc(s).replace(/https:\/\/dart\.fss\.or\.kr\/[^\s<)]+/g, (u) => `<a href="${u}" target="_blank" rel="noopener noreferrer">${u}</a>`);
  const lines = md.split("\n");
  const out = [];
  let list = null, table = null, inImportant = false;
  const flush = () => {
    if (list) { out.push(`<ul>${list.join("")}</ul>`); list = null; }
    if (table) {
      const rows = table.filter((r) => !/^\|\s*-+/.test(r));
      const cells = (r) => r.replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
      const [h, ...b] = rows;
      out.push(`<table><thead><tr>${cells(h).map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${b.map((r) => `<tr>${cells(r).map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
      table = null;
    }
  };
  for (const raw of lines) {
    const t = raw.trim();
    if (t.startsWith("|")) { if (list) { out.push(`<ul>${list.join("")}</ul>`); list = null; } (table ||= []).push(t); continue; }
    if (table) flush();
    if (t.startsWith("- ")) { (list ||= []).push(`<li>${link(t.slice(2))}</li>`); continue; }
    flush();
    if (!t) continue;
    if (t.startsWith("### ")) {
      if (inImportant) out.push("</div>");
      out.push(`<div class="important"><h3>${link(t.slice(4))}</h3>`); inImportant = true; continue;
    }
    if (inImportant && (t.startsWith("## ") || t === "---")) { out.push("</div>"); inImportant = false; }
    if (t.startsWith("# ")) out.push(`<h1>${link(t.slice(2))}</h1>`);
    else if (t.startsWith("## ")) out.push(`<h2>${link(t.slice(3))}</h2>`);
    else if (t === "---") out.push("<hr>");
    else out.push(`<p>${link(t)}</p>`);
  }
  flush();
  if (inImportant) out.push("</div>");
  return out.join("\n");
}

/* 점검 상세: 서버가 준 값을 그대로, 사람이 읽는 말로. 비율은 반올림으로 한도 경계가 가려지지 않게 소수 넷째 자리까지. */
function detailText(d) {
  if (typeof d === "string") return d;
  const who = d.name ? `${d.name}(${d.ticker})` : d.ticker || "";
  const parts = [];
  if (d.value !== undefined) parts.push(`${d.traded_krw !== undefined ? "매매금액/NAV" : "주문 후 비중"} ${pct(d.value, 4)}`);
  if (d.limit !== undefined) parts.push(`한도 ${pct(d.limit, 0)}`);
  if (d.side) parts.push(d.side === "SELL" ? "매도" : "매수");
  const rest = Object.entries(d).filter(([k]) => !["name", "ticker", "value", "limit", "side", "traded_krw"].includes(k)).map(([k, v]) => `${k} ${v}`);
  return [who, parts.join(", "), ...rest].filter(Boolean).join(" ");
}

function checksHTML(res, labelOk = "통과") {
  if (!res) return `<p class="muted">아직 점검하지 않았습니다.</p>`;
  return `<ul class="checks">${res.results.map((r) => {
    const cls = r.passed ? "ok" : r.severity === "warn" ? "warn" : "bad";
    const word = r.passed ? labelOk : r.severity === "warn" ? "경고" : "위반";
    const det = !r.passed && r.details?.length ? `<span class="detail">${esc(r.details.map(detailText).join(" / "))}</span>` : "";
    return `<li><span class="rule">${esc(r.rule)}</span><span>${esc(r.desc)}</span><span class="${cls}">${word}</span>${det}</li>`;
  }).join("")}</ul>`;
}

function kyuljaeHTML(run, stampNow = false) {
  const a = run.approval;
  const draftAt = a?.history?.find((h) => h.event === "draft_created")?.at;
  let cell;
  if (!a) cell = `<div class="k-cell wait"><span class="k-wait">${run.status === "blocked" ? "결재 불가" : "초안 없음"}</span></div>`;
  else if (a.status === "approved") cell = `<div class="k-cell"><span class="seal ${stampNow ? "stamp" : ""}" role="img" aria-label="${esc(a.reviewer)} 승인"><span>${esc(a.reviewer)}<small>승인</small></span></span><span class="k-when">${esc(time(a.decided_at))}</span></div>`;
  else if (a.status === "rejected") cell = `<div class="k-cell rejected"><span class="k-name">${esc(a.reviewer)}</span><span class="k-when">${esc(time(a.decided_at))}</span></div>`;
  else if (a.status === "invalidated") cell = `<div class="k-cell invalidated"><span class="k-wait">파일이 바뀌어 다시 만들어야 합니다</span></div>`;
  else cell = `<div class="k-cell wait"><span class="k-wait">검토 대기</span></div>`;
  return `<div class="kyuljae" aria-label="결재란">
      <div><div class="k-head">작성</div><div class="k-cell"><span class="k-name">에이전트</span><span class="k-when">${esc(time(draftAt))}</span></div></div>
      <div><div class="k-head">승인</div>${cell}</div>
    </div>`;
}

const EVENT = { draft_created: "초안 작성", approved: "승인", rejected: "반려", exported: "보관함으로 내보냄", invalidated: "무효 처리" };

function panelHTML(run, stampNow) {
  const a = run.approval;
  const pending = a && a.status === "pending_review";
  const approved = a && a.status === "approved";
  const exported = approved && a.history.some((h) => h.event === "exported");
  const form = pending ? `
    <form class="decide" id="decide">
      <div class="field"><label for="by">결재자 이름 <span aria-hidden="true">*</span></label>
        <input type="text" id="by" autocomplete="name" required value="${esc(localStorage.getItem("rebal.reviewer") || "")}"></div>
      <div class="field"><label for="cm">의견</label><textarea id="cm" placeholder="반려할 때는 사유를 적어 주세요"></textarea></div>
      <p class="err" id="derr" role="alert" hidden></p>
      <div class="actions">
        <button class="btn approve" data-d="approve">승인</button>
        <button class="btn secondary" data-d="reject">반려</button>
      </div>
      <p class="help muted" style="margin:0;font-size:13px">승인하면 지금 보이는 파일의 지문(sha256)이 고정됩니다. 이후 파일이 바뀌면 승인이 무효가 됩니다.</p>
    </form>` : "";
  const exp = approved ? `<div class="decide">${exported
    ? `<p style="margin:0">보관함(outbox)으로 내보냈습니다. 실제 발송은 하지 않습니다.</p>`
    : `<button class="btn" id="export">보관함으로 내보내기</button><p class="help muted" style="margin:0;font-size:13px">outbox/ 폴더로 복사만 합니다. 메일 발송·배포는 하지 않습니다.</p>`}</div>` : "";
  const files = a ? `<details class="hashes"><summary>검토 대상 파일 지문</summary>${Object.entries(a.files).map(([k, h]) => `<div><b>${esc(a.file_names[k])}</b><br>${esc(h)}</div>`).join("")}</details>` : "";
  const hist = a ? `<ul class="history">${a.history.map((h) => `<li><time>${esc(time(h.at))}</time><span>${esc(EVENT[h.event] || h.event)}${h.by ? ` · ${esc(h.by)}` : ""}${h.channel ? ` (${h.channel === "web" ? "화면" : "터미널"})` : ""}${h.comment ? `<br><span class="muted">${esc(h.comment)}</span>` : ""}${h.reason ? `<br><span class="muted">${esc(h.reason)}</span>` : ""}</span></li>`).join("")}</ul>` : `<p class="muted" style="margin:0">기록 없음</p>`;
  return `<aside class="panel" aria-label="결재">
      <section class="box">${kyuljaeHTML(run, stampNow)}${form}${exp}</section>
      <section class="box"><h2>결재 기록</h2>${hist}${files}</section>
    </aside>`;
}

function docHTML(run) {
  if (run.kind === "disclosure") {
    if (!run.briefing) return `<div class="sheet"><p class="muted">아직 브리핑 초안이 없습니다. 공시 브리핑 화면에서 다시 만들어 주세요.</p></div>`;
    const changed = run.analysis?.meta?.rules_changed_since_fetch ? `<div class="banner note"><strong>수집 후 분류 규칙이 바뀌었습니다.</strong>이 문서는 바뀐 규칙으로 다시 분석한 결과입니다.</div>` : "";
    return `<article class="sheet">${changed}<p class="sheet-label">결재 대상 원문 · briefing.md</p><div class="md">${renderBriefing(run.briefing)}</div></article>`;
  }
  const blocked = run.status === "blocked" ? `<div class="banner"><strong>한도 점검 또는 검증을 통과하지 못해 주문지를 만들지 않았습니다.</strong>아래 점검 결과에서 사유를 확인하세요. 화면에서는 우회할 수 없습니다.</div>` : "";
  const orders = run.orders.length ? `<div class="table-wrap"><table>
      <thead><tr><th>구분</th><th>종목</th><th class="num">수량</th><th class="num">기준가</th><th class="num">예상금액(원)</th><th class="num">비중 전</th><th class="num">비중 후</th><th class="num">목표</th></tr></thead>
      <tbody>${run.orders.map((o) => `<tr>
        <td class="${o.side === "SELL" ? "side-sell" : "side-buy"}">${o.side === "SELL" ? "매도" : "매수"}${o.scaled === "True" ? " <span class='muted'>(축소)</span>" : ""}</td>
        <td>${esc(o.name)} <span class="muted">${esc(o.ticker)}</span></td>
        <td class="num">${won(o.quantity)}</td><td class="num">${won(o.ref_price)}</td><td class="num">${won(o.est_amount)}</td>
        <td class="num">${pct(o.weight_before)}</td><td class="num">${pct(o.weight_after)}</td><td class="num">${pct(o.target_weight)}</td></tr>`).join("")}</tbody>
    </table></div>` : `<p class="muted">주문이 없습니다.</p>`;
  const mail = run.email ? `<article class="sheet"><p class="sheet-label">결재 대상 원문 · 증권사 주문 메일 (order_email.eml)</p>
      <h2 class="mail-subject">${esc(run.email.subject)}</h2><pre class="mail">${esc(run.email.text)}</pre></article>` : "";
  return `<div class="doc-col">${blocked}${mail}
    <section><h2 class="section">주문 내역</h2>${orders}</section>
    <section><h2 class="section">한도 점검</h2><div class="box">${checksHTML(run.compliance)}</div></section>
    <section><h2 class="section">독립 재계산 검증</h2><div class="box">${checksHTML(run.validation)}</div></section></div>`;
}

async function viewRun(runId, stampNow = false) {
  const run = await api(`/api/runs/${runId}`);
  const m = run.meta;
  const title = run.kind === "disclosure" ? `관심 종목 공시 브리핑 ${run.asof}` : `${m.fund_id} 리밸런싱 주문 ${run.asof}`;
  const dl = run.files.filter((f) => ["order_sheet.xlsx", "order_email.eml", "briefing.md", "compliance_report.csv"].includes(f))
    .map((f) => `<a href="/api/runs/${esc(runId)}/files/${esc(f)}" download>${esc(f)}</a>`).join("");
  const src = run.draft_meta ? (run.draft_meta.n_llm !== undefined
    ? (run.draft_meta.n_llm ? `Claude ${run.draft_meta.n_llm}건, 템플릿 ${run.draft_meta.n_template}건` : "템플릿 (Claude 사용 불가)")
    : (run.draft_meta.source === "llm" ? "Claude" : "템플릿 (Claude 사용 불가)")) : null;
  main.innerHTML = `
    <a class="back" href="#/">결재함으로</a>
    <div class="doc-head">
      <div>
        <h1 class="page-title">${esc(title)}</h1>
        <dl class="doc-meta">
          <div><dt>상태</dt><dd>${stateTag(run.status === "blocked" ? "blocked" : run.approval?.status || run.status)}</dd></div>
          <div><dt>run</dt><dd>${esc(runId)}</dd></div>
          ${src ? `<div><dt>문장 출처</dt><dd>${esc(src)}</dd></div>` : ""}
          <div><dt>코드 버전</dt><dd>${esc((m.code_version || "").slice(0, 7))}</dd></div>
        </dl>
      </div>
      ${dl ? `<div class="downloads" aria-label="파일 내려받기">${dl}</div>` : ""}
    </div>
    <div class="desk">${docHTML(run)}${panelHTML(run, stampNow)}</div>
    <section><h2 class="section">이 문서의 실행 기록</h2>${auditTable(run.audit)}</section>`;

  const form = document.getElementById("decide");
  if (form) {
    form.addEventListener("submit", (e) => e.preventDefault());
    form.querySelectorAll("[data-d]").forEach((b) => b.addEventListener("click", async (e) => {
      e.preventDefault();
      const by = document.getElementById("by").value.trim();
      const comment = document.getElementById("cm").value.trim();
      const err = document.getElementById("derr");
      err.hidden = true;
      if (!by) { err.textContent = "결재자 이름을 적어 주세요."; err.hidden = false; document.getElementById("by").focus(); return; }
      if (b.dataset.d === "reject" && !comment) { err.textContent = "반려 사유를 의견에 적어 주세요. 작성자가 무엇을 고칠지 알 수 있어야 합니다."; err.hidden = false; document.getElementById("cm").focus(); return; }
      busy(b, true);
      try {
        await post(`/api/runs/${runId}/decision`, { decision: b.dataset.d, by, comment });
        localStorage.setItem("rebal.reviewer", by);
        const rejectMsg = run.kind === "disclosure" ? "반려했습니다. 이 브리핑의 공시는 다음 수집 때 다시 올라옵니다." : "반려했습니다.";
        toast(b.dataset.d === "approve" ? "승인했습니다." : rejectMsg);
        await viewRun(runId, b.dataset.d === "approve");
        refreshChrome();
      } catch (ex) {
        err.textContent = ex.message; err.hidden = false; busy(b, false);
      }
    }));
  }
  const ex = document.getElementById("export");
  if (ex) ex.addEventListener("click", async () => {
    busy(ex, true);
    try {
      const r = await post(`/api/runs/${runId}/export`);
      if (r.exported) toast("보관함(outbox)으로 내보냈습니다.");
      else toast(`내보내지 못했습니다: ${r.reason}`);
      await viewRun(runId);
    } catch (e2) { toast(e2.message); busy(ex, false); }
  });
}

// ---------------- 실행 기록 ----------------

const ACTOR = { agent: "에이전트", script: "스크립트", "human-cli": "사람 (터미널)", "human-web": "사람 (화면)" };

function auditTable(recs) {
  if (!recs?.length) return `<p class="muted">기록이 없습니다.</p>`;
  return `<div class="table-wrap"><table>
    <thead><tr><th>시각</th><th>누가</th><th>무엇을</th><th>대상</th><th>결과</th></tr></thead>
    <tbody>${recs.map((r) => {
      const res = r.result || {};
      const bad = res.refused || res.passed === false;
      const txt = res.refused ? `거절: ${res.reason || ""}` : Object.entries(res).filter(([k]) => k !== "run_id" && k !== "path").map(([k, v]) => `${k} ${Array.isArray(v) ? v.join(",") || "-" : v}`).join(", ");
      const rid = r.inputs?.run_id || res.run_id;
      return `<tr><td>${esc(time(r.ts))}</td>
        <td class="log-actor ${String(r.actor).startsWith("human") ? "human" : ""}">${esc(ACTOR[r.actor] || r.actor)}</td>
        <td>${esc(r.tool)}</td>
        <td>${rid ? `<a href="#/run/${esc(rid)}">${esc(rid)}</a>` : ""}</td>
        <td class="log-res ${bad ? "bad" : ""}">${esc(txt.slice(0, 160))}</td></tr>`;
    }).join("")}</tbody></table></div>`;
}

async function viewLog(day) {
  const d = await api(`/api/audit${day ? `?date=${day}` : ""}`);
  main.innerHTML = `
    <h1 class="page-title">실행 기록</h1>
    <p class="lede">누가 어떤 도구를 언제 실행했는지 모두 남습니다. 에이전트, 스크립트, 사람(터미널·화면)이 구분됩니다. 원본은 outputs/날짜/audit.jsonl 입니다.</p>
    <div class="form-row" style="margin-bottom:var(--s4)">
      <div class="field"><label for="day">날짜</label>
        <select id="day">${d.days.map((x) => `<option ${x === d.date ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></div>
    </div>
    ${auditTable(d.records)}`;
  document.getElementById("day")?.addEventListener("change", (e) => { location.hash = `#/log/${e.target.value}`; });
}

route();
