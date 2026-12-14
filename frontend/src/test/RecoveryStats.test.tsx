// 복구 지표: 서버가 센 숫자를 그대로, 사람이 읽는 말로
import { screen } from "@testing-library/react";
import { RecoveryStats } from "../components/RecoveryStats";
import { json, mockFetch, renderApp } from "./utils";

const stats = {
  since: "2026-11-15", until: "2026-12-14", n_runs: 5,
  outcomes: { info: 3, failed: 1, refused: 1 }, causes: { business_rule: 1, internal: 1 },
  auto_retry: { runs: 1, recovered: 1, exhausted: 0 },
  reruns: { count: 1, succeeded: 1, recovered_chains: 1, recovery_minutes_median: 2.5, recovery_minutes_max: 2.5 },
  not_measured: ["원인 확인 시간: 기록하지 않아 측정하지 않습니다."],
};

test("결과·원인·복구 시간을 보여 준다", async () => {
  mockFetch({ "GET /api/v1/recovery-stats": () => json(200, stats) });
  renderApp(<RecoveryStats />);
  expect(await screen.findByText(/실행 5건 기준/)).toBeInTheDocument();
  expect(screen.getByRole("row", { name: /실패 1건/ })).toBeInTheDocument();
  expect(screen.getByRole("row", { name: /업무 규칙에 따른 거절 1건/ })).toBeInTheDocument();
  expect(screen.getByText("중앙값 2.5분, 최대 2.5분 (1건)")).toBeInTheDocument();
  expect(screen.getByText(/측정하지 않음: 원인 확인 시간/)).toBeInTheDocument();
});

test("잴 수 있는 복구 사례가 없으면 그렇게 말한다", async () => {
  mockFetch({ "GET /api/v1/recovery-stats": () => json(200, { ...stats, causes: {}, reruns: { ...stats.reruns, recovery_minutes_median: null, recovery_minutes_max: null, recovered_chains: 0 } }) });
  renderApp(<RecoveryStats />);
  expect(await screen.findByText("아직 잴 수 있는 사례 없음")).toBeInTheDocument();
  expect(screen.queryByText("멈추거나 실패한 원인")).not.toBeInTheDocument();
});
