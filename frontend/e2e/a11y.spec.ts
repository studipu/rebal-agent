// 접근성 자동 점검 (axe-core): 화면마다 한 번씩, 심각(serious)·치명(critical) 위반이 있으면 실패.
// 덜 심각한 것(moderate·minor)은 실패시키지 않고 시험 결과의 메모(annotation)로만 남긴다.
// 점검 대상: 로그인, 결재함, 공시 브리핑, 리밸런싱, 문서 상세(결재 대기·승인 후), 실행 기록, 토큰.
// 문서는 이 시험이 직접 만든다(FUND-A 주문 한 건). 다른 시험은 자기 run 을 따로 만들어 쓰므로 서로 건드리지 않는다.
import AxeBuilder from "@axe-core/playwright";
import type { Page, TestInfo } from "@playwright/test";
import { expect, login, logout, person, runIdOf, test } from "./support";

/** 지금 화면을 axe 로 점검한다. WCAG 2.1 A·AA 규칙. serious·critical 이 하나라도 있으면 실패 */
async function checkA11y(page: Page, info: TestInfo, screen: string) {
  // 움직임(도장 찍기 등)이 끝난 뒤에 점검한다 — 투명도가 바뀌는 중간에 재면 글자 대비가 실제보다 낮게 나온다
  await page.waitForFunction(() => document.getAnimations().every((a) => a.playState !== "running" || a.effect?.getTiming().iterations === Infinity));
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  const line = (v: (typeof result.violations)[number]) =>
    `${v.impact} ${v.id}: ${v.help} — ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`;
  const severe = result.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  const mild = result.violations.filter((v) => !severe.includes(v));
  if (mild.length) info.annotations.push({ type: `접근성 참고 (${screen})`, description: mild.map(line).join("\n") });
  expect(severe.map(line), `${screen}: 심각한 접근성 위반`).toEqual([]);
}

test("A01 화면별 접근성 점검 (serious·critical 없음)", async ({ page }, info) => {
  const approver = person("approver1");

  // 로그인 화면 (실패 문구가 보이는 상태까지)
  await page.goto("/app/login");
  await expect(page.getByRole("heading", { name: "결재 데스크 로그인" })).toBeVisible();
  await checkA11y(page, info, "로그인");
  await page.getByRole("button", { name: "로그인" }).click();  // 빈 칸 → 화면 안 오류 문구
  await expect(page.getByRole("alert")).toBeVisible();
  await checkA11y(page, info, "로그인 (오류 문구)");

  // 작성자: 결재함 → 공시 → 리밸런싱(주문 만들기) → 문서 상세(결재 대기) → 실행 기록 → 토큰
  await login(page, "author");
  await expect(page.getByRole("heading", { level: 1, name: /결재할 문서/ })).toBeVisible();
  await checkA11y(page, info, "결재함");

  const nav = page.getByRole("navigation", { name: "주 메뉴" });
  await nav.getByRole("link", { name: "펀드 공시" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "펀드 공시" })).toBeVisible();
  await expect(page.getByRole("list", { name: "가상전자 공시, 최신순" })).toBeVisible();
  await checkA11y(page, info, "펀드 공시");
  await page.getByRole("link", { name: "유상증자결정", exact: true }).click();
  await expect(page.getByRole("region", { name: "저장된 원문" })).toBeVisible();
  await page.getByRole("button", { name: /1,000,000.*원문에서 보기/ }).click();
  await checkA11y(page, info, "공시 원문과 요약 근거");

  await nav.getByRole("link", { name: "리밸런싱 주문" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "리밸런싱 주문" })).toBeVisible();
  await checkA11y(page, info, "리밸런싱");
  await page.getByRole("row", { name: /FUND-A/ }).getByRole("button", { name: "주문 만들기" }).click();
  const box = page.getByRole("region", { name: "FUND-A 주문 만들기" });
  const review = box.getByRole("link", { name: "주문 검토하기" });
  await expect(review).toBeVisible();
  await checkA11y(page, info, "리밸런싱 (진행 끝)");

  await review.click();
  await expect(page.getByRole("heading", { level: 1, name: /FUND-A 리밸런싱 주문/ })).toBeVisible();
  const runId = runIdOf(page);
  const panel = page.getByRole("complementary", { name: "결재" });
  await expect(panel.getByRole("note")).toContainText("이 문서는 결재할 수 없습니다");
  await checkA11y(page, info, "문서 상세 (결재 대기, 작성자)");

  await nav.getByRole("link", { name: "실행 기록" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "실행 기록" })).toBeVisible();
  await checkA11y(page, info, "실행 기록");

  await nav.getByRole("link", { name: "내 에이전트 토큰" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "내 에이전트 토큰" })).toBeVisible();
  await checkA11y(page, info, "토큰");
  await logout(page);

  // 다른 승인자: 결재 대기(버튼 있음) → 승인 후(도장)
  await login(page, "approver1");
  await page.goto(`/app/runs/${encodeURIComponent(runId)}`);
  await expect(panel.getByRole("button", { name: "승인" })).toBeVisible();
  await checkA11y(page, info, "문서 상세 (결재 대기, 승인자)");
  await panel.getByRole("button", { name: "승인" }).click();
  await expect(panel.getByRole("img", { name: `${approver.name} 승인` })).toBeVisible();
  await checkA11y(page, info, "문서 상세 (승인 후)");
});
