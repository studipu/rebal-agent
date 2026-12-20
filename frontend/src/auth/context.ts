/* 로그인 상태를 나눠 주는 통로(context)와 꺼내 쓰는 훅(useAuth). 채우는 쪽은 AuthContext.tsx 의 AuthProvider */
import { createContext, useContext } from "react";
import type { User } from "../api/types";

export type AuthState = {
  user: User | null;
  ready: boolean;          // /auth/me 확인이 끝났나
  notice: string;          // 로그인 화면에 보여 줄 안내 ("로그인이 끝났습니다" 등)
  loggedOut: boolean;      // 직접 로그아웃했나 (그러면 다음 로그인 때 "보던 화면"으로 돌아가지 않는다)
  lastUserId: number | null; // 로그인이 끝나기 전 사람 (다른 사람이 다시 로그인하면 "보던 화면"으로 보내지 않으려고)
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  publicDemo: boolean;     // 공개 시연(둘러보기 전용) 서버인가 — 서버의 /auth/mode
  guestLogin: () => Promise<void>;
  can: (perm: string) => boolean;
  canRun: (kind: "rebalancing" | "disclosure") => boolean;
};

export const Ctx = createContext<AuthState | null>(null);

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("AuthProvider 안에서만 쓸 수 있습니다");
  return v;
}
