/* 화면의 시작점: 글꼴·디자인 토큰을 불러오고, 서버 데이터 도우미(react-query)·로그인·주소(router)를 감싼다. */
import "./lib/zod-setup"; // 맨 처음에 (CSP: eval 시험 끄기)
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "./styles/fonts.css";
import "./styles/tokens.css";
import { AuthProvider } from "./auth/AuthContext";
import { ApiError } from "./api/client";
import { App } from "./App";

const qc = new QueryClient({
  defaultOptions: {
    queries: {
      // 권한(403)·없음(404)·로그인 끝남(401)은 다시 시도해도 같다 → 바로 보여 준다
      retry: (n, e) => !(e instanceof ApiError && e.status < 500) && n < 1,
      refetchOnWindowFocus: false,
      staleTime: 5_000,
    },
  },
});

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={qc}>
      <BrowserRouter basename="/app">
        <AuthProvider>
          <App />
        </AuthProvider>
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
