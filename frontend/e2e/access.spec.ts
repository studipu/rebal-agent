// 역할별 화면과 로그아웃: 열람자는 실행할 수 없고, 로그아웃하면 앞 사람의 화면·이름이 남지 않는다.
import { expect, test, login, logout, person, whoami } from "./support";

test("E04 열람자에게는 실행 버튼이 잠겨 있고 이유가 보이며, 토큰 메뉴가 없다", async ({ page }) => {
  await login(page, "viewer");
  const nav = page.getByRole("navigation", { name: "주 메뉴" });
  await expect(nav.getByRole("link", { name: /에이전트 토큰/ })).toHaveCount(0);

  await nav.getByRole("link", { name: "리밸런싱 주문" }).click();
  const buttons = page.getByRole("button", { name: "주문 만들기" });
  await expect(buttons.first()).toBeVisible();
  for (const b of await buttons.all()) await expect(b).toBeDisabled();
  await expect(page.getByText(/역할은 .*권한이 없습니다/).first()).toBeVisible();

  await nav.getByRole("link", { name: "펀드별 공시 검토" }).click();
  await expect(page.getByRole("button", { name: "공시 모아서 브리핑 만들기" })).toBeDisabled();
  await expect(page.getByText(/역할은 .*권한이 없습니다/).first()).toBeVisible();

  // 주소를 직접 쳐도 토큰 화면은 볼 수 없음
  await page.goto("/app/tokens");
  await expect(page.getByRole("note")).toContainText("이 화면을 볼 수 없습니다");
  await expect(page.getByRole("button", { name: "발급" })).toHaveCount(0);
});

test("E05 로그아웃하면 앞 사람의 화면이 남지 않고, 다음 사람은 자기 결재함에서 시작한다", async ({ page }) => {
  const author = person("author");
  const next = person("approver2");
  await login(page, "author");
  await page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "내 에이전트 토큰" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "내 에이전트 토큰" })).toBeVisible();

  await logout(page);
  await expect(page.getByText(author.name)).toHaveCount(0);
  // 뒤로 가기를 눌러도 앞 사람의 화면으로 돌아가지 않음
  await page.goBack();
  await expect(page.getByRole("heading", { name: "결재 데스크 로그인" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "내 에이전트 토큰" })).toHaveCount(0);
  await expect(page.getByText(author.name)).toHaveCount(0);

  await login(page, "approver2", { here: true });  // 로그아웃한 그 화면에서 바로 다음 사람
  await expect(page).toHaveURL(/\/app\/inbox$/);  // 앞 사람이 보던 토큰 화면으로 가지 않음
  await expect(whoami(page)).toContainText(next.name);
  await expect(whoami(page)).not.toContainText(author.name);

  // 로그인 없이 업무 주소를 직접 열면 로그인 화면. 로그인하면 그 주소로 가되, 보이는 것은 로그인한 사람의 것
  await logout(page);
  await page.goto("/app/tokens");
  await expect(page.getByRole("heading", { name: "결재 데스크 로그인" })).toBeVisible();
  await login(page, "approver2", { here: true });
  await expect(page).toHaveURL(/\/app\/tokens$/);
  await expect(page.getByRole("heading", { level: 2, name: "내 토큰" })).toBeVisible();
  await expect(page.getByRole("cell", { name: author.name })).toHaveCount(0);
});

test("E08 관리자는 토큰을 볼 수 있지만 발급할 수 없다", async ({ page }) => {
  await login(page, "admin");
  await page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "에이전트 토큰" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "에이전트 토큰" })).toBeVisible();
  await expect(page.getByRole("button", { name: "발급" })).toHaveCount(0);
  await expect(page.getByLabel(/^이름/)).toHaveCount(0);
});
