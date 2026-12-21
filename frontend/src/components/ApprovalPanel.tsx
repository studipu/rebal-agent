/* 결재 패널: 결재란(작성 / 승인 도장) + 결재할 수 없는 이유 + 승인·반려 + 보관함으로 내보내기 + 결재 기록.
   결재할 수 있는지는 서버가 알려 준다(can_decide). 화면은 그에 맞춰 버튼을 보이거나 사유를 안내할 뿐이고,
   진짜로 막는 것은 서버다: 버튼을 억지로 눌러도 서버가 403(권한)·409(4-eyes)로 거절한다. */
import { useRef, useState } from "react";
import { post } from "../api/client";
import type { DecisionOut, ExportOut, RunDetail } from "../api/types";
import { useAuth } from "../auth/context";
import { EVENT, isBlocked, time } from "../lib/format";
import { cx, noPermText } from "../lib/ui";
import { ReviewGapNote } from "./DisclosureReview";
import { useToast } from "./toast";
import ui from "./ui.module.css";
import s from "./ApprovalPanel.module.css";

type Run = Pick<RunDetail, "run_id" | "kind" | "status" | "approval" | "can_decide" | "created_by"> & Partial<Pick<RunDetail, "disclosure">>;

/* 결재란 "작성" 칸에 쓸 이름. 에이전트(서비스 계정)가 사람의 토큰으로 만든 초안이면 "에이전트 (요청: 시킨 사람)" */
function drafterName(run: Run): string | null {
  const a = run.approval;
  const who = run.created_by ?? a?.requested_by;
  if (!who) return null;
  if (who.is_service && a?.on_behalf_of) return `${who.name} (요청: ${a.on_behalf_of.name})`;
  return who.name;
}

function Kyuljae({ run, stampNow }: { run: Run; stampNow: boolean }) {
  const a = run.approval;
  const drafter = drafterName(run);
  const draftAt = a?.history.find((h) => h.event === "draft_created")?.at;
  const nameInSeal = !!a?.reviewer && [...a.reviewer].length <= 3;
  let cell;
  if (!a)
    cell = (
      <div className={cx(s.cell, s.wait)}>
        <span className={s.waitText}>{isBlocked(run.status) || run.status === "failed" ? "결재 불가" : "초안 없음"}</span>
      </div>
    );
  else if (a.status === "approved")
    cell = (
      <div className={s.cell}>
        {/* 인주 도장: 이 화면에서 단 하나의 강조 */}
        <span className={cx(s.seal, stampNow && s.stamp)} role="img" aria-label={`${a.reviewer ?? ""} 승인`}>
          {nameInSeal ? (
            <span>
              {a.reviewer}
              <small>승인</small>
            </span>
          ) : (
            <span>승인</span>
          )}
        </span>
        {/* 도장에 들어가지 않는 긴 이름은 아래에 (화면 읽기 프로그램은 도장의 이름표로 이미 읽음) */}
        {!nameInSeal && <span className={s.name} aria-hidden="true">{a.reviewer}</span>}
        <span className={s.when}>{time(a.decided_at)}</span>
      </div>
    );
  else if (a.status === "rejected")
    cell = (
      <div className={cx(s.cell, s.rejected)}>
        <span className={s.name}>{a.reviewer}</span>
        <span className={s.when}>{time(a.decided_at)}</span>
      </div>
    );
  else if (a.status === "invalidated")
    cell = (
      <div className={cx(s.cell, s.invalidated)}>
        <span className={s.waitText}>파일이 바뀌어 다시 만들어야 합니다</span>
      </div>
    );
  else
    cell = (
      <div className={cx(s.cell, s.wait)}>
        <span className={s.waitText}>{a.status === "draft" ? "초안 · 제출 전" : "검토 대기"}</span>
      </div>
    );
  return (
    <div className={s.kyuljae} role="group" aria-label="결재란">
      <div>
        <div className={s.head}>작성</div>
        <div className={s.cell}>
          {drafter ? <span className={s.name}>{drafter}</span> : <span className={s.waitText}>기록 없음</span>}
          <span className={s.when}>{time(draftAt)}</span>
        </div>
      </div>
      <div>
        <div className={s.head}>승인</div>
        {cell}
      </div>
    </div>
  );
}

export function ApprovalPanel({ run, onChanged }: { run: Run; onChanged: () => Promise<unknown> | void }) {
  const { user, can } = useAuth();
  const toast = useToast();
  const [comment, setComment] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState<"" | "approve" | "reject" | "export">("");
  const [stampNow, setStampNow] = useState(false);
  const cmRef = useRef<HTMLTextAreaElement>(null);

  const a = run.approval;
  const pending = a?.status === "pending_review";
  const approved = a?.status === "approved";
  const exported = approved && a.history.some((h) => h.event === "exported");
  const cd = run.can_decide;
  const mayDecide = pending && cd?.allowed === true;

  async function decide(decision: "approve" | "reject") {
    setErr("");
    const c = comment.trim();
    if (decision === "reject" && !c) {
      setErr("반려 사유를 의견에 적어 주세요. 작성자가 무엇을 고칠지 알 수 있어야 합니다.");
      cmRef.current?.focus();
      return;
    }
    setBusy(decision);
    try {
      // 누가 결재했는지는 보내지 않는다. 서버가 로그인 세션으로 정한다.
      await post<DecisionOut>(`/runs/${encodeURIComponent(run.run_id)}/approval`, { decision, comment: c });
      toast(
        decision === "approve"
          ? "승인했습니다."
          : run.kind === "disclosure"
            ? "반려했습니다. 이 브리핑의 공시는 다음 수집 때 다시 올라옵니다."
            : "반려했습니다.",
      );
      setStampNow(decision === "approve");  // 방금 승인했으면 도장을 찍는 움직임
      setComment("");
      await onChanged();
    } catch (ex) {
      // 403(권한 없음)·409(4-eyes, 이미 결정됨)의 사유를 그대로 보여 준다
      setErr((ex as Error).message);
    } finally {
      setBusy("");
    }
  }

  async function doExport() {
    setBusy("export");
    try {
      // 내보내지 못하면 서버가 409 problem 으로 답한다 → 아래 catch 에서 서버 문장을 보여 준다
      const r = await post<ExportOut>(`/runs/${encodeURIComponent(run.run_id)}/export`);
      toast(r.exported ? "보관함(outbox)으로 내보냈습니다." : "내보내지 못했습니다.");
      await onChanged();
    } catch (e) {
      toast((e as Error).message);
    } finally {
      setBusy("");
    }
  }

  return (
    <aside className={s.panel} aria-label="결재">
      <section className={ui.box}>
        <Kyuljae run={run} stampNow={stampNow} />
        {pending && !mayDecide && (
          <div className={ui.notice} role="note">
            <strong>이 문서는 결재할 수 없습니다</strong>
            <p>{cd?.reason || "결재 권한을 확인하지 못했습니다. 페이지를 새로 고쳐 주세요."}</p>
          </div>
        )}
        {/* 주의(warning): 결재를 막지는 않지만 확인이 필요한 경우. 서버 문장 그대로 */}
        {pending && cd?.warning && (
          <div className={cx(ui.notice, ui.caution)} role="note">
            <strong>결재 전에 확인하세요</strong>
            <p>{cd.warning}</p>
          </div>
        )}
        {mayDecide && run.kind === "disclosure" && (
          <ReviewGapNote items={run.disclosure?.items} when="결재는 할 수 있지만, 작성자의 검토가 끝났는지 확인하세요." />
        )}
        {mayDecide && (
          <form className={s.decide} onSubmit={(e) => e.preventDefault()}>
            {/* 결재자는 입력받지 않는다. 서버가 로그인한 사람으로 기록한다 */}
            <p className={s.decider}>
              결재자 <b>{user?.name}</b> <span className={ui.muted}>({user?.role_label || user?.role})</span>
            </p>
            <div className={ui.field}>
              <label htmlFor="cm">의견</label>
              <textarea id="cm" ref={cmRef} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="반려할 때는 사유를 적어 주세요" />
            </div>
            {err && <p className={ui.err} role="alert">{err}</p>}
            <div className={s.actions}>
              <button type="button" className={cx(ui.btn, ui.approve)} disabled={!!busy} aria-busy={busy === "approve"} onClick={() => void decide("approve")}>
                승인
              </button>
              <button type="button" className={cx(ui.btn, ui.secondary)} disabled={!!busy} aria-busy={busy === "reject"} onClick={() => void decide("reject")}>
                반려
              </button>
            </div>
            <p className={s.help}>승인하면 지금 보이는 파일의 지문(sha256)이 고정됩니다. 이후 파일이 바뀌면 승인이 무효가 됩니다.</p>
          </form>
        )}
        {approved && (
          <div className={s.decide}>
            {exported ? (
              <p className={s.flat}>보관함(outbox)으로 내보냈습니다. 실제 발송은 하지 않습니다.</p>
            ) : !can("export") ? (
              // 내보내기 권한이 없으면 버튼 대신 이유 한 줄
              <p className={cx(ui.permNote, s.flat)}>{noPermText(user?.role_label, "export")}</p>
            ) : (
              <>
                <button type="button" className={ui.btn} disabled={!!busy} aria-busy={busy === "export"} onClick={() => void doExport()}>
                  보관함으로 내보내기
                </button>
                <p className={s.help}>outbox/ 폴더로 복사만 합니다. 메일 발송·배포는 하지 않습니다.</p>
              </>
            )}
          </div>
        )}
      </section>
      <section className={ui.box}>
        <h2>결재 기록</h2>
        {a ? (
          <>
            <ul className={s.history}>
              {a.history.map((h, i) => (
                <li key={i}>
                  <time>{time(h.at)}</time>
                  <span>
                    {EVENT[h.event] ?? h.event}
                    {h.by && ` · ${h.by}`}
                    {h.channel && ` (${h.channel === "web" ? "화면" : "터미널"})`}
                    {h.comment && (
                      <>
                        <br />
                        <span className={ui.muted}>{h.comment}</span>
                      </>
                    )}
                    {h.reason && (
                      <>
                        <br />
                        <span className={ui.muted}>{h.reason}</span>
                      </>
                    )}
                  </span>
                </li>
              ))}
            </ul>
            <details className={s.hashes}>
              <summary>검토 대상 파일 지문</summary>
              {Object.entries(a.files).map(([k, h]) => (
                <div key={k}>
                  <b>{a.file_names[k] ?? k}</b>
                  <br />
                  {h}
                </div>
              ))}
            </details>
          </>
        ) : (
          <p className={s.flat}>기록 없음</p>
        )}
      </section>
    </aside>
  );
}
