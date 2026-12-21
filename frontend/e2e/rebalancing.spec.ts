// 리밸런싱 주문: 작성 → 진행 표시(SSE) → 본인은 결재 못 함 → 다른 승인자가 승인·반려 → 내려받기 → 기록.
// 시험마다 다른 펀드를 쓴다 (FUND-A 승인, FUND-B 반려, FUND-C 한도 위반 차단) → 시험끼리 서로의 문서를 건드리지 않는다.
import type { Page } from "@playwright/test";
import fs from "node:fs";
import { expect, test, assertOrderedProgress, assertStepwise, login, logout, person, recordSteps, runIdOf, stepLog, steps } from "./support";

/** 작성자가 펀드의 "주문 만들기"를 누르고, 진행 상자에서 단계가 끝날 때까지 지켜본다. 끝나면 진행 상자를 돌려준다. */
async function makeOrder(page: Page, fund: string) {
  await page.goto("/app/rebalancing");
  await expect(page.getByRole("heading", { level: 1, name: "리밸런싱 주문" })).toBeVisible();
  await recordSteps(page);
  await page.getByRole("row", { name: new RegExp(fund) }).getByRole("button", { name: "주문 만들기" }).click();
  const box = page.getByRole("region", { name: `${fund} 주문 만들기` });
  await expect(box).toBeVisible();
  return box;
}

test("E01 작성자가 만든 주문을 다른 승인자가 승인하고, 승인 뒤 파일을 내려받으며 기록에 남는다", async ({ page }, info) => {
  const author = person("author");
  const approver = person("approver1");

  await login(page, "author");
  const box = await makeOrder(page, "FUND-A");

  // 다섯 단계가 모두 끝나고 결재 대기로 올라감
  await expect(steps(box)).toHaveCount(5);
  for (const li of await steps(box).all()) await expect(li).toHaveAttribute("data-s", "done");
  const review = box.getByRole("link", { name: "주문 검토하기" });
  await expect(review).toBeVisible();
  await expect(box.getByText("결재 대기로 올라갔습니다.")).toBeVisible();

  // 진행 표시가 앞 단계부터 차례로 바뀌었음 (한 번 끝난 단계가 되돌아가지 않음)
  // M52: 진행 표시가 한 단계씩 바뀜 — "진행 중 → 끝남" 중간 상태를 단계 수-1 번 이상 봄 (서버는 단계마다 기본 800ms 기다림)
  const log = await stepLog(page);
  assertOrderedProgress(log);
  assertStepwise(log, 4);
  info.annotations.push({ type: "단계 표시 변화", description: log.map((r) => r.join("/")).join(" → ") });

  // 작성자 본인: 결재 버튼 대신 사유
  await review.click();
  await expect(page.getByRole("heading", { level: 1, name: /FUND-A 리밸런싱 주문/ })).toBeVisible();
  const runId = runIdOf(page);
  const panel = page.getByRole("complementary", { name: "결재" });
  await expect(panel.getByRole("group", { name: "결재란" })).toContainText(author.name);
  await expect(panel.getByRole("group", { name: "결재란" })).toContainText("검토 대기");
  await expect(panel.getByRole("note")).toContainText("이 문서는 결재할 수 없습니다");
  await expect(panel.getByRole("button", { name: "승인" })).toHaveCount(0);
  await expect(panel.getByRole("button", { name: "반려" })).toHaveCount(0);

  // 로그아웃 → 다른 승인자
  await logout(page);
  await login(page, "approver1", { here: true });
  await expect(page).toHaveURL(/\/app\/inbox$/);  // 앞 사람이 보던 문서로 이어지지 않음
  await page.goto(`/app/runs/${encodeURIComponent(runId)}`);
  await expect(panel.getByRole("button", { name: "승인" })).toBeVisible();
  await expect(panel).toContainText(approver.name);  // 결재자 = 로그인한 사람 (입력받지 않음)
  await panel.getByRole("button", { name: "승인" }).click();

  // 도장: "시험승인1 승인"
  await expect(panel.getByRole("img", { name: `${approver.name} 승인` })).toBeVisible();
  await expect(page.getByText("승인했습니다.")).toBeVisible();
  await expect(panel.getByRole("button", { name: "승인" })).toHaveCount(0);

  // 결재 기록: 초안 작성 → 승인(승인자, 화면). 작성자 이름은 결재란 "작성" 칸에 (위에서 확인)
  const history = panel.getByRole("listitem");
  await expect(history.filter({ hasText: "초안 작성" })).toHaveCount(1);
  await expect(history.filter({ hasText: "승인 ·" })).toContainText(`${approver.name} (화면)`);

  // 내려받기: 주문지 파일이 실제로 받아지고 비어 있지 않음
  const files = page.getByLabel("파일 내려받기");
  const link = files.getByRole("link", { name: "order_sheet.xlsx" });
  await expect(link).toBeVisible();
  const [dl] = await Promise.all([page.waitForEvent("download"), link.click()]);
  expect(dl.suggestedFilename()).toBe(`${runId}_order_sheet.xlsx`);
  const saved = info.outputPath("order_sheet.xlsx");
  await dl.saveAs(saved);
  const head = fs.readFileSync(saved).subarray(0, 2).toString("latin1");
  expect(head, "xlsx(zip) 파일이어야 함").toBe("PK");

  // 이 문서의 실행 기록(감사 기록)에 승인이 사람(화면)으로 남음
  const audit = page.getByRole("table").filter({ has: page.getByRole("columnheader", { name: "무엇을" }) });
  await expect(audit.getByRole("row").filter({ hasText: approver.name })).not.toHaveCount(0);

  // 전체 실행 기록 화면에도 남음
  await page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "실행 기록" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "실행 기록" })).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: approver.name }).first()).toBeVisible();
});

test("E02 승인자가 사유 없이 반려하면 막히고, 사유를 적으면 반려되어 기록에 사유가 남는다", async ({ page }) => {
  const approver = person("approver2");
  await login(page, "author");
  const box = await makeOrder(page, "FUND-B");
  await box.getByRole("link", { name: "주문 검토하기" }).click();
  const runId = runIdOf(page);
  await logout(page);

  await login(page, "approver2");
  await page.goto(`/app/runs/${encodeURIComponent(runId)}`);
  const panel = page.getByRole("complementary", { name: "결재" });
  await panel.getByRole("button", { name: "반려" }).click();
  await expect(panel.getByRole("alert")).toContainText("반려 사유를 의견에 적어 주세요");
  await expect(panel.getByRole("group", { name: "결재란" })).toContainText("검토 대기");  // 아직 그대로

  const reason = "E2E 시험: 현금 비중 재확인 필요";
  await panel.getByLabel("의견").fill(reason);
  await panel.getByRole("button", { name: "반려" }).click();
  await expect(page.getByText("반려했습니다.")).toBeVisible();
  await expect(panel.getByRole("group", { name: "결재란" })).toContainText(approver.name);
  await expect(panel.getByRole("button", { name: "승인" })).toHaveCount(0);
  const rejected = panel.getByRole("listitem").filter({ hasText: "반려 ·" });
  await expect(rejected).toContainText(approver.name);
  await expect(rejected).toContainText(reason);
});

test("E03 한도 위반 펀드는 한도 점검에서 멈추고 사유가 보이며, 결재할 수 없다", async ({ page }) => {
  await login(page, "author");
  const box = await makeOrder(page, "FUND-C");

  const items = steps(box);
  await expect(items.nth(1)).toHaveAttribute("data-s", "stopped");  // 한도 점검
  await expect(items.nth(1)).toContainText("한도 점검");
  await expect(items.nth(1)).toContainText(/위반|C1/);
  await expect(items.nth(0)).toHaveAttribute("data-s", "done");     // 주문 계산은 끝남
  for (const i of [2, 3, 4]) await expect(items.nth(i)).not.toHaveAttribute("data-s", "done");
  await expect(box.getByText("한도·검증 실패는 화면에서 우회할 수 없습니다", { exact: false })).toBeVisible();
  await expect(box.getByRole("link", { name: "주문 검토하기" })).toHaveCount(0);
  assertOrderedProgress(await stepLog(page));

  await box.getByRole("link", { name: "차단 사유 보기" }).click();
  const panel = page.getByRole("complementary", { name: "결재" });
  await expect(panel.getByRole("group", { name: "결재란" })).toContainText("결재 불가");
  await expect(panel.getByRole("button", { name: "승인" })).toHaveCount(0);
  await expect(page.getByLabel("파일 내려받기").getByRole("link", { name: "order_sheet.xlsx" })).toHaveCount(0);
  await expect(page.getByText("한도 점검 또는 검증을 통과하지 못해", { exact: false })).toHaveCount(0); // 안내가 겹치지 않게
  // 실행 결과 안내(15-2): 업무 규칙 거절 · 완료된 단계 · 다시 시도로 우회하지 않음
  const note = page.getByRole("region", { name: "실행 결과 안내" });
  await expect(note).toContainText("규칙에 따라 멈춤 · 업무 규칙에 따른 거절");
  await expect(note).toContainText("한도 위반 C1: 주문지를 만들 수 없음"); // 규칙 이름만 (['C1'] 같은 코드 표기 없이)
  await expect(note).toContainText("완료된 단계: 주문 계산");
  await expect(note).toContainText("우회하지 않습니다");
  await page.screenshot({ path: test.info().outputPath("e03-recovery.png"), fullPage: false });
  // 복구 지표(15-2): 실행 기록 화면에 이 거절이 원인별로 잡힌다
  await page.getByRole("link", { name: "실행 기록" }).click();
  const stats = page.getByRole("region", { name: "복구 지표" });
  await expect(stats.getByRole("row", { name: /업무 규칙에 따른 거절 \d+건/ })).toBeVisible();
  await stats.scrollIntoViewIfNeeded();
  await page.screenshot({ path: test.info().outputPath("e03-stats.png"), fullPage: false });
});
