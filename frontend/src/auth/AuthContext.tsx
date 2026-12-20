/* 로그인 상태를 화면 전체에 나눠 주는 곳.
   - 처음 열 때 /auth/me 로 "이미 로그인돼 있나" 묻는다 (쿠키는 HttpOnly 라 자바스크립트가 직접 읽지 못한다).
   - 권한(permissions)은 서버가 준 목록으로만 판단한다. 화면은 버튼을 보일지 정할 뿐, 막는 것은 서버다.
   - CSRF 토큰은 api/client.ts 의 변수(메모리)에만 둔다. localStorage·쿠키에 저장하지 않는다. */
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, ApiError, post, setCsrf, setUnauthorizedHandler } from "../api/client";
import type { AuthMode, LoginOut, Me, User } from "../api/types";
import { Ctx, type AuthState } from "./context";


export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const [notice, setNotice] = useState("");
  const [loggedOut, setLoggedOut] = useState(false);
  const [lastUserId, setLastUserId] = useState<number | null>(null);
  const [publicDemo, setPublicDemo] = useState(false);

  // 지금 로그인한 사람 (401 처리 함수가 화면 그리기와 상관없이 읽는다). 그리기 중에는 바꾸지 않고 그린 뒤에 맞춘다
  const userRef = useRef<User | null>(null);
  useEffect(() => {
    userRef.current = user;
  }, [user]);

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

  useEffect(() => {
    // 쓰던 중에 401 이 오면 "로그인이 끝났다"고 알리고 로그인 화면으로 (처음 열 때의 401 은 안내 없이)
    setUnauthorizedHandler(() => {
      if (userRef.current) clear("로그인이 끝났습니다. 다시 로그인해 주세요.");
    });
    // 공개 시연 여부 (로그인 없이 묻는다). 실패하면 일반 모드로 본다 — 막는 것은 어차피 서버다
    api<AuthMode>("/auth/mode").then((m) => setPublicDemo(m.public_demo)).catch(() => {});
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

  const guestLogin = useCallback(async () => {
    const r = await post<LoginOut>("/auth/guest");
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
      publicDemo,
      guestLogin,
      can,
      // 실행 권한은 업무 종류별(run:rebalancing, run:disclosure). 묶음 권한 run 이 있으면 둘 다.
      canRun: (kind) => can("run") || can(`run:${kind}`),
    };
  }, [user, ready, notice, loggedOut, lastUserId, login, logout, publicDemo, guestLogin]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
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
    publicDemo: false,
    guestLogin: async () => {},
    can,
    canRun: (kind) => can("run") || can(`run:${kind}`),
    ...value,
  };
  return <Ctx.Provider value={full}>{children}</Ctx.Provider>;
}
