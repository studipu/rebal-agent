/* 화면에 숫자·시각·이름을 보여 주는 도우미. 숫자는 서버가 계산한 값을 "표시"만 한다 (화면에서 계산하지 않음).
   문자열을 돌려주고, 화면(React)이 글자로 넣으므로 서버 문자열이 HTML 로 해석되지 않는다. */
import type { Step } from "../api/types";

type Num = number | string | null | undefined;

export const won = (n: Num) => (n === null || n === undefined || n === "" ? "-" : Number(n).toLocaleString("ko-KR"));
export const pct = (x: Num, d = 2) => (x === null || x === undefined || x === "" ? "-" : (Number(x) * 100).toFixed(d) + "%");
/** 서버 시각(+09:00) 문자열에서 "MM-DD HH:MM" 만 잘라 보여 준다 (한국 시각 그대로) */
export const time = (iso?: string | null) => (iso ? iso.replace("T", " ").slice(5, 16) : "");
/** "HH:MM" (한국 시각). 다시 시도 예정 시각 등 */
export const clock = (iso?: string | null) => {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d.getTime()) ? "" : d.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Seoul" });
};

/** 공시 중요도 */
export const IMPORTANCE: Record<string, string> = { high: "중요", medium: "참고", low: "일반" };

export const KIND: Record<string, string> = { disclosure: "공시 브리핑", rebalancing: "리밸런싱 주문" };

export const STATE: Record<string, string> = {
  draft: "초안", pending_review: "결재 대기", approved: "승인", rejected: "반려", invalidated: "무효 (파일 변경)",
  blocked: "차단 (한도·검증)", in_progress: "작성 중",
  queued: "대기 중", running: "실행 중", refused: "차단 (한도·검증)", failed: "실패", exported: "내보냄",
  done: "끝남 (결재할 초안 없음)", incomplete: "미완료",
};

/** 아직 작업 워커가 일하는 중인 상태 */
export const ACTIVE = new Set(["queued", "running"]);
export const isBlocked = (status?: string) => status === "blocked" || status === "refused";

export type Kind = "rebalancing" | "disclosure";

/* 단계 정의: [화면 키, 표시 이름, 서버가 쓸 수 있는 이름들]. 단계 순서는 서버(작업 워커)가 정한다. */
export const STEP_DEFS: Record<Kind, [string, string, string[]][]> = {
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

export function stepKey(kind: string, name: string): string {
  const d = (STEP_DEFS[kind as Kind] ?? []).find(([, , alias]) => alias.includes(name));
  return d ? d[0] : name;
}
export function stepLabel(kind: string, key: string): string {
  const d = (STEP_DEFS[kind as Kind] ?? []).find(([k]) => k === key);
  return d ? d[1] : key;
}

export const RUNNING_TEXT: Record<string, string> = {
  fetch: "관심 종목마다 DART를 조회하고 있습니다", analyze: "제목을 규칙으로 분류하고 있습니다",
  draft: "중요 공시마다 설명 문장을 쓰고 숫자를 대조하고 있습니다", email: "메일 문장을 쓰고 숫자를 대조하고 있습니다",
};

type R = Record<string, unknown>;
const v = (x: unknown) => (x === null || x === undefined ? "-" : String(x));
const arr = (x: unknown) => (Array.isArray(x) ? (x as unknown[]).map(String) : []);

/** 단계가 끝났을 때 한 줄 요약 (서버가 계산한 숫자 그대로) */
export function stepSummary(key: string, result: unknown): string {
  const r = (result && typeof result === "object" ? result : {}) as R;
  switch (key) {
    case "compute":
      return `주문 ${v(r.n_orders)}건 (매도 ${won(r.total_sell_krw as Num)}원, 매수 ${won(r.total_buy_krw as Num)}원)${r.scaled ? " · 현금 부족으로 매수 축소" : ""}`;
    case "compliance": {
      const w = arr(r.warnings);
      return `통과${w.length ? " · 경고 " + w.join(", ") : ""}`;
    }
    case "validate": {
      const m = r.metrics as R | undefined;
      return m ? `통과 · 목표 이탈 종목 ${v(m.M1_off_target_before)} → ${v(m.M1_off_target_after)}` : "통과";
    }
    case "sheet":
      return "order_sheet.xlsx";
    case "email":
    case "draft": {
      if (!r.source) return "작성함";
      const src = r.source === "llm" ? "Claude" : r.source === "template_fallback" || r.source === "template" ? "템플릿 (Claude 사용 불가)" : v(r.source);
      return `문장 출처 ${src}, 반려 ${v(r.rejections)}회`;
    }
    case "fetch": {
      const miss = arr(r.missing_companies);
      return `${v(r.range)} · 전체 ${v(r.n_disclosures)}건 중 새 공시 ${v(r.n_new)}건${miss.length ? ` · 고유번호 없음: ${miss.join(", ")}` : ""}`;
    }
    case "analyze": {
      const c = r.counts as R | undefined;
      const cl = r.classify as R | undefined;
      if (!c) return "분류함";
      return `중요 ${v(c.high)}건, 참고 ${v(c.medium)}건, 그 외 ${v(c.low)}건${cl ? ` (규칙 ${v(cl.n_rule)}, LLM ${v(cl.n_llm)}, 미분류 ${v(cl.n_unclassified)})` : ""}`;
    }
    default:
      return "끝남";
  }
}

/** 단계가 멈춘(refused) 이유. 서버가 준 사유 그대로 */
export function refusedText(key: string, s: Pick<Step, "result" | "error">): string {
  const r = (s.result && typeof s.result === "object" ? s.result : {}) as R;
  if (r.reason) return String(r.reason);
  const blocked = arr(r.blocked_by);
  if (blocked.length) return `위반 ${blocked.join(", ")}`;
  const failed = arr(r.failed);
  if (failed.length) return `실패 ${failed.join(", ")}`;
  if (s.error) return s.error;
  return key === "sheet" ? "만들지 않음: 위 점검을 통과하지 못했습니다" : "중단됨";
}

/** 단계 상태 → 화면 표시 상태 (CSS 의 data-s) */
export const STEP_VIEW: Record<string, string> = {
  pending: "idle", skipped: "idle", running: "running", done: "done", refused: "stopped", failed: "failed",
};

export const ACTOR: Record<string, string> = {
  agent: "에이전트", script: "스크립트", scheduler: "예약 실행", "human-cli": "사람 (터미널)", "human-web": "사람 (화면)", unknown: "알 수 없음",
};

export const EVENT: Record<string, string> = {
  submitted: "결재 요청", draft_created: "초안 작성", approved: "승인", rejected: "반려", exported: "보관함으로 내보냄", invalidated: "무효 처리",
};

/** 실행 기록의 도구 이름 → 사람이 읽는 말. 없는 이름은 원래 이름만 보여 준다 */
export const TOOL: Record<string, string> = {
  request_run: "실행 요청", rerun_run: "다시 실행", read_portfolio: "보유내역 읽기", compute_rebalance: "주문 계산",
  check_compliance: "한도 점검", validate_orders: "독립 재계산 검증", write_order_sheet: "주문지 작성", draft_order_email: "증권사 메일 초안",
  fetch_disclosures: "공시 수집", analyze_disclosures: "공시 분류", draft_briefing: "브리핑 초안", submit_briefing: "브리핑 제출",
  review_disclosure: "공시 검토", ingest_disclosures: "시장 공시 저장", get_run_status: "상태 확인", get_audit_log: "실행 기록 보기",
  export_approved: "보관함으로 내보내기", "approval.approve": "승인", "approval.reject": "반려",
};

/** 실행 기록의 결과 한 줄. 값은 서버 기록 그대로, 아는 항목만 우리말 이름을 붙인다. 빈 목록은 적지 않는다 */
export function auditText(res: Record<string, unknown>): string {
  if (res.refused) return `거절: ${String(res.reason ?? "")}`;
  const one = (k: string, x: unknown): string => {
    if (Array.isArray(x) && !x.length) return "";
    const val = Array.isArray(x) ? x.join(", ") : typeof x === "object" && x !== null ? JSON.stringify(x) : String(x);
    if (k === "passed" && typeof x === "boolean") return x ? "통과" : "통과하지 못함";
    if (k === "scaled" && typeof x === "boolean") return x ? "현금 부족으로 매수 축소" : "";
    if (k === "n_orders") return `주문 ${val}건`;
    if (k === "rejections") return `문장 반려 ${val}회`;
    if (k === "blocked_by") return `위반 ${val}`;
    if (k === "warnings") return `경고 ${val}`;
    if (k === "failed") return `실패 ${val}`;
    if (k === "status") return STATE[val] ?? `${k} ${val}`;
    if (k === "source") return `문장 출처 ${val === "llm" ? "Claude" : val.startsWith("template") ? "템플릿" : val}`;
    return `${k} ${val}`;
  };
  return Object.entries(res).filter(([k]) => k !== "run_id" && k !== "path").map(([k, x]) => one(k, x)).filter(Boolean).join(" · ");
}

/** 점검 상세 한 줄 (서버 값 그대로, 비율은 한도 경계가 가려지지 않게 넷째 자리까지) */
export function detailText(d: unknown): string {
  if (typeof d === "string") return d;
  if (!d || typeof d !== "object") return String(d ?? "");
  const o = d as R;
  const who = o.name ? `${String(o.name)}(${v(o.ticker)})` : o.ticker ? String(o.ticker) : "";
  const parts: string[] = [];
  if (o.value !== undefined) parts.push(`${o.traded_krw !== undefined ? "매매금액/NAV" : "주문 후 비중"} ${pct(o.value as Num, 4)}`);
  if (o.limit !== undefined) parts.push(`한도 ${pct(o.limit as Num, 0)}`);
  if (o.side) parts.push(o.side === "SELL" ? "매도" : "매수");
  const rest = Object.entries(o)
    .filter(([k]) => !["name", "ticker", "value", "limit", "side", "traded_krw"].includes(k))
    .map(([k, x]) => `${k} ${String(x)}`);
  return [who, parts.join(", "), ...rest].filter(Boolean).join(" ");
}

/** 끝난 문서의 단계 기록을 화면 키로 바꾼다 (실패·멈춤 사유 표시용) */
export function stepsFromDetail(kind: string, list: Step[]): Record<string, Step> {
  const out: Record<string, Step> = {};
  for (const st of list) out[stepKey(kind, st.step)] = st;
  return out;
}
