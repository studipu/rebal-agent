import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { post } from "../api/client";
import type { RunDetail } from "../api/types";
import { useAuth } from "../auth/context";
import { ReviewGapNote } from "./DisclosureReview";
import ui from "./ui.module.css";

export function SubmitBriefing({ run }: { run: RunDetail }) {
  const { user, can, canRun } = useAuth();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (run.status !== "draft") return null;
  const owned = user && ([run.approval?.requested_by_id, run.approval?.on_behalf_of_id].includes(user.id)
    || (run.approval?.requested_by?.role === "scheduler" && !run.approval?.on_behalf_of_id));
  async function submit() {
    setBusy(true);
    setError("");
    try {
      await post(`/runs/${encodeURIComponent(run.run_id)}/submit-review`, {});
      await qc.invalidateQueries({ queryKey: ["run", run.run_id] });
      await qc.invalidateQueries({ queryKey: ["runs"] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <details className={ui.block}>
      <summary>공식 배포용 결재 요청 (선택)</summary>
      <p>내부 검토에는 결재가 필요하지 않습니다. 공식 배포가 필요할 때만 요청하세요.</p>
      {owned && canRun("disclosure") ? (<>
        <ReviewGapNote items={run.disclosure?.items} when="결재를 요청할 수는 있지만, 먼저 위에서 공시별 검토를 기록하는 것을 권합니다." />
        {can("decide") && <p className={ui.permNote}>결재를 요청한 사람은 이 결재를 할 수 없습니다 (4-eyes 원칙). 다른 승인자가 결재합니다.</p>}
        <button type="button" className={ui.btn} disabled={busy} aria-busy={busy} onClick={() => void submit()}>
          {busy ? "제출 중…" : "공식 배포 결재 요청"}
        </button>
      </>) : <p className={ui.muted}>브리핑을 요청한 작성자만 제출할 수 있습니다.</p>}
      {error && <p role="alert" className={ui.badText}>{error}</p>}
    </details>
  );
}
