// [QA 원태] 결재함 "더 보기": 서버가 준 커서(next_cursor)를 그대로 보내 다음 묶음을 이어 붙이고, 마지막이면 버튼이 사라진다.
// 결재 대기 문서 중 내가 결재할 수 없는 것은 4-eyes 이유와 함께 "다른 사람이 결재할 문서"로 나뉜다.
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { RunItem } from "../api/types";
import { Inbox } from "../pages/Inbox";
import { json, mockFetch, problem, renderApp } from "./utils";

const row = (id: string, over: Partial<RunItem> = {}): RunItem => ({
  run_id: id, kind: "rebalancing", asof: "2026-12-10", status: "exported", title: `문서 ${id}`, facts: {},
  created_at: "2026-12-09T09:00:00+09:00", created_by: null, reviewer: null, decided_at: null, can_decide: null, ...over,
});
const CURSOR = "MjAyNi0xMi0wOVQwOTowMDowMHxS/1+="; // 서버가 준 그대로 (특수문자 포함)
const PAGE2 = `GET /api/v1/runs?limit=50&cursor=${encodeURIComponent(CURSOR)}`;

test("'더 보기'는 서버가 준 커서를 그대로(주소에 안전하게) 보내고, 받은 묶음을 이어 붙인 뒤 마지막이면 버튼이 사라진다", async () => {
  const fetch = mockFetch({
    "GET /api/v1/runs?limit=50": () => json(200, { items: [row("R1")], next_cursor: CURSOR }),
    [PAGE2]: () => json(200, { items: [row("R2")], next_cursor: null }),
  });
  renderApp(<Inbox />);
  expect(await screen.findByText("문서 R1")).toBeInTheDocument();
  expect(screen.getByText("지금 1건 표시")).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "더 보기" }));
  expect(await screen.findByText("문서 R2")).toBeInTheDocument();
  expect(screen.getByText("문서 R1")).toBeInTheDocument(); // 앞 묶음도 그대로
  expect(screen.queryByRole("button", { name: "더 보기" })).not.toBeInTheDocument();
  expect(fetch.mock.calls.map(([u]) => String(u))).toContain(PAGE2.slice(4));
  // 마지막 묶음을 받으면 '최근 처리' 제목으로 포커스 (키보드 사용자가 이어서 읽게)
  await waitFor(() => expect(screen.getByRole("heading", { name: "최근 처리" })).toHaveFocus());
});

test("다음 묶음을 못 받으면 알림으로 알리고, 받아 둔 목록은 그대로 둔다", async () => {
  mockFetch({
    "GET /api/v1/runs?limit=50": () => json(200, { items: [row("R1")], next_cursor: CURSOR }),
    [PAGE2]: () => problem(500, "잠시 후 다시 시도하세요"),
  });
  renderApp(<Inbox />);
  await userEvent.click(await screen.findByRole("button", { name: "더 보기" }));
  await waitFor(() => expect(document.querySelector(".toast")).toHaveTextContent("더 불러오지 못했습니다: 잠시 후 다시 시도하세요"));
  expect(screen.getByText("문서 R1")).toBeInTheDocument();
});

test("결재 대기 문서: 내가 결재할 수 있는 것과(서버 can_decide) 4-eyes 로 못 하는 것이 나뉘고, 못 하는 이유가 줄에 보인다", async () => {
  const reason = "내가 요청한 초안은 내가 결재할 수 없습니다 (4-eyes).";
  mockFetch({
    "GET /api/v1/runs?limit=50": () =>
      json(200, {
        items: [
          row("MINE", { status: "pending_review", can_decide: { allowed: true, reason: null, warning: null } }),
          row("OWN", { status: "pending_review", can_decide: { allowed: false, reason, warning: null } }),
        ],
        next_cursor: null,
      }),
  });
  renderApp(<Inbox />);
  expect(await screen.findByRole("heading", { name: "결재할 문서 1건" })).toBeInTheDocument();
  const others = screen.getByRole("region", { name: "다른 사람이 결재할 문서" });
  expect(others).toHaveTextContent("문서 OWN");
  expect(others).toHaveTextContent(reason);
  expect(screen.getByRole("region", { name: "내가 결재할 문서" })).toHaveTextContent("문서 MINE");
});
