// E2E 공용 도구: 가짜 계정 읽기, 로그인·로그아웃, 진행 단계 기록.
// 비밀번호는 시드가 임시 폴더에 적은 파일에서만 읽고, 화면·로그·시험 이름에 내지 않는다.
import fs from "node:fs";
import path from "node:path";
import { test as base, expect, type Locator, type Page } from "@playwright/test";

/**
 * 모든 E2E 시험에 자동으로 붙는 감시: 브라우저 콘솔의 CSP 위반("Refused to …", "Content Security Policy")과
 * 화면의 잡히지 않은 오류(pageerror)를 모았다가, 시험이 끝날 때 하나라도 있으면 실패시킨다 (수동 M37 자동화).
 */
export const test = base.extend<{ browserErrors: void }>({
  browserErrors: [
    async ({ page }, use) => {
      const bad: string[] = [];
      page.on("console", (m) => {
        const t = m.text();
        if (/Content Security Policy|Refused to (load|apply|execute|connect|frame)/i.test(t)) bad.push(`CSP: ${t}`);
      });
      page.on("pageerror", (e) => bad.push(`화면 오류: ${e.message}`));
      await use();
      expect(bad, "브라우저 콘솔에 CSP 위반이나 화면 오류가 있음").toEqual([]);
    },
    { auto: true },
  ],
});
export { expect };

export type Who = "author" | "approver1" | "approver2" | "viewer" | "admin";
type Account = { key: Who; email: string; name: string; role: string; password: string };

let cache: Account[] | null = null;
function accounts(): Account[] {
  if (cache) return cache;
  const home = process.env.E2E_REBAL_HOME;
  if (!home) throw new Error("E2E_REBAL_HOME 이 없습니다 (playwright.config.ts 가 만든다)");
  const f = path.join(home, "state", "e2e_accounts.json");
  cache = (JSON.parse(fs.readFileSync(f, "utf-8")) as { accounts: Account[] }).accounts;
  return cache;
}

export function person(who: Who): { email: string; name: string; role: string } {
  const a = accounts().find((x) => x.key === who);
  if (!a) throw new Error(`시드에 ${who} 계정이 없습니다`);
  return { email: a.email, name: a.name, role: a.role };
}

/** 로그인 화면에서 이메일·비밀번호를 넣고 로그인. 끝나면 업무 화면(주 메뉴)과 내 이름이 보인다.
 *  here=true 면 지금 떠 있는 로그인 화면에서 바로 (업무 주소에서 로그인 화면으로 넘어온 경우 — 돌아갈 주소를 유지) */
export async function login(page: Page, who: Who, { here = false } = {}) {
  const a = accounts().find((x) => x.key === who)!;
  if (!here) await page.goto("/app/login");
  await expect(page.getByRole("heading", { name: "결재 데스크 로그인" })).toBeVisible();
  await page.getByLabel("이메일").fill(a.email);
  await page.getByLabel("비밀번호").fill(a.password);
  await page.getByRole("button", { name: "로그인" }).click();
  await expect(page.getByRole("navigation", { name: "주 메뉴" })).toBeVisible();
  await expect(whoami(page)).toContainText(a.name);
}

export function whoami(page: Page): Locator {
  return page.getByLabel("로그인한 사용자");
}

export async function logout(page: Page) {
  await whoami(page).getByRole("button", { name: "로그아웃" }).click();
  await expect(page.getByRole("heading", { name: "결재 데스크 로그인" })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "주 메뉴" })).toHaveCount(0);
}

/** 진행 상자의 단계 목록(ol) 안 항목들. 각 항목의 data-s = idle | running | done | stopped | failed | retry */
export function steps(box: Locator): Locator {
  return box.getByRole("listitem");
}

/**
 * 진행 단계 표시가 바뀔 때마다 (단계 이름 → data-s) 묶음을 window.__stepLog 에 쌓는다.
 * SSE 로 단계 소식이 올 때 화면이 "한 단계씩" 바뀌는지(마지막에 한꺼번에가 아닌지) 확인하는 데 쓴다.
 * 고정 대기 없이 브라우저 안의 MutationObserver 가 기록한다.
 */
export async function recordSteps(page: Page) {
  await page.evaluate(() => {
    const w = window as unknown as { __stepLog: string[][] };
    w.__stepLog = [];
    const snap = () => {
      const box = document.querySelector('[aria-labelledby="h-run"]');
      const items = box ? Array.from(box.querySelectorAll("ol > li")) : [];
      const row = items.map((li) => li.getAttribute("data-s") ?? "");
      const last = w.__stepLog[w.__stepLog.length - 1];
      if (row.length && (!last || last.join() !== row.join())) w.__stepLog.push(row);
    };
    new MutationObserver(snap).observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-s"] });
    snap();
  });
}

export async function stepLog(page: Page): Promise<string[][]> {
  return page.evaluate(() => (window as unknown as { __stepLog: string[][] }).__stepLog);
}

const RANK: Record<string, number> = { idle: 0, running: 1, retry: 1, done: 2, stopped: 2, failed: 2 };

/** 기록된 단계 묶음이 앞 단계부터 차례로 진행했는지: 어떤 순간에도 뒤 단계가 앞 단계보다 먼저 끝나 있지 않고, 한 번 끝난 단계가 되돌아가지 않음 */
export function assertOrderedProgress(log: string[][]) {
  expect(log.length, "단계 표시가 한 번도 기록되지 않음").toBeGreaterThan(0);
  for (const row of log) {
    for (let i = 1; i < row.length; i++) {
      const prev = RANK[row[i - 1]!] ?? 0;
      const cur = RANK[row[i]!] ?? 0;
      if (cur === 2) expect(prev, `앞 단계가 끝나기 전에 뒤 단계가 끝남: ${row.join(",")}`).toBe(2);
    }
  }
  for (let t = 1; t < log.length; t++) {
    log[t]!.forEach((s, i) => {
      const before = RANK[log[t - 1]![i]!] ?? 0;
      expect(RANK[s] ?? 0, `끝난 단계가 되돌아감: ${log[t - 1]!.join(",")} → ${log[t]!.join(",")}`).toBeGreaterThanOrEqual(before);
    });
  }
}

/** 지금 주소의 run_id (/app/runs/<id>) */
export function runIdOf(page: Page): string {
  const m = /\/app\/runs\/([^/?#]+)/.exec(page.url());
  if (!m) throw new Error(`문서 주소가 아닙니다: ${page.url()}`);
  return decodeURIComponent(m[1]!);
}

/**
 * 단계가 "하나씩" 진행됐는지 (M52): 중간 상태 = 어떤 단계가 진행 중(running)인 순간.
 * 서로 다른 중간 상태가 최소 minDistinct 번 있어야 하고, 각 중간 상태는 "앞은 끝남, 지금 하나만 진행 중, 뒤는 아직" 모양이어야 한다.
 * (마지막에 한꺼번에 바뀌었다면 중간 상태가 0번 → 실패)
 */
export function assertStepwise(log: string[][], minDistinct: number) {
  const mids = [...new Set(log.filter((r) => r.includes("running")).map((r) => r.join(",")))].map((x) => x.split(","));
  expect(mids.length, `중간 상태가 ${minDistinct}번 이상 보여야 함 (기록: ${log.map((r) => r.join("/")).join(" → ")})`).toBeGreaterThanOrEqual(minDistinct);
  for (const r of mids) {
    const i = r.indexOf("running");
    expect(r.filter((x) => x === "running").length, `진행 중 단계는 하나: ${r.join(",")}`).toBe(1);
    expect(r.slice(0, i).every((x) => x === "done"), `진행 중 단계 앞은 모두 끝남: ${r.join(",")}`).toBe(true);
    expect(r.slice(i + 1).every((x) => x === "idle"), `진행 중 단계 뒤는 모두 아직: ${r.join(",")}`).toBe(true);
  }
}
