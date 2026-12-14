// README 용 시연 녹화 설정 (F8). 일반 E2E(`npm run e2e`, CI)와 분리된 설정 — testDir 이 이 폴더라 e2e 와 섞이지 않는다.
// 실행: frontend/ 에서 `npm run build` 다음 `npm run demo:record` → docs/demo.gif
//
// 서버·데이터는 E2E 와 똑같이 e2e/global-setup.ts 가 만든다: 새 임시 REBAL_HOME + 빈 DB + 가짜 계정·가짜 DART, 포트 8767.
// 끝나면 같은 정리 함수가 서버를 끄고 임시 폴더를 지운다. 실제 DB·8765·실제 계정은 쓰지 않는다.
import { defineConfig, devices } from "@playwright/test";
import { PORT } from "../e2e/global-setup";

// 단계 사이 기다림: 진행 단계가 하나씩 바뀌는 것이 보이도록 (보기 좋은 속도)
process.env.REBAL_E2E_STEP_DELAY_MS ??= "650";

export const VIEW = { width: 1280, height: 800 };

export default defineConfig({
  testDir: ".",
  testMatch: "record.ts",
  workers: 1,
  retries: 0,
  timeout: 180_000,
  expect: { timeout: 20_000 },
  reporter: [["list"]],
  outputDir: "out",                  // 원본 영상(webm). .gitignore 로 올리지 않는다
  globalSetup: "../e2e/global-setup.ts",
  use: {
    ...devices["Desktop Chrome"],
    baseURL: `http://127.0.0.1:${PORT}`,
    locale: "ko-KR",
    timezoneId: "Asia/Seoul",
    viewport: VIEW,
    deviceScaleFactor: 1,
    video: { mode: "on", size: VIEW },
    trace: "off",
    screenshot: "off",
    launchOptions: { slowMo: 120 },  // 클릭이 눈에 보이는 속도
  },
});
