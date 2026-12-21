/* 업무 화면의 틀: 왼쪽 사이드바(메뉴·로그인한 사람·연결 상태) + 본문.
   좁은 화면(860px 이하)에서는 사이드바가 위쪽 한 줄로 바뀐다. */
import { useEffect, useRef } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { RunPage, Status } from "../api/types";
import { useAuth } from "../auth/context";
import { cx, mineToDecide } from "../lib/ui";
import ui from "./ui.module.css";
import s from "./Layout.module.css";

export function Layout() {
  const { user, can, logout, publicDemo } = useAuth();
  const loc = useLocation();
  const mainRef = useRef<HTMLElement>(null);
  const navRef = useRef<HTMLUListElement>(null);

  // 배지 = "내가 결재할 수 있는" 문서 수 (서버가 준 can_decide 기준)
  const pending = useQuery({
    queryKey: ["runs", { status: "pending_review", limit: 100 }],
    queryFn: () => api<RunPage>("/runs?status=pending_review&limit=100"),
  });
  const status = useQuery({ queryKey: ["status"], queryFn: () => api<Status>("/status") });
  const n = pending.data?.items.filter(mineToDecide).length ?? 0;

  // 화면을 옮기면 본문으로 포커스를 옮기고 맨 위로 (화면 읽기 프로그램이 새 화면을 읽게)
  useEffect(() => {
    window.scrollTo(0, 0);
    mainRef.current?.focus({ preventScroll: true });
    // 좁은 화면에서 옆으로 미는 메뉴: 지금 화면의 메뉴가 가려져 있으면 보이게 민다
    const ul = navRef.current;
    const here = ul?.querySelector(`[aria-current="page"], .${s.active}`)?.getBoundingClientRect();
    if (!ul || !here) return;
    const box = ul.getBoundingClientRect();
    if (here.right > box.right) ul.scrollLeft += here.right - box.right;
    else if (here.left < box.left) ul.scrollLeft -= box.left - here.left;
  }, [loc.pathname]);

  // 에이전트 토큰 메뉴: 실행 권한이 있거나 관리자일 때만 (열람자는 숨김)
  const canIssue = can("run");
  const showTokens = canIssue || can("admin");

  return (
    <div className={s.shell}>
      <a className={s.skip} href="#main">본문으로 건너뛰기</a>
      <header className={s.side}>
        <NavLink className={s.brand} to="/inbox">
          <img className={s.brandMark} src={`${import.meta.env.BASE_URL}favicon.svg`} alt="" width="36" height="36" />
          <span className={s.brandName}>결재 데스크</span>
        </NavLink>
        <nav aria-label="주 메뉴" className={s.navWrap}>
          <ul className={s.nav} ref={navRef}>
            <li>
              <NavLink to="/inbox" className={({ isActive }) => cx(isActive || loc.pathname.startsWith("/runs/") ? s.active : "")}>
                결재함
                {n > 0 && <span className={s.count} aria-label={`내가 결재할 문서 ${n}건`}>{n}</span>}
              </NavLink>
            </li>
            <li><NavLink to="/disclosures">펀드 공시</NavLink></li>
            <li><NavLink to="/rebalancing">리밸런싱 주문</NavLink></li>
            <li><NavLink to="/audit">실행 기록</NavLink></li>
            {showTokens && <li><NavLink to="/tokens">{canIssue ? "내 에이전트 토큰" : "에이전트 토큰"}</NavLink></li>}
          </ul>
        </nav>
        {/* 사용자 메뉴: 이름과 역할, 로그아웃 */}
        <div className={s.whoami} aria-label="로그인한 사용자">
          <div className={s.whoText}>
            <span className={s.whoName}>{user?.name}</span>
            <span className={s.whoRole}>{user?.role_label || user?.role}</span>
          </div>
          <button type="button" className={cx(ui.btn, ui.secondary, ui.small)} onClick={() => void logout()}>
            로그아웃
          </button>
        </div>
        {status.data && (
          <dl className={s.conn} aria-label="연결 상태">
            <div>
              <dt>DART</dt>
              <dd className={status.data.dart_key ? "" : s.off}>{status.data.dart_key ? "키 연결됨" : "키 없음 (.env)"}</dd>
            </div>
            <div>
              <dt>문장 작성</dt>
              <dd className={status.data.llm ? "" : s.off}>{status.data.llm ? `키 있음 (${status.data.model})` : "키 없음, 템플릿 사용"}</dd>
            </div>
          </dl>
        )}
      </header>
      <main id="main" ref={mainRef} tabIndex={-1} className={s.main}>
        {publicDemo && (
          <div className={cx(ui.notice, s.demo)} role="note">
            <strong>공개 시연 · 읽기 전용</strong>
            <p>실행·결재·내보내기·토큰 발급은 막혀 있습니다. 결재 과정은 저장소 README 의 시연 영상으로 볼 수 있습니다. 공시는 실제 DART 공개 정보, 펀드와 주문 데이터는 가상입니다.</p>
          </div>
        )}
        <Outlet />
      </main>
    </div>
  );
}
