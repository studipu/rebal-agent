// 주문 문서 상세: 승인자가 먼저 볼 것(점검 결과 → 주문 내역)이 메일 원문보다 위에 온다. 통과하지 못한 검증은 펼쳐져 있다.
import { screen } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import { RunDetail } from "../pages/RunDetail";
import { json, mockFetch, renderApp } from "./utils";

const rule = (r: string, passed: boolean, severity = "block") => ({ rule: r, desc: `${r} 설명`, severity, passed, details: passed ? [] : ["사유"] });

function open(compliance: unknown, validation: unknown) {
  mockFetch({
    "/api/v1/runs/R1": () =>
      json(200, {
        run_id: "R1", kind: "rebalancing", status: "pending_review", run: { asof: "2026-12-10", meta: { fund_id: "FUND-A" } },
        artifacts: [], audit: [], steps: [], approval: null, can_decide: null, created_by: null,
        document: { kind: "order_email", title: "[주문요청] 메일 제목", text: "안녕하세요" },
        rebalancing: {
          orders: [{ side: "SELL", ticker: "011470", name: "누리바이오", quantity: "2001", ref_price: "210000", est_amount: "420210000", weight_before: "0.125", weight_after: "0.09", target_weight: "0.09", scaled: "False" }],
          compliance, validation,
        },
      }),
  });
  renderApp(<Routes><Route path="/runs/:runId" element={<RunDetail />} /></Routes>, { route: "/runs/R1" });
}

test("점검 결과 → 주문 내역 → 메일 원문 순서이고, 통과한 검증은 접혀 있다", async () => {
  open({ passed: true, results: [rule("C1", true), rule("C2", false, "warn")] }, { passed: true, results: [rule("V1", true)] });
  await screen.findByText("[주문요청] 메일 제목");
  const names = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
  const at = ["점검 결과", "주문 내역", "[주문요청] 메일 제목"].map((n) => names.indexOf(n));
  expect(at).not.toContain(-1);
  expect(at).toEqual([...at].sort((a, b) => a - b));
  expect(screen.getByText("통과 · 경고 C2")).toBeInTheDocument(); // 통과했어도 경고는 숨기지 않는다
  expect(screen.getByText("V1 설명")).not.toBeVisible();
});

test("통과하지 못한 검증은 펼쳐져 사유가 바로 보이고, 점검 기록이 없으면 통과라고 하지 않는다", async () => {
  open(null, { passed: false, results: [rule("V1", false)] });
  expect(await screen.findByText("V1 설명")).toBeVisible();
  expect(screen.getByText("통과하지 못함")).toBeInTheDocument();
  expect(screen.getByText("아직 점검하지 않음")).toBeInTheDocument();
  expect(screen.queryByText("통과")).not.toBeInTheDocument();
});
