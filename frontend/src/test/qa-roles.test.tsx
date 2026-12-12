// [QA 원태] 역할별로 메뉴·버튼이 맞게 보이는가.
// 화면은 서버가 준 권한 목록(permissions)으로 버튼을 보일지 정할 뿐이고, 실제로 막는 것은 서버다 (서버 쪽은 시나리오 시험).
// 여기서는 "권한 없는 사람에게 누를 수 있는 버튼이 보이지 않는가, 이유가 한 줄로 보이는가" 를 본다.
import { screen } from "@testing-library/react";
import type { User } from "../api/types";
import { Layout } from "../components/Layout";
import { Disclosure } from "../pages/Disclosure";
import { Inbox } from "../pages/Inbox";
import { Rebalancing } from "../pages/Rebalancing";
import { json, mockFetch, renderApp, users } from "./utils";

const admin: User = { ...users.viewer, id: 9, name: "정관리", email: "m@example.test", role: "admin", role_label: "관리자", permissions: ["view", "admin"] };
const people: [string, User][] = [["열람자", users.viewer], ["관리자", admin], ["작성자", users.preparer], ["승인자", users.approver]];

const empty = { items: [], next_cursor: null };
const funds = {
  asof: "2026-12-10",
  drift_threshold: 0.02,
  funds: [{ fund_id: "FUND-A", nav_krw: 1000, cash_krw: 100, cash_weight: 0.1, n_off_target: 0, off_target: [] }],
};

beforeEach(() => {
  window.scrollTo = vi.fn() as unknown as typeof window.scrollTo; // jsdom 에 없는 기능 (화면 이동 시 맨 위로)
});

function server() {
  return mockFetch({
    "GET /api/v1/runs?status=pending_review&limit=100": () => json(200, empty),
    "GET /api/v1/runs?limit=50": () => json(200, empty),
    "GET /api/v1/runs?kind=rebalancing&limit=20": () => json(200, empty),
    "GET /api/v1/runs?kind=disclosure&limit=20": () => json(200, empty),
    "GET /api/v1/disclosure-funds": () => json(200, [{ fund_id: "TEST", name: "시험 펀드", asof: "2026-01-01", cash_krw: 100, nav_krw: 1000, is_demo: true, source: "시험", positions: [] }]),
    "GET /api/v1/status": () => json(200, { dart_key: true, llm: false, model: "-" }),
    "GET /api/v1/funds": () => json(200, funds),
  });
}

describe("사이드바 메뉴: 토큰 메뉴는 실행할 수 있는 사람(내 토큰)과 관리자(전체)에게만", () => {
  const expected: Record<string, string | null> = { 열람자: null, 관리자: "에이전트 토큰", 작성자: "내 에이전트 토큰", 승인자: "내 에이전트 토큰" };
  test.each(people)("%s", async (who, user) => {
    server();
    renderApp(<Layout />, { user });
    const nav = screen.getByRole("navigation", { name: "주 메뉴" });
    for (const name of ["결재함", "펀드별 공시 검토", "리밸런싱 주문", "실행 기록"]) {
      expect(nav).toHaveTextContent(name);
    }
    const want = expected[who];
    const tokenLinks = [...nav.querySelectorAll("a")].filter((a) => a.textContent?.includes("토큰"));
    expect(tokenLinks.map((a) => a.textContent)).toEqual(want ? [want] : []);
    // 로그인한 사람 이름·역할이 보인다
    expect(screen.getByLabelText("로그인한 사용자")).toHaveTextContent(user.name);
    expect(screen.getByLabelText("로그인한 사용자")).toHaveTextContent(user.role_label);
  });
});

describe("리밸런싱 '주문 만들기': 실행 권한이 없으면 잠기고 이유가 보인다", () => {
  test.each(people)("%s", async (who, user) => {
    server();
    renderApp(<Rebalancing />, { user });
    const btn = await screen.findByRole("button", { name: "주문 만들기" });
    const mayRun = who === "작성자" || who === "승인자";
    if (mayRun) {
      expect(btn).toBeEnabled();
      expect(screen.queryByText(/권한이 없습니다/)).not.toBeInTheDocument();
    } else {
      expect(btn).toBeDisabled();
      // 버튼이 왜 잠겼는지 화면 읽기 프로그램도 알 수 있게 버튼에 설명이 이어져 있다
      expect(btn).toHaveAccessibleDescription(`${user.role_label} 역할은 초안을 만들 권한이 없습니다.`);
    }
  });
});

describe("공시 브리핑 버튼도 같은 규칙", () => {
  test.each(people)("%s", async (who, user) => {
    server();
    renderApp(<Disclosure />, { user });
    const btn = await screen.findByRole("button", { name: "공시 모아서 브리핑 만들기" });
    if (who === "작성자" || who === "승인자") expect(btn).toBeEnabled();
    else expect(btn).toHaveAccessibleDescription(`${user.role_label} 역할은 초안을 만들 권한이 없습니다.`);
    if (!(who === "작성자" || who === "승인자")) expect(btn).toBeDisabled();
  });
});

describe("빈 결재함의 '만들기' 바로가기: 실행 권한이 있을 때만", () => {
  test.each(people)("%s", async (who, user) => {
    server();
    renderApp(<Inbox />, { user });
    await screen.findByText("대기 중인 초안이 없습니다.");
    const links = screen.queryAllByRole("link", { name: /만들기/ }).map((a) => a.textContent);
    if (who === "작성자" || who === "승인자") {
      expect(links).toEqual(["오늘 공시 브리핑 만들기", "리밸런싱 주문 만들기"]);
    } else {
      expect(links).toEqual([]);
      expect(screen.getByText(`${user.role_label} 역할은 초안을 만들 실행 권한이 없습니다 (열람 전용).`)).toBeInTheDocument();
    }
  });
});
