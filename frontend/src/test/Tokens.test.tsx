// 토큰 원문: 발급 직후 한 번만 보이고, "저장했어요"·화면 떠남 뒤에는 화면·데이터 캐시 어디에도 남지 않는다
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Tokens } from "../pages/Tokens";
import { json, mockFetch, renderApp, users } from "./utils";

const FAKE = "rbl_FAKE_TEST_VALUE_0001";  // 시험용 가짜 값
const meta = { id: 7, name: "내 노트북", owner: { id: 1, name: "김작성", role: "preparer", is_service: false }, service: null, created_at: "2026-12-08T09:00:00+09:00", last_used_at: null, revoked_at: null };

function setup() {
  return mockFetch({
    "GET /api/v1/tokens": () => json(200, []),
    "POST /api/v1/tokens": () => json(201, { ...meta, token: FAKE }),
  });
}

test("발급하면 원문을 한 번 보여 주고, '저장했어요'를 누르면 지운다", async () => {
  const fetch = setup();
  const { qc } = renderApp(<Tokens />, { user: users.preparer });
  await screen.findByText("아직 만든 토큰이 없습니다.");
  await userEvent.type(screen.getByLabelText(/이름/), "내 노트북");
  await userEvent.click(screen.getByRole("button", { name: "발급" }));

  expect(await screen.findByTestId("token-value")).toHaveTextContent(FAKE);
  // 발급 요청에는 Idempotency-Key 가 붙는다
  const call = fetch.mock.calls.find(([u, i]) => String(u).endsWith("/tokens") && i?.method === "POST");
  expect((call?.[1]?.headers as Record<string, string>)["Idempotency-Key"]).toBeTruthy();
  // 목록(데이터 캐시)에는 원문이 들어가지 않는다
  expect(JSON.stringify(qc.getQueryData(["tokens"]))).not.toContain(FAKE);
  expect(screen.getByRole("rowheader", { name: "내 노트북" })).toBeInTheDocument();

  await userEvent.click(screen.getByRole("button", { name: "저장했어요 (값 지우기)" }));
  expect(screen.queryByTestId("token-value")).not.toBeInTheDocument();
  expect(document.body.textContent).not.toContain(FAKE);
  expect(JSON.stringify(localStorage)).not.toContain(FAKE);
});

test("화면을 떠나면(컴포넌트가 사라지면) 원문도 사라진다", async () => {
  setup();
  const { unmount, qc } = renderApp(<Tokens />, { user: users.preparer });
  await screen.findByText("아직 만든 토큰이 없습니다.");
  await userEvent.type(screen.getByLabelText(/이름/), "내 노트북");
  await userEvent.click(screen.getByRole("button", { name: "발급" }));
  await screen.findByTestId("token-value");
  unmount();
  expect(document.body.textContent).not.toContain(FAKE);
  expect(JSON.stringify(qc.getQueryCache().getAll().map((q) => q.state.data))).not.toContain(FAKE);
  expect(JSON.stringify(qc.getMutationCache().getAll().map((m) => m.state.data))).not.toContain(FAKE);
});

test("관리자는 발급 칸 없이 목록·폐기만, 열람자는 볼 수 없다", async () => {
  mockFetch({ "GET /api/v1/tokens": () => json(200, [meta]) });
  const admin = { ...users.viewer, id: 9, name: "정관리", role: "admin", role_label: "관리자", permissions: ["view", "admin"] };
  const { unmount } = renderApp(<Tokens />, { user: admin });
  expect(await screen.findByRole("button", { name: "내 노트북 폐기" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "발급" })).not.toBeInTheDocument();
  unmount();
  renderApp(<Tokens />, { user: users.viewer });
  expect(screen.getByText("이 화면을 볼 수 없습니다")).toBeInTheDocument();
});

test("폐기는 두 단계: 확인 줄이 열리면 '취소'에 포커스", async () => {
  mockFetch({ "GET /api/v1/tokens": () => json(200, [meta]) });
  renderApp(<Tokens />, { user: users.preparer });
  await userEvent.click(await screen.findByRole("button", { name: "내 노트북 폐기" }));
  expect(screen.getByRole("button", { name: "취소" })).toHaveFocus();
  expect(screen.getByRole("button", { name: "폐기 확정" })).toBeInTheDocument();
});
