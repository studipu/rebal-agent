/// <reference types="vitest/config" />
// Vite 설정: 개발 서버, 빌드, 테스트(Vitest) 를 한 곳에서 정한다.
import { defineConfig } from "vite";

// 설정 파일은 Node 에서 돈다. Node 타입 패키지를 따로 넣지 않으려고 쓰는 부분(process.env)만 적어 둔다.
declare const process: { env: Record<string, string | undefined> };

// 개발용 API 서버 (샌드박스). 사용자의 실제 서버(8765)가 아니라 샌드박스(8766)를 가리킨다.
const API_TARGET = process.env.REBAL_API_TARGET ?? "http://127.0.0.1:8766";
// 개발 서버(vite) 자신의 포트와 주소. 이 주소에서 온 요청만 Origin 을 바꿔 준다 (아래 proxy 참고)
const DEV_PORT = 5173;
const DEV_ORIGINS = new Set([`http://localhost:${DEV_PORT}`, `http://127.0.0.1:${DEV_PORT}`]);

// 프록시 요청에서 쓰는 부분만 적은 타입 (Node 타입 패키지를 넣지 않으려고)
type ProxyLike = {
  on(event: "proxyReq", fn: (proxyReq: { setHeader(name: string, value: string): void }, req: { headers: Record<string, string | string[] | undefined> }) => void): void;
};

export default defineConfig({
  // 빌드 결과(frontend/dist)는 FastAPI 가 같은 주소의 /app/ 에서 서빙한다.
  // 그래서 쿠키·CSRF·Origin 규칙을 바꾸지 않고 그대로 쓴다.
  base: "/app/",
  server: {
    port: DEV_PORT,
    strictPort: true,
    proxy: {
      // 개발 모드에서만: 화면(5173)에서 부른 /api 를 샌드박스 서버로 넘긴다.
      "/api": {
        target: API_TARGET,
        changeOrigin: true,
        // 서버는 "다른 사이트에서 온 요청"을 막으려고 Origin 헤더를 허용 목록과 비교한다.
        // 개발 서버 주소(localhost:5173)는 그 목록에 없으므로, 서버 설정을 바꾸는 대신
        // 요청이 개발 서버 자신의 화면에서 왔을 때만 Origin 을 대상 서버 주소로 바꿔 보낸다.
        // 그 밖의 Origin(다른 사이트 등)은 그대로 넘겨 개발 중에도 서버의 Origin 검사가 거절하게 한다.
        // 배포(같은 주소의 /app/)에서는 프록시 자체가 쓰이지 않는다.
        configure: (proxy) => {
          (proxy as unknown as ProxyLike).on("proxyReq", (proxyReq, req) => {
            const origin = req.headers.origin;
            if (typeof origin === "string" && DEV_ORIGINS.has(origin)) proxyReq.setHeader("origin", API_TARGET);
          });
        },
      },
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
    // 작은 파일(글꼴 조각 등)도 data: 주소로 끼워 넣지 않고 파일로 낸다 — 서버 보안 규칙(CSP font-src 'self')이 data: 를 막는다
    assetsInlineLimit: 0,
    rollupOptions: {
      // react-query 의 "use client" 표시(서버 렌더링용)는 이 화면과 상관없어 경고를 숨긴다
      onwarn(w, warn) {
        if (w.code === "MODULE_LEVEL_DIRECTIVE") return;
        warn(w);
      },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: { modules: { classNameStrategy: "non-scoped" } },
  },
});
