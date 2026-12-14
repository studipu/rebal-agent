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
  const link = list.getByRole("link", { name: /유상증자결정/ });
  await expect(link).toHaveAttribute("href", /^https:\/\/dart\.fss\.or\.kr\/dsaf001\/main\.do\?rcpNo=20261208\d{6}$/);
  await expect(link).toHaveAttribute("target", "_blank");
  await expect(list.getByRole("listitem").filter({ hasText: "유상증자결정" })).toContainText("중요유상증자");

  // 키보드로 다음 종목 → 주소에 남아 새로 고쳐도 같은 종목
  await first.focus();
  await page.keyboard.press("ArrowDown");
  const second = tabs.getByRole("tab", { name: /가상바이오/ });
  await expect(second).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("list", { name: "가상바이오 공시, 최신순" }).getByRole("link", { name: /전환사채권발행결정/ })).toBeVisible();
  await expect(page).toHaveURL(/stock=990020/);
  await page.reload();
  await expect(tabs.getByRole("tab", { name: /가상바이오/ })).toHaveAttribute("aria-selected", "true");

  // 예전 화면 주소는 새 화면으로
  await page.goto("/app/disclosure");
  await expect(page).toHaveURL(/\/app\/disclosures$/);
});
