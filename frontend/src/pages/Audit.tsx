/* 실행 기록: 날짜를 고르면 그날의 기록을 보여 준다 (주소 ?date=YYYY-MM-DD 로 남아 새로 고쳐도 유지). */
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { Audit as AuditOut } from "../api/types";
import { AuditTable } from "../components/AuditTable";
import { RecoveryStats } from "../components/RecoveryStats";
import { Loading, PageError } from "../components/common";
import ui from "../components/ui.module.css";

export function Audit() {
  const [params, setParams] = useSearchParams();
  const day = params.get("date") ?? "";
  const q = useQuery({
    queryKey: ["audit", day],
    queryFn: () => api<AuditOut>(`/audit${day ? `?date=${encodeURIComponent(day)}` : ""}`),
  });
  return (
    <>
      <h1 className={ui.pageTitle}>실행 기록</h1>
      <p className={ui.lede}>
        누가 어떤 도구를 언제 실행했는지 모두 남습니다. 에이전트, 스크립트, 예약 실행, 사람(터미널·화면)이 구분되고, 로그인한 계정 이름이 함께 남습니다.
      </p>
      {q.isPending ? (
        <Loading />
      ) : q.isError ? (
        <PageError error={q.error} onRetry={() => void q.refetch()} />
      ) : (
        <>
          <div className={ui.formRow}>
            <div className={ui.field}>
              <label htmlFor="day">날짜</label>
              <select id="day" value={q.data.date ?? ""} onChange={(e) => setParams({ date: e.target.value })}>
                {q.data.days.map((x) => (
                  <option key={x} value={x}>{x}</option>
                ))}
              </select>
            </div>
          </div>
          <div className={ui.stack}>
            <AuditTable records={q.data.records} />
          </div>
          <RecoveryStats />
        </>
      )}
    </>
  );
}
