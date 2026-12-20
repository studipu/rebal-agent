/* 공시 원문과 요약: 저장해 둔 DART 원문을 앱 안에서 읽고, 요약 문장의 근거를 누르면 원문의 그 자리로 간다.
   서버가 준 글자만 그린다. 원문의 HTML 을 그대로 넣지 않으므로 원문에 든 스크립트·서식은 실행되지 않는다.
   자리(ref): 글 조각은 b3, 표의 칸은 b5.r2.c1. 서버가 "그 자리의 start~end 글자가 인용 구절과 같다"를 확인해 보낸다. */
import { useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { useInfiniteQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { DisclosureContext, DisclosureDocument, DisclosureSummary, DocumentBlock, SummaryEvidence } from "../api/types";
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
const NO_SUMMARY: Record<string, string> = {
  periodic: "정기보고서(사업·반기·분기보고서)는 요약하지 않습니다. 아래 원문을 확인하세요.",
  too_long: "문서가 길어 요약하지 않았습니다. 아래 원문을 확인하세요.",
  failed: "근거를 원문에서 확인할 수 있는 요약을 만들지 못했습니다. 아래 원문을 확인하세요.",
  none: "아직 요약이 없습니다. 다음 수집 때 만듭니다 (Claude API 를 쓸 수 있을 때).",
};
const domId = (ref: string) => `ref-${ref}`;

/** 글자에 인용 구절을 칠한다. 지금 고른 근거가 아니면 글자 그대로. */
function Text({ at, text, picked }: { at: string; text: string; picked: SummaryEvidence | null }) {
  if (picked?.ref !== at) return <>{text}</>;
  return <>{text.slice(0, picked.start)}<mark className={s.mark}>{text.slice(picked.start, picked.end)}</mark>{text.slice(picked.end)}</>;
}

function Block({ b, picked }: { b: DocumentBlock; picked: SummaryEvidence | null }) {
  const at = { id: domId(b.id), tabIndex: -1 };
  if (b.type === "img") return <p className={s.img}>[그림은 DART 원문에서 확인하세요]</p>;
  if (b.type === "h") return <h3 {...at} className={s.h}><Text at={b.id} text={b.text ?? ""} picked={picked} /></h3>;
  if (b.type === "p") return <p {...at} className={s.p}><Text at={b.id} text={b.text ?? ""} picked={picked} /></p>;
  return (
    <div className={s.tableWrap}>
      <table className={s.table}>
        <tbody>
          {b.rows?.map((r, i) => (
            <tr key={i} className={picked?.ref.startsWith(`${b.id}.r${i}.`) ? s.pickedRow : undefined}>
              {r.map((c, j) => {
                const Cell = c.h ? "th" : "td";
                const ref = `${b.id}.r${i}.c${j}`;
                const on = picked?.ref === ref;
                return (
                  <Cell key={j} colSpan={c.cs} rowSpan={c.rs} {...(on ? { id: domId(ref), tabIndex: -1 } : {})}>
                    <Text at={ref} text={c.t} picked={picked} />
                  </Cell>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SummaryBox({ summary, picked, onPick }: { summary: DisclosureSummary; picked: SummaryEvidence | null; onPick: (e: SummaryEvidence) => void }) {
  return (
    <>
      <ol className={s.sentences}>
        {summary.sentences.map((x, i) => (
          <li key={i}>
            <p className={s.sentence}>{x.text}</p>
            <ul className={s.evidence} aria-label="근거 원문">
              {x.evidence.map((e, j) => (
                <li key={j}>
                  <button type="button" className={s.quote} aria-pressed={picked === e} onClick={() => onPick(e)}>
                    {e.labels.length > 0 && <span className={s.labels}>{e.labels.join(" › ")}</span>}
                    <span className={s.quoteText}>“{e.quote}”</span>
                    <span className={ui.srOnly}> 원문에서 보기</span>
                  </button>
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ol>
      <p className={s.caveat}>
        AI({summary.model ?? "Claude"})가 쓴 요약입니다. 인용 구절이 원문에 있는지와 숫자는 코드가 확인했지만, 해석이 맞는지는 근거를 눌러 원문에서 확인하세요.
        {summary.n_dropped > 0 && ` 근거를 확인하지 못한 문장 ${summary.n_dropped}개는 뺐습니다.`}
      </p>
    </>
  );
}

/** 정정 관계: 원래 공시에는 "나중에 정정됨", 정정 공시에는 고친 원래 공시. 원래 공시는 원문의 최초제출일로 서버가 찾는다. */
const won = (s: string) => Number(s).toLocaleString("ko-KR");

/** 이 공시의 맥락: 코드가 정한 종류(정정·후속·연속 보고·정기·새 사건), 찾아본 범위, 앞선 관련 공시, 정정 전후 값. */
function ContextBox({ c, fund }: { c: DisclosureContext; fund: string | null }) {
  const to = (no: string) => `/disclosures/${no}${fund ? `?fund=${encodeURIComponent(fund)}` : ""}`;
  const diff = c.correction_diff;
  return (
    <section aria-labelledby="h-ctx" className={s.docWrap}>
      <h2 className={ui.section} id="h-ctx">이 공시의 맥락</h2>
      <div className={s.ctx}>
        <p className={s.ctxKind}><strong>{c.label}</strong></p>
        <p className={ui.muted}>
          {c.history_since
            ? `이 회사 공시를 ${c.history_since}부터 받아 두고 찾아봤습니다 (${c.history_days.toLocaleString("ko-KR")}일).`
            : "이 회사의 앞선 공시를 받아 두지 않았습니다."}
          {" "}코드가 제목·제출인·날짜 단서로 정한 분류입니다.
        </p>
        {c.prior.length > 0 && (
          <ul className={s.prior} aria-label="앞선 관련 공시">
            {c.prior.map((p) => (
              <li key={p.rcept_no}>
                <span className={s.relation}>{p.relation}</span> <Link to={to(p.rcept_no)}>{p.rcept_dt} {p.title}</Link>
              </li>
            ))}
          </ul>
        )}
        {diff && (
          <>
            {diff.reason && <p>정정사유: {diff.reason}</p>}
            <div className={s.tableWrap}>
              <table className={s.table} aria-label="정정 전후 값">
                <thead><tr><th>항목</th><th>정정 전</th><th>정정 후</th><th>변화 (코드 계산)</th></tr></thead>
                <tbody>
                  {diff.items.map((it, i) => (
                    <tr key={i}>
                      <th scope="row">{it.item}</th>
                      <td>{it.before}</td>
                      <td>{it.after}</td>
                      <td>{it.change ? `${Number(it.change.delta) > 0 ? "+" : ""}${won(it.change.delta)}${it.change.unit}${it.change.pct ? ` (${Number(it.change.pct) > 0 ? "+" : ""}${it.change.pct}%)` : ""}` : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </section>
  );
}

function CorrectionNote({ d, fund }: { d: DisclosureDocument["disclosure"]; fund: string | null }) {
  const to = (no: string) => `/disclosures/${no}${fund ? `?fund=${encodeURIComponent(fund)}` : ""}`;
  const by = d.corrected_by ?? [];
  const latest = by[0];
  if (latest) {
    return (
      <div className={cx(ui.notice, ui.caution, s.correction)} role="note">
        <strong>이 공시는 나중에 정정되었습니다</strong>
        <p>
          아래 원문과 요약은 정정 전 내용입니다. 최근 정정 공시: <Link to={to(latest.rcept_no)}>{latest.rcept_dt} {latest.title}</Link>
          {by.length > 1 && ` (정정 ${by.length}번)`}
        </p>
      </div>
    );
  }
  const c = d.correction_of;
  if (!c) return null;
  return (
    <div className={cx(ui.notice, s.correction)} role="note">
      <strong>정정 공시입니다</strong>
      <p>
        {c.original ? (
          <>원래 공시: <Link to={to(c.original.rcept_no)}>{c.original.rcept_dt} {c.original.title}</Link></>
        ) : c.first_filed ? (
          `원래 공시는 ${c.first_filed}에 낸 공시입니다. ${c.n_candidates > 1 ? "같은 날 같은 제목의 공시가 여러 건이라 하나로 정하지 않았습니다." : "저장된 기간 밖이라 연결하지 않았습니다."}`
        ) : "원문에서 원래 공시의 제출일을 찾지 못했습니다."}
      </p>
    </div>
  );
}

export function DisclosureDetail() {
  const { rceptNo = "" } = useParams();
  const [params] = useSearchParams();
  // 고른 근거. 같은 근거를 다시 눌러도 그 자리로 다시 가게 누른 횟수를 함께 둔다
  const [pick, setPick] = useState<{ evidence: SummaryEvidence; n: number } | null>(null);
  const q = useInfiniteQuery({
    queryKey: ["disclosure", rceptNo],
    queryFn: ({ pageParam }) => api<DisclosureDocument>(`/disclosures/${encodeURIComponent(rceptNo)}?offset=${pageParam}`),
    initialPageParam: 0,
    getNextPageParam: (last) => last.next_offset ?? undefined,
  });
  const blocks = q.data?.pages.flatMap((p) => p.blocks) ?? [];
  const { hasNextPage, isFetching, isFetchNextPageError, fetchNextPage } = q;
  const loaded = blocks.length;

  // 한 번 옮긴 뒤에는 다시 옮기지 않는다 (목록을 새로 받아도 읽던 자리가 튀지 않게).
  const handled = useRef<typeof pick>(null);
  // 고른 근거가 아직 받지 않은 뒷부분에 있으면 거기까지 이어 받은 뒤 그 자리로 옮긴다
  useEffect(() => {
    if (!pick || handled.current === pick) return;
    const el = document.getElementById(domId(pick.evidence.ref));
    if (el) {
      handled.current = pick;
      el.scrollIntoView({ block: "center" });
      el.focus({ preventScroll: true });
    } else if (hasNextPage && !isFetching && !isFetchNextPageError) {
      void fetchNextPage();
    }
  }, [pick, loaded, hasNextPage, isFetching, isFetchNextPageError, fetchNextPage]);

  if (q.isPending) return <Loading />;
  const first = q.data?.pages[0];
  if (!first) return <PageError error={q.error} onRetry={() => void q.refetch()} />;

  const { disclosure: d, document: doc, summary } = first;
  const picked = pick?.evidence ?? null;
  const fund = params.get("fund");
  const back = new URLSearchParams({ ...(fund ? { fund } : {}), ...(first.stock_code ? { stock: first.stock_code } : {}) });
  const [title, text] = MISSING[d.document_status ?? "none"] ?? MISSING.none!;
  const toSummary = () => {
    setPick(null);
    const h = document.getElementById("h-sum");
    h?.scrollIntoView({ block: "center" });
    h?.focus({ preventScroll: true });
  };
  return (
    <>
      <Link className={ui.back} to={`/disclosures?${back}`}>← {d.corp_name} 공시 목록</Link>
      <h1 className={ui.pageTitle}>{d.title}</h1>
      <p className={cx(ui.muted, s.meta)}>
        {d.corp_name} · 접수일 {d.rcept_dt} · {IMPORTANCE[d.importance]} · {d.category_name}
        {d.corrected && " · 정정 공시"} · 접수번호 {d.rcept_no}
      </p>
      <p><a className={cx(ui.btn, ui.secondary)} href={d.url} target="_blank" rel="noopener noreferrer">DART 원문 보기<span className={ui.srOnly}> (새 창)</span></a></p>
      <CorrectionNote d={d} fund={fund} />
      {first.context && <ContextBox c={first.context} fund={fund} />}
      {doc ? (
        <>
          <section aria-labelledby="h-sum" className={s.docWrap}>
            <h2 className={ui.section} id="h-sum" tabIndex={-1}>요약</h2>
            {summary ? (
              <SummaryBox summary={summary} picked={picked} onPick={(evidence) => setPick((p) => ({ evidence, n: (p?.n ?? 0) + 1 }))} />
            ) : (
              <p className={ui.muted}>{NO_SUMMARY[d.summary_status ?? "none"] ?? NO_SUMMARY.none}</p>
            )}
          </section>
          <section aria-labelledby="h-doc" className={s.docWrap}>
            <h2 className={ui.section} id="h-doc">저장된 원문</h2>
            <p className={ui.sectionNote}>
              {time(doc.fetched_at)}에 DART 에서 받아 저장한 글자 그대로입니다 ({doc.n_chars.toLocaleString("ko-KR")}자). 글꼴·색·그림은 빠져 있습니다.
            </p>
            <article className={s.doc}>{blocks.map((b) => <Block key={b.id} b={b} picked={picked} />)}</article>
            {isFetchNextPageError && <p className={ui.err} role="alert">이어서 불러오지 못했습니다. 다시 눌러 주세요.</p>}
            {hasNextPage && (
              <button type="button" className={cx(ui.btn, ui.secondary, s.more)} disabled={q.isFetchingNextPage}
                aria-busy={q.isFetchingNextPage} onClick={() => void fetchNextPage()}>
                원문 이어서 보기 ({loaded.toLocaleString("ko-KR")} / {doc.n_blocks.toLocaleString("ko-KR")} 조각)
              </button>
            )}
          </section>
          {picked && (
            <button type="button" className={cx(ui.btn, s.toSummary)} onClick={toSummary}>요약으로 돌아가기</button>
          )}
        </>
      ) : (
        <div className={cx(ui.notice, ui.caution)} role="note"><strong>{title}</strong><p>{text}</p></div>
      )}
    </>
  );
}
