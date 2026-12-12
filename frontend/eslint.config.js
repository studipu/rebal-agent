// ESLint 설정 (flat config). 코드의 흔한 실수를 자동으로 찾는다: 타입스크립트 규칙, React 훅 규칙, 빠른 새로 고침(HMR) 규칙.
// 실행: npm run lint  (CI 순서: tsc → eslint → vitest → build)
import js from "@eslint/js";
import globals from "globals";
import tseslint from "typescript-eslint";
import reactHooks from "eslint-plugin-react-hooks";
import reactRefresh from "eslint-plugin-react-refresh";

export default tseslint.config(
  // 검사하지 않는 곳: 빌드 결과, 설치한 패키지, 자동 생성 타입, 시험 결과 폴더
  { ignores: ["dist", "node_modules", "src/api/schema.d.ts", "playwright-report", "test-results", "demo/out"] },
  {
    files: ["**/*.{ts,tsx}"],
    extends: [js.configs.recommended, ...tseslint.configs.recommended],
    languageOptions: { ecmaVersion: 2022, globals: globals.browser },
    plugins: { "react-hooks": reactHooks, "react-refresh": reactRefresh },
    rules: {
      ...reactHooks.configs.flat.recommended.rules,
      // 한 파일이 컴포넌트만 내보내야 개발 중 빠른 새로 고침이 상태를 유지한다 (상수는 괜찮음)
      "react-refresh/only-export-components": ["warn", { allowConstantExport: true }],
      // 쓰지 않는 변수는 오류. 이름이 _ 로 시작하면 일부러 안 쓰는 것으로 본다
      "@typescript-eslint/no-unused-vars": ["error", { argsIgnorePattern: "^_", varsIgnorePattern: "^_" }],
    },
  },
  // 시험·E2E 는 Node·테스트 전역(vi, expect 등)을 쓴다
  {
    files: ["src/test/**/*.{ts,tsx}", "e2e/**/*.ts", "demo/**/*.ts", "*.config.ts"],
    languageOptions: { globals: { ...globals.browser, ...globals.node, ...globals.vitest } },
    rules: { "react-refresh/only-export-components": "off" },
  },
  // 설정·도구 스크립트 (Node 에서 실행)
  {
    files: ["*.js", "scripts/**/*.mjs", "demo/**/*.mjs"],
    extends: [js.configs.recommended],
    languageOptions: { ecmaVersion: 2022, sourceType: "module", globals: globals.node },
  },
);
