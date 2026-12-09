/* 공시·리밸런싱 화면의 "만들기" 진행 상자.
   실행 요청(POST /runs)은 한 번만 보내고, 받은 run_id 의 진행 소식(SSE)으로 단계를 갱신한다.
   Idempotency-Key 는 버튼을 누를 때마다 새로 만든다 (같은 클릭이 두 번 전송돼도 서버가 한 번만 실행). */
import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { newKey, post } from "../api/client";
import type { RunAccepted, RunRequest } from "../api/types";
import { RunProgressView, RunSteps, useRunEvents } from "./RunProgress";
import { FinishLinks } from "./Finish";
import ui from "./ui.module.css";
import s from "./RunProgress.module.css";

export function useRunner(kind: "rebalancing" | "disclosure") {
  const qc = useQueryClient();
  const [runId, setRunId] = useState<string | null>(null);
  const [reqError, setReqError] = useState("");
  const [busy, setBusy] = useState(false);
  const [end, setEnd] = useState<{ status: string; steps: Parameters<typeof FinishLinks>[0]["steps"] } | null>(null);
  const progress = useRunEvents(runId, kind, (status, steps) => {
    setEnd({ status, steps });
    setBusy(false);
    // 끝나면 목록(결재함·지난 문서)과 배지를 새로 받는다
    void qc.invalidateQueries({ queryKey: ["runs"] });
  });

  async function start(body: RunRequest) {
    setBusy(true);
    setReqError("");
    setEnd(null);
    setRunId(null);
    try {
      const r = await post<RunAccepted>("/runs", body, { "Idempotency-Key": newKey() });
      setRunId(r.run_id);
      void qc.invalidateQueries({ queryKey: ["runs"] });
    } catch (e) {
      // 요청 자체가 거절됨 (권한 없음·입력 오류 등): 서버가 준 사유를 그대로
      setReqError((e as Error).message);
      setBusy(false);
    }
  }
  return { runId, busy, start, view: <RunnerBody kind={kind} runId={runId} reqError={reqError} progress={progress} end={end} /> };
}

function RunnerBody({
  kind, runId, reqError, progress, end,
}: {
  kind: string;
  runId: string | null;
  reqError: string;
  progress: ReturnType<typeof useRunEvents>;
  end: { status: string; steps: Parameters<typeof FinishLinks>[0]["steps"] } | null;
}) {
  return (
    <>
      {reqError ? (
        <p className={s.status}><span className={ui.badText} role="alert">요청하지 못했습니다: {reqError}</span></p>
      ) : runId ? (
        <RunProgressView kind={kind} progress={progress} />
      ) : (
        <RunSteps kind={kind} steps={{}} />
      )}
      {runId && end && (
        <div className={s.end}>
          <FinishLinks kind={kind} runId={runId} status={end.status} steps={end.steps} />
        </div>
      )}
    </>
  );
}
