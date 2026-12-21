// 실패·대체 처리 안내: 서버가 준 문장을 그대로 보여 준다. 다시 시도 대기면 다음 시도 시각, 원인·영향·할 일.
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router-dom";
import type { Recovery } from "../api/types";
import { RecoveryNote } from "../components/RecoveryNote";
import { json, mockFetch, problem, renderApp, users } from "./utils";

const base: Recovery = {
  state: "retry_wait", title: "다시 시도 대기", cause: "external_temporary", cause_label: "외부 서비스 일시 장애",
  message: "주문 계산 단계에서 외부 서비스 일시 장애가 있었습니다: 외부 서비스 오류: 외부 서비스가 HTTP 500 로 응답",
  impact: "완료된 단계(없음)는 다시 하지 않고, 멈춘 단계부터 이어서 합니다.",
  action: "잠시 뒤 자동으로 다시 시도합니다.", step: "computed", done_steps: [],
  attempts: 1, max_attempts: 3, next_retry_at: "2026-12-14T15:00:30+09:00",
  rerunnable: false, rerun_note: "자동으로 이어서 하는 중이라 다시 실행할 필요가 없습니다.",
};
const failed: Recovery = { ...base, state: "failed", title: "실패", next_retry_at: null, rerunnable: true, rerun_note: null };
const run = { run_id: "20261210_FUND-B_01", kind: "rebalancing" as const, rerun: null };

test("다시 시도 대기: 원인·다음 시도 시각·영향·할 일", () => {
  renderApp(<RecoveryNote rec={base} />);
  const box = screen.getByRole("region", { name: "실행 결과 안내" });
  expect(box).toHaveTextContent("다시 시도 대기 · 외부 서비스 일시 장애");
  expect(box).toHaveTextContent("다음 시도: 12-14 15:00 이후 (1/3번째 시도 후)");
  expect(box).toHaveTextContent("영향 완료된 단계(없음)");
  expect(box).toHaveTextContent("할 일 잠시 뒤 자동으로");
  expect(screen.queryByRole("button")).not.toBeInTheDocument(); // 1단계는 읽기 전용
});

test("일부 대체 처리는 원인 종류 없이 완료로 알린다", () => {
  renderApp(<RecoveryNote rec={{ ...base, state: "fallback", title: "완료 · 일부는 대체 처리", cause: null, cause_label: null, next_retry_at: null, message: "템플릿으로 작성했습니다." }} />);
  expect(screen.getByRole("region", { name: "실행 결과 안내" })).toHaveTextContent(/^완료 · 일부는 대체 처리템플릿/);
  expect(screen.queryByText(/다음 시도/)).not.toBeInTheDocument();
});

test("안내가 없으면 아무것도 그리지 않는다", () => {
  renderApp(<RecoveryNote rec={null} />);
  expect(screen.queryByRole("region", { name: "실행 결과 안내" })).not.toBeInTheDocument();
});

test("다시 시도 대기 중에는 다시 실행 버튼 대신 이유를 보여 준다", () => {
  renderApp(<RecoveryNote rec={base} run={run} />, { user: users.preparer });
  expect(screen.queryByRole("button", { name: "다시 실행" })).not.toBeInTheDocument();
  expect(screen.getByText(/자동으로 이어서 하는 중/)).toBeInTheDocument();
});

test("다시 실행: 같은 키로 한 번 요청하고 새 실행 화면으로 간다", async () => {
  const fetch = mockFetch({
    "POST /api/v1/runs/20261210_FUND-B_01/rerun": () => json(201, { run_id: "20261210_FUND-B_02", job_id: 2, status: "queued", events_url: "" }),
  });
  renderApp(
    <Routes>
      <Route path="/runs/20261210_FUND-B_01" element={<RecoveryNote rec={failed} run={run} />} />
      <Route path="/runs/20261210_FUND-B_02" element={<p>새 실행 화면</p>} />
    </Routes>,
    { user: users.preparer, route: "/runs/20261210_FUND-B_01" },
  );
  await userEvent.click(screen.getByRole("button", { name: "다시 실행" }));
  expect(await screen.findByText("새 실행 화면")).toBeInTheDocument();
  const posts = fetch.mock.calls.filter(([, init]) => init?.method === "POST");
  expect(posts).toHaveLength(1);
  expect((posts[0]![1]!.headers as Record<string, string>)["Idempotency-Key"]).toBeTruthy();
});

test("서버가 거절하면 사유를 보여 준다 (이미 다시 실행함 등)", async () => {
  mockFetch({ "POST /api/v1/runs/20261210_FUND-B_01/rerun": () => problem(409, "이미 다시 실행했습니다: 20261210_FUND-B_02") });
  renderApp(<RecoveryNote rec={failed} run={run} />, { user: users.preparer });
  await userEvent.click(screen.getByRole("button", { name: "다시 실행" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("이미 다시 실행했습니다");
});

test("이미 다시 실행했으면 새 실행 링크, 실행 권한이 없으면 버튼 없이 안내", () => {
  const { unmount } = renderApp(<RecoveryNote rec={failed} run={{ ...run, rerun: "20261210_FUND-B_02" }} />, { user: users.preparer });
  expect(screen.getByRole("link", { name: "20261210_FUND-B_02 보기" })).toHaveAttribute("href", "/runs/20261210_FUND-B_02");
  expect(screen.queryByRole("button", { name: "다시 실행" })).not.toBeInTheDocument();
  unmount();
  renderApp(<RecoveryNote rec={failed} run={run} />, { user: users.viewer });
  expect(screen.queryByRole("button", { name: "다시 실행" })).not.toBeInTheDocument();
  expect(screen.getByText(/실행 권한이 있는 사람/)).toBeInTheDocument();
});

test("참고(info)는 조용한 상자로, 다시 실행 버튼 없이", () => {
  renderApp(<RecoveryNote rec={{ ...failed, state: "info", title: "완료 · 새 공시 없음", cause: null, cause_label: null, rerunnable: false }} run={run} />, { user: users.preparer });
  const box = screen.getByRole("region", { name: "실행 결과 안내" });
  expect(box).toHaveTextContent("완료 · 새 공시 없음");
  expect(box.className).not.toMatch(/banner/);
  expect(screen.getByText("완료 · 새 공시 없음")).toBeVisible();
  expect(screen.getByText(failed.message)).not.toBeVisible(); // 자세한 내용은 펼쳐야 보인다
  expect(screen.queryByRole("button", { name: "다시 실행" })).not.toBeInTheDocument();
});
