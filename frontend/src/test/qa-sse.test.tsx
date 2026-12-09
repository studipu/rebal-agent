// [QA 원태] 진행 알림(SSE) 연결이 새거나 쌓이지 않는가, 실패한 단계에 "다시 시도 예정"이 보이는가.
// 가짜 EventSource 로 서버 소식을 흉내 낸다 (실제 서버를 부르지 않는다).
import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RunProgressView, useRunEvents } from "../components/RunProgress";
import { Rebalancing } from "../pages/Rebalancing";
import { json, mockFetch, renderApp, users } from "./utils";

class FakeES {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSED = 2;
  static all: FakeES[] = [];
  url: string;
  readyState = 1;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  listeners: Record<string, ((e: MessageEvent) => void)[]> = {};
  constructor(url: string) {
    this.url = url;
    FakeES.all.push(this);
  }
  addEventListener(type: string, fn: (e: MessageEvent) => void) {
    (this.listeners[type] ??= []).push(fn);
  }
  close() {
    this.readyState = 2;
  }
  emit(type: string, data: unknown) {
    for (const fn of this.listeners[type] ?? []) fn(new MessageEvent(type, { data: JSON.stringify(data) }));
  }
}
const open = () => FakeES.all.filter((e) => e.readyState !== FakeES.CLOSED);

beforeEach(() => {
  FakeES.all = [];
  vi.stubGlobal("EventSource", FakeES);
});

const step = (name: string, status: string, seq: number, error: string | null = null) => ({
  step: name, name, seq, status, started_at: null, finished_at: null, result: null, error,
});

function Probe({ runId, kind = "disclosure" }: { runId: string; kind?: string }) {
  const p = useRunEvents(runId, kind);
  return (
    <>
      <RunProgressView kind={kind} progress={p} />
      <button type="button" onClick={p.reconnect}>시험용 다시 연결</button>
    </>
  );
}

test("외부 오류로 실패한 단계는 '다시 시도 예정'(몇 번째 시도인지)으로 보이고, 다시 실행되면 문구가 사라진다", async () => {
  mockFetch({
    "GET /api/v1/runs/R1": () =>
      json(200, { status: "running", job: { id: 1, status: "queued", attempts: 1, max_attempts: 3, run_after: "2026-12-09T07:31:00+09:00" } }),
  });
  renderApp(<Probe runId="R1" />);
  const es = FakeES.all[0]!;
  act(() => es.emit("step", step("fetched", "failed", 1, "외부 서비스 오류: 연결 실패")));
  expect(await screen.findByText(/다시 시도 예정 · 1\/3번째 시도 후/)).toBeInTheDocument();
  expect(screen.getByText(/오류: 외부 서비스 오류: 연결 실패/)).toBeInTheDocument();

  act(() => es.emit("step", step("fetched", "running", 1)));
  expect(screen.queryByText(/다시 시도 예정/)).not.toBeInTheDocument();
});

test("시도를 다 써서 run 이 끝났으면(failed) '다시 시도 예정'을 보이지 않는다", async () => {
  const fetch = mockFetch({
    "GET /api/v1/runs/R2": () =>
      json(200, { status: "failed", job: { id: 2, status: "failed", attempts: 3, max_attempts: 3, run_after: "2026-12-09T07:35:00+09:00" } }),
  });
  renderApp(<Probe runId="R2" />);
  act(() => FakeES.all[0]!.emit("step", step("fetched", "failed", 1, "외부 서비스 오류")));
  await waitFor(() => expect(fetch).toHaveBeenCalled());
  await act(async () => {});
  expect(screen.queryByText(/다시 시도 예정/)).not.toBeInTheDocument();
});

test("done 을 받은 뒤 연결이 닫히고, 그 뒤 오류 신호가 와도 '연결이 끊겼습니다'로 바꾸지 않는다", async () => {
  mockFetch({});
  renderApp(<Probe runId="R3" />);
  const es = FakeES.all[0]!;
  await act(async () => es.emit("done", { run_id: "R3", status: "pending_review" }));
  expect(es.readyState).toBe(FakeES.CLOSED);
  act(() => es.onerror?.());
  expect(screen.queryByText(/연결이 끊겼습니다/)).not.toBeInTheDocument();
});

test("'다시 연결'을 눌러도 열린 연결은 항상 하나 (앞 연결을 닫고 새로 연다)", async () => {
  mockFetch({});
  renderApp(<Probe runId="R4" />);
  for (let i = 0; i < 3; i++) await userEvent.click(screen.getByRole("button", { name: "시험용 다시 연결" }));
  expect(FakeES.all).toHaveLength(4);
  expect(open()).toHaveLength(1);
});

test("리밸런싱 화면에서 주문을 만들다가 다른 화면으로 떠나면 진행 알림 연결이 닫힌다 (작업은 서버에서 계속)", async () => {
  window.scrollTo = vi.fn() as unknown as typeof window.scrollTo;
  const fetch = mockFetch({
    "GET /api/v1/funds": () =>
      json(200, { asof: "2026-12-10", drift_threshold: 0.02, funds: [{ fund_id: "FUND-B", nav_krw: 1, cash_krw: 1, cash_weight: 0.1, n_off_target: 0, off_target: [] }] }),
    "GET /api/v1/runs?kind=rebalancing&limit=20": () => json(200, { items: [], next_cursor: null }),
    "POST /api/v1/runs": () => json(201, { run_id: "R5", job_id: 5, status: "queued", events_url: "/api/v1/runs/R5/events" }),
  });
  const { unmount } = renderApp(<Rebalancing />, { user: users.preparer });
  await userEvent.click(await screen.findByRole("button", { name: "주문 만들기" }));
  await waitFor(() => expect(FakeES.all).toHaveLength(1));
  expect(FakeES.all[0]!.url).toBe("/api/v1/runs/R5/events");
  // 실행 요청은 한 번, 요청 키를 붙여서
  const posts = fetch.mock.calls.filter(([u, i]) => String(u) === "/api/v1/runs" && i?.method === "POST");
  expect(posts).toHaveLength(1);
  expect((posts[0]![1]!.headers as Record<string, string>)["Idempotency-Key"]).toBeTruthy();

  unmount();
  expect(open()).toHaveLength(0);
});
