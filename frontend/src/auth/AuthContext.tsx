/* 로그인 상태를 화면 전체에 나눠 주는 곳.
   - 처음 열 때 /auth/me 로 "이미 로그인돼 있나" 묻는다 (쿠키는 HttpOnly 라 자바스크립트가 직접 읽지 못한다).
   - 권한(permissions)은 서버가 준 목록으로만 판단한다. 화면은 버튼을 보일지 정할 뿐, 막는 것은 서버다.
   - CSRF 토큰은 api/client.ts 의 변수(메모리)에만 둔다. localStorage·쿠키에 저장하지 않는다. */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, ApiError, post, setCsrf, setUnauthorizedHandler } from "../api/client";
import type { LoginOut, Me, User } from "../api/types";

type AuthState = {
  user: User | null;
  ready: boolean;          // /auth/me 확인이 끝났나
  notice: string;          // 로그인 화면에 보여 줄 안내 ("로그인이 끝났습니다" 등)
  loggedOut: boolean;      // 직접 로그아웃했나 (그러면 다음 로그인 때 "보던 화면"으로 돌아가지 않는다)
  lastUserId: number | null; // 로그인이 끝나기 전 사람 (다른 사람이 다시 로그인하면 "보던 화면"으로 보내지 않으려고)
  login: (email: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  can: (perm: string) => boolean;
  canRun: (kind: "rebalancing" | "disclosure") => boolean;
};

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const [notice, setNotice] = useState("");
  const [loggedOut, setLoggedOut] = useState(false);
  const [lastUserId, setLastUserId] = useState<number | null>(null);

  // 로그인 상태를 비운다: 사용자·CSRF·화면에 받아 둔 모든 서버 데이터(이전 사람의 문서가 남지 않게)
  const clear = useCallback(
    (msg: string, byUser = false) => {
      setLoggedOut(byUser);
      setLastUserId(userRef.current?.id ?? null);
      setUser(null);
      setCsrf(null);
      qc.clear();
      setNotice(msg);
    },
    [qc],
  );

  const userRef = useRef<User | null>(null);
  userRef.current = user;

  useEffect(() => {
    // 쓰던 중에 401 이 오면 "로그인이 끝났다"고 알리고 로그인 화면으로 (처음 열 때의 401 은 안내 없이)
    setUnauthorizedHandler(() => {
      if (userRef.current) clear("로그인이 끝났습니다. 다시 로그인해 주세요.");
    });
    api<Me>("/auth/me")
      .then((r) => {
        setCsrf(r.csrf ?? null);
        setUser(r.user);
      })
      .catch((e) => {
        if (!(e instanceof ApiError && e.status === 401)) setNotice(`서버에 연결하지 못했습니다: ${(e as Error).message}`);
      })
      .finally(() => setReady(true));
    return () => setUnauthorizedHandler(null);
  }, [clear]);

  const login = useCallback(async (email: string, password: string) => {
    const r = await post<LoginOut>("/auth/login", { email, password });
    setCsrf(r.csrf);
    setNotice("");
    setLoggedOut(false);
    setUser(r.user);
  }, []);

  const logout = useCallback(async () => {
    try {
      await post("/auth/logout");
    } catch {
      /* 이미 세션이 끝났어도 로그인 화면으로 */
    }
    clear("로그아웃했습니다.", true);
  }, [clear]);

  const value = useMemo<AuthState>(() => {
    const perms = user?.permissions ?? [];
    const can = (p: string) => perms.includes(p);
    return {
      user,
      ready,
      notice,
      loggedOut,
      lastUserId,
      login,
      logout,
      can,
      // 실행 권한은 업무 종류별(run:rebalancing, run:disclosure). 묶음 권한 run 이 있으면 둘 다.
      canRun: (kind) => can("run") || can(`run:${kind}`),
    };
  }, [user, ready, notice, loggedOut, lastUserId, login, logout]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("AuthProvider 안에서만 쓸 수 있습니다");
  return v;
}

/** 시험(테스트)에서 로그인 상태를 바로 넣을 때 쓰는 공급자 */
export function TestAuthProvider({ value, children }: { value: Partial<AuthState>; children: ReactNode }) {
  const perms = value.user?.permissions ?? [];
  const can = (p: string) => perms.includes(p);
  const full: AuthState = {
    user: null,
    ready: true,
    notice: "",
    loggedOut: false,
    lastUserId: null,
    login: async () => {},
    logout: async () => {},
    can,
    canRun: (kind) => can("run") || can(`run:${kind}`),
    ...value,
  };
  return <Ctx.Provider value={full}>{children}</Ctx.Provider>;
}
