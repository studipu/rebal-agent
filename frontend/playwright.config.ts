// E2E 시험 설정 (F7, Playwright). 실행: frontend/ 에서 `npm run build` 다음 `npm run e2e`
//
// 시험마다 **새 임시 폴더(REBAL_HOME)와 빈 DB** 를 쓴다. 실제 state/rebal.db, Docker 시연 DB(rebal_demo), 8765·8766 은 쓰지 않는다.
// 임시 폴더·시드·서버(8767)·정리는 e2e/global-setup.ts 가 맡는다 (시험을 실제로 돌릴 때만. `--list` 에서는 아무것도 만들지 않음).
// DB: E2E_DATABASE_URL 이 있으면 그 DB (rebal_e2e / rebal_<이름>_e2e 만 — 시드가 검사), 없으면 임시 폴더 안 SQLite.
//     셸의 REBAL_DATABASE_URL 은 쓰지 않는다 (개발 DB 로 새지 않게).
// 비밀번호는 실행마다 무작위(시드가 만듦). 로컬에서 실패한 시험의 trace 에는 이 가짜 비밀번호가 남을 수 있어 CI 에서는 trace 를 끈다.
import { defineConfig, devices } from "@playwright/test";
import { PORT } from "./e2e/global-setup";

export default defineConfig({
  testDir: "./e2e",
  // 공개 시연 모드 서버(E2E_PUBLIC_DEMO=1)에서는 그 시험만, 일반 서버에서는 그 시험을 빼고 돈다
  ...(process.env.E2E_PUBLIC_DEMO === "1" ? { testMatch: "public-demo.spec.ts" } : { testIgnore: "public-demo.spec.ts" }),
  // 서버 하나·작업 워커 하나를 함께 쓰므로 한 번에 한 시험씩 (시험끼리는 서로 다른 펀드·run 을 써서 독립)
  workers: 1,
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: 0,                       // 흔들리는 시험을 재시도로 감추지 않는다
  timeout: 60_000,
  expect: { timeout: 15_000 },      // 고정 대기 대신 expect 의 자동 대기
  reporter: [["list"], ["html", { outputFolder: "playwright-report", open: "never" }]],
  outputDir: "test-results",
  globalSetup: "./e2e/global-setup.ts",
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
    trace: process.env.CI ? "off" : "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
    acceptDownloads: true,
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
