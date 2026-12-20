// 시험 도우미: 서버 응답 흉내(fetch), 로그인한 사람 흉내, 화면 감싸기
import type { ReactElement } from "react";
import { render } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { vi } from "vitest";
import { TestAuthProvider } from "../auth/AuthContext";
import { ToastProvider } from "../components/common";
import type { User } from "../api/types";
import type { AuthState } from "../auth/context";

export const json = (status: number, body: unknown, type = "application/json") =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": type } });
export const problem = (status: number, detail: string) =>
  json(status, { type: "about:blank", title: "Error", status, detail }, "application/problem+json");

type Handler = (url: string, init: RequestInit) => Response | Promise<Response>;
/** 주소별 가짜 서버. 맞는 주소가 없으면 404 problem */
export function mockFetch(routes: Record<string, Handler>) {
  const fn = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input);
    const method = (init.method ?? "GET").toUpperCase();
    const h = routes[`${method} ${url}`] ?? routes[url];
    return h ? h(url, init) : problem(404, `없는 주소: ${method} ${url}`);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

export const users = {
  preparer: { id: 1, name: "김작성", email: "w@example.test", role: "preparer", role_label: "작성자", is_service: false, permissions: ["view", "export", "review:disclosure", "run", "run:rebalancing", "run:disclosure"] },
  approver: { id: 2, name: "이승인", email: "a@example.test", role: "approver", role_label: "승인자", is_service: false, permissions: ["view", "export", "review:disclosure", "run", "run:rebalancing", "run:disclosure", "decide"] },
  viewer: { id: 3, name: "최열람", email: "v@example.test", role: "viewer", role_label: "열람자", is_service: false, permissions: ["view"] },
} satisfies Record<string, User>;

export function renderApp(ui: ReactElement, { user = users.approver, route = "/", auth = {} }: { user?: User | null; route?: string; auth?: Partial<AuthState> } = {}) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const utils = render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[route]}>
        <TestAuthProvider value={{ user, ...auth }}>
          <ToastProvider>{ui}</ToastProvider>
        </TestAuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { ...utils, qc };
}
