// [QA 원태] 반려는 의견(사유)이 꼭 있어야 한다 — 빈칸뿐인 의견도 사유가 아니다. 사유가 있으면 앞뒤 빈칸을 지우고 보낸다.
// (결재 요청은 가짜 fetch 로만 흉내 낸다. 실제 서버에 결재를 보내지 않는다.)
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { RunDetail } from "../api/types";
import { ApprovalPanel } from "../components/ApprovalPanel";
import { json, mockFetch, renderApp, users } from "./utils";

const run: Pick<RunDetail, "run_id" | "kind" | "status" | "approval" | "can_decide" | "created_by"> = {
  run_id: "R1",
  kind: "rebalancing",
  status: "pending_review",
  created_by: { id: 1, name: "김작성", role: "preparer", is_service: false },
  approval: {
    run_id: "R1", status: "pending_review", history: [], files: {}, file_names: {}, participant_ids: [1],
    unattributed_service: false, comment: null, decided_at: null, decided_by_id: null, export_file: null,
    on_behalf_of: null, on_behalf_of_id: null, requested_by: null, requested_by_id: 1, reviewer: null,
  },
  can_decide: { allowed: true, reason: null, warning: null },
};

test("빈칸만 적은 의견으로는 반려를 보내지 않는다", async () => {
  const fetch = mockFetch({});
  renderApp(<ApprovalPanel run={run} onChanged={() => {}} />, { user: users.approver });
  await userEvent.type(screen.getByRole("textbox"), "    ");
  await userEvent.click(screen.getByRole("button", { name: "반려" }));
  expect(screen.getByRole("alert")).toHaveTextContent("반려 사유를 의견에 적어 주세요");
  expect(fetch).not.toHaveBeenCalled();
});

test("사유를 적으면 앞뒤 빈칸을 지운 의견과 함께 반려를 보낸다", async () => {
  const fetch = mockFetch({
    "POST /api/v1/runs/R1/approval": () =>
      json(200, { run_id: "R1", status: "rejected", reviewer: "이승인", decided_at: "2026-12-09T10:00:00+09:00", comment: "수량 확인 필요" }),
  });
  const changed = vi.fn();
  renderApp(<ApprovalPanel run={run} onChanged={changed} />, { user: users.approver });
  await userEvent.type(screen.getByRole("textbox"), "  수량 확인 필요  ");
  await userEvent.click(screen.getByRole("button", { name: "반려" }));
  const call = fetch.mock.calls.find(([u]) => String(u) === "/api/v1/runs/R1/approval");
  expect(JSON.parse(String(call?.[1]?.body))).toEqual({ decision: "reject", comment: "수량 확인 필요" });
});
