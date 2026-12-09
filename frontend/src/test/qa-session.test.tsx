// [QA 원태] 로그인이 끝났을 때(401)와 직접 로그아웃했을 때의 흐름. 실제 화면 전체(App + AuthProvider)로 시험한다.
// - 쓰던 중 401: "로그인이 끝났습니다" → 다시 로그인하면 보던 화면(주소 그대로)으로 돌아간다.
// - 직접 로그아웃: 다음 사람이 로그인하면 앞 사람이 보던 화면이 아니라 결재함으로 간다.
// - 로그아웃하면 앞 사람의 서버 데이터(react-query 캐시)·알림(토스트)·토큰 원문이 남지 않는다.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { User } from "../api/types";
import { App } from "../App";
import { AuthProvider } from "../auth/AuthContext";
import { json, mockFetch, problem, users } from "./utils";

const FAKE = "rbl_FAKE_QA_VALUE_0002"; // 시험용 가짜 토큰 값
const empty = { items: [], next_cursor: null };
const AUDIT = "/api/v1/audit?date=2026-12-10";

beforeEach(() => {
  window.scrollTo = vi.fn() as unknown as typeof window.scrollTo;
});

function start(route: string, opts: { me?: User | null; auditFirst?: number } = {}) {
  const me = opts.me === undefined ? users.preparer : opts.me;
  let auditCalls = 0;
  let current: User | null = me;
  const fetch = mockFetch({
    "GET /api/v1/auth/me": () => (current ? json(200, { user: current, csrf: "csrf-1", via: "session" }) : problem(401, "로그인이 필요합니다.")),
    "POST /api/v1/auth/login": (_u, init) => {
      const email = JSON.parse(String(init.body)).email as string;
      current = email.startsWith("a") ? users.approver : users.preparer;
      return json(200, { user: current, csrf: "csrf-2" });
    },
    "POST /api/v1/auth/logout": () => {
      current = null;
      return json(200, { ok: true });
    },
    "GET /api/v1/runs?status=pending_review&limit=100": () => json(200, empty),
    "GET /api/v1/runs?limit=50": () => json(200, empty),
    "GET /api/v1/status": () => json(200, { dart_key: false, llm: false, model: "-" }),
    [`GET ${AUDIT}`]: () =>
      ++auditCalls <= (opts.auditFirst ?? 0)
        ? problem(401, "로그인이 필요합니다.")
        : json(200, { days: ["2026-12-10"], date: "2026-12-10", records: [] }),
    "GET /api/v1/tokens": () => json(200, []),
    "POST /api/v1/tokens": () =>
      json(201, { id: 7, name: "내 노트북", owner: { id: 1, name: "김작성", role: "preparer", is_service: false }, service: null, created_at: null, last_used_at: null, revoked_at: null, token: FAKE }),
  });
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[route]}>
        <AuthProvider>
          <App />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { fetch, qc };
}

async function loginAs(email: string) {
  await userEvent.type(await screen.findByLabelText("이메일"), email);
  await userEvent.type(screen.getByLabelText("비밀번호"), "test-only-password");
  await userEvent.click(screen.getByRole("button", { name: "로그인" }));
}

const toastText = () => document.querySelector(".toast")?.textContent ?? "";

test("쓰던 중 로그인이 끝나면(401) 안내와 함께 로그인 화면으로, 다시 로그인하면 보던 화면(주소 그대로)으로 돌아온다", async () => {
  const { fetch } = start("/audit?date=2026-12-10", { auditFirst: 1 });
  expect(await screen.findByText("로그인이 끝났습니다. 다시 로그인해 주세요.")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "결재 데스크 로그인" })).toBeInTheDocument();

  await loginAs("w@example.test");
  expect(await screen.findByRole("heading", { name: "실행 기록" })).toBeInTheDocument();
  await waitFor(() => expect(fetch.mock.calls.filter(([u]) => String(u) === AUDIT)).toHaveLength(2)); // 날짜까지 그대로
});

test("로그인이 끝난(401) 화면에서 다른 사람이 로그인하면 앞 사람이 보던 화면이 아니라 결재함으로 간다", async () => {
  const { fetch } = start("/audit?date=2026-12-10", { auditFirst: 1 }); // 앞 사람 = 작성자
  expect(await screen.findByText("로그인이 끝났습니다. 다시 로그인해 주세요.")).toBeInTheDocument();

  await loginAs("a@example.test"); // 다른 사람(승인자)이 같은 브라우저에서 로그인
  expect(await screen.findByRole("heading", { name: "내가 결재할 문서가 없습니다" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "실행 기록" })).not.toBeInTheDocument();
  expect(screen.getByLabelText("로그인한 사용자")).toHaveTextContent("이승인");
  // 앞 사람이 보던 화면(실행 기록, 그 날짜)을 다시 부르지 않았다
  expect(fetch.mock.calls.filter(([u]) => String(u) === AUDIT)).toHaveLength(1);
});

test("직접 로그아웃한 뒤 다음 사람이 로그인하면 앞 사람이 보던 화면이 아니라 결재함으로 간다", async () => {
  start("/audit?date=2026-12-10");
  expect(await screen.findByRole("heading", { name: "실행 기록" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "로그아웃" }));
  expect(await screen.findByText("로그아웃했습니다.")).toBeInTheDocument();

  await loginAs("a@example.test"); // 다음 사람(승인자)
  expect(await screen.findByRole("heading", { name: "내가 결재할 문서가 없습니다" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "실행 기록" })).not.toBeInTheDocument();
  expect(screen.getByLabelText("로그인한 사용자")).toHaveTextContent("이승인");
});

test("로그아웃하면 앞 사람의 서버 데이터·알림·토큰 원문이 하나도 남지 않는다", async () => {
  const { qc } = start("/tokens");
  await screen.findByText("아직 만든 토큰이 없습니다.");
  // 토큰 하나 발급 → '저장했어요'로 알림(토스트)을 띄움 → 다시 발급해서 원문이 화면에 있는 채로 로그아웃
  await userEvent.type(screen.getByLabelText(/이름/), "내 노트북");
  await userEvent.click(screen.getByRole("button", { name: "발급" }));
  await userEvent.click(await screen.findByRole("button", { name: "저장했어요 (값 지우기)" }));
  expect(toastText()).toContain("토큰 값을 화면에서 지웠습니다.");
  await userEvent.type(screen.getByLabelText(/이름/), "두 번째");
  await userEvent.click(screen.getByRole("button", { name: "발급" }));
  expect(await screen.findByTestId("token-value")).toHaveTextContent(FAKE);

  await userEvent.click(screen.getByRole("button", { name: "로그아웃" }));
  await screen.findByText("로그아웃했습니다.");
  expect(document.body.textContent).not.toContain(FAKE);
  expect(toastText()).toBe("");
  expect(qc.getQueryCache().getAll().filter((q) => q.state.data !== undefined)).toEqual([]);
  expect(JSON.stringify(qc.getMutationCache().getAll().map((m) => m.state.data))).not.toContain(FAKE);
  expect(JSON.stringify(localStorage) + JSON.stringify(sessionStorage)).not.toContain(FAKE);
});

test("CSRF 토큰은 로그인 때 받은 것을 상태 변경 요청에 붙이고, 로그아웃 뒤에는 붙이지 않는다", async () => {
  const { fetch } = start("/tokens");
  await screen.findByText("아직 만든 토큰이 없습니다.");
  await userEvent.type(screen.getByLabelText(/이름/), "내 노트북");
  await userEvent.click(screen.getByRole("button", { name: "발급" }));
  await screen.findByTestId("token-value");
  const issue = fetch.mock.calls.find(([u, i]) => String(u).endsWith("/tokens") && i?.method === "POST");
  expect((issue?.[1]?.headers as Record<string, string>)["X-CSRF-Token"]).toBe("csrf-1");

  await userEvent.click(screen.getByRole("button", { name: "로그아웃" }));
  await screen.findByText("로그아웃했습니다.");
  await loginAs("w@example.test");
  await screen.findByRole("heading", { name: "내가 결재할 문서가 없습니다" });
  const login = fetch.mock.calls.filter(([u]) => String(u).endsWith("/auth/login")).at(-1);
  expect((login?.[1]?.headers as Record<string, string>)["X-CSRF-Token"]).toBeUndefined();
});
