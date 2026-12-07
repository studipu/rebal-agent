/* 결재 데스크 화면. 빌드 도구 없이 동작하는 바닐라 JS.
   데이터는 모두 서버(/api)에서 받고, 숫자는 서버가 계산한 값을 표시만 한다. */

"use strict";

const main = document.getElementById("main");

/* 로그인 상태 (F2).
   - 로그인 여부는 서버가 준 세션 쿠키로 판단한다. 쿠키는 HttpOnly 라 자바스크립트가 읽을 수 없고,
     같은 주소로 보내는 fetch 에 브라우저가 알아서 붙인다.
   - CSRF 토큰은 "이 요청이 우리 화면에서 보낸 것"이라는 증표다. 상태를 바꾸는 POST 마다 헤더로 보낸다.
     메모리 변수에만 둔다 (localStorage·쿠키에 저장하지 않는다). 새로 고치면 /api/auth/me 로 다시 받는다. */
let ME = null;    // 로그인한 사람 {id, name, email, role, role_label, is_service, permissions}
let CSRF = null;  // 메모리에만 보관

// 이 사람에게 권한(view, run, decide, export, admin)이 있나. 화면 안내용일 뿐, 진짜 검사는 서버가 한다.
const can = (perm) => !!ME?.permissions?.includes(perm);
// 권한이 없을 때 버튼 옆에 보여 줄 한 줄 설명
const PERM_WORD = { run: "초안을 만들", export: "보관함으로 내보낼", decide: "결재할" };
const noPermText = (perm) => `${ME?.role_label || "현재"} 역할은 ${PERM_WORD[perm] || "이 일을 할"} 권한이 없습니다.`;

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
  // 상태를 바꾸는 요청(POST 등)에는 CSRF 토큰을 붙인다. 없으면 서버가 403 으로 거절한다.
  if (init.method && init.method !== "GET" && CSRF) init.headers["X-CSRF-Token"] = CSRF;
  const res = await fetch(path, init);
  let body = null;
  try { body = await res.json(); } catch { /* 본문 없음 */ }
  // 401 = 로그인이 안 되어 있거나 세션이 끝남 → 로그인 화면으로 돌아간다 (로그인 요청 자체는 제외).
  if (res.status === 401 && path !== "/api/auth/login") {
    // 처음 열었을 때(아직 로그인 전)는 안내 없이, 쓰던 중이면 "세션이 끝났다"고 알려 준다.
    showLogin(ME ? "로그인이 끝났습니다. 다시 로그인해 주세요." : "");
  }
  // 403(권한 없음)·409(4-eyes 위반, 이미 결정됨)는 서버가 준 사유(detail)를 그대로 보여 준다.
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

// ---------------- 로그인 ----------------

const loginBox = document.getElementById("login");
const shell = document.getElementById("shell");
const skipLink = document.querySelector(".skip");

/* 로그인 화면을 보여 준다. msg 는 "세션이 끝났습니다" 같은 안내(선택).
   주소의 #해시는 그대로 두므로, 로그인하면 원래 가려던 화면으로 바로 간다. */
function showLogin(msg = "") {
  ME = null; CSRF = null;
  shell.hidden = true;
  skipLink.hidden = true;
  main.innerHTML = "";  // 로그아웃 뒤 이전 사람의 문서가 화면(DOM)에 남지 않게 비운다
  if (!loginBox.hidden) {  // 이미 로그인 화면이면 안내만 바꾼다 (입력 중인 값 유지)
    const n = document.getElementById("login-note");
    if (msg) { n.textContent = msg; n.hidden = false; }
    return;
  }
  loginBox.hidden = false;
  loginBox.innerHTML = `
    <form class="login-sheet" id="login-form" novalidate aria-labelledby="login-title">
      <div class="login-head">
        <span class="brand-mark" aria-hidden="true">결</span>
        <div>
          <p class="login-kicker">rebal 운용 업무</p>
          <h1 class="login-title" id="login-title">결재 데스크 로그인</h1>
        </div>
      </div>
      <p class="login-note" id="login-note" role="status" ${msg ? "" : "hidden"}>${esc(msg)}</p>
      <div class="field">
        <label for="login-email">이메일</label>
        <input type="email" id="login-email" name="email" autocomplete="username" inputmode="email" required spellcheck="false">
      </div>
      <div class="field">
        <label for="login-pw">비밀번호</label>
        <input type="password" id="login-pw" name="password" autocomplete="current-password" required>
      </div>
      <p class="err" id="login-err" role="alert" hidden></p>
      <button class="btn login-submit" id="login-go">로그인</button>
      <p class="login-foot">이 컴퓨터에서만 접속되는 시연용 화면입니다. 데이터는 모두 가상입니다.</p>
    </form>`;
  const form = document.getElementById("login-form");
  const email = document.getElementById("login-email");
  const pw = document.getElementById("login-pw");
  const err = document.getElementById("login-err");
  const go = document.getElementById("login-go");
  email.focus();
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    err.hidden = true;
    // 빈 칸은 서버에 보내기 전에 바로 알려 준다 (어느 칸인지 포커스로 표시)
    if (!email.value.trim()) { err.textContent = "이메일을 적어 주세요."; err.hidden = false; email.focus(); return; }
    if (!pw.value) { err.textContent = "비밀번호를 적어 주세요."; err.hidden = false; pw.focus(); return; }
    busy(go, true);  // 제출 중에는 버튼을 막아 두 번 누르지 않게
    try {
      const r = await api("/api/auth/login", { method: "POST", body: JSON.stringify({ email: email.value.trim(), password: pw.value }) });
      pw.value = "";  // 비밀번호는 화면에 남기지 않는다
      enterApp(r.user, r.csrf);
    } catch (ex) {
      // 401 이면 서버가 "이메일 또는 비밀번호가 맞지 않습니다." 를 준다 (어느 쪽이 틀렸는지는 알려 주지 않음)
      err.textContent = ex.message; err.hidden = false;
      pw.value = ""; pw.focus();
      busy(go, false);
    }
  });
}

// 로그인 확인이 끝나면 업무 화면을 보여 주고, 지금 주소(#해시)의 화면을 그린다.
function enterApp(user, csrf) {
  ME = user; CSRF = csrf;
  loginBox.hidden = true;
  loginBox.innerHTML = "";
  shell.hidden = false;
  skipLink.hidden = false;
  renderWhoami();
  route();
}

// 사이드바의 "로그인한 사람" 영역. 이름·역할은 서버 문자열이라 esc() 로 감싼다.
function renderWhoami() {
  const box = document.getElementById("whoami");
  box.innerHTML = `
    <div class="who-text"><span class="who-name">${esc(ME.name)}</span><span class="who-role">${esc(ME.role_label || ME.role)}</span></div>
    <button class="btn secondary small" id="logout" type="button">로그아웃</button>`;
  document.getElementById("logout").addEventListener("click", async (e) => {
    busy(e.currentTarget, true);
    try { await post("/api/auth/logout"); } catch { /* 이미 세션이 끝났어도 로그인 화면으로 */ }
    showLogin("로그아웃했습니다.");
  });
}

// 처음 열 때: 이미 로그인되어 있는지(쿠키) 서버에 묻는다. 401 이면 api() 가 로그인 화면을 띄운다.
async function boot() {
  try {
    const r = await api("/api/auth/me");
    enterApp(r.user, r.csrf);
  } catch (e) {
    if (e.status !== 401) showLogin(`서버에 연결하지 못했습니다: ${e.message}`);
  }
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
        if (e.status === 401) return;  // 세션이 끝남: api() 가 이미 로그인 화면으로 바꿨다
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
window.addEventListener("hashchange", () => { if (!ME) return; window.scrollTo(0, 0); route(); });

async function refreshChrome() {
  try {
    const [{ runs }, st] = await Promise.all([api("/api/runs"), api("/api/status")]);
    // 배지 숫자 = "내가 결재할 수 있는" 문서 수 (서버가 준 can_decide 기준). 4-eyes·권한으로 못 하는 문서는 세지 않는다.
    const n = runs.filter(mineToDecide).length;
    const c = document.getElementById("pending-count");
    c.textContent = n;
    c.hidden = n === 0;
    c.setAttribute("aria-label", `내가 결재할 문서 ${n}건`);
    document.getElementById("conn").innerHTML = `
      <div><dt>DART</dt><dd class="${st.dart_key ? "" : "off"}">${st.dart_key ? "키 연결됨" : "키 없음 (.env)"}</dd></div>
      <div><dt>문장 작성</dt><dd class="${st.llm ? "" : "off"}">${st.llm ? `키 있음 (${esc(st.model)})` : "키 없음, 템플릿 사용"}</dd></div>`;
  } catch { /* 보조 정보라 실패해도 화면은 유지 */ }
}

// ---------------- 결재함 ----------------

// 결재 대기 중이고, 서버가 "이 사람이 결재할 수 있다"고 한 문서인가
const mineToDecide = (r) => r.status === "pending_review" && r.can_decide?.allowed === true;

function ledgerRow(r) {
  const facts = Object.entries(r.facts || {}).filter(([, v]) => v !== null && v !== undefined && v !== false)
    .map(([k, v]) => `<span>${esc(k)} <b>${esc(v === true ? "있음" : v)}</b></span>`).join("");
  const who = r.reviewer ? ` <span class="muted">${esc(r.reviewer)}</span>` : "";
  return `<a class="ledger-row" href="#/run/${esc(r.run_id)}">
      <span class="kind">${esc(KIND[r.kind] || r.kind)}</span>
      <span><span class="title">${esc(r.title)}</span><span class="facts">${facts}<span>작성 ${esc(time(r.created_at))}</span></span>${
        /* 결재 대기인데 내가 결재할 수 없으면 그 이유(4-eyes, 권한)를 한 줄로 */
        r.status === "pending_review" && r.can_decide && !r.can_decide.allowed && r.can_decide.reason
          ? `<span class="row-reason">${esc(r.can_decide.reason)}</span>` : ""}${
        /* 내가 결재할 수 있지만 주의(warning)가 붙은 문서: 짧게 표시 (자세한 문장은 문서 화면에) */
        mineToDecide(r) && r.can_decide.warning ? `<span class="row-warn">확인 필요: 요청자 기록 없음</span>` : ""}</span>
      <span>${stateTag(r.status)}${who}</span>
    </a>`;
}

async function viewInbox() {
  const { runs } = await api("/api/runs");
  /* 결재 대기를 둘로 나눈다 (기준은 서버가 준 can_decide):
     - mine  : 내가 결재할 수 있는 문서
     - others: 결재 대기지만 내가 할 수 없는 문서 (내가 요청한 초안 → 4-eyes, 결재 권한 없음 등) */
  const pending = runs.filter((r) => r.status === "pending_review");
  const mine = pending.filter(mineToDecide);
  const others = pending.filter((r) => !mineToDecide(r));
  const rest = runs.filter((r) => r.status !== "pending_review").slice(0, 20);
  const emptyPending = `<div class="ledger-empty">
        <p>대기 중인 초안이 없습니다.</p>
        <a class="btn secondary" href="#/disclosure">오늘 공시 브리핑 만들기</a>
        <a class="btn secondary" href="#/rebalancing">리밸런싱 주문 만들기</a></div>`;
  main.innerHTML = `
    <h1 class="page-title">${mine.length ? `결재할 문서 ${mine.length}건` : "내가 결재할 문서가 없습니다"}</h1>
    <p class="lede">에이전트나 작성자가 만든 초안입니다. 원문을 확인하고 승인하거나 반려하세요. 승인한 문서만 보관함(outbox)으로 내보낼 수 있습니다.</p>
    <section aria-labelledby="h-pending">
      <h2 class="section" id="h-pending">내가 결재할 문서</h2>
      <div class="ledger">${mine.map(ledgerRow).join("") || (pending.length
        ? `<div class="ledger-empty"><p>지금 내가 결재할 수 있는 초안은 없습니다.</p></div>` : emptyPending)}</div>
    </section>
    ${others.length ? `<section aria-labelledby="h-others">
      <h2 class="section" id="h-others">다른 사람이 결재할 문서</h2>
      <p class="section-note">결재 대기 중이지만 내가 결재할 수 없는 문서입니다. 이유는 각 줄에 적혀 있습니다.</p>
      <div class="ledger">${others.map(ledgerRow).join("")}</div>
    </section>` : ""}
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
  // 실행 권한(run)이 없으면 버튼을 비활성으로 두고 이유를 한 줄 적는다. 서버도 403 으로 막는다.
  const mayRun = can("run");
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
        <button class="btn" id="go" ${st.dart_key && mayRun ? "" : "disabled"} ${mayRun ? "" : `aria-describedby="go-perm"`}>공시 모아서 브리핑 만들기</button>
      </form>
      ${mayRun ? "" : `<p class="perm-note" id="go-perm">${esc(noPermText("run"))}</p>`}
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
  const mayRun = can("run");  // 없으면 "주문 만들기" 버튼을 비활성 + 표 위에 이유 한 줄
  main.innerHTML = `
    <h1 class="page-title">리밸런싱 주문</h1>
    <p class="lede">기준일 ${esc(pf.asof)} 보유내역과 목표 비중을 비교해 주문을 계산합니다. 한도 점검이나 검증에 걸리면 주문지를 만들지 않고 사유를 보여 줍니다. 펀드 데이터는 시연용 가상 데이터입니다.</p>
    <section aria-labelledby="h-funds">
      <h2 class="section" id="h-funds">펀드</h2>
      ${mayRun ? "" : `<p class="perm-note" id="fund-perm">${esc(noPermText("run"))}</p>`}
      <div class="table-wrap"><table>
        <thead><tr><th>펀드</th><th class="num">순자산(원)</th><th class="num">현금(원)</th><th class="num">현금 비중</th><th>목표에서 벗어난 종목 (기준 ±${pct(pf.drift_threshold, 0)})</th><th><span class="sr-only">실행</span></th></tr></thead>
        <tbody>${pf.funds.map((f) => `<tr>
          <th scope="row">${esc(f.fund_id)}</th>
          <td class="num">${won(f.nav_krw)}</td><td class="num">${won(f.cash_krw)}</td><td class="num">${pct(f.cash_weight)}</td>
          <td>${f.n_off_target}개 <span class="muted">${f.off_target.map((o) => `${esc(o.name)} ${pct(o.weight, 1)}→${pct(o.target_weight, 1)}`).join(", ")}</span></td>
          <td><button class="btn secondary" data-fund="${esc(f.fund_id)}" ${mayRun ? "" : `disabled aria-describedby="fund-perm"`}>주문 만들기</button></td></tr>`).join("")}</tbody>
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
      main.querySelectorAll("[data-fund]").forEach((b) => (b.disabled = !mayRun));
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

/* 결재란 "작성" 칸에 쓸 이름.
   - run 을 만든 사람(run.created_by)을 먼저 쓴다. 차단된 run(결재 기록 없음)에도 있다.
     없으면 결재 요청자(approval.requested_by)를 쓴다.
   - 에이전트(서비스 계정)가 사람의 토큰으로 만든 초안: "에이전트 (요청: 시킨 사람)"
   - F1 시절 기록처럼 누가 만들었는지 없는 경우: null → 화면에 "기록 없음" */
function drafterName(run) {
  const a = run.approval;
  const who = run.created_by || a?.requested_by;
  if (!who) return null;
  if (who.is_service && a?.on_behalf_of) return `${who.name} (요청: ${a.on_behalf_of.name})`;
  return who.name;
}

function kyuljaeHTML(run, stampNow = false) {
  const a = run.approval;
  const drafter = drafterName(run);
  const draftAt = a?.history?.find((h) => h.event === "draft_created")?.at;
  let cell;
  if (!a) cell = `<div class="k-cell wait"><span class="k-wait">${run.status === "blocked" ? "결재 불가" : "초안 없음"}</span></div>`;
  else if (a.status === "approved") cell = `<div class="k-cell"><span class="seal ${stampNow ? "stamp" : ""}" role="img" aria-label="${esc(a.reviewer)} 승인"><span>${esc(a.reviewer)}<small>승인</small></span></span><span class="k-when">${esc(time(a.decided_at))}</span></div>`;
  else if (a.status === "rejected") cell = `<div class="k-cell rejected"><span class="k-name">${esc(a.reviewer)}</span><span class="k-when">${esc(time(a.decided_at))}</span></div>`;
  else if (a.status === "invalidated") cell = `<div class="k-cell invalidated"><span class="k-wait">파일이 바뀌어 다시 만들어야 합니다</span></div>`;
  else cell = `<div class="k-cell wait"><span class="k-wait">검토 대기</span></div>`;
  return `<div class="kyuljae" aria-label="결재란">
      <div><div class="k-head">작성</div><div class="k-cell">${drafter ? `<span class="k-name">${esc(drafter)}</span>` : `<span class="k-wait">기록 없음</span>`}<span class="k-when">${esc(time(draftAt))}</span></div></div>
      <div><div class="k-head">승인</div>${cell}</div>
    </div>`;
}

const EVENT = { draft_created: "초안 작성", approved: "승인", rejected: "반려", exported: "보관함으로 내보냄", invalidated: "무효 처리" };

function panelHTML(run, stampNow) {
  const a = run.approval;
  const pending = a && a.status === "pending_review";
  const approved = a && a.status === "approved";
  const exported = approved && a.history.some((h) => h.event === "exported");
  /* 결재 가능 여부는 서버가 알려 준다 (run.can_decide). 화면은 그에 맞춰 버튼을 보이거나 사유를 안내할 뿐이고,
     진짜로 막는 것은 서버다: 버튼을 억지로 눌러도 서버가 403(권한)·409(4-eyes)로 거절한다. */
  const cd = run.can_decide;
  const mayDecide = pending && cd?.allowed === true;
  const blockedNote = pending && !mayDecide ? `
    <div class="notice" role="note">
      <strong>이 문서는 결재할 수 없습니다</strong>
      <p>${esc(cd?.reason || "결재 권한을 확인하지 못했습니다. 페이지를 새로 고쳐 주세요.")}</p>
    </div>` : "";
  /* 주의(warning): 결재를 막지는 않지만 확인이 필요한 경우 (예: 에이전트에게 누가 시켰는지 기록이 없어
     4-eyes 를 확인할 수 없음). 서버가 준 문장을 그대로 보여 준다. 막을지 말지는 allowed 가 따로 정한다. */
  const warnNote = pending && cd?.warning ? `
    <div class="notice caution" role="note">
      <strong>결재 전에 확인하세요</strong>
      <p>${esc(cd.warning)}</p>
    </div>` : "";
  // 결재자는 입력받지 않는다. 서버가 로그인한 사람으로 기록한다.
  const form = mayDecide ? `
    <form class="decide" id="decide">
      <p class="decider">결재자 <b>${esc(ME.name)}</b> <span class="muted">(${esc(ME.role_label || ME.role)})</span></p>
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
    : !can("export")  // 내보내기 권한이 없으면 버튼 대신 이유 한 줄
    ? `<p class="perm-note" style="margin:0">${esc(noPermText("export"))}</p>`
    : `<button class="btn" id="export">보관함으로 내보내기</button><p class="help muted" style="margin:0;font-size:13px">outbox/ 폴더로 복사만 합니다. 메일 발송·배포는 하지 않습니다.</p>`}</div>` : "";
  const files = a ? `<details class="hashes"><summary>검토 대상 파일 지문</summary>${Object.entries(a.files).map(([k, h]) => `<div><b>${esc(a.file_names[k])}</b><br>${esc(h)}</div>`).join("")}</details>` : "";
  const hist = a ? `<ul class="history">${a.history.map((h) => `<li><time>${esc(time(h.at))}</time><span>${esc(EVENT[h.event] || h.event)}${h.by ? ` · ${esc(h.by)}` : ""}${h.channel ? ` (${h.channel === "web" ? "화면" : "터미널"})` : ""}${h.comment ? `<br><span class="muted">${esc(h.comment)}</span>` : ""}${h.reason ? `<br><span class="muted">${esc(h.reason)}</span>` : ""}</span></li>`).join("")}</ul>` : `<p class="muted" style="margin:0">기록 없음</p>`;
  return `<aside class="panel" aria-label="결재">
      <section class="box">${kyuljaeHTML(run, stampNow)}${blockedNote}${warnNote}${form}${exp}</section>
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
      const comment = document.getElementById("cm").value.trim();
      const err = document.getElementById("derr");
      err.hidden = true;
      if (b.dataset.d === "reject" && !comment) { err.textContent = "반려 사유를 의견에 적어 주세요. 작성자가 무엇을 고칠지 알 수 있어야 합니다."; err.hidden = false; document.getElementById("cm").focus(); return; }
      busy(b, true);
      try {
        // 누가 결재했는지는 보내지 않는다. 서버가 로그인 세션으로 정한다.
        await post(`/api/runs/${runId}/decision`, { decision: b.dataset.d, comment });
        const rejectMsg = run.kind === "disclosure" ? "반려했습니다. 이 브리핑의 공시는 다음 수집 때 다시 올라옵니다." : "반려했습니다.";
        toast(b.dataset.d === "approve" ? "승인했습니다." : rejectMsg);
        await viewRun(runId, b.dataset.d === "approve");
        refreshChrome();
      } catch (ex) {
        // 403(권한 없음)·409(4-eyes, 이미 결정됨)의 사유를 그대로 보여 준다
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

const ACTOR = { agent: "에이전트", script: "스크립트", scheduler: "예약 실행", "human-cli": "사람 (터미널)", "human-web": "사람 (화면)", unknown: "알 수 없음" };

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
        <td class="log-actor ${String(r.actor).startsWith("human") ? "human" : ""}">${esc(ACTOR[r.actor] || r.actor)}${
          /* F2: 실제 계정 이름. "에이전트"처럼 종류와 이름이 같으면 한 번만 쓴다. */
          r.user && r.user !== ACTOR[r.actor] ? ` <span class="log-user">${esc(r.user)}</span>` : ""}</td>
        <td>${esc(r.tool)}</td>
        <td>${rid ? `<a href="#/run/${esc(rid)}">${esc(rid)}</a>` : ""}</td>
        <td class="log-res ${bad ? "bad" : ""}">${esc(txt.slice(0, 160))}</td></tr>`;
    }).join("")}</tbody></table></div>`;
}

async function viewLog(day) {
  const d = await api(`/api/audit${day ? `?date=${day}` : ""}`);
  main.innerHTML = `
    <h1 class="page-title">실행 기록</h1>
    <p class="lede">누가 어떤 도구를 언제 실행했는지 모두 남습니다. 에이전트, 스크립트, 예약 실행, 사람(터미널·화면)이 구분되고, 로그인한 계정 이름이 함께 남습니다. 원본은 outputs/날짜/audit.jsonl 입니다.</p>
    <div class="form-row" style="margin-bottom:var(--s4)">
      <div class="field"><label for="day">날짜</label>
        <select id="day">${d.days.map((x) => `<option ${x === d.date ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></div>
    </div>
    ${auditTable(d.records)}`;
  document.getElementById("day")?.addEventListener("change", (e) => { location.hash = `#/log/${e.target.value}`; });
}

boot();
