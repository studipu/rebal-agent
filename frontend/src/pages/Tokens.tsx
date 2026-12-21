/* 에이전트 토큰: 에이전트(Claude Code 의 MCP)가 내 이름으로 서버를 부를 때 쓰는 "출입증"(API 토큰).
   - 발급: 업무를 실행할 수 있는 사람(작성자·승인자)만, 자기 이름(책임자)으로. 권한은 서버가 준 permissions 로 판단.
   - 관리자: 모든 토큰을 보고 폐기만 (발급 버튼 없음). 열람자: 메뉴 자체가 숨겨진다. 진짜로 막는 것은 서버(403).
   토큰 원문은 발급 직후 한 번만 보여 준다. 서버에는 원문이 남지 않아 다시 볼 수 없다.
   원문은 이 화면의 상태(state) 한 곳에만 두고 localStorage·콘솔·서버 데이터 캐시(react-query)에 넣지 않는다.
   "저장했어요"를 누르거나, 목록이 바뀌거나(새 발급·폐기), 화면을 떠나면 지워진다. */
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, newKey, post } from "../api/client";
import type { Token, TokenCreated } from "../api/types";
import { useAuth } from "../auth/context";
import { Loading, PageError } from "../components/common";
import { cx } from "../lib/ui";
import { useToast } from "../components/toast";
import { time } from "../lib/format";
import ui from "../components/ui.module.css";
import rp from "../components/RunProgress.module.css";
import s from "./Tokens.module.css";

export function Tokens() {
  const { user, can } = useAuth();
  const mayIssue = can("run");
  const admin = can("admin");
  if (!mayIssue && !admin)
    return (
      <>
        <h1 className={ui.pageTitle}>에이전트 토큰</h1>
        <div className={ui.notice} role="note">
          <strong>이 화면을 볼 수 없습니다</strong>
          <p>{user?.role_label || user?.role} 역할은 에이전트 토큰을 다룰 수 없습니다.</p>
        </div>
      </>
    );
  return <TokensView mayIssue={mayIssue} admin={admin} />;
}

function TokensView({ mayIssue, admin }: { mayIssue: boolean; admin: boolean }) {
  const toast = useToast();
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["tokens"], queryFn: () => api<Token[]>("/tokens") });
  const [name, setName] = useState("");
  const [err, setErr] = useState("");
  const [issuing, setIssuing] = useState(false);
  const [raw, setRaw] = useState<string | null>(null);  // 한 번만 보이는 원문 (이 화면 안에만)
  const [confirmId, setConfirmId] = useState<number | null>(null);
  const [revoking, setRevoking] = useState(false);
  const nameRef = useRef<HTMLInputElement>(null);
  const headRef = useRef<HTMLHeadingElement>(null);
  const focusAfter = useRef<string | null>(null);

  // 폐기 확인을 열고 닫을 때 포커스: 열면 "취소"에 (실수로 확정하지 않게), 닫으면 원래 "폐기" 버튼에
  useEffect(() => {
    const sel = focusAfter.current;
    focusAfter.current = null;
    if (sel) document.querySelector<HTMLElement>(sel)?.focus();
  }, [confirmId, list.data]);

  async function issue(e: FormEvent) {
    e.preventDefault();
    setErr("");
    const n = name.trim();
    if (!n) {
      setErr("토큰 이름을 적어 주세요. 나중에 어느 컴퓨터에서 쓰는 토큰인지 알아보기 위한 것입니다.");
      nameRef.current?.focus();
      return;
    }
    setIssuing(true);
    setRaw(null);  // 이전 원문 상자는 먼저 지운다
    try {
      // 서버 데이터 캐시에 원문이 남지 않도록 useMutation 대신 직접 부른다
      const r = await post<TokenCreated>("/tokens", { name: n, service: "agent" }, { "Idempotency-Key": newKey() });
      setName("");
      setConfirmId(null);
      // 목록에는 원문을 뺀 정보만 넣는다
      const { token, ...meta } = r;
      qc.setQueryData<Token[]>(["tokens"], (old) => [meta, ...(old ?? []).filter((t) => t.id !== meta.id)]);
      setRaw(token);
    } catch (ex) {
      setErr((ex as Error).message);
    } finally {
      setIssuing(false);
    }
  }

  async function revoke(id: number) {
    setRevoking(true);
    try {
      await api(`/tokens/${encodeURIComponent(String(id))}`, { method: "DELETE" });
      toast("토큰을 폐기했습니다. 이 토큰을 쓰던 에이전트는 더 이상 서버를 부를 수 없습니다.");
      setConfirmId(null);
      setRaw(null);  // 목록이 바뀌면 원문 상자도 지운다
      await qc.invalidateQueries({ queryKey: ["tokens"] });
      headRef.current?.focus();
    } catch (ex) {
      toast(`폐기하지 못했습니다: ${(ex as Error).message}`);
    } finally {
      setRevoking(false);
    }
  }

  // 사용 중인 것을 위로, 그 안에서는 최근 것부터
  const items = [...(list.data ?? [])].sort(
    (a, b) => Number(!!a.revoked_at) - Number(!!b.revoked_at) || String(b.created_at).localeCompare(String(a.created_at)),
  );

  return (
    <>
      <h1 className={ui.pageTitle}>{mayIssue ? "내 에이전트 토큰" : "에이전트 토큰"}</h1>
      <p className={ui.lede}>
        {mayIssue
          ? "Claude Code(에이전트)가 내 이름으로 초안을 만들 때 쓰는 출입증입니다. 이 토큰으로 만든 초안은 내가 시킨 것으로 기록되어, 그 초안은 내가 결재할 수 없습니다(4-eyes). 쓰지 않는 토큰은 폐기하세요."
          : "모든 사람의 에이전트 토큰입니다. 관리자는 토큰을 발급할 수 없고, 문제가 있는 토큰을 폐기할 수 있습니다."}
      </p>
      {mayIssue && (
        <section className={rp.runner} aria-labelledby="h-issue">
          <h2 className={ui.section} id="h-issue">새 토큰 발급</h2>
          <form className={ui.formRow} onSubmit={issue} noValidate>
            <div className={ui.field}>
              <label htmlFor="tok-name">이름 <span className={ui.muted}>(어디에 쓰는지)</span></label>
              <input
                ref={nameRef}
                type="text"
                id="tok-name"
                maxLength={64}
                placeholder="예: 내 노트북 Claude Code"
                autoComplete="off"
                spellCheck={false}
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            </div>
            <button className={ui.btn} disabled={issuing} aria-busy={issuing}>발급</button>
          </form>
          {err && <p className={ui.err} role="alert">{err}</p>}
          {raw && <RevealOnce raw={raw} onDone={() => { setRaw(null); toast("토큰 값을 화면에서 지웠습니다."); nameRef.current?.focus(); }} />}
        </section>
      )}
      <section className={ui.block} aria-labelledby="h-toks">
        <h2 className={ui.section} id="h-toks" tabIndex={-1} ref={headRef}>{admin ? "전체 토큰" : "내 토큰"}</h2>
        {list.isPending ? (
          <Loading />
        ) : list.isError ? (
          <PageError error={list.error} onRetry={() => void list.refetch()} />
        ) : items.length ? (
          <div className={ui.tableWrap}>
            <table className={s.table}>
              <thead>
                <tr>
                  <th>이름</th><th>책임자</th><th>만든 때</th><th>마지막 사용</th><th>상태</th>
                  <th><span className={ui.srOnly}>폐기</span></th>
                </tr>
              </thead>
              <tbody>
                {items.map((t) => {
                  const revoked = !!t.revoked_at;
                  return (
                    <tr key={t.id} className={revoked ? s.revoked : undefined}>
                      <th scope="row">{t.name}</th>
                      <td>{t.owner?.name || "-"}</td>
                      <td>{time(t.created_at)}</td>
                      <td>{t.last_used_at ? time(t.last_used_at) : <span className={ui.muted}>아직 없음</span>}</td>
                      <td>
                        {revoked ? (
                          <span className={ui.state} data-state="rejected">폐기됨 <span className={ui.muted}>{time(t.revoked_at)}</span></span>
                        ) : (
                          <span className={ui.state} data-state="pending_review">사용 중</span>
                        )}
                      </td>
                      <td className={s.action}>
                        {/* 폐기는 두 단계: [폐기] → 같은 줄에 "정말 폐기할까요? [폐기 확정] [취소]" (브라우저 확인창은 쓰지 않는다) */}
                        {revoked ? null : confirmId === t.id ? (
                          <span className={s.confirm} role="group" aria-label={`${t.name} 폐기 확인`}>
                            <span>정말 폐기할까요? 이 토큰을 쓰는 에이전트는 바로 멈춥니다.</span>
                            <button type="button" className={cx(ui.btn, ui.danger, ui.small)} disabled={revoking} aria-busy={revoking} onClick={() => void revoke(t.id)}>폐기 확정</button>
                            <button
                              type="button"
                              className={cx(ui.btn, ui.secondary, ui.small)}
                              data-revoke-no=""
                              onClick={() => {
                                focusAfter.current = `[data-revoke="${t.id}"]`;
                                setConfirmId(null);
                              }}
                            >
                              취소
                            </button>
                          </span>
                        ) : (
                          <button
                            type="button"
                            className={cx(ui.btn, ui.secondary, ui.small)}
                            data-revoke={t.id}
                            aria-label={`${t.name} 폐기`}
                            onClick={() => {
                              focusAfter.current = "[data-revoke-no]";
                              setConfirmId(t.id);
                            }}
                          >
                            폐기
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <div className={cx(ui.ledger, ui.ledgerEmpty)}><p>아직 만든 토큰이 없습니다.</p></div>
        )}
      </section>
    </>
  );
}

/* 원문 상자: 값은 이 상자의 글자로만 보인다. 복사 버튼은 클립보드에 넣는다. */
function RevealOnce({ raw, onDone }: { raw: string; onDone: () => void }) {
  const [copied, setCopied] = useState("");
  const valueRef = useRef<HTMLElement>(null);
  const copyRef = useRef<HTMLButtonElement>(null);
  useEffect(() => copyRef.current?.focus(), []);

  async function copy() {
    try {
      await navigator.clipboard.writeText(raw);
      setCopied("복사했습니다. .env 파일에 붙여 넣으세요.");
    } catch {
      // 클립보드를 못 쓰는 브라우저: 글자를 선택해 두어 직접 복사(Ctrl+C / ⌘+C)할 수 있게
      const el = valueRef.current;
      if (el) {
        const range = document.createRange();
        range.selectNodeContents(el);
        const sel = getSelection();
        sel?.removeAllRanges();
        sel?.addRange(range);
      }
      setCopied("자동 복사가 안 됩니다. 선택된 값을 직접 복사해 주세요.");
    }
  }

  return (
    <div className={s.reveal} id="tok-reveal" role="region" aria-labelledby="tok-reveal-h">
      <h3 id="tok-reveal-h">발급됨 · 지금 한 번만 보입니다</h3>
      <div className={s.valueRow}>
        <code className={s.value} ref={valueRef} tabIndex={0} aria-label="토큰 값" data-testid="token-value">{raw}</code>
        <button type="button" className={cx(ui.btn, ui.small)} ref={copyRef} onClick={() => void copy()}>복사</button>
      </div>
      <p className={s.help}>
        이 값을 저장소의 <b>.env</b> 파일에 <code>REBAL_AGENT_TOKEN=&lt;값&gt;</code> 으로 넣고 Claude Code 를 다시 여세요.{" "}
        <strong>이 화면을 떠나면 다시 볼 수 없습니다.</strong>
      </p>
      {copied && <p className={s.copied} role="status">{copied}</p>}
      <button type="button" className={cx(ui.btn, ui.secondary, ui.small)} onClick={onDone}>저장했어요 (값 지우기)</button>
    </div>
  );
}
