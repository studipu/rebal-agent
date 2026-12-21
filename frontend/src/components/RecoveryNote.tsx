/* 실패·다시 시도 대기·일부 대체 처리 안내 (설계 15-2).
   문장과 "다시 실행할 수 있나"는 서버(rebal.jobs.diagnosis)가 기록을 읽어 정한다. 화면은 그대로 보여 줄 뿐 판단하지 않는다.
   다시 실행 = 같은 입력으로 **새 실행**을 만든다. 이 실행의 기록은 바뀌지 않는다 (2단계). */
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { newKey, post } from "../api/client";
import type { Recovery, RunAccepted, RunDetail } from "../api/types";
import { useAuth } from "../auth/context";
import { time } from "../lib/format";
import { cx } from "../lib/ui";
import ui from "./ui.module.css";

type Run = Pick<RunDetail, "run_id" | "kind"> & Partial<Pick<RunDetail, "rerun">>;

const runLink = (id: string) => `/runs/${encodeURIComponent(id)}`;

function Rerun({ rec, run }: { rec: Recovery; run: Run }) {
  const { canRun } = useAuth();
  const qc = useQueryClient();
  const nav = useNavigate();
  // 화면을 연 동안 같은 키: 두 번 눌리거나 다시 전송돼도 서버는 새 실행을 하나만 만든다
  const [key] = useState(newKey);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  if (run.rerun)
    return <p>이미 다시 실행했습니다: <Link to={runLink(run.rerun)}>{run.rerun} 보기</Link></p>;
  if (!rec.rerunnable) return rec.rerun_note ? <p className={ui.muted}>{rec.rerun_note}</p> : null;
  if (!canRun(run.kind as "rebalancing" | "disclosure"))
    return <p className={ui.muted}>다시 실행은 실행 권한이 있는 사람이 할 수 있습니다.</p>;
  async function go() {
    setBusy(true);
    setErr("");
    try {
      const r = await post<RunAccepted>(`/runs/${encodeURIComponent(run.run_id)}/rerun`, {}, { "Idempotency-Key": key });
      void qc.invalidateQueries({ queryKey: ["runs"] });
      await qc.invalidateQueries({ queryKey: ["run", run.run_id] });
      nav(runLink(r.run_id));
    } catch (e) {
      setErr((e as Error).message);
      void qc.invalidateQueries({ queryKey: ["run", run.run_id] }); // 다른 사람이 먼저 다시 실행했으면 그 링크가 보이게
    } finally {
      setBusy(false);
    }
  }
  return (
    <div>
      <p>같은 입력으로 새 실행을 만듭니다. 이 실행의 기록은 그대로 남고, 새 실행은 누른 사람의 요청으로 기록됩니다.</p>
      <button type="button" className={cx(ui.btn, ui.secondary)} disabled={busy} aria-busy={busy} onClick={() => void go()}>
        {busy ? "요청 중…" : "다시 실행"}
      </button>
      {err && <p role="alert" className={ui.badText}>{err}</p>}
    </div>
  );
}

export function RecoveryNote({ rec, run }: { rec: Recovery | null | undefined; run?: Run }) {
  if (!rec) return null;
  const soft = rec.state === "retry_wait" || rec.state === "fallback";
  // info: 설정에 따른 정상 결과(새 공시 없음, 문장 생성 꺼짐) → 경고색이 아닌 회색 한 줄. 자세한 내용은 펼쳐서
  if (rec.state === "info")
    return (
      <section className={cx(ui.notice, ui.noticeBlock)} aria-label="실행 결과 안내">
        <details>
          <summary className={ui.noticeSummary}>{rec.title}{rec.cause_label ? ` · ${rec.cause_label}` : ""}</summary>
          <p>{rec.message}</p>
          <p><b>영향</b> {rec.impact}</p>
          <p><b>할 일</b> {rec.action}</p>
        </details>
      </section>
    );
  const box = cx(ui.banner, soft && ui.bannerNote);
  return (
    <section className={box} aria-label="실행 결과 안내">
      <strong>{rec.title}{rec.cause_label ? ` · ${rec.cause_label}` : ""}</strong>
      <p>{rec.message}</p>
      {rec.state === "retry_wait" && rec.next_retry_at && (
        <p>다음 시도: {time(rec.next_retry_at)} 이후 ({rec.attempts}/{rec.max_attempts}번째 시도 후)</p>
      )}
      <p><b>영향</b> {rec.impact}</p>
      <p><b>할 일</b> {rec.action}</p>
      {run && rec.state !== "fallback" && <Rerun rec={rec} run={run} />}
    </section>
  );
}
