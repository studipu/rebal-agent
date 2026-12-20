// 공개 시연 모드: 로그인 화면은 "둘러보기" 하나, 모든 화면 위에 읽기 전용 안내.
import { fireEvent, screen } from "@testing-library/react";
import { Layout } from "../components/Layout";
import { Login } from "../pages/Login";
import { json, mockFetch, renderApp, users } from "./utils";

beforeEach(() => {
  window.scrollTo = vi.fn() as unknown as typeof window.scrollTo;
});

test("공개 시연이면 비밀번호 칸 없이 둘러보기 버튼만 보이고, 누르면 둘러보기로 들어간다", async () => {
  const guestLogin = vi.fn(async () => {});
  renderApp(<Login />, { user: null, auth: { publicDemo: true, guestLogin } });
  expect(screen.getByRole("heading", { name: "결재 데스크 둘러보기" })).toBeInTheDocument();
  expect(screen.queryByLabelText("비밀번호")).toBeNull();
  expect(screen.getByText(/읽기 전용입니다/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "둘러보기" }));
  expect(guestLogin).toHaveBeenCalledTimes(1);
});

test("둘러보기 계정이 준비되지 않았으면 서버 문장을 보여 준다", async () => {
  const guestLogin = vi.fn(async () => { throw new Error("둘러보기 계정이 준비되지 않았습니다."); });
  renderApp(<Login />, { user: null, auth: { publicDemo: true, guestLogin } });
  fireEvent.click(screen.getByRole("button", { name: "둘러보기" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("둘러보기 계정이 준비되지 않았습니다.");
  expect(screen.getByRole("button", { name: "둘러보기" })).toBeEnabled();
});

test("일반 모드에서는 지금처럼 이메일·비밀번호 로그인", () => {
  renderApp(<Login />, { user: null });
  expect(screen.getByRole("heading", { name: "결재 데스크 로그인" })).toBeInTheDocument();
  expect(screen.getByLabelText("비밀번호")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "둘러보기" })).toBeNull();
});

test.each([[true, 1], [false, 0]])("공개 시연(%s)이면 화면 위에 읽기 전용 안내", (publicDemo, n) => {
  mockFetch({
    "GET /api/v1/runs?status=pending_review&limit=100": () => json(200, { items: [], next_cursor: null }),
    "GET /api/v1/status": () => json(200, { dart_key: true, llm: false, model: "-" }),
  });
  renderApp(<Layout />, { user: users.viewer, auth: { publicDemo } });
  expect(screen.queryAllByText("공개 시연 · 읽기 전용")).toHaveLength(n);
});
