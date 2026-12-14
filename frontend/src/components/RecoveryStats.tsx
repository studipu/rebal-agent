/* 복구 지표 (설계 15-2): 최근 30일 실행을 결과·원인별로 센 기준선. 숫자는 서버가 센 그대로 보여 준다. */
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { RecoveryStats as Stats } from "../api/types";
import { Loading, PageError } from "./common";
import ui from "./ui.module.css";
import st from "./RecoveryStats.module.css";

const OUTCOME: [string, string][] = [
  ["ok", "정상 완료"], ["info", "완료 · 참고(새 공시 없음, 정해진 문장)"], ["fallback", "완료 · 일부 대체 처리"],
  ["retry_wait", "다시 시도 대기"], ["in_progress", "진행 중"], ["failed", "실패"], ["refused", "멈춤(규칙·권한)"],
];
const CAUSE: Record<string, string> = {
  external_temporary: "외부 서비스 일시 장애", external_auth: "외부 서비스 인증 문제", input: "입력 값 문제",
  business_rule: "업무 규칙에 따른 거절", permission: "권한·계정 문제", worker_restart: "작업 처리기 중단", internal: "처리 중 오류",
};

export function RecoveryStats() {
  const q = useQuery({ queryKey: ["recovery-stats"], queryFn: () => api<Stats>("/recovery-stats") });
  if (q.isPending) return <Loading />;
  if (q.isError) return <PageError error={q.error} onRetry={() => void q.refetch()} />;
  const s = q.data;
  const causes = Object.entries(s.causes);
  return (
    <section className={`${ui.block} ${st.stats}`} aria-labelledby="h-recovery">
      <h2 className={ui.section} id="h-recovery">복구 지표</h2>
      <p className={ui.muted}>{s.since} ~ {s.until}에 만든 실행 {s.n_runs}건 기준입니다. 개선 효과를 말하기 전의 기준선입니다.</p>
      <div className={ui.tableWrap}><table>
        <caption>실행 결과</caption>
        <tbody>
          {OUTCOME.filter(([k]) => s.outcomes[k]).map(([k, label]) => <tr key={k}><th scope="row">{label}</th><td>{s.outcomes[k]}건</td></tr>)}
        </tbody>
      </table></div>
      {causes.length > 0 && <div className={ui.tableWrap}><table>
        <caption>멈추거나 실패한 원인</caption>
        <tbody>{causes.map(([k, n]) => <tr key={k}><th scope="row">{CAUSE[k] ?? k}</th><td>{n}건</td></tr>)}</tbody>
      </table></div>}
      <div className={ui.tableWrap}><table>
        <caption>복구</caption>
        <tbody>
          <tr><th scope="row">자동 재시도한 실행</th><td>{s.auto_retry.runs}건 (문서까지 감 {s.auto_retry.recovered}건, 시도 소진 {s.auto_retry.exhausted}건)</td></tr>
          <tr><th scope="row">사람이 다시 실행</th><td>{s.reruns.count}건 (문서까지 감 {s.reruns.succeeded}건)</td></tr>
          <tr><th scope="row">복구 소요 시간</th><td>{s.reruns.recovery_minutes_median == null ? "아직 잴 수 있는 사례 없음" : `중앙값 ${s.reruns.recovery_minutes_median}분, 최대 ${s.reruns.recovery_minutes_max}분 (${s.reruns.recovered_chains}건)`}</td></tr>
        </tbody>
      </table></div>
      {s.not_measured.map((t) => <p key={t} className={ui.muted}>측정하지 않음: {t}</p>)}
    </section>
  );
}
