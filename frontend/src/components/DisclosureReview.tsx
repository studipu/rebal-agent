import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { post } from "../api/client";
import type { DisclosureFund, DisclosureReviewItem, RunDetail } from "../api/types";
import { useAuth } from "../auth/context";
import { pct, time, won } from "../lib/format";
import ui from "./ui.module.css";
import s from "./DisclosureReview.module.css";

const reviewLabel = { unreviewed: "미확인", reviewed: "확인 완료", follow_up: "추가 검토 필요" };

/** 검토가 끝나지 않은 공시(미확인·추가 검토 필요)가 남아 있으면 알린다. 막지는 않는다: 결재 요청·결재는 사람이 판단한다. */
export function ReviewGapNote({ items, when }: { items: DisclosureReviewItem[] | null | undefined; when: string }) {
  const open = (items ?? []).filter((i) => i.review.status === "unreviewed").length;
  const follow = (items ?? []).filter((i) => i.review.status === "follow_up").length;
  if (!open && !follow) return null;
  const parts = [open && `미확인 ${open}건`, follow && `추가 검토 필요 ${follow}건`].filter(Boolean).join(", ");
  return (
    <div className={`${ui.notice} ${ui.caution}`} role="note">
      <strong>검토가 끝나지 않은 공시가 있습니다</strong>
      <p>{parts}. {when}</p>
    </div>
  );
}

export function FundHoldings({ fund, asof }: { fund: DisclosureFund; asof: string }) {
  return (
    <section className={ui.block} aria-label="보유 내역">
      <h2 className={ui.section}>{fund.name} · 보유 내역</h2>
      <p>학습용 펀드 · 실제 종목코드, 가상 보유 수량·평가가격입니다. 리밸런싱 시연 펀드와는 별개입니다.</p>
      <p className={ui.muted}>보유 기준일 {fund.asof} · 평가액 {won(fund.nav_krw)}원 · 현금 {won(fund.cash_krw)}원</p>
      {fund.asof !== asof && <p className={ui.permNote}>보유 기준일과 공시 기준일이 다릅니다. 현재 보유 내역인지 확인해 주세요.</p>}
      <div className={ui.tableWrap}><table>
        <thead><tr><th>종목</th><th>종목코드</th><th>보유 수량</th><th>평가 비중</th></tr></thead>
        <tbody>{fund.positions.map((p) => <tr key={p.stock_code}><th scope="row">{p.name}</th><td>{p.stock_code}</td><td>{won(p.quantity)}주</td><td>{pct(p.weight)}</td></tr>)}</tbody>
      </table></div>
      <p className={ui.muted}>비중은 보유 기준일의 가상 평가금액 기준입니다. 현재 시세나 투자 권고가 아닙니다.</p>
    </section>
  );
}

function ReviewRow({ item, runId, mayReview }: { item: DisclosureReviewItem; runId: string; mayReview: boolean }) {
  const qc = useQueryClient();
  const [comment, setComment] = useState(item.review.comment);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function save(status: keyof typeof reviewLabel) {
    setBusy(true);
    setError("");
    try {
      await post(`/runs/${encodeURIComponent(runId)}/disclosures/${encodeURIComponent(item.rcept_no)}/review`, { status, comment });
      await qc.invalidateQueries({ queryKey: ["run", runId] });
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  return (
    <article className={s.row} aria-label={`${item.corp_name} ${item.title}`}>
      <h3>{item.corp_name} · {item.title}{item.corrected ? " (정정 공시)" : ""}</h3>
      <p>{({ high: "중요", medium: "참고", low: "일반" } as Record<string, string>)[item.importance]} · {item.category_name} · 분류 {item.classified_by}</p>
      <p>{item.holding ? `보유 ${won(item.holding.quantity)}주 · 평가 비중 ${pct(item.holding.weight)}` : "관심 종목 · 보유 내역 연결 없음"}</p>
      <p><a href={item.url} target="_blank" rel="noopener noreferrer">DART 원문 보기</a> · 접수번호 {item.rcept_no}</p>
      <p role="status">{reviewLabel[item.review.status]}{item.review.by ? ` · ${item.review.by} ${time(item.review.at)}` : ""}</p>
      {mayReview ? <>
        <div className={ui.field}>
          <label htmlFor={`review-${item.rcept_no}`}>검토 메모 (추가 검토 시 필수)</label>
          <textarea id={`review-${item.rcept_no}`} value={comment} maxLength={2000} onChange={(e) => setComment(e.target.value)} />
        </div>
        <div className={ui.formRow}>
          <button className={ui.btn} disabled={busy} onClick={() => void save("reviewed")}>확인 완료</button>
          <button className={`${ui.btn} ${ui.secondary}`} disabled={busy} onClick={() => void save("follow_up")}>추가 검토 필요</button>
          {item.review.status !== "unreviewed" && <button className={`${ui.btn} ${ui.secondary}`} disabled={busy} onClick={() => void save("unreviewed")}>미확인으로 되돌리기</button>}
        </div>
      </> : item.review.comment && <p>{item.review.comment}</p>}
      {error && <p role="alert" className={ui.badText}>{error}</p>}
      {item.history.length > 0 && <details><summary>검토 이력 ({item.history.length})</summary><ul>{item.history.map((h, i) => <li key={i}>{time(h.at)} {h.by} · {reviewLabel[h.status]} {h.comment}</li>)}</ul></details>}
    </article>
  );
}

export function DisclosureReview({ run }: { run: RunDetail }) {
  const { can } = useAuth();
  const [filter, setFilter] = useState("all");
  const data = run.disclosure;
  if (!data) return null;
  return (
    <section className={ui.block} aria-label="공시별 내부 검토">
      {data.fund && <FundHoldings fund={data.fund} asof={run.run.asof} />}
      {!!data.missing_companies?.length && <p role="alert" className={ui.badText}>DART 연결 실패: {data.missing_companies.join(", ")}. 이 종목의 공시가 없다는 뜻은 아닙니다.</p>}
      <h2 className={ui.section}>공시별 내부 검토</h2>
      <p>중요도 순으로, 같은 중요도에서는 보유 비중이 큰 종목부터 표시합니다. 일반 공시도 모두 확인할 수 있습니다. 검토 기록은 매매 승인이나 공식 배포 승인이 아닙니다.</p>
      <p>미확인 {(data.items ?? []).filter((i) => i.review.status === "unreviewed").length}건 · 확인 완료 {(data.items ?? []).filter((i) => i.review.status === "reviewed").length}건 · 추가 검토 필요 {(data.items ?? []).filter((i) => i.review.status === "follow_up").length}건</p>
      <div className={`${ui.field} ${s.filter}`}><label htmlFor="review-filter">검토 상태 필터</label>
        <select id="review-filter" value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="all">전체 공시</option><option value="unreviewed">미확인</option><option value="follow_up">추가 검토 필요</option><option value="reviewed">확인 완료</option>
        </select>
      </div>
      {(data.items ?? []).filter((item) => filter === "all" || item.review.status === filter).map((item) => <ReviewRow key={item.rcept_no} item={item} runId={run.run_id} mayReview={can("review:disclosure")} />)}
      {!data.items?.length && <p>이 수집 결과에 검토할 공시가 없습니다.</p>}
    </section>
  );
}
