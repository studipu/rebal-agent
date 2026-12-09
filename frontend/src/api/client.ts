/* 서버와 이야기하는 단 하나의 함수 (api). 모든 화면이 이것을 쓴다.
   - 주소: 모두 /api/v1/... (같은 주소라 로그인 쿠키는 브라우저가 알아서 붙인다)
   - CSRF 토큰: 상태를 바꾸는 요청(POST·DELETE)마다 헤더로 보낸다. 메모리(변수)에만 둔다.
   - 오류: 서버는 problem+json({type, title, status, detail}) 으로 답한다 → detail(없으면 title)을 그대로 보여 준다.
   - 401(로그인 끝남): 등록해 둔 함수(onUnauthorized)를 불러 로그인 화면으로 보낸다. */

export const V1 = "/api/v1";

let csrf: string | null = null;
let onUnauthorized: (() => void) | null = null;

export function setCsrf(v: string | null) {
  csrf = v;
}
export function setUnauthorizedHandler(fn: (() => void) | null) {
  onUnauthorized = fn;
}

/** 서버가 거절한 요청. message 는 화면에 그대로 보여 줄 문장(서버가 준 detail). */
export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
    this.name = "ApiError";
  }
}

type Opts = { method?: string; body?: unknown; headers?: Record<string, string>; signal?: AbortSignal };

export async function api<T>(path: string, opts: Opts = {}): Promise<T> {
  const method = opts.method ?? "GET";
  const headers: Record<string, string> = { ...(opts.headers ?? {}) };
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrf) headers["X-CSRF-Token"] = csrf;
  const res = await fetch(V1 + path, {
    method,
    headers,
    body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
    credentials: "same-origin",
    signal: opts.signal,
  });
  let body: unknown = null;
  if (res.status !== 204) {
    try {
      body = await res.json();
    } catch {
      /* 본문 없음 */
    }
  }
  if (res.status === 401 && path !== "/auth/login") onUnauthorized?.();
  if (!res.ok) {
    const b = (body ?? {}) as { detail?: unknown; title?: unknown };
    const raw = b.detail ?? b.title ?? `요청 실패 (${res.status})`;
    throw new ApiError(typeof raw === "string" ? raw : JSON.stringify(raw), res.status);
  }
  return body as T;
}

/** 버튼을 한 번 누를 때마다 새로 만드는 무작위 값. 같은 요청이 두 번 가도 서버가 한 번만 실행한다. */
export function newKey(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

export const post = <T>(path: string, body?: unknown, headers?: Record<string, string>) =>
  api<T>(path, { method: "POST", body: body ?? {}, headers });
