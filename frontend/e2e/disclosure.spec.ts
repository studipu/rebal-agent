// 공시 브리핑: 가짜 DART(고정 가상 공시, 네트워크 없음)로 브리핑을 만들고 다른 승인자가 승인한다.
import { expect, test, assertOrderedProgress, assertStepwise, login, logout, person, recordSteps, runIdOf, stepLog, steps } from "./support";

// 가짜 DART 는 기준일마다 새 공시를 낸다. 같은 기준일을 다시 돌리면 0건이라, 반복 실행(--repeat-each)마다 기준일을 바꾼다
function asofFor(repeat: number): string {
  const d = new Date(Date.UTC(2026, 11, 8 - repeat));  // 2026-12-08 부터 하루씩 앞으로
  return d.toISOString().slice(0, 10);
}

test("E06 작성자가 공시 브리핑을 만들고, 다른 승인자가 승인한다", async ({ page }, info) => {
  const approver = person("approver1");
  await login(page, "author");
  await page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "공시 브리핑" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "관심 종목 공시 브리핑" })).toBeVisible();
  await expect(page.getByText("DART 키가 없습니다.")).toHaveCount(0);  // 가짜 DART 가 켜져 있음

  await page.getByLabel("기준일").fill(asofFor(info.repeatEachIndex));
  await recordSteps(page);
  await page.getByRole("button", { name: "공시 모아서 브리핑 만들기" }).click();
  const box = page.getByRole("region", { name: "브리핑 만들기" });
  await expect(steps(box)).toHaveCount(3);
  for (const li of await steps(box).all()) await expect(li).toHaveAttribute("data-s", "done");
  const log = await stepLog(page);
  assertOrderedProgress(log);
  assertStepwise(log, 2);  // M52: 세 단계 → 중간 상태 2번 이상
  info.annotations.push({ type: "단계 표시 변화", description: log.map((r) => r.join("/")).join(" → ") });

  await box.getByRole("link", { name: "브리핑 검토하기" }).click();
  await expect(page.getByRole("heading", { level: 1, name: /관심 종목 공시 브리핑/ })).toBeVisible();
  await expect(page.getByText("가상전자").first()).toBeVisible();  // 가상 회사의 공시가 브리핑에 들어감
  const runId = runIdOf(page);
  const panel = page.getByRole("complementary", { name: "결재" });
  await expect(panel.getByRole("button", { name: "승인" })).toHaveCount(0);  // 본인은 결재 못 함

  await logout(page);
  await login(page, "approver1");
  await page.goto(`/app/runs/${encodeURIComponent(runId)}`);
  await panel.getByRole("button", { name: "승인" }).click();
  await expect(panel.getByRole("img", { name: `${approver.name} 승인` })).toBeVisible();
  await expect(page.getByLabel("파일 내려받기").getByRole("link", { name: "briefing.md" })).toBeVisible();
});
