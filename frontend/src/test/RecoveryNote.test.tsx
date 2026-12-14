// 실패·대체 처리 안내: 서버가 준 문장을 그대로 보여 준다. 다시 시도 대기면 다음 시도 시각, 원인·영향·할 일.
import { screen } from "@testing-library/react";
import type { Recovery } from "../api/types";
import { RecoveryNote } from "../components/RecoveryNote";
import { renderApp } from "./utils";

const base: Recovery = {
  state: "retry_wait", title: "다시 시도 대기", cause: "external_temporary", cause_label: "외부 서비스 일시 장애",
  message: "주문 계산 단계에서 외부 서비스 일시 장애가 있었습니다: 외부 서비스 오류: 외부 서비스가 HTTP 500 로 응답",
  impact: "완료된 단계(없음)는 다시 하지 않고, 멈춘 단계부터 이어서 합니다.",
  action: "잠시 뒤 자동으로 다시 시도합니다.", step: "computed", done_steps: [],
  attempts: 1, max_attempts: 3, next_retry_at: "2026-12-14T15:00:30+09:00",
};

test("다시 시도 대기: 원인·다음 시도 시각·영향·할 일", () => {
  renderApp(<RecoveryNote rec={base} />);
  const box = screen.getByRole("region", { name: "실행 결과 안내" });
  expect(box).toHaveTextContent("다시 시도 대기 · 외부 서비스 일시 장애");
  expect(box).toHaveTextContent("다음 시도: 12-14 15:00 이후 (1/3번째 시도 후)");
  expect(box).toHaveTextContent("영향 완료된 단계(없음)");
  expect(box).toHaveTextContent("할 일 잠시 뒤 자동으로");
  expect(screen.queryByRole("button")).not.toBeInTheDocument(); // 1단계는 읽기 전용
});

test("일부 대체 처리는 원인 종류 없이 완료로 알린다", () => {
  renderApp(<RecoveryNote rec={{ ...base, state: "fallback", title: "완료 · 일부는 대체 처리", cause: null, cause_label: null, next_retry_at: null, message: "템플릿으로 작성했습니다." }} />);
  expect(screen.getByRole("region", { name: "실행 결과 안내" })).toHaveTextContent(/^완료 · 일부는 대체 처리템플릿/);
  expect(screen.queryByText(/다음 시도/)).not.toBeInTheDocument();
});

test("안내가 없으면 아무것도 그리지 않는다", () => {
  renderApp(<RecoveryNote rec={null} />);
  expect(screen.queryByRole("region", { name: "실행 결과 안내" })).not.toBeInTheDocument();
});
