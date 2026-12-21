// README 시연 녹화 (F8, 2026-12-19 갱신): 작성자가 리밸런싱 주문을 만들고(진행 단계가 실시간으로 바뀜) → 본인은 결재할 수 없음을 확인 →
// 펀드 공시에서 요약과 근거를 눌러 원문의 그 칸을 확인 → 다른 승인자가 주문을 승인(도장).
//
// 계정은 시드가 임시 폴더에 만든 가짜 계정이다. 로그인은 화면 입력 대신 API 로 해서(같은 브라우저 쿠키),
// 녹화에 이메일·비밀번호 입력 장면이 나오지 않는다. 비밀번호는 화면·로그·파일 어디에도 내지 않는다.
import fs from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

type Who = "author" | "approver1";

function credentials(who: Who): { email: string; password: string } {
  const home = process.env.E2E_REBAL_HOME;
  if (!home) throw new Error("E2E_REBAL_HOME 이 없습니다 (global-setup 이 만든다)");
  const list = (JSON.parse(fs.readFileSync(path.join(home, "state", "e2e_accounts.json"), "utf-8")) as {
    accounts: { key: string; email: string; password: string }[];
  }).accounts;
  const a = list.find((x) => x.key === who);
  if (!a) throw new Error(`시드에 ${who} 계정이 없습니다`);
  return { email: a.email, password: a.password };
}

/** 화면 입력 없이 로그인: 같은 브라우저(쿠키)로 로그인 API 를 부르고 결재함을 연다 */
async function signIn(page: Page, who: Who, baseURL: string) {
  const res = await page.request.post("/api/v1/auth/login", { data: credentials(who), headers: { Origin: baseURL } });
  expect(res.status(), "로그인 실패").toBe(200);
  await page.goto("/app/inbox");
  await expect(page.getByRole("navigation", { name: "주 메뉴" })).toBeVisible();
}

/** 화면 아래 자막 한 줄 (녹화용. 앱 화면에는 없는 것). style 은 CSSOM 으로 넣어 CSP(인라인 style 금지)에 걸리지 않는다 */
async function caption(page: Page, text: string) {
  await page.evaluate((t) => {
    let el = document.getElementById("demo-caption");
    if (!el) {
      el = document.createElement("div");
      el.id = "demo-caption";
      el.setAttribute("aria-hidden", "true");
      const s = el.style;
      s.setProperty("position", "fixed");
      s.setProperty("left", "50%");
      s.setProperty("bottom", "18px");
      s.setProperty("transform", "translateX(-50%)");
      s.setProperty("z-index", "9999");
      s.setProperty("background", "rgba(29,35,43,.92)");
      s.setProperty("color", "#fff");
      s.setProperty("padding", "8px 16px");
      s.setProperty("border-radius", "4px");
      s.setProperty("font", "500 16px/1.4 'IBM Plex Sans KR', sans-serif");
      s.setProperty("pointer-events", "none");
      document.body.appendChild(el);
    }
    el.textContent = t;
  }, text);
}

const pause = (page: Page, ms: number) => page.waitForTimeout(ms);  // 녹화용 쉼 (보는 사람이 읽을 시간)

test("README 시연 녹화", async ({ page, baseURL }) => {
  const base = baseURL!;

  // 1. 작성자: 리밸런싱 주문 만들기 → 진행 단계가 실시간으로 바뀜
  await signIn(page, "author", base);
  await page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "리밸런싱 주문" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "리밸런싱 주문" })).toBeVisible();
  await caption(page, "① 작성자가 펀드 리밸런싱 주문을 만든다");
  await pause(page, 1200);
  await page.getByRole("row", { name: /FUND-A/ }).getByRole("button", { name: "주문 만들기" }).click();
  const box = page.getByRole("region", { name: "FUND-A 주문 만들기" });
  await caption(page, "② 서버가 계산 → 한도 점검 → 검증 → 주문지 → 메일 초안을 차례로 (실시간 진행)");
  const review = box.getByRole("link", { name: "주문 검토하기" });
  await expect(review).toBeVisible();
  await pause(page, 1200);

  // 2. 문서 상세: 점검 결과·주문 표·메일 초안, 본인은 결재할 수 없음
  await review.click();
  await expect(page.getByRole("heading", { level: 1, name: /FUND-A 리밸런싱 주문/ })).toBeVisible();
  const runPath = new URL(page.url()).pathname;
  await caption(page, "③ 점검 결과와 비중 변화, 그 아래 메일 초안 — 작성자 본인은 결재할 수 없다 (4-eyes)");
  await pause(page, 2200);
  await page.getByRole("heading", { level: 2, name: "주문 내역" }).evaluate((el) => el.scrollIntoView({ block: "start", behavior: "smooth" }));
  await pause(page, 1800);

  // 3. 펀드 공시: 보유 종목을 고르면 저장된 공시가 최신순으로
  await page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "펀드 공시" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "펀드 공시" })).toBeVisible();
  await caption(page, "④ 매일 저장해 둔 공시를 펀드 보유 종목별로, 최신순으로 (가짜 DART, 가짜 요약)");
  await pause(page, 1800);
  await page.getByRole("link", { name: "유상증자결정", exact: true }).click();
  const summary = page.getByRole("region", { name: "요약" });
  await expect(summary).toBeVisible();
  await caption(page, "⑤ 요약 문장마다 원문 근거 — 근거를 확인하지 못한 문장은 코드가 뺀다");
  await pause(page, 2000);
  await summary.getByRole("button", { name: /1,000,000/ }).click();
  await expect(page.getByRole("region", { name: "저장된 원문" }).locator("mark")).toBeVisible();
  await caption(page, "⑥ 근거를 누르면 저장된 원문의 그 칸으로");
  await pause(page, 2200);

  // 4. 다른 승인자: 주문 승인 → 도장
  await page.getByRole("button", { name: "로그아웃" }).click();
  await expect(page.getByRole("heading", { name: "결재 데스크 로그인" })).toBeVisible();
  await signIn(page, "approver1", base);
  await caption(page, "⑦ 다른 승인자의 결재함");
  await pause(page, 1600);
  await page.goto(runPath);
  const panel = page.getByRole("complementary", { name: "결재" });
  await expect(panel.getByRole("button", { name: "승인" })).toBeVisible();
  await caption(page, "⑧ 승인자가 점검 결과와 비중 변화를 확인하고 승인");
  await pause(page, 1500);
  await panel.getByRole("button", { name: "승인" }).click();
  await expect(panel.getByRole("img", { name: /승인$/ })).toBeVisible();
  await caption(page, "⑨ 승인 도장 — 이제 보관함으로 내보낼 수 있다 (실제 발송은 사람이)");
  await pause(page, 2600);
});
