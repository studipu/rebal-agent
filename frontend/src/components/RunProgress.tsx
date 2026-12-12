/* 작업 진행 표시 (SSE).
   단계 순서는 서버(작업 워커)가 정한다. 화면은 "실행해 주세요"를 한 번 보내고, 진행 소식을
   EventSource(서버가 계속 보내 주는 소식 연결) 하나로 받아 단계 목록을 갱신한다.
   - 연결 직후 서버가 현재 상태를 한꺼번에 보낸다 → 중간에 열어도 지금까지의 진행이 보인다.
   - done 을 받으면 화면이 직접 닫는다 (안 닫으면 브라우저가 자동으로 다시 연결한다).
   - 화면을 떠나면(컴포넌트가 사라지면) 연결을 닫는다 → 연결이 쌓이지 않는다. 작업은 서버에서 계속된다.
   - 화면 읽기 프로그램 알림은 단계가 "끝날 때"만 (진행 중 잦은 알림은 시끄럽다). */
import { useCallback, useEffect, useRef, useState } from "react";
import { api, V1 } from "../api/client";
import type { RunDetail, Step } from "../api/types";
import {
  ACTIVE, RUNNING_TEXT, STATE, STEP_DEFS, STEP_VIEW, clock, refusedText, stepKey, stepLabel, stepSummary, type Kind,
} from "../lib/format";
import { StateTag } from "./common";
import { cx } from "../lib/ui";
import ui from "./ui.module.css";
import s from "./RunProgress.module.css";

export type Progress = {
  steps: Record<string, Step>;   // 화면 키 → 마지막으로 받은 단계 정보
  runStatus: string;
  finished: boolean;
  lost: boolean;                 // 연결이 완전히 끊김 (작업은 서버에서 계속)
  announce: string;              // 화면 읽기 프로그램에 알릴 한 줄
  retry: Record<string, string>; // 화면 키 → "다시 시도 예정" 문구
};

const empty = (): Progress => ({ steps: {}, runStatus: "queued", finished: false, lost: false, announce: "", retry: {} });

/** run 하나의 진행 소식을 구독한다. runId 가 null 이면 아무것도 하지 않는다.
    (훅을 컴포넌트와 같은 파일에 둔다: 시험 파일들이 이 경로에서 가져다 쓴다. 개발 중 빠른 새로 고침 경고만 끈다) */
// eslint-disable-next-line react-refresh/only-export-components
export function useRunEvents(
  runId: string | null,
  kind: string,
  onFinish?: (status: string, steps: Record<string, Step>) => void,
): Progress & { reconnect: () => void } {
  const [attempt, setAttempt] = useState(0);
  // 진행 상태는 어느 연결(run·재연결 횟수)의 것인지 표시해 둔다 → run 이 바뀌면 이전 run 의 진행은 버리고 빈 상태로 시작
  const key = `${runId ?? ""}#${attempt}`;
  const [state, setState] = useState<Progress & { key: string }>(() => ({ ...empty(), key }));
  const p: Progress = state.key === key ? state : empty();
  // setP: 이 연결(key)의 진행만 고친다 (예전 연결에서 늦게 온 소식이 섞이지 않게)
  const setP = useCallback(
    (fn: (old: Progress) => Progress) =>
      setState((cur) => ({ ...fn(cur.key === key ? cur : empty()), key })),
    [key],
  );
  // 끝났을 때 부를 함수는 최신 것을 쓴다 (그리기 중에는 바꾸지 않고 그린 뒤에 맞춘다)
  const finishRef = useRef(onFinish);
  useEffect(() => {
    finishRef.current = onFinish;
  }, [onFinish]);

  useEffect(() => {
    if (!runId) return;
    let alive = true;  // 이 연결이 아직 유효한가 (화면을 떠나면 false)
    const steps: Record<string, Step> = {};
    let runStatus = "queued";
    let finished = false;
    const es = new EventSource(`${V1}/runs/${encodeURIComponent(runId)}/events`);
    // 연결(또는 자동 재연결) 직후 현재 상태를 한꺼번에 받는 동안은 알림을 쉰다
    let quietUntil = Date.now() + 500;
    es.onopen = () => {
      quietUntil = Date.now() + 500;
    };
    const parse = (e: Event) => {
      try {
        return JSON.parse((e as MessageEvent<string>).data) as Record<string, unknown>;
      } catch {
        return null;
      }
    };
    const detail = () => api<RunDetail>(`/runs/${encodeURIComponent(runId)}`);

    es.addEventListener("step", (e) => {
      const st = parse(e) as Step | null;
      if (!alive || !st) return;
      const key = stepKey(kind, st.step);
      const prev = steps[key]?.status;
      steps[key] = st;
      const ended = ["done", "refused", "failed"].includes(st.status);
      const blocked = st.status === "done" && (st.result as { passed?: boolean } | null)?.passed === false;
      const word = st.status === "done" && !blocked ? "끝남" : st.status === "failed" ? "오류" : "멈춤";
      setP((old) => {
        const retry = { ...old.retry };
        if (st.status !== "failed") delete retry[key];
        return {
          ...old,
          steps: { ...steps },
          retry,
          announce: Date.now() > quietUntil && ended && prev !== st.status ? `${stepLabel(kind, key)}: ${word}` : old.announce,
        };
      });
      // 실패: 외부 호출 단계는 서버가 잠시 뒤 다시 시도한다 → 작업 정보(시도 횟수·다음 시각)로 "다시 시도 예정"
      if (st.status === "failed") {
        detail()
          .then((d) => {
            if (!alive || steps[key]?.status !== "failed") return;
            const job = d.job;
            if (ACTIVE.has(d.status) && job?.run_after) {
              const tries = `${job.attempts}/${job.max_attempts}번째 시도 후`;
              setP((old) => ({ ...old, retry: { ...old.retry, [key]: `다시 시도 예정 · ${tries}, ${clock(job.run_after)} 이후` } }));
            }
          })
          .catch(() => {});
      }
    });
    es.addEventListener("run", (e) => {
      const r = parse(e);
      if (!alive || typeof r?.status !== "string") return;
      runStatus = r.status;
      setP((old) => ({ ...old, runStatus }));
    });
    es.addEventListener("done", async (e) => {
      // finished: 이 연결에서 done 처리는 한 번만 (같은 소식이 두 번 와도 다시 묻지 않는다)
      if (!alive || finished) return;
      finished = true;
      const r = parse(e);
      if (typeof r?.status === "string") runStatus = r.status;
      es.close();
      /* 끝나면 상태와 상관없이 문서 정보를 한 번 다시 받아 단계 표시를 맞춘다.
         이유: 서버가 마지막 단계 소식(끝남)을 보내기 전에 done 을 보내는 경우가 있다 → 화면에 "실행 중"이 남는 것을 막는다.
         연결 하나당 한 번뿐이고(finished), 다시 연결해도 사람이 "다시 연결"을 눌렀을 때만이라 반복되지 않는다. */
      try {
        const d = await detail();
        if (!alive) return;
        for (const st of d.steps) steps[stepKey(kind, st.step)] = st;
        // done 에 최종 상태가 없었거나(진행 중으로 남음) 서버 기록이 더 정확하면 서버 상태로
        if (ACTIVE.has(runStatus) || !ACTIVE.has(d.status)) runStatus = d.status;
      } catch {
        /* 다시 받지 못하면 받은 소식 그대로 (401 이면 로그인 화면으로 간다) */
      }
      if (!alive) return;
      setP((old) => {
        // 최종 기록에서 실패가 아닌 단계는 "다시 시도 예정" 표시를 지운다
        const retry = Object.fromEntries(Object.entries(old.retry).filter(([k]) => steps[k]?.status === "failed"));
        return { ...old, steps: { ...steps }, retry, runStatus, finished: true, announce: `작업 끝: ${STATE[runStatus] ?? runStatus}` };
      });
      finishRef.current?.(runStatus, { ...steps });
    });
    // 잠깐 끊긴 것은 브라우저가 스스로 다시 연결한다. 완전히 닫혔으면 서버에 물어 이유를 확인한다(401 → 로그인 화면)
    es.onerror = () => {
      if (!alive || es.readyState !== EventSource.CLOSED || finished) return;
      detail()
        .then(() => alive && setP((old) => ({ ...old, lost: true })))
        .catch(() => alive && setP((old) => ({ ...old, lost: true })));
    };
    return () => {
      alive = false;
      es.close();
    };
  }, [runId, kind, setP]);

  return { ...p, reconnect: () => setAttempt((n) => n + 1) };
}

/** 단계 목록. 아직 소식이 없는 단계는 "아직"(idle) 으로 그린다. finished 면 실행 안 된 단계에 "실행하지 않음" */
export function RunSteps({
  kind, steps, retry = {}, finished = false,
}: { kind: string; steps: Record<string, Step>; retry?: Record<string, string>; finished?: boolean }) {
  const defs = STEP_DEFS[kind as Kind] ?? [];
  const known = defs.map(([k]) => k);
  // 화면이 모르는 새 단계도 서버 순서(seq)대로 끝에 붙인다
  const extra = Object.values(steps)
    .filter((st) => !known.includes(stepKey(kind, st.step)))
    .sort((a, b) => a.seq - b.seq)
    .map((st) => stepKey(kind, st.step));
  return (
    <ol className={s.steps}>
      {[...known, ...extra].map((key) => {
        const st = steps[key];
        const blocked = st?.status === "done" && (st.result as { passed?: boolean } | null)?.passed === false;
        let view = st ? (blocked ? "stopped" : STEP_VIEW[st.status] ?? "idle") : "idle";
        if (retry[key]) view = "retry";
        let out = "";
        if (st?.status === "running") out = RUNNING_TEXT[key] ?? "처리하고 있습니다";
        else if (st?.status === "done") out = blocked ? refusedText(key, st) : stepSummary(key, st.result);
        else if (st?.status === "refused") out = refusedText(key, st);
        else if (st?.status === "failed") out = `오류: ${st.error || "처리하지 못했습니다"}`;
        else if (st?.status === "skipped") out = "실행하지 않음 (앞 단계에서 멈춤)";
        else if (finished) out = "실행하지 않음";
        return (
          <li key={key} data-s={view}>
            <span>
              <span className={s.stepName}>{stepLabel(kind, key)}</span>
              <div className={s.stepOut}>
                {out}
                {retry[key] && (
                  <>
                    <br />
                    <span className={s.retryNote}>{retry[key]}</span>
                  </>
                )}
              </div>
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/** 진행 상황 상자 안의 상태 한 줄 + 단계 + 화면 읽기 알림 */
export function RunProgressView({ kind, progress }: { kind: string; progress: Progress & { reconnect: () => void } }) {
  const note: Record<string, string> = {
    queued: "작업 워커가 곧 시작합니다. 이 화면을 떠나도 작업은 서버에서 계속됩니다.",
    running: "서버가 단계를 차례로 처리하고 있습니다. 이 화면을 떠나도 작업은 계속됩니다.",
  };
  return (
    <>
      <p className={s.status}>
        {progress.lost ? (
          <>
            <span className={ui.muted}>진행 상황 연결이 끊겼습니다. 작업은 서버에서 계속됩니다.</span>
            <button type="button" className={cx(ui.btn, ui.secondary, ui.small)} onClick={progress.reconnect}>
              다시 연결
            </button>
          </>
        ) : (
          <>
            <StateTag status={progress.runStatus} />
            {note[progress.runStatus] && <span className={ui.muted}>{note[progress.runStatus]}</span>}
          </>
        )}
      </p>
      <RunSteps kind={kind} steps={progress.steps} retry={progress.retry} finished={progress.finished} />
      <p className={ui.srOnly} aria-live="polite" aria-atomic="true">
        {progress.announce}
      </p>
    </>
  );
}
