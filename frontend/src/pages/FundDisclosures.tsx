/* 펀드 공시: 펀드 보유 종목을 고르면 그 종목의 저장된 DART 공시를 최신순으로 보여 준다.
   공시는 서버가 매일(07:30·18:30) 시장 전체를 받아 DB 에 쌓아 둔다. 이 화면은 읽기만 한다.
   주소 ?fund=&stock= 로 고른 펀드·종목이 남아 새로 고치거나 링크로 보내도 같은 화면이 열린다. */
import { useRef, type KeyboardEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { CompanyInfo, DisclosureFund, IngestStatus, StockDisclosures } from "../api/types";
import { Loading, PageError } from "../components/common";
import { IMPORTANCE, pct, time } from "../lib/format";
import { cx } from "../lib/ui";
import ui from "../components/ui.module.css";
import s from "./FundDisclosures.module.css";

const INGEST: Record<string, string> = { ok: "완료", partial: "일부 완료", failed: "실패", running: "진행 중" };

function UpdateNote({ st }: { st: IngestStatus }) {
  const ok = st.last_success;
  if (!st.n_stored) {
    return (
      <div className={cx(ui.notice, ui.caution)} role="note">
        <strong>아직 저장된 공시가 없습니다</strong>
        <p>예약 실행이 매일 07:30·18:30에 공시를 받아 저장합니다. 지금 채우려면 터미널에서 uv run python -m rebal.cli ingest --days 7 을 실행하세요.</p>
      </div>
    );
  }
  const failed = st.last && st.last.status === "failed";
  const partial = st.last?.status === "partial" ? st.last.error : null;  // 예: 요약 중단(잔액 부족), 업종 조회 중단
  return (
    <>
      <p className={ui.muted}>
        저장된 공시 {st.n_stored.toLocaleString("ko-KR")}건 · 접수일 {st.stored_from} ~ {st.stored_to}
        {ok && <> · 마지막 업데이트 {time(ok.finished_at)} ({INGEST[ok.status]})</>}
      </p>
      {partial && (
        <div className={cx(ui.notice, ui.caution)} role="note">
          <strong>최근 수집에서 끝내지 못한 일이 있습니다</strong>
          <p>{partial}. 공시 목록은 저장됐고, 남은 일은 다음 수집 때 이어서 합니다.</p>
        </div>
      )}
      {failed && (
        <div className={cx(ui.notice, ui.caution)} role="note">
          <strong>최근 공시 수집이 실패했습니다</strong>
          <p>{time(st.last?.started_at)} 수집: {st.last?.error ?? "원인 기록 없음"}. 아래 목록은 마지막으로 성공한 수집까지의 공시입니다.</p>
        </div>
      )}
    </>
  );
}

function DisclosureList({ stockCode, name, fundId }: { stockCode: string; name: string; fundId: string }) {
  const q = useInfiniteQuery({
    queryKey: ["stock-disclosures", stockCode],
    queryFn: ({ pageParam }) =>
      api<StockDisclosures>(`/disclosures?stock_code=${stockCode}&limit=30${pageParam ? `&before=${pageParam}` : ""}`),
    initialPageParam: "",
    getNextPageParam: (last) => last.next_before ?? undefined,
  });
  if (q.isPending) return <Loading />;
  if (q.isError && !q.data) return <PageError error={q.error} onRetry={() => void q.refetch()} />;
  const items = q.data.pages.flatMap((p) => p.items);
  if (!items.length) return <div className={ui.ledgerEmpty}><p>저장된 기간에 {name} 공시가 없습니다.</p></div>;
  return (
    <>
      <ol className={s.list} aria-label={`${name} 공시, 최신순`}>
        {items.map((d) => (
          <li key={d.rcept_no} className={s.item}>
            <span className={s.date}>{d.rcept_dt}</span>
            <div className={s.body}>
              <Link className={s.title} to={`/disclosures/${d.rcept_no}?fund=${encodeURIComponent(fundId)}`}>{d.title}</Link>
              {d.summary_head && <p className={s.head}>{d.summary_head}</p>}
              <p className={s.meta}>
                <span className={cx(s.imp, d.importance === "high" && s.high)}>{IMPORTANCE[d.importance]}</span>
                {d.category_name}
                {d.corrected && <span className={s.tag}>정정</span>}
                {(d.corrected_by ?? []).length > 0 && <span className={s.tag}>나중에 정정됨</span>}
                {d.flr_nm && d.flr_nm !== d.corp_name && <> · 제출 {d.flr_nm}</>}
                {d.document_status !== "ok" && <span>저장된 원문 없음</span>}
                <a href={d.url} target="_blank" rel="noopener noreferrer">
                  DART 원문<span className={ui.srOnly}> {d.title} (새 창)</span>
                </a>
              </p>
            </div>
          </li>
        ))}
      </ol>
      {q.hasNextPage && (
        <button type="button" className={cx(ui.btn, ui.secondary, s.more)} disabled={q.isFetchingNextPage}
          aria-busy={q.isFetchingNextPage} onClick={() => void q.fetchNextPage()}>
          이전 공시 더 보기
        </button>
      )}
    </>
  );
}

export function FundDisclosures() {
  const [params, setParams] = useSearchParams();
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  const funds = useQuery({ queryKey: ["disclosure-funds"], queryFn: () => api<DisclosureFund[]>("/disclosure-funds") });
  const status = useQuery({ queryKey: ["disclosure-status"], queryFn: () => api<IngestStatus>("/disclosures/status") });
  const fund = funds.data?.find((f) => f.fund_id === params.get("fund")) ?? funds.data?.[0];
  const codes = fund?.positions.map((p) => p.stock_code).join(",") ?? "";
  const companies = useQuery({
    queryKey: ["disclosure-companies", codes],
    queryFn: () => api<Record<string, CompanyInfo>>(`/disclosures/companies?codes=${codes}`),
    enabled: !!codes,
  });

  if (funds.isPending || status.isPending) return <Loading />;
  if (funds.isError) return <PageError error={funds.error} onRetry={() => void funds.refetch()} />;
  if (status.isError) return <PageError error={status.error} onRetry={() => void status.refetch()} />;

  const positions = fund?.positions ?? [];
  const selected = positions.find((p) => p.stock_code === params.get("stock")) ?? positions[0];
  const pick = (next: Record<string, string>) => setParams({ ...Object.fromEntries(params), ...next }, { replace: true });

  // 탭 키보드 이동: 좌우(위아래) 화살표·Home·End (WAI-ARIA 탭 패턴)
  const onKey = (e: KeyboardEvent, i: number) => {
    const n = positions.length;
    const to = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: n - 1 }[e.key];
    if (to === undefined) return;
    e.preventDefault();
    const j = (to + n) % n;
    const next = positions[j];
    if (!next) return;
    pick({ stock: next.stock_code });
    tabs.current[j]?.focus();
  };

  return (
    <>
      <h1 className={ui.pageTitle}>펀드 공시</h1>
      <p className={ui.lede}>
        펀드 보유 종목을 고르면 그 종목의 DART 공시가 최신순으로 나옵니다. 제목을 누르면 저장해 둔 원문이 열리고, DART 사이트의 원문도 새 창으로 볼 수 있습니다.
        공시는 매일 07:30·18:30에 시장 전체를 받아 저장합니다.
      </p>
      <UpdateNote st={status.data} />
      {!fund ? (
        <p>등록된 공시 검토용 펀드가 없습니다. config/disclosure_funds.yaml 에 펀드를 추가하세요.</p>
      ) : (
        <>
          {funds.data.length > 1 && (
            <div className={cx(ui.formRow, s.fundRow)}>
              <div className={ui.field}>
                <label htmlFor="fund">펀드</label>
                <select id="fund" value={fund.fund_id} onChange={(e) => pick({ fund: e.target.value, stock: "" })}>
                  {funds.data.map((f) => <option key={f.fund_id} value={f.fund_id}>{f.name}</option>)}
                </select>
              </div>
            </div>
          )}
          <p className={cx(ui.muted, s.fundNote)}>
            {fund.name} · 보유 기준일 {fund.asof} · 가상 보유 수량·평가가격 (실제 종목코드, 공시는 실제 DART)
          </p>
          <div className={s.layout}>
            <div role="tablist" aria-label="보유 종목" aria-orientation="vertical" className={s.tabs}>
              {positions.map((p, i) => {
                const co = companies.data?.[p.stock_code];
                const on = p.stock_code === selected?.stock_code;
                return (
                  <button key={p.stock_code} ref={(el) => { tabs.current[i] = el; }} type="button" role="tab"
                    id={`tab-${p.stock_code}`} aria-controls="stock-panel" aria-selected={on} tabIndex={on ? 0 : -1}
                    className={s.tab} onClick={() => pick({ stock: p.stock_code })} onKeyDown={(e) => onKey(e, i)}>
                    <span className={s.tabName}>{p.name}</span>
                    <span className={s.tabMeta}>{p.stock_code} · 비중 {pct(p.weight, 1)}</span>
                    <span className={s.tabMeta}>{co ? [co.market, co.sector_name].filter(Boolean).join(" · ") || "업종 확인 중" : "업종 정보 없음"}</span>
                  </button>
                );
              })}
            </div>
            {selected && (
              <section id="stock-panel" role="tabpanel" aria-labelledby={`tab-${selected.stock_code}`} className={s.panel}>
                <h2 className={ui.section}>{selected.name} 공시</h2>
                <DisclosureList key={selected.stock_code} stockCode={selected.stock_code} name={selected.name} fundId={fund.fund_id} />
              </section>
            )}
          </div>
        </>
      )}
    </>
  );
}
