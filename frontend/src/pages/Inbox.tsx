/* 결재함: 서버가 준 can_decide 로 "내가 결재할 문서"와 "다른 사람이 결재할 문서"를 나눈다.
   목록은 50건씩. 다음 묶음은 서버가 준 next_cursor 로 "더 보기"를 눌러 받는다. */
import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";
import { useInfiniteQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { RunPage } from "../api/types";
import { useAuth } from "../auth/context";
import { LedgerRow, Loading, PageError } from "../components/common";
import { cx, mineToDecide } from "../lib/ui";
import { useToast } from "../components/toast";
import { ACTIVE } from "../lib/format";
import ui from "../components/ui.module.css";

const PAGE = 50;

export function Inbox() {
  const { user, canRun } = useAuth();
  const toast = useToast();
  const q = useInfiniteQuery({
    queryKey: ["runs", "inbox"],
    queryFn: ({ pageParam }) =>
      api<RunPage>(`/runs?limit=${PAGE}${pageParam ? `&cursor=${encodeURIComponent(pageParam)}` : ""}`),
    initialPageParam: "" as string,
    getNextPageParam: (last) => last.next_cursor || undefined,
  });
  const moreRef = useRef<HTMLButtonElement>(null);
  const recentRef = useRef<HTMLHeadingElement>(null);
  const loadedMore = useRef(false);

  // "더 보기"로 다음 묶음을 받은 뒤: 버튼이 남아 있으면 버튼에, 마지막 묶음이면 제목에 포커스 (키보드 사용자가 이어서 쓰게)
  const pages = q.data?.pages.length ?? 0;
  useEffect(() => {
    if (!loadedMore.current) return;
    loadedMore.current = false;
    (moreRef.current ?? recentRef.current)?.focus();
  }, [pages]);
  useEffect(() => {
    if (q.isFetchNextPageError) toast(`더 불러오지 못했습니다: ${(q.error as Error).message}`);
  }, [q.isFetchNextPageError, q.error, toast]);

  if (q.isPending) return <Loading />;
  if (q.isError && !q.data) return <PageError error={q.error} onRetry={() => void q.refetch()} />;

  const items = q.data.pages.flatMap((p) => p.items);
  const pending = items.filter((r) => r.status === "pending_review");
  const mine = pending.filter(mineToDecide);
  const others = pending.filter((r) => !mineToDecide(r));
  const active = items.filter((r) => ACTIVE.has(r.status));
  const rest = items.filter((r) => r.status !== "pending_review" && !ACTIVE.has(r.status));
  // 빈 결재함의 "만들기" 바로가기는 실행 권한이 있는 업무만. 없으면 안내 한 줄 (실제로 막는 것은 서버)
  const sc = cx(ui.btn, ui.secondary);
  const shortcuts = [
    canRun("disclosure") && <Link key="d" className={sc} to="/disclosure">오늘 공시 브리핑 만들기</Link>,
    canRun("rebalancing") && <Link key="r" className={sc} to="/rebalancing">리밸런싱 주문 만들기</Link>,
  ].filter(Boolean);

  return (
    <>
      <h1 className={ui.pageTitle}>{mine.length ? `결재할 문서 ${mine.length}건` : "내가 결재할 문서가 없습니다"}</h1>
      <p className={ui.lede}>
        에이전트나 작성자가 만든 초안입니다. 원문을 확인하고 승인하거나 반려하세요. 승인한 문서만 보관함(outbox)으로 내보낼 수 있습니다.
      </p>
      <section className={ui.block} aria-labelledby="h-pending">
        <h2 className={ui.section} id="h-pending">내가 결재할 문서</h2>
        <div className={ui.ledger}>
          {mine.length ? (
            mine.map((r) => <LedgerRow key={r.run_id} r={r} />)
          ) : pending.length ? (
            <div className={ui.ledgerEmpty}><p>지금 내가 결재할 수 있는 초안은 없습니다.</p></div>
          ) : (
            <div className={ui.ledgerEmpty}>
              <p>대기 중인 초안이 없습니다.</p>
              {shortcuts.length ? shortcuts : (
                <p className={ui.permNote}>{user?.role_label || "현재"} 역할은 초안을 만들 실행 권한이 없습니다 (열람 전용).</p>
              )}
            </div>
          )}
        </div>
      </section>
      {others.length > 0 && (
        <section className={ui.block} aria-labelledby="h-others">
          <h2 className={ui.section} id="h-others">다른 사람이 결재할 문서</h2>
          <p className={ui.sectionNote}>결재 대기 중이지만 내가 결재할 수 없는 문서입니다. 이유는 각 줄에 적혀 있습니다.</p>
          <div className={ui.ledger}>{others.map((r) => <LedgerRow key={r.run_id} r={r} />)}</div>
        </section>
      )}
      {active.length > 0 && (
        <section className={ui.block} aria-labelledby="h-active">
          <h2 className={ui.section} id="h-active">만드는 중</h2>
          <p className={ui.sectionNote}>서버의 작업 워커가 단계를 차례로 처리하고 있습니다. 끝나면 결재 대기로 올라옵니다. 문서를 열면 진행 상황을 볼 수 있습니다.</p>
          <div className={ui.ledger}>{active.map((r) => <LedgerRow key={r.run_id} r={r} />)}</div>
        </section>
      )}
      <section className={ui.block} aria-labelledby="h-recent">
        <h2 className={ui.section} id="h-recent" tabIndex={-1} ref={recentRef}>최근 처리</h2>
        <div className={ui.ledger}>
          {rest.length ? rest.map((r) => <LedgerRow key={r.run_id} r={r} />) : <div className={ui.ledgerEmpty}><p>아직 처리한 문서가 없습니다.</p></div>}
        </div>
        {q.hasNextPage && (
          <div className={ui.moreRow}>
            <button
              ref={moreRef}
              type="button"
              className={sc}
              disabled={q.isFetchingNextPage}
              aria-busy={q.isFetchingNextPage}
              onClick={() => {
                loadedMore.current = true;
                void q.fetchNextPage();
              }}
            >
              더 보기
            </button>
            <span className={ui.muted}>지금 {items.length}건 표시</span>
          </div>
        )}
      </section>
    </>
  );
}
