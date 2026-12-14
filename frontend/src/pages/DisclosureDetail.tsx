/* 공시 원문: 저장해 둔 DART 원문을 앱 안에서 읽는다 (펀드 보유 종목 공시).
   서버가 준 글자만 그린다. 원문의 HTML 을 그대로 넣지 않으므로 원문에 든 스크립트·서식은 실행되지 않는다.
   조각마다 id(b0, b1 …)가 있어 주소 끝 #b12 로 그 위치를 가리킬 수 있다 (요약의 근거 표시에 쓸 자리). */
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useInfiniteQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { DisclosureDocument, DocumentBlock } from "../api/types";
import { Loading, PageError } from "../components/common";
import { IMPORTANCE, time } from "../lib/format";
import { cx } from "../lib/ui";
import ui from "../components/ui.module.css";
import s from "./DisclosureDetail.module.css";

const MISSING: Record<string, [string, string]> = {
  unavailable: ["DART 에 원문 파일이 없는 공시입니다", "DART 가 이 공시의 원문 파일을 주지 않습니다. 위의 DART 원문 보기로 확인하세요."],
  failed: ["원문을 읽지 못했습니다", "받은 원문을 해석하지 못했습니다. 위의 DART 원문 보기로 확인하세요."],
  none: ["아직 저장된 원문이 없습니다", "원문은 펀드 보유 종목의 공시만, 매일 07:30·18:30 수집 때 함께 저장합니다. 지금은 DART 원문 보기로 확인하세요."],
};

function Block({ b }: { b: DocumentBlock }) {
  if (b.type === "h") return <h3 id={b.id} className={s.h}>{b.text}</h3>;
  if (b.type === "p") return <p id={b.id} className={s.p}>{b.text}</p>;
  if (b.type === "img") return <p id={b.id} className={s.img}>[그림은 DART 원문에서 확인하세요]</p>;
  return (
    <div id={b.id} className={s.tableWrap}>
      <table className={s.table}>
        <tbody>
          {b.rows?.map((r, i) => (
            <tr key={i}>
              {r.map((c, j) => {
                const Cell = c.h ? "th" : "td";
                return <Cell key={j} colSpan={c.cs} rowSpan={c.rs}>{c.t}</Cell>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function DisclosureDetail() {
  const { rceptNo = "" } = useParams();
  const [params] = useSearchParams();
  const q = useInfiniteQuery({
    queryKey: ["disclosure", rceptNo],
    queryFn: ({ pageParam }) => api<DisclosureDocument>(`/disclosures/${encodeURIComponent(rceptNo)}?offset=${pageParam}`),
    initialPageParam: 0,
    getNextPageParam: (last) => last.next_offset ?? undefined,
  });
  if (q.isPending) return <Loading />;
  const first = q.data?.pages[0];
  if (!q.data || !first) return <PageError error={q.error} onRetry={() => void q.refetch()} />;

  const { disclosure: d, document: doc } = first;
  const blocks = q.data.pages.flatMap((p) => p.blocks);
  const back = new URLSearchParams({ ...(params.get("fund") ? { fund: params.get("fund")! } : {}), ...(first.stock_code ? { stock: first.stock_code } : {}) });
  const [title, text] = MISSING[d.document_status ?? "none"] ?? MISSING.none!;
  return (
    <>
      <Link className={ui.back} to={`/disclosures?${back}`}>← {d.corp_name} 공시 목록</Link>
      <h1 className={ui.pageTitle}>{d.title}</h1>
      <p className={cx(ui.muted, s.meta)}>
        {d.corp_name} · 접수일 {d.rcept_dt} · {IMPORTANCE[d.importance]} · {d.category_name}
        {d.corrected && " · 정정 공시"} · 접수번호 {d.rcept_no}
      </p>
      <p><a className={cx(ui.btn, ui.secondary)} href={d.url} target="_blank" rel="noopener noreferrer">DART 원문 보기<span className={ui.srOnly}> (새 창)</span></a></p>
      {doc ? (
        <section aria-labelledby="h-doc" className={s.docWrap}>
          <h2 className={ui.section} id="h-doc">저장된 원문</h2>
          <p className={ui.sectionNote}>
            {time(doc.fetched_at)}에 DART 에서 받아 저장한 글자 그대로입니다 ({doc.n_chars.toLocaleString("ko-KR")}자). 글꼴·색·그림은 빠져 있습니다.
          </p>
          <article className={s.doc}>{blocks.map((b) => <Block key={b.id} b={b} />)}</article>
          {q.isFetchNextPageError && <p className={ui.err} role="alert">이어서 불러오지 못했습니다. 다시 눌러 주세요.</p>}
          {q.hasNextPage && (
            <button type="button" className={cx(ui.btn, ui.secondary, s.more)} disabled={q.isFetchingNextPage}
              aria-busy={q.isFetchingNextPage} onClick={() => void q.fetchNextPage()}>
              원문 이어서 보기 ({blocks.length.toLocaleString("ko-KR")} / {doc.n_blocks.toLocaleString("ko-KR")} 조각)
            </button>
          )}
        </section>
      ) : (
        <div className={cx(ui.notice, ui.caution)} role="note"><strong>{title}</strong><p>{text}</p></div>
      )}
    </>
  );
}
