/* 여러 화면이 같이 쓰는 작은 부품들 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import ui from "./ui.module.css";
import { KIND, STATE, time } from "../lib/format";
import type { RunItem } from "../api/types";
import { cx, mineToDecide } from "../lib/ui";
import { ToastCtx } from "./toast";

/** 상태 표시: 점 + 글자. 색만으로 구분하지 않고 글자를 함께 쓴다 */
export function StateTag({ status }: { status: string }) {
  return (
    <span className={ui.state} data-state={status}>
      {STATE[status] ?? status}
    </span>
  );
}

export function Loading() {
  return <p className={ui.loading}>불러오는 중</p>;
}

export function PageError({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  return (
    <div className={ui.errorBox} role="alert">
      <strong>화면을 불러오지 못했습니다.</strong>
      <p>{(error as Error)?.message ?? String(error)}</p>
      {onRetry && (
        <button type="button" className={cx(ui.btn, ui.secondary)} onClick={onRetry}>
          다시 불러오기
        </button>
      )}
    </div>
  );
}

/** 결재함 장부 한 줄. 서버 문자열은 모두 React 가 글자로 넣는다 */
export function LedgerRow({ r }: { r: RunItem }) {
  const facts = Object.entries(r.facts ?? {}).filter(([, v]) => v !== null && v !== undefined && v !== false);
  const cd = r.can_decide;
  return (
    <Link className={ui.ledgerRow} to={`/runs/${encodeURIComponent(r.run_id)}`}>
      <span className={ui.kind}>{KIND[r.kind] ?? r.kind}</span>
      <span>
        <span className={ui.title}>{r.title || `${KIND[r.kind] ?? r.kind} ${r.asof}`}</span>
        <span className={ui.facts}>
          {facts.map(([k, v]) => (
            <span key={k}>
              {k} <b>{v === true ? "있음" : String(v)}</b>
            </span>
          ))}
          <span>작성 {time(r.created_at)}</span>
        </span>
        {/* 결재 대기인데 내가 결재할 수 없으면 그 이유(4-eyes, 권한)를 한 줄로 */}
        {r.status === "pending_review" && cd && !cd.allowed && cd.reason && <span className={ui.rowReason}>{cd.reason}</span>}
        {mineToDecide(r) && cd?.warning && <span className={ui.rowWarn}>확인 필요: 요청자 기록 없음</span>}
      </span>
      <span>
        <StateTag status={r.status} />
        {r.reviewer && <span className={ui.muted}> {r.reviewer}</span>}
      </span>
    </Link>
  );
}

/* ---------- 알림(토스트): 화면 아래에 잠깐 보이는 한 줄 ---------- */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [msg, setMsg] = useState("");
  const [show, setShow] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const toast = useCallback((m: string) => {
    setMsg(m);
    setShow(true);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setShow(false), 4000);
  }, []);
  useEffect(() => () => clearTimeout(timer.current), []);
  return (
    <ToastCtx.Provider value={toast}>
      {children}
      <div className={cx(ui.toast, show && ui.toastShow)} role="status" aria-live="polite">
        {show ? msg : ""}
      </div>
    </ToastCtx.Provider>
  );
}

