// 펀드 공시: 시드가 가짜 DART(가상 회사 둘, 네트워크 없음)로 저장해 둔 공시를 종목별로 본다.
import { expect, test, login } from "./support";

test("E06 펀드 보유 종목을 고르면 그 종목 공시가 최신순으로, DART 원문 링크와 함께 보인다", async ({ page }) => {
  await login(page, "author");
  await page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "펀드 공시" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "펀드 공시" })).toBeVisible();
  await expect(page.getByText(/저장된 공시 4건/)).toBeVisible();

  const tabs = page.getByRole("tablist", { name: "보유 종목" });
  const first = tabs.getByRole("tab", { name: /가상전자/ });
  await expect(first).toHaveAttribute("aria-selected", "true");
  await expect(first).toContainText("유가증권 · 전자부품");  // 업종: 가짜 회사 개황의 업종 코드 264 → 중분류 26

  const list = page.getByRole("list", { name: "가상전자 공시, 최신순" });
  await expect(list.getByRole("listitem")).toHaveCount(2);
  const link = list.getByRole("link", { name: /DART 원문 유상증자결정/ });
  await expect(link).toHaveAttribute("href", /^https:\/\/dart\.fss\.or\.kr\/dsaf001\/main\.do\?rcpNo=20261208\d{6}$/);
  await expect(link).toHaveAttribute("target", "_blank");
  await expect(list.getByRole("listitem").filter({ hasText: "유상증자결정" })).toContainText("중요유상증자");

  // 키보드로 다음 종목 → 주소에 남아 새로 고쳐도 같은 종목
  await first.focus();
  await page.keyboard.press("ArrowDown");
  const second = tabs.getByRole("tab", { name: /가상바이오/ });
  await expect(second).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("list", { name: "가상바이오 공시, 최신순" }).getByRole("link", { name: "전환사채권발행결정", exact: true })).toBeVisible();
  await expect(page).toHaveURL(/stock=990020/);
  await page.reload();
  await expect(tabs.getByRole("tab", { name: /가상바이오/ })).toHaveAttribute("aria-selected", "true");

  // 예전 화면 주소는 새 화면으로
  await page.goto("/app/disclosure");
  await expect(page).toHaveURL(/\/app\/disclosures$/);
});

test("E11 공시 제목을 누르면 저장된 원문이 표까지 앱 안에서 열리고, 목록으로 돌아오면 같은 종목이다", async ({ page }) => {
  await login(page, "viewer");
  await page.goto("/app/disclosures?fund=E2E-FUND&stock=990020");
  await page.getByRole("link", { name: "전환사채권발행결정", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: "전환사채권발행결정" })).toBeVisible();
  const doc = page.getByRole("region", { name: "저장된 원문" });
  await expect(doc.getByRole("row", { name: "사채의 권면총액 (원) 8,000,000,000" })).toBeVisible();
  await expect(doc.getByText("가상 회사의 시험용 원문입니다.")).toBeVisible();
  await expect(page.getByRole("link", { name: /DART 원문 보기/ })).toHaveAttribute("href", /rcpNo=20261208\d{6}$/);
  await page.getByRole("link", { name: /공시 목록/ }).click();
  await expect(page.getByRole("tab", { name: /가상바이오/ })).toHaveAttribute("aria-selected", "true");
});

test("E12 요약 문장의 근거를 누르면 원문의 그 칸이 칠해지고, 근거 없는 문장은 요약에 없다", async ({ page }) => {
  await login(page, "viewer");
  await page.goto("/app/disclosures?fund=E2E-FUND&stock=990010");
  const row = page.getByRole("listitem").filter({ hasText: "유상증자결정" });
  await expect(row).toContainText("보통주식 1,000,000주를 새로 발행하기로 했습니다.");
  await row.getByRole("link", { name: "유상증자결정", exact: true }).click();
  const box = page.getByRole("region", { name: "요약" });
  await expect(box).toContainText("근거를 확인하지 못한 문장 1개는 뺐습니다");
  await expect(box).not.toContainText("9,999억원");  // 가짜 요약이 지어낸 숫자
  await box.getByRole("button", { name: /보통주식 \(주\).*1,000,000/ }).click();
  const mark = page.getByRole("region", { name: "저장된 원문" }).locator("mark");
  await expect(mark).toHaveText("1,000,000");
  await expect(mark).toBeInViewport();
  await page.getByRole("button", { name: "요약으로 돌아가기" }).click();
  await expect(mark).toHaveCount(0);
});
