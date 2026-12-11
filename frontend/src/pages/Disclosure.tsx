/* 공시 브리핑: DART 에서 관심 종목의 새 공시를 모아 브리핑 초안을 만든다. */
import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { Status } from "../api/types";
import { useAuth } from "../auth/context";
import { Loading, PageError } from "../components/common";
import { cx, noPermText } from "../lib/ui";
import { PastList } from "../components/PastList";
import { RunnerBody } from "../components/Runner";
import { useRunner } from "../hooks/useRunner";
import ui from "../components/ui.module.css";
import rp from "../components/RunProgress.module.css";

// 한국 날짜(오늘)
const todayKST = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);

export function Disclosure() {
  const { user, canRun } = useAuth();
  const status = useQuery({ queryKey: ["status"], queryFn: () => api<Status>("/status") });
  const runner = useRunner("disclosure");
  const [asof, setAsof] = useState(todayKST);
  const [lookback, setLookback] = useState("1");
  const mayRun = canRun("disclosure");

  if (status.isPending) return <Loading />;
  if (status.isError) return <PageError error={status.error} onRetry={() => void status.refetch()} />;
  const hasKey = status.data.dart_key;

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void runner.start({ kind: "disclosure", asof, lookback_days: Number(lookback) });
  };

  return (
    <>
      <h1 className={ui.pageTitle}>관심 종목 공시 브리핑</h1>
      <p className={ui.lede}>
        DART에서 관심 종목의 새 공시를 모아 중요한 것만 골라 브리핑 초안을 만듭니다. 중요도는 분류 규칙이 정하고, 유상증자·전환사채는 신주 수와 희석률 같은 수치를 함께 붙입니다.
      </p>
      {!hasKey && (
        <div className={cx(ui.banner, ui.bannerNote)}>
          <strong>DART 키가 없습니다.</strong>
          opendart.fss.or.kr에서 무료로 받아 프로젝트의 .env 파일에 DART_API_KEY=로 넣은 뒤 서버를 다시 켜세요.
        </div>
      )}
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
            disabled={!hasKey || !mayRun || runner.busy}
            aria-busy={runner.busy}
            aria-describedby={mayRun ? undefined : "go-perm"}
          >
            공시 모아서 브리핑 만들기
          </button>
        </form>
        {!mayRun && <p className={ui.permNote} id="go-perm">{noPermText(user?.role_label, "run")}</p>}
        <RunnerBody {...runner} />
      </section>
      <PastList kind="disclosure" title="지난 브리핑" empty="아직 만든 브리핑이 없습니다." />
    </>
  );
}
