/* 공시·리밸런싱 화면의 "만들기" 진행 상자. 상태는 hooks/useRunner.ts 가 갖고, 이 파일은 그리기만 한다. */
import type { useRunEvents } from "./RunProgress";
import { RunProgressView, RunSteps } from "./RunProgress";
import { FinishLinks } from "./Finish";
import type { RunEnd } from "../hooks/useRunner";
import ui from "./ui.module.css";
import s from "./RunProgress.module.css";

export function RunnerBody({
  kind, runId, reqError, progress, end,
}: {
  kind: string;
  runId: string | null;
  reqError: string;
  progress: ReturnType<typeof useRunEvents>;
  end: RunEnd | null;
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
