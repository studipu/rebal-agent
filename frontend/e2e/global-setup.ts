// E2E 시작·정리 (F7). 시험 실행기가 시험 전에 한 번 부른다 (`--list`·UI 모드 목록 보기에서는 부르지 않음).
//
//   1. 8767 이 비었는지 확인 (남의 서버를 쓰지 않는다 — 차 있으면 아무것도 만들지 않고 실패)
//   2. 예전 실행이 남긴 임시 폴더(운영체제 임시 폴더 바로 아래 rebal-e2e-*)를 지운다 (서버 기동 실패·강제 종료로 남은 것)
//   3. 새 임시 폴더(REBAL_HOME) → 시드(scripts/e2e_seed.py: 가짜 계정·가상 데이터, 빈 DB 가 아니면 거절)
//   4. 서버(python -m rebal.web --port 8767) 기동 → /healthz 응답까지 기다림
//   5. 돌려주는 정리 함수: 서버 종료 + 임시 폴더 삭제. 3·4 단계에서 실패해도 같은 정리를 하고 실패를 알린다.
//
// 서버·시드에 넘기는 환경은 **허용 목록**만 (개발자 셸의 비밀값·DB 주소·토큰이 섞이지 않게).
// DB: E2E_DATABASE_URL 만 읽어 REBAL_DATABASE_URL 로 넘긴다 (PostgreSQL 은 rebal_e2e / rebal_<이름>_e2e 만, 시드가 검사).
//     없으면 임시 폴더 안 SQLite. 셸의 REBAL_DATABASE_URL 은 쓰지 않는다.
import { spawn, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const PORT = 8767;
const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..", "..");
const DIST = path.join(REPO, "frontend", "dist");
const PREFIX = "rebal-e2e-";
const STARTUP_MS = 120_000;

// 개발자 셸에서 그대로 넘길 것: 프로그램 찾기·uv·언어·임시 폴더·CI 표시 정도
const PASS_EXACT = ["PATH", "HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "TMP", "TEMP", "LANG", "CI", "SYSTEMROOT"];
const PASS_PREFIX = ["UV_", "LC_"];

export function serverEnv(home: string): Record<string, string> {
  const env: Record<string, string> = {};
  for (const [k, v] of Object.entries(process.env)) {
    if (v === undefined) continue;
    if (PASS_EXACT.includes(k) || PASS_PREFIX.some((p) => k.startsWith(p))) env[k] = v;
  }
  return {
    ...env,
    REBAL_E2E: "1",
    REBAL_HOME: home,
    REBAL_DART_FAKE: "1",            // 네트워크 없는 가짜 DART (시드가 만든 표시 파일이 있어야 켜짐)
    REBAL_LLM_DISABLED: "1",         // 문장은 템플릿으로 (외부 호출 없음)
    REBAL_FRONTEND_DIST: DIST,
    // 단계마다 일부러 기다림 (E2E 전용). 진행 알림(SSE)이 DB 를 0.5초마다 보므로 그보다 길어야
    // 단계 하나하나의 "진행 중" 상태가 합쳐지지 않고 화면에 보인다 → 기본 800ms. CI 는 1000 을 준다.
    REBAL_E2E_STEP_DELAY_MS: process.env.REBAL_E2E_STEP_DELAY_MS ?? "800",
    ...(process.env.E2E_DATABASE_URL ? { REBAL_DATABASE_URL: process.env.E2E_DATABASE_URL } : {}),
    // 공개 시연 모드로 띄우기 (npm run e2e:public). 둘러보기는 시드의 가짜 열람자 계정
    ...(process.env.E2E_PUBLIC_DEMO === "1" ? { REBAL_PUBLIC_DEMO: "1", REBAL_GUEST_EMAIL: "viewer@e2e.test" } : {}),
    PYTHONUNBUFFERED: "1",
  };
}

/** 운영체제 임시 폴더 바로 아래의 rebal-e2e-* 인지 (다른 곳은 절대 지우지 않는다) */
function isOurTemp(p: string): boolean {
  if (!fs.existsSync(p)) return false;
  const real = fs.realpathSync(p);
  return path.dirname(real) === fs.realpathSync(os.tmpdir()) && path.basename(real).startsWith(PREFIX);
}

function removeTemp(p: string) {
  if (isOurTemp(p) && process.env.E2E_KEEP_HOME !== "1") fs.rmSync(fs.realpathSync(p), { recursive: true, force: true });
}

function removeStale() {
  const tmp = os.tmpdir();
  for (const name of fs.readdirSync(tmp)) if (name.startsWith(PREFIX)) removeTemp(path.join(tmp, name));
}

function portFree(port: number): Promise<boolean> {
  return new Promise((resolve) => {
    const srv = net.createServer();
    srv.once("error", () => resolve(false));
    srv.once("listening", () => srv.close(() => resolve(true)));
    srv.listen(port, "127.0.0.1");
  });
}

function run(cmd: string, args: string[], env: Record<string, string>): Promise<{ code: number | null; err: string }> {
  return new Promise((resolve) => {
    const p = spawn(cmd, args, { cwd: REPO, env, stdio: ["ignore", "ignore", "pipe"] });
    let err = "";
    p.stderr.on("data", (b) => (err += String(b)));
    p.on("close", (code) => resolve({ code, err }));
  });
}

async function waitReady(server: ChildProcess, log: () => string) {
  const until = Date.now() + STARTUP_MS;
  while (Date.now() < until) {
    if (server.exitCode !== null) throw new Error(`서버가 시작 중에 꺼졌습니다 (종료 ${server.exitCode}).\n${log().slice(-2000)}`);
    try {
      const r = await fetch(`http://127.0.0.1:${PORT}/healthz`);
      if (r.ok) return;
    } catch {
      /* 아직 안 뜸 */
    }
    await new Promise((r) => setTimeout(r, 200));  // 기동 확인 간격 (시험 안의 대기가 아님)
  }
  throw new Error(`서버가 ${STARTUP_MS / 1000}초 안에 뜨지 않았습니다.\n${log().slice(-2000)}`);
}

function stopServer(server: ChildProcess | null): Promise<void> {
  if (!server || server.exitCode !== null || server.pid === undefined) return Promise.resolve();
  return new Promise((resolve) => {
    const done = setTimeout(() => {
      try { process.kill(-server.pid!, "SIGKILL"); } catch { /* 이미 꺼짐 */ }
      resolve();
    }, 10_000);
    server.once("exit", () => { clearTimeout(done); resolve(); });
    try { process.kill(-server.pid!, "SIGTERM"); } catch { clearTimeout(done); resolve(); }  // uv 와 그 아래 python 까지 (프로세스 그룹)
  });
}

export default async function globalSetup() {
  if (!fs.existsSync(path.join(DIST, "index.html"))) {
    throw new Error("frontend/dist 가 없습니다. E2E 전에 `npm run build` 로 화면을 빌드하세요.");
  }
  if (!(await portFree(PORT))) {
    throw new Error(`127.0.0.1:${PORT} 를 이미 누가 쓰고 있습니다. E2E 는 남의 서버를 쓰지 않습니다 — 그 서버를 끄고 다시 실행하세요.`);
  }
  removeStale();
  const home = fs.mkdtempSync(path.join(os.tmpdir(), PREFIX));
  process.env.E2E_REBAL_HOME = home;  // 이후 띄워지는 시험 워커가 물려받는다 (계정 파일 위치)
  const env = serverEnv(home);
  let server: ChildProcess | null = null;
  const cleanup = async () => {
    await stopServer(server);
    removeTemp(home);
  };

  try {
    const seed = await run("uv", ["run", "python", "scripts/e2e_seed.py"], env);
    if (seed.code !== 0) throw new Error(`시드 실패 (종료 ${seed.code}): ${seed.err.trim().split("\n").pop() ?? ""}`);

    let log = "";
    server = spawn("uv", ["run", "python", "-m", "rebal.web", "--port", String(PORT), "--no-schedule", "--no-browser"], {
      cwd: REPO, env, detached: true, stdio: ["ignore", "ignore", "pipe"],
    });
    server.stderr!.on("data", (b) => {
      log += String(b);
      if (log.length > 200_000) log = log.slice(-100_000);
      if (process.env.E2E_SERVER_LOG === "1") process.stderr.write(b);
    });
    await waitReady(server, () => log);
  } catch (e) {
    await cleanup();
    throw e;
  }
  return cleanup;  // 시험이 끝나면 (실패·중단 포함) 실행기가 부른다
}
