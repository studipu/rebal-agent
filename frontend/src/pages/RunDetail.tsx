/* 문서 상세: 결재 대상 원문(브리핑, 또는 점검 결과·주문 내역·주문 메일) + 결재 패널 + 이 문서의 실행 기록.
   아직 만드는 중(대기·실행 중)이면 진행 상황(SSE)을 보여 주고, 끝나면 문서 화면으로 바뀐다. */
import { Link, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, V1 } from "../api/client";
import type { ComplianceOut, RunDetail as Detail, Step, ValidationOut } from "../api/types";
import { DisclosureReview } from "../components/DisclosureReview";
import { SubmitBriefing } from "../components/BriefingReview";
import { ApprovalPanel } from "../components/ApprovalPanel";
import { AuditTable } from "../components/AuditTable";
import { RecoveryNote } from "../components/RecoveryNote";
import { Loading, PageError, StateTag } from "../components/common";
import { cx } from "../lib/ui";
import { RunProgressView, RunSteps, useRunEvents } from "../components/RunProgress";
import { Briefing } from "../lib/Briefing";
import { OrderEmail } from "../lib/OrderEmail";
import { ACTIVE, detailText, isBlocked, pct, stepsFromDetail, won } from "../lib/format";
import ui from "../components/ui.module.css";
import rp from "../components/RunProgress.module.css";
import s from "./RunDetail.module.css";

const DOWNLOADS = ["order_sheet.xlsx", "order_email.eml", "briefing.md", "compliance_report.csv"];

const titleOf = (d: Detail) => {
  const meta = (d.run.meta ?? {}) as { fund_id?: string };
  return d.kind === "disclosure" ? `${d.disclosure?.fund?.name ?? "관심 종목"} 공시 브리핑` : `${meta.fund_id ?? ""} 리밸런싱 주문`;
};

export function RunDetail() {
  const { runId = "" } = useParams();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["run", runId], queryFn: () => api<Detail>(`/runs/${encodeURIComponent(runId)}`) });
  const refresh = async () => {
    await qc.invalidateQueries({ queryKey: ["run", runId] });
    void qc.invalidateQueries({ queryKey: ["runs"] });
  };

  if (q.isPending) return <Loading />;
  if (q.isError) return <PageError error={q.error} onRetry={() => void q.refetch()} />;
  const d = q.data;
  if (ACTIVE.has(d.status)) return <RunLive key={runId} d={d} onDone={refresh} />;

  // 내려받을 파일: 서버가 준 주소(url)가 우리 v1 주소일 때만 그대로 쓰고, 아니면 이름으로 주소를 만든다
  const urlOf = (name: string, url?: string | null) =>
    typeof url === "string" && url.startsWith(`${V1}/`) ? url : `${V1}/runs/${encodeURIComponent(runId)}/artifacts/${encodeURIComponent(name)}`;
  const downloads = d.artifacts.filter((a) => DOWNLOADS.includes(a.name));
  // 문장 출처: 공시 브리핑은 Claude·템플릿 건수(n_llm), 주문 메일은 source 하나
  const dm = d.draft_meta;
  const src = dm
    ? dm.n_llm != null
      ? dm.n_llm
        ? `Claude ${dm.n_llm}건, 템플릿 ${dm.n_template ?? 0}건`
        : "템플릿 (Claude 사용 불가)"
      : dm.source === "llm"
        ? "Claude"
        : "템플릿 (Claude 사용 불가)"
    : null;
  const showSteps = d.status === "failed" || (isBlocked(d.status) && d.kind === "disclosure");

  return (
    <>
      <Link className={ui.back} to="/inbox">결재함으로</Link>
      <div className={s.docHead}>
        <div>
          <h1 className={ui.pageTitle}>{titleOf(d)} <span className={ui.keep}>{d.run.asof}</span></h1>
          <dl className={s.meta}>
            <div><dt>상태</dt><dd><StateTag status={isBlocked(d.status) ? d.status : d.approval?.status || d.status} /></dd></div>
            <div><dt>run</dt><dd>{runId}</dd></div>
            {d.rerun_of && <div><dt>다시 실행</dt><dd><Link to={`/runs/${encodeURIComponent(d.rerun_of)}`}>원 실행 {d.rerun_of}</Link></dd></div>}
            {src && <div><dt>문장 출처</dt><dd>{src}</dd></div>}
            <div><dt>코드 버전</dt><dd>{(d.run.code_version ?? "").slice(0, 7)}</dd></div>
          </dl>
        </div>
        {downloads.length > 0 && (
          <div className={s.downloads} aria-label="파일 내려받기">
            {downloads.map((a) => (
              <a key={a.name} href={urlOf(a.name, a.url)} download>{a.name}</a>
            ))}
          </div>
        )}
      </div>
      <RecoveryNote rec={d.recovery} run={d} />
      <div className={d.kind === "disclosure" && d.status === "draft" ? s.docCol : s.desk}>
        <DocView d={d} />
        {(d.kind !== "disclosure" || (d.approval && d.approval.status !== "draft")) && <ApprovalPanel run={d} onChanged={refresh} />}
      </div>
      {showSteps && <StaticSteps d={d} />}
      <section className={ui.block}>
        <h2 className={ui.section}>이 문서의 실행 기록</h2>
        <AuditTable records={d.audit} />
      </section>
    </>
  );
}

/* 아직 만드는 중인 문서: 단계 진행을 실시간으로. 끝나면 문서 정보를 새로 받아 문서 화면으로 바뀐다.
   서버가 아직 "진행 중"이라고 하면 자동으로 다시 그리지 않는다 (같은 화면을 끝없이 다시 여는 일 방지) */
function RunLive({ d, onDone }: { d: Detail; onDone: () => Promise<void> }) {
  const progress = useRunEvents(d.run_id, d.kind, (status) => {
    if (!ACTIVE.has(status)) void onDone();
  });
  return (
    <>
      <Link className={ui.back} to="/inbox">결재함으로</Link>
      <h1 className={ui.pageTitle}>{titleOf(d)} <span className={ui.keep}>{d.run.asof}</span></h1>
      <p className={ui.lede}>서버의 작업 워커가 이 문서를 만들고 있습니다. 끝나면 이 화면이 결재할 수 있는 문서로 바뀝니다.</p>
      <section className={rp.runner} aria-labelledby="h-run">
        <h2 className={ui.section} id="h-run">진행 상황</h2>
        <RunProgressView kind={d.kind} progress={progress} />
        {progress.finished && ACTIVE.has(progress.runStatus) && (
          <div className={rp.end}>
            <button type="button" className={cx(ui.btn, ui.secondary)} onClick={() => void onDone()}>새로 고침</button>
          </div>
        )}
      </section>
    </>
  );
}

// 끝난 작업의 단계 기록 (실패·멈춤일 때 어느 단계에서 왜 멈췄는지)
function StaticSteps({ d }: { d: Detail }) {
  const steps: Record<string, Step> = stepsFromDetail(d.kind, d.steps);
  if (!d.steps.length) return null;
  return (
    <section className={ui.block}>
      <h2 className={ui.section}>실행 단계</h2>
      <div className={rp.runner}>
        <RunSteps kind={d.kind} steps={steps} finished />
        {d.job?.attempts ? (
          <p className={s.jobNote}>
            시도 {d.job.attempts}회{d.job.error ? ` · 마지막 오류: ${d.job.error}` : ""}
          </p>
        ) : null}
      </div>
    </section>
  );
}

/* 점검 전체 결과 한마디. 서버의 passed 를 그대로 쓰고, 통과했어도 경고가 있으면 함께 적는다 */
function Verdict({ res }: { res: ComplianceOut | ValidationOut | null | undefined }) {
  if (!res) return <span className={ui.muted}>아직 점검하지 않음</span>;
  if (!res.passed) return <span className={s.bad}>통과하지 못함</span>;
  const warned = (res.results ?? []).filter((r) => !r.passed && r.severity === "warn").map((r) => r.rule);
  return warned.length ? <span className={s.warn}>통과 · 경고 {warned.join(", ")}</span> : <span className={s.ok}>통과</span>;
}

/* 점검 상세: 서버가 준 값을 그대로, 사람이 읽는 말로 */
function ChecksList({ res, labelOk = "통과" }: { res: ComplianceOut | ValidationOut | null | undefined; labelOk?: string }) {
  if (!res) return <p className={ui.muted}>아직 점검하지 않았습니다.</p>;
  return (
    <ul className={s.checks}>
      {(res.results ?? []).map((r, i) => {
        const cls = r.passed ? s.ok : r.severity === "warn" ? s.warn : s.bad;
        const word = r.passed ? labelOk : r.severity === "warn" ? "경고" : "위반";
        return (
          <li key={i}>
            <span className={s.rule}>{r.rule}</span>
            <span>{r.desc}</span>
            <span className={cls}>{word}</span>
            {!r.passed && r.details?.length ? <span className={s.detail}>{r.details.map(detailText).join(" / ")}</span> : null}
          </li>
        );
      })}
    </ul>
  );
}

function DocView({ d }: { d: Detail }) {
  const doc = d.document;
  if (d.kind === "disclosure") {
    if (doc?.kind !== "briefing")
      return (
        <div className={s.sheet}>
          <DisclosureReview run={d} />
          <p className={ui.muted}>
            {["failed", "refused"].includes(d.status)
              ? "이 작업은 브리핑을 만들지 못하고 끝났습니다. 아래 실행 단계에서 사유를 확인하세요."
              : "아직 브리핑 초안이 없습니다. 공시 브리핑 화면에서 다시 만들어 주세요."}
          </p>
        </div>
      );
    const analysis = d.disclosure?.analysis;
    return (
      <article className={s.sheet}>
        {analysis?.meta?.rules_changed_since_fetch && (
          <div className={cx(ui.banner, ui.bannerNote)}>
            <strong>수집 후 분류 규칙이 바뀌었습니다.</strong>이 문서는 바뀐 규칙으로 다시 분석한 결과입니다.
          </div>
        )}
        <DisclosureReview run={d} />
        <p className={s.sheetLabel}>내부 검토용 브리핑 · briefing.md</p>
        {/* 원문은 정해진 형식만 React 요소로 바꿔 보여 준다 (HTML 로 해석하지 않음) */}
        <Briefing text={doc.text} />
        <SubmitBriefing run={d} />
      </article>
    );
  }
  const rb = d.rebalancing;
  // 주문 칸은 CSV 값이라 문자열로 온다. won()·pct() 가 표시할 때만 숫자로 읽는다 (계산하지 않음)
  const orders = rb?.orders ?? [];
  return (
    <div className={s.docCol}>
      {/* 서버의 실행 결과 안내(RecoveryNote)가 있으면 그쪽이 사유·할 일을 모두 말하므로 겹쳐 띄우지 않는다 */}
      {isBlocked(d.status) && !d.recovery && (
        <div className={ui.banner}>
          <strong>한도 점검 또는 검증을 통과하지 못해 주문지를 만들지 않았습니다.</strong>
          아래 점검 결과에서 사유를 확인하세요. 화면에서는 우회할 수 없습니다.
        </div>
      )}
      {/* 승인자가 먼저 볼 것: 점검 결과 → 비중 변화 → 보낼 메일 원문 */}
      <section aria-labelledby="h-checks">
        <h2 className={ui.section} id="h-checks">점검 결과</h2>
        <div className={ui.box}>
          <div className={s.checkHead}>
            <h3>한도 점검</h3>
            <Verdict res={rb?.compliance} />
          </div>
          {rb?.compliance && <ChecksList res={rb.compliance} />}
          {rb?.validation ? (
            // 통과했으면 접어 두고, 통과하지 못했으면 사유가 바로 보이게 펼친다
            <details className={s.more} open={!rb.validation.passed}>
              <summary className={s.checkHead}>
                <h3>독립 재계산 검증</h3>
                <Verdict res={rb.validation} />
              </summary>
              <ChecksList res={rb.validation} />
            </details>
          ) : (
            <div className={cx(s.checkHead, s.more)}>
              <h3>독립 재계산 검증</h3>
              <Verdict res={null} />
            </div>
          )}
        </div>
      </section>
      <section>
        <h2 className={ui.section}>주문 내역</h2>
        {orders.length ? (
          <div className={cx(ui.tableWrap, s.orders)}>
            <table>
              <thead>
                <tr>
                  <th>구분</th><th>종목</th><th className={ui.num}>비중 전</th><th className={ui.num}>비중 후</th><th className={ui.num}>목표</th>
                  <th className={ui.num}>수량</th><th className={ui.num}>기준가</th><th className={ui.num}>예상금액(원)</th>
                </tr>
              </thead>
              <tbody>
                {orders.map((o, i) => (
                  <tr key={i}>
                    <td className={o.side === "SELL" ? s.sell : s.buy}>
                      {o.side === "SELL" ? "매도" : "매수"}
                      {o.scaled === "True" && <span className={ui.muted}> (축소)</span>}
                    </td>
                    <td className={s.stock}>{o.name} <span className={ui.muted}>{o.ticker}</span></td>
                    <td className={ui.num}>{pct(o.weight_before)}</td>
                    <td className={cx(ui.num, s.after)}>{pct(o.weight_after)}</td>
                    <td className={ui.num}>{pct(o.target_weight)}</td>
                    <td className={ui.num}>{won(o.quantity)}</td>
                    <td className={ui.num}>{won(o.ref_price)}</td>
                    <td className={ui.num}>{won(o.est_amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className={ui.muted}>주문이 없습니다.</p>
        )}
      </section>
      {doc?.kind === "order_email" && (
        <article className={s.sheet}>
          <p className={s.sheetLabel}>결재 대상 원문 · 증권사 주문 메일 (order_email.eml)</p>
          <h2 className={s.mailSubject}>{doc.title}</h2>
          {/* 저장된 본문의 표만 표시 형식으로 변환. 다운로드 원문은 그대로 유지한다. */}
          <OrderEmail text={doc.text} />
        </article>
      )}
    </div>
  );
}
