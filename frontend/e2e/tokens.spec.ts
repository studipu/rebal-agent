// 에이전트 토큰: 발급 직후 원문이 한 번만 보이고, 지우거나 화면을 다시 열면 다시 볼 수 없다.
// 토큰은 이 시험의 임시 DB 안에서만 만들어지고, 원문은 어디에도 출력하지 않는다 (길이·형식만 확인).
import type { Page } from "@playwright/test";
import { expect, test, login } from "./support";

// 원문이 화면 어디에 남았는지는 참/거짓만 돌려받는다 (실패 메시지·trace 에 원문이 찍히지 않게)
const showsRaw = (page: Page, raw: string) => page.evaluate((r) => document.body.innerText.includes(r), raw);
// 브라우저 저장소(localStorage·sessionStorage)에 원문이 들어갔는지
const storedRaw = (page: Page, raw: string) =>
  page.evaluate((r) => {
    const all = [localStorage, sessionStorage].flatMap((st) => Object.keys(st).map((k) => `${k}=${st.getItem(k) ?? ""}`));
    return all.some((x) => x.includes(r));
  }, raw);

test("E07 토큰 원문은 발급 직후 한 번만 보이고, 지우면 다시 볼 수 없다", async ({ page }, info) => {
  await login(page, "author");
  await page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "내 에이전트 토큰" }).click();
  const name = `E2E 노트북 ${info.repeatEachIndex}`;
  await page.getByLabel(/^이름/).fill(name);
  await page.getByRole("button", { name: "발급" }).click();

  const value = page.getByTestId("token-value");
  await expect(value).toBeVisible();
  const raw = (await value.textContent()) ?? "";
  expect(raw.length, "토큰 원문이 충분히 길어야 함").toBeGreaterThanOrEqual(20);
  expect(/\s/.test(raw), "토큰 원문에 공백이 없어야 함").toBe(false);
  await expect(page.getByRole("row", { name: new RegExp(name) })).toContainText("사용 중");
  expect(await storedRaw(page, raw), "원문이 브라우저 저장소에 들어감").toBe(false);

  await page.getByRole("button", { name: "저장했어요 (값 지우기)" }).click();
  await expect(value).toHaveCount(0);
  expect(await showsRaw(page, raw), "지운 뒤에도 원문이 화면에 남음").toBe(false);

  // 화면을 다시 열어도 원문은 없음 (목록에는 이름만)
  await page.reload();
  await expect(page.getByRole("row", { name: new RegExp(name) })).toBeVisible();
  await expect(page.getByTestId("token-value")).toHaveCount(0);
  expect(await showsRaw(page, raw), "다시 연 화면에 원문이 보임").toBe(false);
});

test("E09 토큰 원문은 다른 화면에 갔다가 뒤로 가기로 돌아와도 다시 보이지 않는다", async ({ page }, info) => {
  await login(page, "approver2");
  const nav = page.getByRole("navigation", { name: "주 메뉴" });
  await nav.getByRole("link", { name: "내 에이전트 토큰" }).click();
  await page.getByLabel(/^이름/).fill(`E2E 뒤로가기 ${info.repeatEachIndex}`);
  await page.getByRole("button", { name: "발급" }).click();
  const value = page.getByTestId("token-value");
  await expect(value).toBeVisible();
  const raw = (await value.textContent()) ?? "";

  // "저장했어요"를 누르지 않고 떠났다가 뒤로 → 앞으로 → 뒤로
  await nav.getByRole("link", { name: "결재함" }).click();
  await expect(page).toHaveURL(/\/app\/inbox$/);
  // 주소가 먼저 바뀌고 화면은 조금 뒤에 바뀔 수 있다 → 결재함 제목이 보일 때까지 기다린다
  await expect(page.getByRole("heading", { level: 1, name: /결재할 문서/ })).toBeVisible();
  await expect(page.getByTestId("token-value")).toHaveCount(0);
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1, name: "내 에이전트 토큰" })).toBeVisible();
  await expect(page.getByTestId("token-value")).toHaveCount(0);
  await page.goForward();
  await expect(page.getByRole("heading", { level: 1, name: /결재할 문서/ })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1, name: "내 에이전트 토큰" })).toBeVisible();
  await expect(page.getByTestId("token-value")).toHaveCount(0);
  expect(await showsRaw(page, raw), "뒤로 가기 뒤 원문이 보임").toBe(false);
  expect(await storedRaw(page, raw), "원문이 브라우저 저장소에 들어감").toBe(false);
});
