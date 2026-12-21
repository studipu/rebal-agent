/* 리밸런싱 주문: 펀드마다 "주문 만들기". 계산 → 한도 → 검증 → 주문지 → 메일 순서는 서버의 작업 워커가 진행한다. */
import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { Funds } from "../api/types";
import { useAuth } from "../auth/context";
import { Loading, PageError } from "../components/common";
import { cx, noPermText } from "../lib/ui";
import { PastList } from "../components/PastList";
import { RunnerBody } from "../components/Runner";
import { useRunner } from "../hooks/useRunner";
import { pct, won } from "../lib/format";
import ui from "../components/ui.module.css";
import rp from "../components/RunProgress.module.css";
import s from "./Rebalancing.module.css";

export function Rebalancing() {
  const { user, canRun } = useAuth();
  const funds = useQuery({ queryKey: ["funds"], queryFn: () => api<Funds>("/funds") });
  const runner = useRunner("rebalancing");
  const [fund, setFund] = useState<string | null>(null);
  const boxRef = useRef<HTMLElement>(null);
  const mayRun = canRun("rebalancing");

  // 진행 상자가 화면 밖이면 보일 만큼만 옮긴다 → 누른 버튼과 진행 상황이 되도록 한 화면에 (움직임 줄이기 설정이면 바로)
  useEffect(() => {
    if (!fund) return;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    boxRef.current?.scrollIntoView?.({ behavior: reduce ? "auto" : "smooth", block: "nearest" });
  }, [fund, runner.runId]);

  if (funds.isPending) return <Loading />;
  if (funds.isError) return <PageError error={funds.error} onRetry={() => void funds.refetch()} />;
  const pf = funds.data;

  return (
    <>
      <h1 className={ui.pageTitle}>리밸런싱 주문</h1>
      <p className={ui.lede}>
        기준일 {pf.asof} 보유내역과 목표 비중을 비교해 주문을 계산합니다. 한도 점검이나 검증에 걸리면 주문지를 만들지 않고 사유를 보여 줍니다. 펀드 데이터는 시연용 가상 데이터입니다.
      </p>
      <section className={ui.block} aria-labelledby="h-funds">
        <h2 className={ui.section} id="h-funds">펀드</h2>
        {!mayRun && <p className={ui.permNote} id="fund-perm">{noPermText(user?.role_label, "run")}</p>}
        {/* role 을 직접 적는 이유: 좁은 화면에서 CSS 로 줄을 쌓으면 브라우저가 표로 읽어 주지 않을 수 있다 */}
        <div className={cx(ui.tableWrap, s.funds)}>
          <table role="table">
            <thead role="rowgroup">
              <tr role="row">
                <th role="columnheader">펀드</th>
                <th role="columnheader" className={ui.num}>순자산(원)</th>
                <th role="columnheader" className={ui.num}>현금(원)</th>
                <th role="columnheader" className={ui.num}>현금 비중</th>
                <th role="columnheader">목표에서 벗어난 종목 (기준 ±{pct(pf.drift_threshold, 0)})</th>
                <th role="columnheader"><span className={ui.srOnly}>실행</span></th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              {pf.funds.map((f) => (
                <tr key={f.fund_id} role="row">
                  <th scope="row" role="rowheader">{f.fund_id}</th>
                  <td role="cell" data-label="순자산(원)" className={ui.num}>{won(f.nav_krw)}</td>
                  <td role="cell" data-label="현금(원)" className={ui.num}>{won(f.cash_krw)}</td>
                  <td role="cell" data-label="현금 비중" className={ui.num}>{pct(f.cash_weight)}</td>
                  <td role="cell" data-label="목표에서 벗어난 종목" className={s.stocks}>
                    {f.n_off_target}개{" "}
                    <span className={s.off}>
                      {f.off_target.map((o) => <span key={o.name}>{o.name} {pct(o.weight, 1)}→{pct(o.target_weight, 1)}</span>)}
                    </span>
                  </td>
                  <td role="cell">
                    <button
                      type="button"
                      className={cx(ui.btn, ui.secondary)}
                      // 진행 중에는 모든 펀드 버튼을 잠근다 (한 번에 하나씩 지켜보기 위해서. 서버는 여러 개도 처리할 수 있다)
                      disabled={!mayRun || runner.busy}
                      aria-busy={runner.busy && fund === f.fund_id}
                      aria-describedby={mayRun ? undefined : "fund-perm"}
                      onClick={() => {
                        setFund(f.fund_id);
                        void runner.start({ kind: "rebalancing", fund_id: f.fund_id });
                      }}
                    >
                      주문 만들기
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      {fund && (
        <section className={cx(rp.runner, ui.block)} aria-labelledby="h-run" ref={boxRef}>
          <h2 className={ui.section} id="h-run">{fund} 주문 만들기</h2>
          <RunnerBody {...runner} />
        </section>
      )}
      <PastList kind="rebalancing" title="지난 주문" empty="아직 만든 주문이 없습니다." />
    </>
  );
}
