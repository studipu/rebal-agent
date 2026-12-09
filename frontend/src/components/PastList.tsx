/* 공시·리밸런싱 화면 아래의 "지난 문서" 목록 (종류별 최근 20건). 작업이 끝나면 Runner 가 새로 받게 한다. */
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { RunPage } from "../api/types";
import { LedgerRow, Loading } from "./common";
import ui from "./ui.module.css";

export function PastList({ kind, title, empty }: { kind: string; title: string; empty: string }) {
  const q = useQuery({
    queryKey: ["runs", { kind, limit: 20 }],
    queryFn: () => api<RunPage>(`/runs?kind=${encodeURIComponent(kind)}&limit=20`),
  });
  return (
    <section className={ui.block} aria-labelledby="h-past">
      <h2 className={ui.section} id="h-past">{title}</h2>
      {q.isPending ? (
        <Loading />
      ) : q.isError ? (
        <p className={ui.badText}>목록을 불러오지 못했습니다: {(q.error as Error).message}</p>
      ) : (
        <div className={ui.ledger}>
          {q.data.items.length ? q.data.items.map((r) => <LedgerRow key={r.run_id} r={r} />) : <div className={ui.ledgerEmpty}><p>{empty}</p></div>}
        </div>
      )}
    </section>
  );
}
