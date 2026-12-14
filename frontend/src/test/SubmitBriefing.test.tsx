// 공식 배포 결재 요청(제출) 영역: 막지는 않고 알릴 것을 알린다.
// - 검토가 끝나지 않은 공시가 남아 있으면 경고
// - 승인자가 예약 초안을 직접 올리면 그 사람은 결재에서 빠진다는 안내 (서버의 4-eyes 와 같은 규칙)
import { screen } from "@testing-library/react";
import type { RunDetail } from "../api/types";
import { SubmitBriefing } from "../components/BriefingReview";
import { mockFetch, renderApp, users } from "./utils";

const item = (status: string) => ({ rcept_no: status, review: { status } });

function draft(statuses: string[]): RunDetail {
  return {
    run_id: "D1",
    kind: "disclosure",
    status: "draft",
    approval: { status: "draft", requested_by_id: 99, on_behalf_of_id: null, requested_by: { id: 99, name: "예약 실행", role: "scheduler", is_service: true } },
    disclosure: { items: statuses.map(item) },
  } as unknown as RunDetail;
}

test("미확인 공시가 남아 있으면 제출 전에 알리고, 승인자에게는 결재에서 빠진다고 안내한다", () => {
  mockFetch({});
  renderApp(<SubmitBriefing run={draft(["unreviewed", "reviewed"])} />, { user: users.approver });
  expect(screen.getByText("검토가 끝나지 않은 공시가 있습니다")).toBeInTheDocument();
  expect(screen.getByText(/미확인 1건\./)).toBeInTheDocument();
  expect(screen.getByText(/결재를 요청한 사람은 이 결재를 할 수 없습니다/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "공식 배포 결재 요청" })).toBeEnabled();
});

test("모두 확인했으면 경고가 없고, 작성자에게는 4-eyes 안내도 없다", () => {
  mockFetch({});
  renderApp(<SubmitBriefing run={draft(["reviewed"])} />, { user: users.preparer });
  expect(screen.queryByText("검토가 끝나지 않은 공시가 있습니다")).not.toBeInTheDocument();
  expect(screen.queryByText(/결재를 요청한 사람은/)).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "공식 배포 결재 요청" })).toBeInTheDocument();
});
