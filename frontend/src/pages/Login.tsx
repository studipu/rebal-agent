/* 로그인 화면: 책상 위 문서 한 장.
   입력 검사는 zod 로 (빈 칸이면 서버에 보내기 전에 바로 알려 준다). 서버가 거절하면 서버 문장을 그대로 보여 준다. */
import { useRef, useState, type FormEvent } from "react";
import { z } from "zod";
import { useAuth } from "../auth/context";
import { cx } from "../lib/ui";
import ui from "../components/ui.module.css";
import s from "./Login.module.css";

const LoginForm = z.object({
  email: z.string().trim().min(1, "이메일을 적어 주세요."),
  password: z.string().min(1, "비밀번호를 적어 주세요."),
});

export function Login() {
  const { login, notice } = useAuth();
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const emailRef = useRef<HTMLInputElement>(null);
  const pwRef = useRef<HTMLInputElement>(null);

  async function onSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setErr("");
    const fd = new FormData(e.currentTarget);
    const parsed = LoginForm.safeParse({ email: fd.get("email") ?? "", password: fd.get("password") ?? "" });
    if (!parsed.success) {
      const first = parsed.error.issues[0];
      setErr(first?.message ?? "입력을 확인해 주세요.");
      // 어느 칸이 비었는지 포커스로 알려 준다
      (first?.path[0] === "email" ? emailRef : pwRef).current?.focus();
      return;
    }
    setBusy(true);
    try {
      await login(parsed.data.email, parsed.data.password);
    } catch (ex) {
      // 401 이면 서버가 "이메일 또는 비밀번호가 맞지 않습니다." 를 준다 (어느 쪽이 틀렸는지는 알려 주지 않음)
      setErr((ex as Error).message);
      if (pwRef.current) pwRef.current.value = "";  // 비밀번호는 화면에 남기지 않는다
      pwRef.current?.focus();
      setBusy(false);
    }
  }

  return (
    <div className={s.wrap}>
      <form className={s.sheet} onSubmit={onSubmit} noValidate aria-labelledby="login-title">
        <div className={s.head}>
          <img className={s.mark} src={`${import.meta.env.BASE_URL}favicon.svg`} alt="" width="36" height="36" />
          <div>
            <p className={s.kicker}>rebal 운용 업무</p>
            <h1 className={s.title} id="login-title">결재 데스크 로그인</h1>
          </div>
        </div>
        {notice && <p className={s.note} role="status">{notice}</p>}
        <div className={ui.field}>
          <label htmlFor="login-email">이메일</label>
          <input ref={emailRef} type="email" id="login-email" name="email" autoComplete="username" inputMode="email" required spellCheck={false} autoFocus />
        </div>
        <div className={ui.field}>
          <label htmlFor="login-pw">비밀번호</label>
          <input ref={pwRef} type="password" id="login-pw" name="password" autoComplete="current-password" required />
        </div>
        {err && <p className={s.err} role="alert">{err}</p>}
        <button className={cx(ui.btn, s.submit)} disabled={busy} aria-busy={busy}>로그인</button>
        <p className={s.foot}>이 컴퓨터에서만 접속되는 시연용 화면입니다. 데이터는 모두 가상입니다.</p>
      </form>
    </div>
  );
}
