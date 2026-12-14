/* 화면 주소(라우트)와 로그인 확인.
   주소는 모두 /app/... (배포 때 FastAPI 가 같은 주소의 /app/ 에서 이 화면을 준다).
   로그인하지 않았으면 /app/login 으로 보내고, 로그인하면 원래 가려던 화면으로 돌아간다. */
import type { ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "./auth/context";
import { Layout } from "./components/Layout";
import { Loading, ToastProvider } from "./components/common";
import { Audit } from "./pages/Audit";
import { DisclosureDetail } from "./pages/DisclosureDetail";
import { FundDisclosures } from "./pages/FundDisclosures";
import { Inbox } from "./pages/Inbox";
import { Login } from "./pages/Login";
import { Rebalancing } from "./pages/Rebalancing";
import { RunDetail } from "./pages/RunDetail";
import { Tokens } from "./pages/Tokens";

function RequireLogin({ children }: { children: ReactNode }) {
  const { user, loggedOut, lastUserId } = useAuth();
  const loc = useLocation();
  // 로그인이 끝나서(401) 왔으면 다시 로그인한 뒤 보던 화면으로 돌아간다. 직접 로그아웃했으면 기억하지 않는다
  // (다음 사람이 앞 사람이 보던 화면으로 가지 않게)
  if (!user) return <Navigate to="/login" replace state={loggedOut ? undefined : { from: loc.pathname + loc.search, uid: lastUserId }} />;
  return <>{children}</>;
}

function LoginRoute() {
  const { user } = useAuth();
  const loc = useLocation();
  const st = loc.state as { from?: string; uid?: number | null } | null;
  // 같은 사람이 다시 로그인했을 때만 보던 화면으로. 다른 사람이면 결재함으로 (앞 사람의 화면을 이어 보지 않게)
  const back = st?.from && st.from !== "/login" && (st.uid == null || st.uid === user?.id) ? st.from : "/inbox";
  if (user) return <Navigate to={back} replace />;
  return <Login />;
}

export function App() {
  const { ready, user } = useAuth();
  if (!ready) return <Loading />;
  return (
    // 사람이 바뀌면(로그아웃·다른 계정) 알림(토스트)도 새로 시작한다 → 앞 사람의 알림이 남지 않게
    <ToastProvider key={user?.id ?? "anon"}>
      <Routes>
        <Route path="/login" element={<LoginRoute />} />
        <Route
          element={
            <RequireLogin>
              <Layout />
            </RequireLogin>
          }
        >
          <Route path="/inbox" element={<Inbox />} />
          <Route path="/disclosures" element={<FundDisclosures />} />
          <Route path="/disclosures/:rceptNo" element={<DisclosureDetail />} />
          {/* 예전 "펀드별 공시 검토" 주소 → 새 화면 */}
          <Route path="/disclosure" element={<Navigate to="/disclosures" replace />} />
          <Route path="/rebalancing" element={<Rebalancing />} />
          <Route path="/runs/:runId" element={<RunDetail />} />
          <Route path="/audit" element={<Audit />} />
          <Route path="/tokens" element={<Tokens />} />
        </Route>
        <Route path="*" element={<Navigate to="/inbox" replace />} />
      </Routes>
    </ToastProvider>
  );
}
