// 화면 폭: 어느 폭에서도 화면이 옆으로 밀리지 않고, "주문 만들기" 버튼과 지금 메뉴가 화면 안에 보인다. (문서를 만들지 않는다)
import type { Locator, Page } from "@playwright/test";
import { expect, login, test } from "./support";

async function insideX(page: Page, el: Locator, what: string) {
  const b = await el.boundingBox();
  expect(b, what).not.toBeNull();
  expect(b!.x, what).toBeGreaterThanOrEqual(0);
  expect(b!.x + b!.width, what).toBeLessThanOrEqual(page.viewportSize()!.width);
}

test("E13 휴대폰·작은 창·넓은 화면에서 주요 버튼과 지금 메뉴가 화면 밖으로 밀리지 않는다", async ({ page }, info) => {
  await login(page, "author");
  for (const width of [390, 700, 900, 1120, 1160, 1280]) {
    await page.setViewportSize({ width, height: 844 });
    for (const path of ["inbox", "rebalancing", "disclosures", "audit", "tokens"]) {
      await page.goto(`/app/${path}`);
      const here = page.getByRole("navigation", { name: "주 메뉴" }).locator('[aria-current="page"]');
      await expect(here).toBeVisible();
      await insideX(page, here, `${path} ${width}px 지금 메뉴`);
      if (path === "rebalancing") {
        const buttons = page.getByRole("row").getByRole("button", { name: "주문 만들기" });
        await expect(buttons).toHaveCount(3);
        for (const b of await buttons.all()) await insideX(page, b, `${width}px 주문 만들기`);
        // 줄을 쌓아도 표로 읽힌다
        await expect(page.getByRole("row", { name: /FUND-A/ }).getByRole("cell")).toHaveCount(5);
        await page.screenshot({ path: info.outputPath(`rebalancing-${width}.png`) });
      }
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${path} ${width}px 가로 넘침`).toBeLessThanOrEqual(0);
    }
  }
});
