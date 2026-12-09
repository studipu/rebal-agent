// 진행 소식(SSE): 가짜 EventSource 로 step·done 소식을 보내면 단계 표시가 바뀌고, 끝나면 연결을 닫는다
import { act, screen } from "@testing-library/react";
import { useRunEvents, RunProgressView } from "../components/RunProgress";
import { json, mockFetch, renderApp } from "./utils";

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

beforeEach(() => {
  FakeES.all = [];
  vi.stubGlobal("EventSource", FakeES);
});

function Probe({ runId, onFinish }: { runId: string; onFinish?: (s: string) => void }) {
  const p = useRunEvents(runId, "rebalancing", onFinish);
  return <RunProgressView kind="rebalancing" progress={p} />;
}
const step = (name: string, status: string, seq: number, result: unknown = null) => ({
  step: name, name, seq, status, started_at: null, finished_at: null, result, error: null,
});
const li = (label: string) => screen.getByText(label).closest("li")!;

test("step 소식이 오면 해당 단계가 실행 중 → 끝남으로 바뀌고 요약이 붙는다", async () => {
  mockFetch({});
  const done = vi.fn();
  renderApp(<Probe runId="R9" onFinish={done} />);
  expect(FakeES.all).toHaveLength(1);
  const es = FakeES.all[0]!;
  expect(es.url).toBe("/api/v1/runs/R9/events");
  expect(li("주문 계산")).toHaveAttribute("data-s", "idle");

  act(() => es.emit("run", { run_id: "R9", status: "running" }));
  act(() => es.emit("step", step("computed", "running", 1)));
  expect(li("주문 계산")).toHaveAttribute("data-s", "running");
  expect(screen.getByText("실행 중")).toBeInTheDocument();

  act(() => es.emit("step", step("computed", "done", 1, { n_orders: 3, total_sell_krw: 1000, total_buy_krw: 900 })));
  expect(li("주문 계산")).toHaveAttribute("data-s", "done");
  expect(screen.getByText(/주문 3건/)).toBeInTheDocument();

  act(() => es.emit("step", step("compliance", "refused", 2, { blocked_by: ["C1"] })));
  expect(li("한도 점검")).toHaveAttribute("data-s", "stopped");
  expect(screen.getByText("위반 C1")).toBeInTheDocument();

  await act(async () => es.emit("done", { run_id: "R9", status: "refused" }));
  expect(es.readyState).toBe(FakeES.CLOSED);
  expect(done).toHaveBeenCalledWith("refused", expect.anything());
  // 실행되지 않은 단계는 "실행하지 않음"
  expect(li("주문지 작성")).toHaveTextContent("실행하지 않음");
});

test("화면을 떠나면 연결을 닫는다 (연결이 쌓이지 않게)", () => {
  mockFetch({ "GET /api/v1/runs/R9": () => json(200, {}) });
  const { unmount } = renderApp(<Probe runId="R9" />);
  const es = FakeES.all[0]!;
  unmount();
  expect(es.readyState).toBe(FakeES.CLOSED);
});
