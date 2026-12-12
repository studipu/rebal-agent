/* 실행 기록 표: 누가(에이전트·스크립트·예약 실행·사람) 어떤 도구를 언제 실행했는지. 서버 값을 글자로만 넣는다. */
import { Link } from "react-router-dom";
import type { AuditRecord } from "../api/types";
import { ACTOR, time } from "../lib/format";
import { cx } from "../lib/ui";
import ui from "./ui.module.css";
import s from "./AuditTable.module.css";

function resultText(res: Record<string, unknown>): string {
  if (res.refused) return `거절: ${String(res.reason ?? "")}`;
  return Object.entries(res)
    .filter(([k]) => k !== "run_id" && k !== "path")
    .map(([k, v]) => `${k} ${Array.isArray(v) ? v.join(",") || "-" : typeof v === "object" && v !== null ? JSON.stringify(v) : String(v)}`)
    .join(", ");
}

export function AuditTable({ records }: { records: AuditRecord[] | undefined }) {
  if (!records?.length) return <p className={ui.muted}>기록이 없습니다.</p>;
  return (
    <div className={ui.tableWrap}>
      <table>
        <thead>
          <tr><th>시각</th><th>누가</th><th>무엇을</th><th>대상</th><th>결과</th></tr>
        </thead>
        <tbody>
          {records.map((r, i) => {
            const res = (r.result ?? {}) as Record<string, unknown>;
            const bad = Boolean(res.refused) || res.passed === false;
            const rid = (r.inputs as Record<string, unknown> | undefined)?.run_id ?? res.run_id;
            const actor = ACTOR[r.actor] ?? r.actor;
            return (
              <tr key={i}>
                <td>{time(r.ts)}</td>
                <td className={cx(s.actor, r.actor.startsWith("human") && s.human)}>
                  {actor}
                  {/* 실제 계정 이름. "에이전트"처럼 종류와 이름이 같으면 한 번만 쓴다 */}
                  {r.user && r.user !== actor && <span className={s.user}>{r.user}</span>}
                </td>
                <td>{r.tool}</td>
                <td>{typeof rid === "string" && rid ? <Link to={`/runs/${encodeURIComponent(rid)}`}>{rid}</Link> : null}</td>
                <td className={cx(s.res, bad && s.bad)}>{resultText(res).slice(0, 160)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
