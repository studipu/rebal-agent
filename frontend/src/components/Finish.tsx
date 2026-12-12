/* 작업이 끝났을 때 진행 상자 아래에 보여 줄 안내와 버튼 (문서 상세로 가는 길) */
import { Link } from "react-router-dom";
import type { Step } from "../api/types";
import { cx } from "../lib/ui";
import ui from "./ui.module.css";

export function FinishLinks({ kind, runId, status, steps }: { kind: string; runId: string; status: string; steps: Record<string, Step> }) {
  const to = `/runs/${encodeURIComponent(runId)}`;
  const sec = cx(ui.btn, ui.secondary);
  if (status === "draft") return <span className={ui.muted}>브리핑 초안이 완성됐습니다. 아래에서 내용을 확인해 주세요.</span>;
  if (status === "pending_review")
    return (
      <>
        <Link className={ui.btn} to={to}>{kind === "disclosure" ? "브리핑 검토하기" : "주문 검토하기"}</Link>
        <span className={ui.muted}>결재 대기로 올라갔습니다.</span>
      </>
    );
  if (status === "refused")
    return kind === "rebalancing" ? (
      <>
        <Link className={sec} to={to}>차단 사유 보기</Link>
        <span className={ui.muted}>한도·검증 실패는 화면에서 우회할 수 없습니다. 목표 비중이나 설정을 확인하세요.</span>
      </>
    ) : (
      <>
        <Link className={sec} to={to}>문서 보기</Link>
        <span className={ui.muted}>작업이 멈췄습니다. 사유는 위 단계에 적혀 있습니다.</span>
      </>
    );
  if (status === "failed")
    return (
      <>
        <Link className={sec} to={to}>문서 보기</Link>
        <span className={ui.muted}>작업이 실패했습니다. 다시 시도해도 계속되면 서버 기록을 확인하세요.</span>
      </>
    );
  // 새 공시가 없으면 브리핑을 만들지 않고 끝난다
  if (kind === "disclosure" && (steps.fetch?.result as { n_new?: number } | null)?.n_new === 0)
    return <span className={ui.muted}>새 공시가 없어 브리핑을 만들지 않았습니다.</span>;
  return <Link className={sec} to={to}>문서 보기</Link>;
}
