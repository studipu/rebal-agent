// 로그인 실패: 서버가 준 문장(problem+json 의 detail)을 그대로 보여 주고, 비밀번호 칸은 비운다
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider } from "../auth/AuthContext";
import { Login } from "../pages/Login";
import { mockFetch, problem } from "./utils";

function setup() {
  const fetch = mockFetch({
    "GET /api/v1/auth/me": () => problem(401, "로그인이 필요합니다."),
    "POST /api/v1/auth/login": () => problem(401, "이메일 또는 비밀번호가 맞지 않습니다."),
  });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <AuthProvider>
          <Login />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return fetch;
}

test("빈 칸이면 서버에 보내지 않고 바로 알려 준다", async () => {
  const fetch = setup();
  await userEvent.click(screen.getByRole("button", { name: "로그인" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("이메일을 적어 주세요.");
  expect(fetch.mock.calls.some(([u]) => String(u).endsWith("/auth/login"))).toBe(false);
});

test("틀린 비밀번호: 서버 문장을 보여 주고 비밀번호 칸을 비운다", async () => {
  setup();
  await userEvent.type(screen.getByLabelText("이메일"), "writer@example.test");
  await userEvent.type(screen.getByLabelText("비밀번호"), "wrong-pass");
  await userEvent.click(screen.getByRole("button", { name: "로그인" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("이메일 또는 비밀번호가 맞지 않습니다.");
  expect(screen.getByLabelText("비밀번호")).toHaveValue("");
});

test("로그인 화면도 사이드바·탭 아이콘과 같은 브랜드 마크를 쓴다 (예전 '결' 도장 아님)", () => {
  setup();
  const head = screen.getByRole("heading", { name: "결재 데스크 로그인" }).closest("div")!.parentElement!;
  const mark = head.querySelector("img");
  expect(mark?.getAttribute("src")).toMatch(/favicon\.svg$/);
  expect(mark?.getAttribute("alt")).toBe("");  // 꾸밈 그림: 화면 낭독기는 건너뜀
  expect(head).not.toHaveTextContent(/^결/);
});
