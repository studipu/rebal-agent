/* 결재 데스크 화면. 빌드 도구 없이 동작하는 바닐라 JS.
   데이터는 모두 서버(/api)에서 받고, 숫자는 서버가 계산한 값을 표시만 한다. */

"use strict";

const main = document.getElementById("main");

/* 로그인 상태 (F2).
   - 로그인 여부는 서버가 준 세션 쿠키로 판단한다. 쿠키는 HttpOnly 라 자바스크립트가 읽을 수 없고,
     같은 주소로 보내는 fetch 에 브라우저가 알아서 붙인다.
   - CSRF 토큰은 "이 요청이 우리 화면에서 보낸 것"이라는 증표다. 상태를 바꾸는 POST 마다 헤더로 보낸다.
     메모리 변수에만 둔다 (localStorage·쿠키에 저장하지 않는다). 새로 고치면 /api/v1/auth/me 로 다시 받는다. */
let ME = null;    // 로그인한 사람 {id, name, email, role, role_label, is_service, permissions}
let CSRF = null;  // 메모리에만 보관

// 이 사람에게 권한(view, run, decide, export, admin)이 있나. 화면 안내용일 뿐, 진짜 검사는 서버가 한다.
const can = (perm) => !!ME?.permissions?.includes(perm);
/* F3: 실행 권한이 업무 종류별로 나뉘었다 (run:rebalancing, run:disclosure). 묶음 권한 run 이 있으면 둘 다 된다.
   예) 예약 실행 계정은 run:disclosure 만 있어서 공시 브리핑만 만들 수 있다. */
const canRun = (kind) => can("run") || can(`run:${kind}`);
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
  // F3: 작업 워커가 처리하는 동안의 상태
  queued: "대기 중", running: "실행 중", refused: "차단 (한도·검증)", failed: "실패", exported: "내보냄",
  done: "끝남 (결재할 초안 없음)", incomplete: "미완료",
};
// 아직 작업 워커가 일하는 중인 상태. 이 상태의 문서는 진행 상황을 실시간으로 보여 준다.
const ACTIVE = new Set(["queued", "running"]);

/* F3: 서버 주소는 모두 /api/v1/... 로 바뀌었다. 여기 한 곳에서 앞부분을 붙인다.
   예) api("/runs") → /api/v1/runs */
const V1 = "/api/v1";

async function api(path, opts = {}) {
  const url = V1 + path;
  // 기본 헤더에 호출한 쪽이 준 헤더(예: Idempotency-Key)를 덧붙인다.
  const init = { ...opts, headers: { "Content-Type": "application/json", ...(opts.headers || {}) } };
  // 상태를 바꾸는 요청(POST 등)에는 CSRF 토큰을 붙인다. 없으면 서버가 403 으로 거절한다.
  if (init.method && init.method !== "GET" && CSRF) init.headers["X-CSRF-Token"] = CSRF;
  const res = await fetch(url, init);
  let body = null;
  try { body = await res.json(); } catch { /* 본문 없음 */ }
  // 401 = 로그인이 안 되어 있거나 세션이 끝남 → 로그인 화면으로 돌아간다 (로그인 요청 자체는 제외).
  if (res.status === 401 && path !== "/auth/login") {
    // 처음 열었을 때(아직 로그인 전)는 안내 없이, 쓰던 중이면 "세션이 끝났다"고 알려 준다.
    showLogin(ME ? "로그인이 끝났습니다. 다시 로그인해 주세요." : "");
  }
  /* 오류 응답은 F3 부터 "problem+json" 이라는 표준 모양이다: {type, title, status, detail}.
     detail(이번 요청에 대한 구체적인 사유)을 먼저 보여 주고, 없으면 title(오류 종류)을 보여 준다.
     403(권한 없음)·409(4-eyes 위반, 이미 결정됨)의 사유도 이 detail 에 들어 있다. */
  if (!res.ok) {
    const msg = body?.detail || body?.title || body?.error || `요청 실패 (${res.status})`;
    const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    err.status = res.status;
    throw err;
  }
  return body;
}
const post = (path, data, headers) => api(path, { method: "POST", body: JSON.stringify(data ?? {}), headers });

/* 버튼을 한 번 누를 때마다 새로 만드는 무작위 값 (Idempotency-Key).
   같은 요청이 두 번 전송돼도(더블클릭·네트워크 재전송) 서버가 이 값을 보고 한 번만 실행한다. */
function newKey() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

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
  closeLive();  // 진행 상황 연결도 끊는다 (로그아웃 뒤에 계속 받지 않게)
  forgetToken();  // 토큰 원문이 화면에 남아 있었다면 지운다
  // 앞 사람의 알림(토스트)이 다음 사람 화면에 남지 않게 지운다
  clearTimeout(toastTimer);
  document.getElementById("toast").classList.remove("show");
  document.getElementById("toast").textContent = "";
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
      const r = await api("/auth/login", { method: "POST", body: JSON.stringify({ email: email.value.trim(), password: pw.value }) });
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
    try { await post("/auth/logout"); } catch { /* 이미 세션이 끝났어도 로그인 화면으로 */ }
    showLogin("로그아웃했습니다.");
  });
  /* F4: "에이전트 토큰" 메뉴. 볼 수 있는 사람(실행 권한 또는 관리자)에게만 보인다. 열람자는 숨김.
     관리자는 남의 토큰을 관리하므로 메뉴 이름에서 "내"를 뺀다. */
  const navTok = document.getElementById("nav-tokens");
  navTok.hidden = !canSeeTokens();
  navTok.querySelector("a").textContent = canIssueToken() ? "내 에이전트 토큰" : "에이전트 토큰";
}

// 처음 열 때: 이미 로그인되어 있는지(쿠키) 서버에 묻는다. 401 이면 api() 가 로그인 화면을 띄운다.
async function boot() {
  try {
    const r = await api("/auth/me");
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
  [/^#\/tokens$/, viewTokens, "tokens"],
];

async function route() {
  // 다른 화면으로 옮길 때는 앞 화면의 진행 상황 연결(SSE)을 먼저 닫는다. 안 닫으면 연결이 쌓인다.
  // (작업 자체는 서버에서 계속된다. 화면이 소식을 그만 받을 뿐이다.)
  closeLive();
  forgetToken();  // 화면을 떠나면 한 번만 보여 준 토큰 원문도 지운다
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
    // 결재 대기 문서만 서버에서 골라 받는다 (status 필터)
    const [{ items }, st] = await Promise.all([api("/runs?status=pending_review&limit=100"), api("/status")]);
    // 배지 숫자 = "내가 결재할 수 있는" 문서 수 (서버가 준 can_decide 기준). 4-eyes·권한으로 못 하는 문서는 세지 않는다.
    const n = items.filter(mineToDecide).length;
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
      <span><span class="title">${esc(r.title || `${KIND[r.kind] || r.kind || ""} ${r.asof || ""}`)}</span><span class="facts">${facts}<span>작성 ${esc(time(r.created_at))}</span></span>${
        /* 결재 대기인데 내가 결재할 수 없으면 그 이유(4-eyes, 권한)를 한 줄로 */
        r.status === "pending_review" && r.can_decide && !r.can_decide.allowed && r.can_decide.reason
          ? `<span class="row-reason">${esc(r.can_decide.reason)}</span>` : ""}${
        /* 내가 결재할 수 있지만 주의(warning)가 붙은 문서: 짧게 표시 (자세한 문장은 문서 화면에) */
        mineToDecide(r) && r.can_decide.warning ? `<span class="row-warn">확인 필요: 요청자 기록 없음</span>` : ""}</span>
      <span>${stateTag(r.status)}${who}</span>
    </a>`;
}

/* 결재함 (F3: 서버가 목록을 나눠서 준다 = 커서 페이지네이션).
   처음에는 한 묶음(PAGE 건)만 받고, 서버가 next_cursor(다음 묶음의 표시)를 주면 "더 보기" 버튼을 보여 준다.
   "더 보기"를 누르면 그 표시를 서버에 돌려주어 이어지는 묶음을 받아 뒤에 붙인다. */
const PAGE = 50;

async function viewInbox() {
  let items = [];       // 지금까지 받은 문서 전부
  let cursor = null;    // 다음 묶음을 받을 때 쓸 표시 (없으면 끝)
  const first = await api(`/runs?limit=${PAGE}`);
  items = first.items || [];
  cursor = first.next_cursor || null;

  const draw = (focusMore = false) => {
    /* 결재 대기를 둘로 나눈다 (기준은 서버가 준 can_decide):
       - mine  : 내가 결재할 수 있는 문서
       - others: 결재 대기지만 내가 할 수 없는 문서 (내가 요청한 초안 → 4-eyes, 결재 권한 없음 등)
       F3: 작업 워커가 아직 만드는 중인 문서(대기 중·실행 중)는 따로 모아 보여 준다. */
    const pending = items.filter((r) => r.status === "pending_review");
    const mine = pending.filter(mineToDecide);
    const others = pending.filter((r) => !mineToDecide(r));
    const active = items.filter((r) => ACTIVE.has(r.status));
    const rest = items.filter((r) => r.status !== "pending_review" && !ACTIVE.has(r.status));
    /* 빈 결재함의 "만들기" 바로가기는 실행 권한이 있는 업무만 보여 준다 (canRun).
       하나도 없으면(열람자·관리자) 버튼 대신 안내 한 줄. 실제로 막는 것은 서버다. */
    const shortcuts = [
      canRun("disclosure") ? `<a class="btn secondary" href="#/disclosure">오늘 공시 브리핑 만들기</a>` : "",
      canRun("rebalancing") ? `<a class="btn secondary" href="#/rebalancing">리밸런싱 주문 만들기</a>` : "",
    ].join("");
    const emptyPending = `<div class="ledger-empty">
          <p>대기 중인 초안이 없습니다.</p>
          ${shortcuts || `<p class="perm-note">${esc(ME?.role_label || "현재")} 역할은 초안을 만들 실행 권한이 없습니다 (열람 전용).</p>`}</div>`;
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
      ${active.length ? `<section aria-labelledby="h-active">
        <h2 class="section" id="h-active">만드는 중</h2>
        <p class="section-note">서버의 작업 워커가 단계를 차례로 처리하고 있습니다. 끝나면 결재 대기로 올라옵니다. 문서를 열면 진행 상황을 볼 수 있습니다.</p>
        <div class="ledger">${active.map(ledgerRow).join("")}</div>
      </section>` : ""}
      <section aria-labelledby="h-recent">
        <h2 class="section" id="h-recent" tabindex="-1">최근 처리</h2>
        <div class="ledger">${rest.map(ledgerRow).join("") || `<div class="ledger-empty"><p>아직 처리한 문서가 없습니다.</p></div>`}</div>
        ${cursor ? `<div class="more-row"><button class="btn secondary" id="more" type="button">더 보기</button>
          <span class="muted">지금 ${items.length}건 표시</span></div>` : ""}
      </section>`;
    const more = document.getElementById("more");
    if (!more) {
      if (focusMore) document.getElementById("h-recent").focus?.();  // 마지막 묶음이면 제목으로
      return;
    }
    if (focusMore) more.focus();  // 키보드 사용자가 이어서 "더 보기"를 누를 수 있게 포커스를 돌려준다
    more.addEventListener("click", async () => {
      busy(more, true);
      try {
        const next = await api(`/runs?limit=${PAGE}&cursor=${encodeURIComponent(cursor)}`);
        items = items.concat(next.items || []);
        cursor = next.next_cursor || null;
        draw(true);
      } catch (e) {
        toast(`더 불러오지 못했습니다: ${e.message}`);
        busy(more, false);
      }
    });
  };
  draw();
}

// ---------------- 실행 단계 표시 ----------------

/* F3: 단계 순서는 서버(작업 워커)가 정한다. 화면은 "실행해 주세요"를 한 번 보내고,
   진행 상황은 SSE(서버가 보내 주는 소식 연결, EventSource)로 받아 아래 단계 목록을 갱신한다.
   브라우저를 닫아도 작업은 서버에서 끝까지 간다.

   서버가 보내는 단계 이름(step)이 조금 달라도 같은 줄에 표시되도록 별명 목록을 둔다.
   [화면에서 쓰는 키, 표시 이름, 서버가 쓸 수 있는 이름들] */
const STEP_DEFS = {
  rebalancing: [
    ["compute", "주문 계산", ["compute", "computed", "plan", "compute_rebalance"]],
    ["compliance", "한도 점검", ["compliance", "check_compliance"]],
    ["validate", "독립 재계산 검증", ["validate", "validation", "validate_orders"]],
    ["sheet", "주문지 작성", ["sheet", "order_sheet", "write_order_sheet"]],
    ["email", "증권사 메일 초안", ["email", "email_draft", "draft_order_email"]],
  ],
  disclosure: [
    ["fetch", "DART에서 공시 수집", ["fetch", "fetched", "fetch_disclosures"]],
    ["analyze", "분류하고 핵심 수치 추출", ["analyze", "analyzed", "analyze_disclosures"]],
    ["draft", "브리핑 초안 작성", ["draft", "briefing_draft", "draft_briefing"]],
  ],
};
// 서버의 단계 이름 → 화면 키. 목록에 없는 이름이면 그대로 쓴다 (새 단계가 생겨도 줄이 추가되어 보인다).
function stepKey(kind, name) {
  const d = (STEP_DEFS[kind] || []).find(([, , alias]) => alias.includes(name));
  return d ? d[0] : name;
}
function stepLabel(kind, key) {
  const d = (STEP_DEFS[kind] || []).find(([k]) => k === key);
  return d ? d[1] : key;
}

// 단계 목록 HTML. 처음에는 모두 "아직" 상태(idle)로 그린다.
function stepsHTML(kind) {
  return `<ol class="steps">${(STEP_DEFS[kind] || []).map(([k, label]) => stepLi(k, label)).join("")}</ol>`;
}
function stepLi(key, label) {
  return `<li data-s="idle" data-key="${esc(key)}">
      <span><span class="step-name">${esc(label)}</span><div class="step-out"></div></span></li>`;
}

// 서버가 준 단계 상태 → 화면의 표시 상태 (app.css 의 .steps li[data-s=...] 색과 기호)
const STEP_VIEW = { pending: "idle", skipped: "idle", running: "running", done: "done", refused: "stopped", failed: "failed" };

/* 단계가 끝났을 때 한 줄 요약. 숫자는 서버가 계산한 값을 그대로 쓴다 (화면에서 계산하지 않음).
   값이 없으면 "-" 로 보이게 해서 모양이 조금 달라도 화면이 깨지지 않게 한다. */
function stepSummary(key, r) {
  r = r || {};
  const v = (x) => (x === null || x === undefined ? "-" : esc(x));
  switch (key) {
    case "compute":
      return `주문 ${v(r.n_orders)}건 (매도 ${won(r.total_sell_krw)}원, 매수 ${won(r.total_buy_krw)}원)${r.scaled ? " · 현금 부족으로 매수 축소" : ""}`;
    case "compliance":
      return `통과${r.warnings?.length ? " · 경고 " + esc(r.warnings.join(", ")) : ""}`;
    case "validate":
      return r.metrics ? `통과 · 목표 이탈 종목 ${v(r.metrics.M1_off_target_before)} → ${v(r.metrics.M1_off_target_after)}` : "통과";
    case "sheet":
      return "order_sheet.xlsx";
    case "email":
    case "draft": {
      const src = r.source === "llm" ? "Claude" : r.source === "template_fallback" || r.source === "template" ? "템플릿 (Claude 사용 불가)" : v(r.source);
      return r.source ? `문장 출처 ${src}, 반려 ${v(r.rejections)}회` : "작성함";
    }
    case "fetch": {
      const miss = r.missing_companies?.length ? ` · 고유번호 없음: ${esc(r.missing_companies.join(", "))}` : "";
      return `${v(r.range)} · 전체 ${v(r.n_disclosures)}건 중 새 공시 ${v(r.n_new)}건${miss}`;
    }
    case "analyze":
      return r.counts ? `중요 ${v(r.counts.high)}건, 참고 ${v(r.counts.medium)}건, 그 외 ${v(r.counts.low)}건${
        r.classify ? ` (규칙 ${v(r.classify.n_rule)}, LLM ${v(r.classify.n_llm)}, 미분류 ${v(r.classify.n_unclassified)})` : ""}` : "분류함";
    default:
      return "끝남";
  }
}
// 단계가 멈춘(refused) 이유. 서버가 준 사유를 그대로 보여 준다.
function refusedText(key, s) {
  const r = s.result || {};
  if (r.reason) return esc(r.reason);
  if (r.blocked_by?.length) return `위반 ${esc(r.blocked_by.join(", "))}`;
  if (r.failed?.length) return `실패 ${esc(r.failed.join(", "))}`;
  if (s.error) return esc(s.error);
  return key === "sheet" ? "만들지 않음: 위 점검을 통과하지 못했습니다" : "중단됨";
}
// 단계가 실행 중일 때 보여 줄 설명
const RUNNING_TEXT = {
  fetch: "관심 종목마다 DART를 조회하고 있습니다", analyze: "제목을 규칙으로 분류하고 있습니다",
  draft: "중요 공시마다 설명 문장을 쓰고 숫자를 대조하고 있습니다", email: "메일 문장을 쓰고 숫자를 대조하고 있습니다",
};

/* 지금 열려 있는 진행 상황 연결. 한 번에 하나만 둔다.
   화면을 옮기거나(route) 로그아웃하면 closeLive() 로 닫는다 → 연결이 쌓이지(누수) 않는다. */
let LIVE = null;
function closeLive() {
  if (LIVE) { LIVE.close(); LIVE = null; }
}

const fmtClock = (iso) => {
  const d = new Date(iso);
  // 서버 시각(+09:00)을 다른 화면 시각들처럼 한국 시간으로 보여 준다 (이 컴퓨터의 시간대와 상관없이)
  return isNaN(d) ? "" : d.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Seoul" });
};

/* 진행 상황 상자(runner) 안의 단계 목록을 run 하나의 SSE 에 연결한다.
   - root    : .steps, .runner-status, .runner-live 가 들어 있는 요소
   - onFinish: 작업이 끝났을 때(done 이벤트) 부른다. 인자는 마지막 run 상태와 단계 정보.
   서버는 연결 직후 현재 상태를 전부 한 번 보내 주므로, 중간에 열어도(문서 상세) 지금까지의 진행이 그려진다. */
function watchRun(runId, kind, root, onFinish) {
  closeLive();
  const status = root.querySelector(".runner-status");
  const live = root.querySelector(".runner-live");
  const steps = {};        // 화면 키 → 마지막으로 받은 단계 정보
  let runStatus = "queued";
  let finished = false;
  const es = new EventSource(`${V1}/runs/${encodeURIComponent(runId)}/events`);
  LIVE = es;
  const mine = () => LIVE === es;  // 이미 닫힌(다른 화면으로 옮긴) 연결의 소식은 무시한다
  // 연결(또는 자동 재연결) 직후 서버가 현재 상태를 한꺼번에 보내는 동안은 알림을 쉬는 시각
  let quietUntil = Date.now() + 500;
  es.onopen = () => { quietUntil = Date.now() + 500; };

  // 화면 읽기 프로그램 알림: 단계가 "끝날 때"만 한 번씩 (진행 중 잦은 알림은 시끄럽다)
  const announce = (msg) => { live.textContent = msg; };

  const showStatus = () => {
    const shown = runStatus;  // 서버가 보낸 run 상태 그대로 (queued → running → 최종 순서로 온다)
    const note = {
      queued: "작업 워커가 곧 시작합니다. 이 화면을 떠나도 작업은 서버에서 계속됩니다.",
      running: "서버가 단계를 차례로 처리하고 있습니다. 이 화면을 떠나도 작업은 계속됩니다.",
    }[shown];
    status.innerHTML = `${stateTag(shown)}${note ? ` <span class="muted">${esc(note)}</span>` : ""}`;
  };
  showStatus();

  const paint = (s) => {
    const key = stepKey(kind, s.step);
    const prev = steps[key]?.status;
    steps[key] = s;
    let li = root.querySelector(`.steps li[data-key="${CSS.escape(key)}"]`);
    if (!li) {  // 화면이 모르는 새 단계: 목록 끝에 줄을 추가한다
      root.querySelector(".steps").insertAdjacentHTML("beforeend", stepLi(key, stepLabel(kind, key)));
      li = root.querySelector(`.steps li[data-key="${CSS.escape(key)}"]`);
    }
    const out = li.querySelector(".step-out");
    // 서버가 "끝남(done)"이라 해도 점검 결과가 통과가 아니면 멈춤으로 보여 준다 (안전 쪽으로)
    const blocked = s.status === "done" && s.result?.passed === false;
    li.dataset.s = blocked ? "stopped" : STEP_VIEW[s.status] || "idle";
    if (s.status === "running") out.innerHTML = esc(RUNNING_TEXT[key] || "처리하고 있습니다");
    else if (s.status === "done") out.innerHTML = blocked ? refusedText(key, s) : stepSummary(key, s.result);
    else if (s.status === "refused") out.innerHTML = refusedText(key, s);
    else if (s.status === "failed") {
      out.innerHTML = `오류: ${esc(s.error || "처리하지 못했습니다")}`;
      checkRetry(key, li, out);
    } else if (s.status === "skipped") out.textContent = "실행하지 않음 (앞 단계에서 멈춤)";
    else out.innerHTML = "";
    // 연결 직후 한 번에 받는 "현재 상태 전부"는 알리지 않고, 그 뒤 실제로 끝난 단계만 알린다
    if (Date.now() > quietUntil && prev !== s.status && ["done", "refused", "failed"].includes(s.status)) {
      const word = s.status === "done" && !blocked ? "끝남" : s.status === "failed" ? "오류" : "멈춤";
      announce(`${stepLabel(kind, key)}: ${word}`);
    }
  };

  /* 단계가 실패(failed)했을 때: 외부 호출(DART·Claude) 단계는 서버가 잠시 뒤 다시 시도한다.
     그 계획(job.attempts = 몇 번째 시도, job.run_after = 언제 다시)을 문서 정보에서 읽어 "다시 시도 예정"으로 보여 준다. */
  const checkRetry = async (key, li, out) => {
    try {
      const d = await api(`/runs/${encodeURIComponent(runId)}`);
      // 기다리는 사이 화면을 옮겼거나, 그 단계가 이미 다시 시작됐으면 표시하지 않는다
      if (!mine() || steps[key]?.status !== "failed") return;
      const job = d.job || {};
      const st = d.status ?? d.run?.status;
      if (ACTIVE.has(st) && job.run_after) {
        li.dataset.s = "retry";
        const tries = job.max_attempts ? `${job.attempts}/${job.max_attempts}번째 시도 후` : `${job.attempts ?? "?"}번 시도 후`;
        out.insertAdjacentHTML("beforeend", `<br><span class="retry-note">다시 시도 예정 · ${esc(tries)}, ${esc(fmtClock(job.run_after))} 이후</span>`);
      }
    } catch { /* 보조 정보라 못 받아도 오류 표시는 그대로 */ }
  };

  const parse = (e) => { try { return JSON.parse(e.data); } catch { return null; } };
  es.addEventListener("step", (e) => { if (!mine()) return; const s = parse(e); if (s) paint(s); });
  es.addEventListener("run", (e) => {
    if (!mine()) return;
    const r = parse(e);
    if (!r?.status) return;
    runStatus = r.status;
    showStatus();
  });
  es.addEventListener("done", async (e) => {
    if (!mine() || finished) return;
    finished = true;
    const r = parse(e);
    if (r?.status) runStatus = r.status;
    // 끝났으면 직접 닫는다. 안 닫으면 EventSource 가 자동으로 다시 연결해 버린다.
    closeLive();
    // done 에 최종 상태가 없고 마지막 run 소식도 "진행 중"이었으면, 문서 정보에서 최종 상태를 한 번 확인한다
    if (ACTIVE.has(runStatus)) {
      try { runStatus = normRun(await api(`/runs/${encodeURIComponent(runId)}`)).status || runStatus; } catch { /* 그대로 */ }
    }
    showStatus();
    // 끝까지 실행되지 않은 단계는 "실행하지 않음"으로 표시
    root.querySelectorAll('.steps li[data-s="idle"] .step-out').forEach((o) => { if (!o.textContent) o.textContent = "실행하지 않음"; });
    announce(`작업 끝: ${STATE[runStatus] || runStatus}`);
    onFinish?.(runStatus, steps);
  });
  /* 연결 오류: 잠깐 끊긴 것은 EventSource 가 스스로 다시 연결한다 (readyState = CONNECTING).
     완전히 닫혔으면(로그인 만료·문서 없음 등) 서버에 직접 물어서 이유를 확인한다 (401 이면 api() 가 로그인 화면으로). */
  es.onerror = async () => {
    if (!mine() || es.readyState !== EventSource.CLOSED) return;
    LIVE = null;
    try {
      await api(`/runs/${encodeURIComponent(runId)}`);
      status.innerHTML = `<span class="muted">진행 상황 연결이 끊겼습니다. 작업은 서버에서 계속됩니다.</span>
        <button class="btn secondary small" type="button" data-reconnect>다시 연결</button>`;
      status.querySelector("[data-reconnect]").addEventListener("click", () => watchRun(runId, kind, root, onFinish));
    } catch (err) {
      if (err.status !== 401) status.innerHTML = `<span class="bad-text">${esc(err.message)}</span>`;
    }
  };
  return es;
}

// 진행 상황 상자에 들어갈 공통 부품: 상태 한 줄, 단계 목록, 화면 읽기 프로그램용 알림(보이지 않음), 끝난 뒤 버튼 자리
function runnerBody(kind) {
  return `<p class="runner-status"></p>
      ${stepsHTML(kind)}
      <p class="sr-only runner-live" aria-live="polite" aria-atomic="true"></p>
      <div class="runner-end"></div>`;
}
function resetRunner(root, kind) {
  root.querySelector(".steps").outerHTML = stepsHTML(kind);
  root.querySelector(".runner-status").innerHTML = "";
  root.querySelector(".runner-live").textContent = "";
  root.querySelector(".runner-end").innerHTML = "";
}

/* 작업이 끝났을 때 상자 아래에 보여 줄 안내와 버튼 (문서 상세로 가는 길) */
function finishHTML(kind, runId, st, steps) {
  const href = `#/run/${esc(runId)}`;
  if (st === "pending_review") {
    return `<a class="btn" href="${href}">${kind === "disclosure" ? "브리핑 검토하기" : "주문 검토하기"}</a><span class="muted">결재 대기로 올라갔습니다.</span>`;
  }
  if (st === "refused") {
    return kind === "rebalancing"
      ? `<a class="btn secondary" href="${href}">차단 사유 보기</a><span class="muted">한도·검증 실패는 화면에서 우회할 수 없습니다. 목표 비중이나 설정을 확인하세요.</span>`
      : `<a class="btn secondary" href="${href}">문서 보기</a><span class="muted">작업이 멈췄습니다. 사유는 위 단계에 적혀 있습니다.</span>`;
  }
  if (st === "failed") {
    return `<a class="btn secondary" href="${href}">문서 보기</a><span class="muted">작업이 실패했습니다. 다시 시도해도 계속되면 서버 기록을 확인하세요.</span>`;
  }
  // 새 공시가 없으면 브리핑을 만들지 않고 끝난다
  if (kind === "disclosure" && steps?.fetch?.result?.n_new === 0) {
    return `<span class="muted">새 공시가 없어 브리핑을 만들지 않았습니다.</span>`;
  }
  return `<a class="btn secondary" href="${href}">문서 보기</a>`;
}

// 지난 목록(공시·리밸런싱 화면 아래)만 다시 그린다. 작업이 끝난 뒤 새 문서가 보이게.
async function refreshPast(kind, emptyText) {
  try {
    const { items } = await api(`/runs?kind=${kind}&limit=20`);
    const box = document.getElementById("past");
    if (box) box.innerHTML = items.map(ledgerRow).join("") || `<div class="ledger-empty"><p>${esc(emptyText)}</p></div>`;
  } catch { /* 보조 정보 */ }
}

// ---------------- 공시 브리핑 ----------------

async function viewDisclosure() {
  // 지난 브리핑은 서버에서 종류(kind)로 골라 받는다
  const [{ items: past }, st] = await Promise.all([api("/runs?kind=disclosure&limit=20"), api("/status")]);
  const today = new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);
  // 실행 권한(run)이 없으면 버튼을 비활성으로 두고 이유를 한 줄 적는다. 서버도 403 으로 막는다.
  const mayRun = canRun("disclosure");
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
      ${runnerBody("disclosure")}
    </section>
    <section aria-labelledby="h-past">
      <h2 class="section" id="h-past">지난 브리핑</h2>
      <div class="ledger" id="past">${past.map(ledgerRow).join("") || `<div class="ledger-empty"><p>아직 만든 브리핑이 없습니다.</p></div>`}</div>
    </section>`;

  const root = document.getElementById("runner");
  const btn = document.getElementById("go");
  const done = () => { busy(btn, false); btn.disabled = !(st.dart_key && mayRun); };
  document.getElementById("f").addEventListener("submit", async (e) => {
    e.preventDefault();
    busy(btn, true);
    resetRunner(root, "disclosure");
    const end = root.querySelector(".runner-end");
    try {
      /* F3: 실행 요청은 한 번만 보낸다. 수집 → 분류 → 초안 순서는 서버의 작업 워커가 진행한다.
         Idempotency-Key 는 버튼을 누를 때마다 새로 만든다 (같은 클릭이 두 번 전송돼도 한 번만 실행되게). */
      const r = await post("/runs",
        { kind: "disclosure", asof: document.getElementById("d").value, lookback_days: Number(document.getElementById("lb").value) },
        { "Idempotency-Key": newKey() });
      // 받은 run_id 의 진행 상황(SSE)을 연결해서 단계를 실시간으로 갱신한다
      watchRun(r.run_id, "disclosure", root, (status, steps) => {
        end.innerHTML = finishHTML("disclosure", r.run_id, status, steps);
        done();
        refreshPast("disclosure", "아직 만든 브리핑이 없습니다.");
        refreshChrome();
      });
    } catch (err) {
      // 요청 자체가 거절됨 (권한 없음·입력 오류 등): 서버가 준 사유를 그대로
      root.querySelector(".runner-status").innerHTML = `<span class="bad-text">요청하지 못했습니다: ${esc(err.message)}</span>`;
      done();
    }
  });
}

// ---------------- 리밸런싱 ----------------

async function viewRebalancing() {
  const [pf, { items: past }] = await Promise.all([api("/funds"), api("/runs?kind=rebalancing&limit=20")]);
  const mayRun = canRun("rebalancing");  // 없으면 "주문 만들기" 버튼을 비활성 + 표 위에 이유 한 줄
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
      ${runnerBody("rebalancing")}
    </section>
    <section aria-labelledby="h-past">
      <h2 class="section" id="h-past">지난 주문</h2>
      <div class="ledger" id="past">${past.map(ledgerRow).join("") || `<div class="ledger-empty"><p>아직 만든 주문이 없습니다.</p></div>`}</div>
    </section>`;

  const root = document.getElementById("runner");
  main.querySelectorAll("[data-fund]").forEach((btn) => btn.addEventListener("click", async () => {
    const fund = btn.dataset.fund;
    // 진행 중에는 모든 펀드 버튼을 잠근다 (한 번에 하나씩 지켜보기 위해서. 서버는 여러 개도 처리할 수 있다)
    main.querySelectorAll("[data-fund]").forEach((b) => (b.disabled = true));
    const unlock = () => {
      busy(btn, false);
      main.querySelectorAll("[data-fund]").forEach((b) => (b.disabled = !mayRun));
    };
    busy(btn, true);
    root.hidden = false;
    root.querySelector("#h-run").textContent = `${fund} 주문 만들기`;
    resetRunner(root, "rebalancing");
    root.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
    const end = root.querySelector(".runner-end");
    try {
      /* F3: 실행 요청을 한 번 보내면 끝. 계산 → 한도 → 검증 → 주문지 → 메일 순서는 서버의 작업 워커가 진행한다.
         Idempotency-Key 는 버튼을 누를 때마다 새로 만든다 (두 번 눌림·재전송으로 주문이 두 번 만들어지지 않게). */
      const r = await post("/runs", { kind: "rebalancing", fund_id: fund }, { "Idempotency-Key": newKey() });
      watchRun(r.run_id, "rebalancing", root, (status, steps) => {
        end.innerHTML = finishHTML("rebalancing", r.run_id, status, steps);
        unlock();
        refreshPast("rebalancing", "아직 만든 주문이 없습니다.");
        refreshChrome();
      });
    } catch (err) {
      root.querySelector(".runner-status").innerHTML = `<span class="bad-text">요청하지 못했습니다: ${esc(err.message)}</span>`;
      unlock();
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
  if (!a) cell = `<div class="k-cell wait"><span class="k-wait">${isBlocked(run) || run.status === "failed" ? "결재 불가" : "초안 없음"}</span></div>`;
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
    if (!run.briefing) return `<div class="sheet"><p class="muted">${["failed", "refused"].includes(run.status)
      ? "이 작업은 브리핑을 만들지 못하고 끝났습니다. 아래 실행 단계에서 사유를 확인하세요."
      : "아직 브리핑 초안이 없습니다. 공시 브리핑 화면에서 다시 만들어 주세요."}</p></div>`;
    const changed = run.analysis?.meta?.rules_changed_since_fetch ? `<div class="banner note"><strong>수집 후 분류 규칙이 바뀌었습니다.</strong>이 문서는 바뀐 규칙으로 다시 분석한 결과입니다.</div>` : "";
    return `<article class="sheet">${changed}<p class="sheet-label">결재 대상 원문 · briefing.md</p><div class="md">${renderBriefing(run.briefing)}</div></article>`;
  }
  const blocked = isBlocked(run) ? `<div class="banner"><strong>한도 점검 또는 검증을 통과하지 못해 주문지를 만들지 않았습니다.</strong>아래 점검 결과에서 사유를 확인하세요. 화면에서는 우회할 수 없습니다.</div>` : "";
  const orders = run.orders?.length ? `<div class="table-wrap"><table>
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

// 한도·검증에 걸려 멈춘 문서인가 (F2 까지는 "blocked", F3 부터는 "refused")
const isBlocked = (run) => run.status === "blocked" || run.status === "refused";

/* F3 의 문서 상세 응답은 {run, steps, job, approval, artifacts, ...} 모양이다.
   예전 화면 코드가 쓰던 값(kind, asof, status, meta, files)을 한 곳에서 맞춰 두어 아래 그리기 코드는 그대로 쓴다. */
function normRun(d) {
  const r = d.run || {};
  const meta = d.meta || r.meta || r;
  const rb = d.rebalancing || {};   // 리밸런싱 전용 정보 (주문·한도 점검·검증)
  const ds = d.disclosure || {};    // 공시 전용 정보 (분류 결과)
  const doc = d.document || null;   // 결재 대상 원문 {kind: "briefing" | "order_email", title, text}
  return {
    ...d,
    kind: d.kind ?? r.kind,
    asof: d.asof ?? r.asof,
    status: d.status ?? r.status,
    meta: { ...meta, code_version: meta.code_version ?? r.code_version },
    orders: d.orders ?? rb.orders ?? [],
    positions_after: d.positions_after ?? rb.positions_after,
    compliance: d.compliance ?? rb.compliance,
    validation: d.validation ?? rb.validation,
    analysis: d.analysis ?? ds.analysis,
    briefing: d.briefing ?? (doc?.kind === "briefing" ? doc.text : null),
    email: d.email ?? (doc?.kind === "order_email" ? { subject: doc.title, text: doc.text } : null),
    fund_id: meta.fund_id ?? r.fund_id ?? r.params?.fund_id ?? "",
    // 내려받을 파일 목록: 새 artifacts([{name,size,sha256}])가 있으면 그것, 없으면 예전 files
    files: d.artifacts ? d.artifacts.map((a) => a.name) : d.files || [],
    steps: d.steps || [],
  };
}

const DOWNLOADS = ["order_sheet.xlsx", "order_email.eml", "briefing.md", "compliance_report.csv"];

// 끝난 작업의 단계 기록 (실패·멈춤일 때 어느 단계에서 왜 멈췄는지 보여 준다)
function staticStepsHTML(run) {
  const list = [...run.steps].sort((a, b) => (a.seq ?? 0) - (b.seq ?? 0));
  if (!list.length) return "";
  return `<section><h2 class="section">실행 단계</h2><div class="runner"><ol class="steps">${list.map((s) => {
    const key = stepKey(run.kind, s.step);
    const out = s.status === "done" ? stepSummary(key, s.result)
      : s.status === "refused" ? refusedText(key, s)
      : s.status === "failed" ? `오류: ${esc(s.error || "처리하지 못했습니다")}` : "실행하지 않음";
    return `<li data-s="${STEP_VIEW[s.status] || "idle"}"><span><span class="step-name">${esc(stepLabel(run.kind, key))}</span><div class="step-out">${out}</div></span></li>`;
  }).join("")}</ol>${run.job?.attempts ? `<p class="muted" style="margin:var(--s3) 0 0;font-size:13px">시도 ${esc(run.job.attempts)}회${run.job.last_error ? ` · 마지막 오류: ${esc(run.job.last_error)}` : ""}</p>` : ""}</div></section>`;
}

/* 아직 만드는 중(대기·실행 중)인 문서를 열었을 때: 단계 진행을 실시간으로 보여 주고,
   끝나면 문서 화면을 자동으로 다시 그린다. 다른 화면으로 가면 route() 가 연결을 닫는다. */
function viewRunLive(runId, run) {
  const title = run.kind === "disclosure" ? `관심 종목 공시 브리핑 ${run.asof}` : `${run.fund_id} 리밸런싱 주문 ${run.asof}`;
  main.innerHTML = `
    <a class="back" href="#/">결재함으로</a>
    <h1 class="page-title">${esc(title)}</h1>
    <p class="lede">서버의 작업 워커가 이 문서를 만들고 있습니다. 끝나면 이 화면이 결재할 수 있는 문서로 바뀝니다.</p>
    <section class="runner" id="runner" aria-labelledby="h-run">
      <h2 class="section" id="h-run">진행 상황</h2>
      ${runnerBody(run.kind)}
    </section>`;
  const here = location.hash;
  const root = document.getElementById("runner");
  watchRun(runId, run.kind, root, (status) => {
    // 그사이 다른 화면으로 옮겼으면 다시 그리지 않는다
    if (location.hash !== here) return;
    // 서버가 아직 "진행 중"이라고 하면 자동으로 다시 그리지 않는다 (같은 화면을 끝없이 다시 여는 일 방지)
    if (ACTIVE.has(status)) {
      root.querySelector(".runner-end").innerHTML = `<button class="btn secondary" type="button" onclick="route()">새로 고침</button>`;
      return;
    }
    viewRun(runId).catch((e) => { if (e.status !== 401) toast(e.message); });
    refreshChrome();
  });
}

async function viewRun(runId, stampNow = false) {
  const run = normRun(await api(`/runs/${encodeURIComponent(runId)}`));
  if (ACTIVE.has(run.status)) return viewRunLive(runId, run);
  const m = run.meta;
  const title = run.kind === "disclosure" ? `관심 종목 공시 브리핑 ${run.asof}` : `${run.fund_id} 리밸런싱 주문 ${run.asof}`;
  // 파일 내려받기 주소도 v1 (/api/v1/runs/{id}/artifacts/{파일 이름})
  // 서버가 준 주소(url)가 우리 v1 주소일 때만 그대로 쓰고, 아니면 이름으로 주소를 만든다
  const urlOf = (f) => {
    const u = (run.artifacts || []).find((a) => a.name === f)?.url;
    return typeof u === "string" && u.startsWith(`${V1}/`) ? u : `${V1}/runs/${encodeURIComponent(runId)}/artifacts/${encodeURIComponent(f)}`;
  };
  const dl = run.files.filter((f) => DOWNLOADS.includes(f))
    .map((f) => `<a href="${esc(urlOf(f))}" download>${esc(f)}</a>`).join("");
  const src = run.draft_meta ? (run.draft_meta.n_llm !== undefined
    ? (run.draft_meta.n_llm ? `Claude ${run.draft_meta.n_llm}건, 템플릿 ${run.draft_meta.n_template}건` : "템플릿 (Claude 사용 불가)")
    : (run.draft_meta.source === "llm" ? "Claude" : "템플릿 (Claude 사용 불가)")) : null;
  main.innerHTML = `
    <a class="back" href="#/">결재함으로</a>
    <div class="doc-head">
      <div>
        <h1 class="page-title">${esc(title)}</h1>
        <dl class="doc-meta">
          <div><dt>상태</dt><dd>${stateTag(isBlocked(run) ? run.status : run.approval?.status || run.status)}</dd></div>
          <div><dt>run</dt><dd>${esc(runId)}</dd></div>
          ${src ? `<div><dt>문장 출처</dt><dd>${esc(src)}</dd></div>` : ""}
          <div><dt>코드 버전</dt><dd>${esc((m.code_version || "").slice(0, 7))}</dd></div>
        </dl>
      </div>
      ${dl ? `<div class="downloads" aria-label="파일 내려받기">${dl}</div>` : ""}
    </div>
    <div class="desk">${docHTML(run)}${panelHTML(run, stampNow)}</div>
    ${run.status === "failed" || (isBlocked(run) && run.kind === "disclosure") ? staticStepsHTML(run) : ""}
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
        await post(`/runs/${encodeURIComponent(runId)}/approval`, { decision: b.dataset.d, comment });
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
      const r = await post(`/runs/${encodeURIComponent(runId)}/export`);
      if (r.exported) toast("보관함(outbox)으로 내보냈습니다.");
      else toast(`내보내지 못했습니다: ${r.reason}`);
      await viewRun(runId);
    } catch (e2) { toast(e2.message); busy(ex, false); }
  });
}

// ---------------- 에이전트 토큰 (F4) ----------------

/* 에이전트(Claude Code 의 MCP)가 내 이름으로 서버를 부를 때 쓰는 "출입증"(API 토큰)을 만들고 관리하는 화면.
   - 발급: 업무를 실행할 수 있는 사람(작성자·승인자)만, 자기 이름(책임자)으로. 권한은 서버가 준 permissions 로 판단한다.
   - 관리자: 모든 토큰을 보고 폐기만 할 수 있다 (발급 버튼 없음).
   - 열람자: 메뉴 자체가 숨겨진다. 어느 경우든 진짜로 막는 것은 서버다 (403).
   토큰 원문은 발급 직후 한 번만 보여 준다. 서버에는 원문이 남지 않아 다시 볼 수 없다.
   원문은 변수·localStorage·콘솔에 두지 않고, 화면의 상자 한 곳에만 넣었다가 화면을 떠나거나 목록을 다시 그리면 지운다. */
const canIssueToken = () => can("run");
const canSeeTokens = () => can("run") || can("admin");

// 원문 상자를 비운다 (DOM 에서 지움). 화면 이동·로그아웃·목록 다시 그리기 때 부른다.
function forgetToken() {
  const box = document.getElementById("tok-reveal");
  if (box) box.remove();
}

function tokenRow(t, confirming) {
  const revoked = !!t.revoked_at;
  const status = revoked
    ? `<span class="state rejected">폐기됨 <span class="muted">${esc(time(t.revoked_at))}</span></span>`
    : `<span class="state pending_review">사용 중</span>`;
  // 폐기는 두 단계: [폐기] → 같은 줄에 "정말 폐기할까요? [폐기 확정] [취소]" (브라우저 확인창은 쓰지 않는다)
  const action = revoked ? "" : confirming
    ? `<span class="tok-confirm" role="group" aria-label="${esc(t.name)} 폐기 확인">
         <span>정말 폐기할까요? 이 토큰을 쓰는 에이전트는 바로 멈춥니다.</span>
         <button class="btn danger small" type="button" data-revoke-yes="${esc(t.id)}">폐기 확정</button>
         <button class="btn secondary small" type="button" data-revoke-no>취소</button></span>`
    : `<button class="btn secondary small" type="button" data-revoke="${esc(t.id)}" aria-label="${esc(t.name)} 폐기">폐기</button>`;
  return `<tr class="${revoked ? "tok-revoked" : ""}">
      <th scope="row">${esc(t.name)}</th>
      <td>${esc(t.owner?.name || "-")}</td>
      <td>${esc(time(t.created_at))}</td>
      <td>${t.last_used_at ? esc(time(t.last_used_at)) : `<span class="muted">아직 없음</span>`}</td>
      <td>${status}</td>
      <td class="tok-action">${action}</td></tr>`;
}

async function viewTokens() {
  if (!canSeeTokens()) {
    main.innerHTML = `<h1 class="page-title">에이전트 토큰</h1>
      <div class="notice" role="note"><strong>이 화면을 볼 수 없습니다</strong><p>${esc(ME.role_label || ME.role)} 역할은 에이전트 토큰을 다룰 수 없습니다.</p></div>`;
    return;
  }
  const mayIssue = canIssueToken();
  const admin = can("admin");
  main.innerHTML = `
    <h1 class="page-title">${mayIssue ? "내 에이전트 토큰" : "에이전트 토큰"}</h1>
    <p class="lede">${mayIssue
      ? "Claude Code(에이전트)가 내 이름으로 초안을 만들 때 쓰는 출입증입니다. 이 토큰으로 만든 초안은 내가 시킨 것으로 기록되어, 그 초안은 내가 결재할 수 없습니다(4-eyes). 쓰지 않는 토큰은 폐기하세요."
      : "모든 사람의 에이전트 토큰입니다. 관리자는 토큰을 발급할 수 없고, 문제가 있는 토큰을 폐기할 수 있습니다."}</p>
    ${mayIssue ? `<section class="runner" aria-labelledby="h-issue">
      <h2 class="section" id="h-issue">새 토큰 발급</h2>
      <form class="form-row" id="tok-form" novalidate>
        <div class="field"><label for="tok-name">이름 <span class="muted">(어디에 쓰는지)</span></label>
          <input type="text" id="tok-name" maxlength="64" placeholder="예: 내 노트북 Claude Code" autocomplete="off" spellcheck="false" required></div>
        <button class="btn" id="tok-go">발급</button>
      </form>
      <p class="err" id="tok-err" role="alert" hidden></p>
      <div id="tok-slot"></div>
    </section>` : ""}
    <section aria-labelledby="h-toks">
      <h2 class="section" id="h-toks">${admin ? "전체 토큰" : "내 토큰"}</h2>
      <div id="tok-list"><p class="loading">불러오는 중</p></div>
    </section>`;

  let items = [];
  let confirmId = null;  // 폐기 확인 중인 토큰 id (한 번에 하나)
  const listBox = document.getElementById("tok-list");

  const drawList = () => {
    forgetToken();  // 목록을 다시 그리면 원문 상자도 지운다
    listBox.innerHTML = items.length ? `<div class="table-wrap"><table class="tok-table">
        <thead><tr><th>이름</th><th>책임자</th><th>만든 때</th><th>마지막 사용</th><th>상태</th><th><span class="sr-only">폐기</span></th></tr></thead>
        <tbody>${items.map((t) => tokenRow(t, t.id === confirmId)).join("")}</tbody></table></div>`
      : `<div class="ledger-empty"><p>아직 만든 토큰이 없습니다.</p></div>`;
  };
  const load = async () => {
    items = await api("/tokens");
    // 사용 중인 것을 위로, 그 안에서는 최근 것부터
    items.sort((a, b) => (!!a.revoked_at - !!b.revoked_at) || String(b.created_at).localeCompare(String(a.created_at)));
    drawList();
  };

  // 폐기 버튼들 (목록이 다시 그려져도 동작하도록 상자 하나에서 받는다)
  listBox.addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.revoke) {
      confirmId = Number(b.dataset.revoke);
      drawList();
      listBox.querySelector("[data-revoke-no]")?.focus();  // 실수로 확정하지 않게 "취소"에 포커스
    } else if (b.hasAttribute("data-revoke-no")) {
      const id = confirmId;
      confirmId = null;
      drawList();
      listBox.querySelector(`[data-revoke="${id}"]`)?.focus();
    } else if (b.dataset.revokeYes) {
      busy(b, true);
      try {
        await api(`/tokens/${encodeURIComponent(b.dataset.revokeYes)}`, { method: "DELETE" });
        toast("토큰을 폐기했습니다. 이 토큰을 쓰던 에이전트는 더 이상 서버를 부를 수 없습니다.");
        confirmId = null;
        await load();
        document.getElementById("h-toks").setAttribute("tabindex", "-1");
        document.getElementById("h-toks").focus();
      } catch (ex) {
        toast(`폐기하지 못했습니다: ${ex.message}`);
        busy(b, false);
      }
    }
  });

  if (mayIssue) {
    const form = document.getElementById("tok-form");
    const nameIn = document.getElementById("tok-name");
    const err = document.getElementById("tok-err");
    const go = document.getElementById("tok-go");
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      err.hidden = true;
      const name = nameIn.value.trim();
      if (!name) { err.textContent = "토큰 이름을 적어 주세요. 나중에 어느 컴퓨터에서 쓰는 토큰인지 알아보기 위한 것입니다."; err.hidden = false; nameIn.focus(); return; }
      busy(go, true);
      try {
        const r = await post("/tokens", { name, service: "agent" }, { "Idempotency-Key": newKey() });
        nameIn.value = "";
        confirmId = null;
        items = [r, ...items.filter((t) => t.id !== r.id)].map((t) => (t === r ? { ...t, token: undefined } : t));
        drawList();          // 새 토큰을 목록에 보이고 (이때 이전 원문 상자는 지워진다)
        showOnce(r.token);   // 그다음 이번 원문을 한 번만 보여 준다
        r.token = null;      // 응답 객체에 남은 원문도 지운다
      } catch (ex) {
        err.textContent = ex.message; err.hidden = false;
      } finally {
        busy(go, false);
      }
    });
  }

  /* 원문 상자: 값은 이 상자의 글자로만 존재한다. 복사 버튼은 상자에서 글자를 읽어 클립보드에 넣는다. */
  function showOnce(raw) {
    const slot = document.getElementById("tok-slot");
    slot.innerHTML = `<div class="tok-reveal" id="tok-reveal" role="region" aria-labelledby="tok-reveal-h">
        <h3 id="tok-reveal-h">발급됨 · 지금 한 번만 보입니다</h3>
        <div class="tok-value-row">
          <code class="tok-value" id="tok-value" tabindex="0" aria-label="토큰 값"></code>
          <button class="btn small" type="button" id="tok-copy">복사</button>
        </div>
        <p class="tok-help">이 값을 저장소의 <b>.env</b> 파일에 <code>REBAL_AGENT_TOKEN=&lt;값&gt;</code> 으로 넣고 Claude Code 를 다시 여세요. <strong>이 화면을 떠나면 다시 볼 수 없습니다.</strong></p>
        <p class="tok-copied" id="tok-copied" role="status" aria-live="polite"></p>
        <button class="btn secondary small" type="button" id="tok-done">저장했어요 (값 지우기)</button>
      </div>`;
    document.getElementById("tok-value").textContent = raw;  // innerHTML 이 아니라 글자로만 넣는다
    document.getElementById("tok-copy").addEventListener("click", async () => {
      const el = document.getElementById("tok-value");
      const note = document.getElementById("tok-copied");
      try {
        await navigator.clipboard.writeText(el.textContent);
        note.textContent = "복사했습니다. .env 파일에 붙여 넣으세요.";
      } catch {
        // 클립보드를 못 쓰는 브라우저: 글자를 선택해 두어 직접 복사(Ctrl+C / ⌘+C)할 수 있게
        const range = document.createRange(); range.selectNodeContents(el);
        const sel = getSelection(); sel.removeAllRanges(); sel.addRange(range);
        note.textContent = "자동 복사가 안 됩니다. 선택된 값을 직접 복사해 주세요.";
      }
    });
    document.getElementById("tok-done").addEventListener("click", () => {
      forgetToken();
      toast("토큰 값을 화면에서 지웠습니다.");
      document.getElementById("tok-name")?.focus();
    });
    document.getElementById("tok-copy").focus();
  }

  await load();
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
  const d = await api(`/audit${day ? `?date=${encodeURIComponent(day)}` : ""}`);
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
