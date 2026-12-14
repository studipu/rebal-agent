/* 실패·다시 시도 대기·일부 대체 처리 안내 (설계 15-2 1단계, 읽기 전용).
   문장은 서버(rebal.jobs.diagnosis)가 기록을 읽어 만든다. 화면은 그대로 보여 줄 뿐 판단하지 않는다.
   재실행 버튼은 아직 없다 — 단계별 부작용과 재실행 조건을 정한 뒤(2단계) 붙인다. */
import type { Recovery } from "../api/types";
import { time } from "../lib/format";
import { cx } from "../lib/ui";
import ui from "./ui.module.css";

export function RecoveryNote({ rec }: { rec: Recovery | null | undefined }) {
  if (!rec) return null;
  const soft = rec.state === "retry_wait" || rec.state === "fallback";
  return (
    <section className={cx(ui.banner, soft && ui.bannerNote)} aria-label="실행 결과 안내">
      <strong>{rec.title}{rec.cause_label ? ` · ${rec.cause_label}` : ""}</strong>
      <p>{rec.message}</p>
      {rec.state === "retry_wait" && rec.next_retry_at && (
        <p>다음 시도: {time(rec.next_retry_at)} 이후 ({rec.attempts}/{rec.max_attempts}번째 시도 후)</p>
      )}
      <p><b>영향</b> {rec.impact}</p>
      <p><b>할 일</b> {rec.action}</p>
    </section>
  );
}
