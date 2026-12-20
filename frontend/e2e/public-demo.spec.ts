// 공개 시연 모드(npm run e2e:public): 비밀번호 없이 둘러보기 → 공시·요약은 보이고, 바꾸는 일은 서버가 막는다.
import { expect, test } from "./support";

test("P01 둘러보기로 들어가 공시 요약을 보고, 실행·비밀번호 로그인은 막혀 있다", async ({ page, baseURL }) => {
  await page.goto("/app/login");
  await expect(page.getByRole("heading", { name: "결재 데스크 둘러보기" })).toBeVisible();
  await expect(page.getByLabel("비밀번호")).toHaveCount(0);
  await page.getByRole("button", { name: "둘러보기" }).click();
  await expect(page.getByRole("navigation", { name: "주 메뉴" })).toBeVisible();
  await expect(page.getByText("공개 시연 · 읽기 전용")).toBeVisible();
  await expect(page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: /토큰/ })).toHaveCount(0);

  await page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "펀드 공시" }).click();
  await page.getByRole("link", { name: "유상증자결정", exact: true }).click();
  await expect(page.getByRole("region", { name: "요약" })).toContainText("보통주식 1,000,000주");

  await page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "리밸런싱 주문" }).click();
  for (const b of await page.getByRole("button", { name: "주문 만들기" }).all()) await expect(b).toBeDisabled();

  // 화면을 거치지 않고 직접 보내도 서버가 막는다 (로그인한 쿠키 그대로)
  const run = await page.request.post("/api/v1/runs", { data: { kind: "rebalancing", fund_id: "FUND-A" }, headers: { Origin: baseURL! } });
  expect(run.status()).toBe(403);
  const pw = await page.request.post("/api/v1/auth/login", { data: { email: "viewer@e2e.test", password: "x" }, headers: { Origin: baseURL! } });
  expect(pw.status()).toBe(403);
});
