/* 공시 브리핑: DART 에서 관심 종목의 새 공시를 모아 브리핑 초안을 만든다. */
import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { Status, DisclosureFund } from "../api/types";
import { useAuth } from "../auth/context";
import { Loading, PageError } from "../components/common";
import { cx, noPermText } from "../lib/ui";
import { PastList } from "../components/PastList";
import { FundHoldings } from "../components/DisclosureReview";
import { BriefingReview } from "../components/BriefingReview";
import { RunnerBody } from "../components/Runner";
import { useRunner } from "../hooks/useRunner";
import ui from "../components/ui.module.css";
import rp from "../components/RunProgress.module.css";

// 한국 날짜(오늘)
const todayKST = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);

export function Disclosure() {
  const { user, canRun } = useAuth();
  const status = useQuery({ queryKey: ["status"], queryFn: () => api<Status>("/status") });
  const funds = useQuery({ queryKey: ["disclosure-funds"], queryFn: () => api<DisclosureFund[]>("/disclosure-funds") });
  const [scope, setScope] = useState("fund");
  const [selectedFund, setSelectedFund] = useState("");
  const runner = useRunner("disclosure");
  const [asof, setAsof] = useState(todayKST);
  const [lookback, setLookback] = useState("1");
  const mayRun = canRun("disclosure");

  const fund = funds.data?.find((f) => f.fund_id === selectedFund) ?? funds.data?.[0];

  if (status.isPending || funds.isPending) return <Loading />;
  if (status.isError) return <PageError error={status.error} onRetry={() => void status.refetch()} />;
  if (funds.isError) return <PageError error={funds.error} onRetry={() => void funds.refetch()} />;
  const hasKey = status.data.dart_key;

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void runner.start({ kind: "disclosure", asof, lookback_days: Number(lookback), defer_review: true, fund_id: scope === "fund" ? fund?.fund_id : undefined });
  };

  return (
    <>
      <h1 className={ui.pageTitle}>펀드별 공시 검토</h1>
      <p className={ui.lede}>
        펀드의 보유 종목 공시를 비중과 함께 확인하고, 확인 완료 또는 추가 검토 필요를 기록합니다. 내부 검토는 결재 없이 진행하며 공식 배포 시에만 결재를 요청합니다.
      </p>
      {!hasKey && (
        <div className={cx(ui.banner, ui.bannerNote)}>
          <strong>DART 키가 없습니다.</strong>
          opendart.fss.or.kr에서 무료로 받아 프로젝트의 .env 파일에 DART_API_KEY=로 넣은 뒤 서버를 다시 켜세요.
        </div>
      )}
      <div className={ui.formRow}>
        <div className={ui.field}><label htmlFor="disclosure-scope">검토 대상</label>
          <select id="disclosure-scope" value={scope} disabled={runner.busy} onChange={(e) => setScope(e.target.value)}>
            <option value="fund">펀드 보유 종목 (기본)</option><option value="watchlist">관심 종목 (보조)</option>
          </select>
        </div>
        {scope === "fund" && <div className={ui.field}><label htmlFor="disclosure-fund">펀드</label>
          <select id="disclosure-fund" value={fund?.fund_id ?? ""} disabled={runner.busy} onChange={(e) => setSelectedFund(e.target.value)}>
            {funds.data?.map((f) => <option key={f.fund_id} value={f.fund_id}>{f.name}</option>)}
          </select>
        </div>}
      </div>
      {scope === "fund" && (fund ? <FundHoldings fund={fund} asof={asof} /> : <p>등록된 공시 검토용 펀드가 없습니다. 관심 종목 모드를 사용하거나 펀드 설정을 추가하세요.</p>)}
      <p className={ui.muted}>{scope === "fund" ? "선택 기간의 보유 종목 공시 전체를 조회합니다. 다른 펀드나 이전 브리핑에서 확인했어도 제외하지 않습니다." : "설정된 관심 종목의 아직 브리핑하지 않은 공시를 조회합니다. 시장 전체 공시가 아닙니다."}</p>
      <section className={rp.runner} aria-labelledby="h-run">
        <h2 className={ui.section} id="h-run">브리핑 만들기</h2>
        <form className={ui.formRow} onSubmit={onSubmit}>
          <div className={ui.field}>
            <label htmlFor="d">기준일</label>
            <input type="date" id="d" value={asof} onChange={(e) => setAsof(e.target.value)} required />
          </div>
          <div className={ui.field}>
            <label htmlFor="lb">수집 범위</label>
            <select id="lb" value={lookback} onChange={(e) => setLookback(e.target.value)}>
              <option value="1">하루 전부터</option>
              <option value="3">3일 전부터 (월요일)</option>
              <option value="7">7일 전부터</option>
            </select>
          </div>
          <button
            className={ui.btn}
            disabled={!hasKey || !mayRun || runner.busy || (scope === "fund" && (!fund || fund.asof > asof))}
            aria-busy={runner.busy}
            aria-describedby={mayRun ? undefined : "go-perm"}
          >
            공시 모아서 브리핑 만들기
          </button>
        </form>
        {!mayRun && <p className={ui.permNote} id="go-perm">{noPermText(user?.role_label, "run")}</p>}
        {scope === "fund" && fund && fund.asof > asof && <p role="alert">보유 기준일 이후의 공시 기준일을 선택해 주세요.</p>}
        <RunnerBody {...runner} />
      </section>
      {runner.runId && runner.end && <BriefingReview runId={runner.runId} />}
      <PastList kind="disclosure" title="지난 브리핑" empty="아직 만든 브리핑이 없습니다." />
    </>
  );
}
