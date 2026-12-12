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
  await page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name: "펀드별 공시 검토" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "펀드별 공시 검토" })).toBeVisible();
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

  const preview = page.getByRole("region", { name: "만들어진 브리핑" });
  await expect(preview.getByText("가상전자").first()).toBeVisible();
  const review = preview.getByRole("region", { name: "공시별 내부 검토" });
  const item = review.getByRole("article").first();
  await item.getByRole("button", { name: "추가 검토 필요", exact: true }).click();
  await expect(item.getByRole("alert")).toContainText("이유");
  await item.getByRole("textbox").fill("원문 자금 목적 확인 필요");
  await item.getByRole("button", { name: "추가 검토 필요", exact: true }).click();
  await expect(item.getByRole("status")).toContainText("추가 검토 필요");
  await item.getByRole("button", { name: "확인 완료", exact: true }).click();
  await expect(item.getByRole("status")).toContainText("확인 완료");
  await review.getByLabel("검토 상태 필터").selectOption("reviewed");
  await expect(review.getByRole("article")).toHaveCount(1);
  await review.getByLabel("검토 상태 필터").selectOption("follow_up");
  await expect(review.getByRole("article")).toHaveCount(0);
  await review.getByLabel("검토 상태 필터").selectOption("all");
  await preview.getByText("공식 배포용 결재 요청 (선택)", { exact: true }).click();
  await expect(preview.getByRole("button", { name: "공식 배포 결재 요청", exact: true })).toBeVisible();
  await expect(page.getByText("결재 대기로 올라갔습니다.")).toHaveCount(0);
  await preview.getByRole("button", { name: "공식 배포 결재 요청" }).click();
  await expect(preview.getByText("결재 대기로 올라갔습니다.")).toBeVisible();
  await preview.getByRole("link", { name: "브리핑 상세 보기" }).click();
  await expect(page.getByRole("heading", { level: 1, name: /시험 펀드 공시 브리핑/ })).toBeVisible();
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
