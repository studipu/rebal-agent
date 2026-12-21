// 결재 버튼: 서버가 준 can_decide 로만 보인다. 결재할 수 없으면 서버가 준 이유(4-eyes 등)를 그대로 보여 준다.
// (서버를 실제로 부르지 않는다. 가짜 fetch 로 화면 동작만 확인)
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { RunDetail } from "../api/types";
import { ApprovalPanel } from "../components/ApprovalPanel";
import { mockFetch, problem, renderApp, users } from "./utils";

const base: Pick<RunDetail, "run_id" | "kind" | "status" | "approval" | "can_decide" | "created_by"> = {
  run_id: "R1",
  kind: "rebalancing",
  status: "pending_review",
  created_by: { id: 1, name: "김작성", role: "preparer", is_service: false },
  approval: {
    run_id: "R1",
    status: "pending_review",
    history: [{ event: "draft_created", at: "2026-12-08T09:00:00+09:00" }],
    files: { sheet: "abc123" },
    file_names: { sheet: "order_sheet.xlsx" },
    participant_ids: [1],
    unattributed_service: false,
    comment: null, decided_at: null, decided_by_id: null, export_file: null,
    on_behalf_of: null, on_behalf_of_id: null, requested_by: null, requested_by_id: 1, reviewer: null,
  },
  can_decide: { allowed: true, reason: null, warning: null },
};

test("결재할 수 있으면 승인·반려 버튼과 결재자 이름이 보인다", () => {
  mockFetch({});
  renderApp(<ApprovalPanel run={base} onChanged={() => {}} />, { user: users.approver });
  expect(screen.getByRole("button", { name: "승인" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "반려" })).toBeInTheDocument();
  expect(screen.getByText("이승인")).toBeInTheDocument();
  expect(screen.queryByText("이 문서는 결재할 수 없습니다")).not.toBeInTheDocument();
});

test("4-eyes: 내가 요청한 초안이면 버튼 없이 서버가 준 이유를 보여 준다", () => {
  mockFetch({});
  const reason = "내가 요청한 초안은 내가 결재할 수 없습니다 (4-eyes). 다른 승인자에게 맡기세요.";
  renderApp(<ApprovalPanel run={{ ...base, can_decide: { allowed: false, reason, warning: null } }} onChanged={() => {}} />, {
    user: users.approver,
  });
  expect(screen.queryByRole("button", { name: "승인" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "반려" })).not.toBeInTheDocument();
  expect(screen.getByRole("note")).toHaveTextContent("이 문서는 결재할 수 없습니다");
  expect(screen.getByRole("note")).toHaveTextContent(reason);
});

test("주의(warning)는 결재를 막지 않고 호박색 안내로 함께 보인다", () => {
  mockFetch({});
  renderApp(
    <ApprovalPanel run={{ ...base, can_decide: { allowed: true, reason: null, warning: "누가 시켰는지 기록이 없습니다." } }} onChanged={() => {}} />,
  );
  expect(screen.getByText("결재 전에 확인하세요")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "승인" })).toBeInTheDocument();
});

test("반려는 의견(사유)이 없으면 서버에 보내지 않는다", async () => {
  const fetch = mockFetch({});
  renderApp(<ApprovalPanel run={base} onChanged={() => {}} />);
  await userEvent.click(screen.getByRole("button", { name: "반려" }));
  expect(screen.getByRole("alert")).toHaveTextContent("반려 사유를 의견에 적어 주세요");
  expect(fetch).not.toHaveBeenCalled();
});

test("서버가 거절하면(409) problem+json 의 detail 을 그대로 보여 준다", async () => {
  mockFetch({ "POST /api/v1/runs/R1/approval": () => problem(409, "이미 다른 사람이 결정한 문서입니다.") });
  renderApp(<ApprovalPanel run={base} onChanged={() => {}} />);
  await userEvent.click(screen.getByRole("button", { name: "승인" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("이미 다른 사람이 결정한 문서입니다.");
});

test("승인된 문서인데 내보내기 권한이 없으면 버튼 대신 이유 한 줄", () => {
  mockFetch({});
  renderApp(
    <ApprovalPanel
      run={{ ...base, status: "approved", approval: { ...base.approval!, status: "approved", reviewer: "이승인", decided_at: "2026-12-08T10:00:00+09:00" } }}
      onChanged={() => {}}
    />,
    { user: users.viewer },
  );
  expect(screen.getByRole("img", { name: "이승인 승인" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "보관함으로 내보내기" })).not.toBeInTheDocument();
  expect(screen.getByText("열람자 역할은 보관함으로 내보낼 권한이 없습니다.")).toBeInTheDocument();
});

test("공시 브리핑에 검토가 끝나지 않은 공시가 남아 있으면 결재 전에 알린다 (막지는 않음)", () => {
  mockFetch({});
  const item = (status: string) => ({ rcept_no: status, review: { status } });
  const disclosure = { items: [item("unreviewed"), item("unreviewed"), item("follow_up"), item("reviewed")] } as unknown as RunDetail["disclosure"];
  const { unmount } = renderApp(<ApprovalPanel run={{ ...base, kind: "disclosure", disclosure }} onChanged={() => {}} />, { user: users.approver });
  expect(screen.getByText("검토가 끝나지 않은 공시가 있습니다")).toBeInTheDocument();
  expect(screen.getByText(/미확인 2건, 추가 검토 필요 1건/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "승인" })).toBeEnabled();
  unmount();
  const done = { items: [item("reviewed")] } as unknown as RunDetail["disclosure"];
  renderApp(<ApprovalPanel run={{ ...base, kind: "disclosure", disclosure: done }} onChanged={() => {}} />, { user: users.approver });
  expect(screen.queryByText("검토가 끝나지 않은 공시가 있습니다")).not.toBeInTheDocument();
});

test("도장: 세 글자 이름은 도장 안에, 더 긴 이름은 도장 아래에 적는다 (글자가 테두리를 넘지 않게)", () => {
  mockFetch({});
  const signed = (reviewer: string) => ({ ...base, status: "approved", approval: { ...base.approval!, status: "approved", reviewer } }) as typeof base;
  const { unmount } = renderApp(<ApprovalPanel run={signed("이승인")} onChanged={() => {}} />);
  expect(screen.getByRole("img", { name: "이승인 승인" })).toHaveTextContent("이승인승인");
  unmount();
  renderApp(<ApprovalPanel run={signed("시험승인1")} onChanged={() => {}} />);
  expect(screen.getByRole("img", { name: "시험승인1 승인" })).toHaveTextContent(/^승인$/);
  expect(screen.getByText("시험승인1")).toBeInTheDocument();
});
