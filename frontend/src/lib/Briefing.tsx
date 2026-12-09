/* 브리핑 원문(markdown)을 안전하게 보여 준다.
   방법: HTML 문자열을 만들지 않는다(dangerouslySetInnerHTML 금지). 원문을 한 줄씩 읽어 정해진 몇 가지 형식만
   React 요소(<h1>, <h2>, <h3>, <ul>, <table>, <hr>, <p>)로 바꾸고, 글자는 모두 React 가 글자로 넣는다.
   그래서 원문에 <script> 같은 글자가 있어도 화면에는 글자 그대로 보일 뿐 실행되지 않는다.
   링크는 DART 원문 주소(https://dart.fss.or.kr/...)만 살린다. 결재할 문서를 고쳐 보이지 않고 원문 그대로 보여 주는 것이 목적. */
import type { ReactNode } from "react";
import styles from "./Briefing.module.css";

const DART = /https:\/\/dart\.fss\.or\.kr\/[^\s<)]+/g;

/** 한 줄 안의 DART 주소만 링크로, 나머지는 글자로 */
function withLinks(text: string, keyBase: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(DART)) {
    const i = m.index ?? 0;
    if (i > last) out.push(text.slice(last, i));
    out.push(
      <a key={`${keyBase}-${i}`} href={m[0]} target="_blank" rel="noopener noreferrer">
        {m[0]}
      </a>,
    );
    last = i + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const cells = (row: string) => row.replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());

type Block = { kind: "important"; title: string; children: ReactNode[] } | null;

export function Briefing({ text }: { text: string }) {
  const out: ReactNode[] = [];
  let list: string[] | null = null;
  let table: string[] | null = null;
  let important: Block = null;
  let n = 0;
  const key = () => `b${n++}`;
  const push = (node: ReactNode) => (important ? important.children.push(node) : out.push(node));

  const flushList = () => {
    if (!list) return;
    const k = key();
    push(<ul key={k}>{list.map((li, i) => <li key={i}>{withLinks(li, `${k}-${i}`)}</li>)}</ul>);
    list = null;
  };
  const flushTable = () => {
    if (!table) return;
    const rows = table.filter((r) => !/^\|\s*-+/.test(r));
    const [head, ...body] = rows;
    push(
      <table key={key()}>
        <thead>
          <tr>{cells(head ?? "").map((c, i) => <th key={i}>{c}</th>)}</tr>
        </thead>
        <tbody>
          {body.map((r, i) => (
            <tr key={i}>{cells(r).map((c, j) => <td key={j}>{c}</td>)}</tr>
          ))}
        </tbody>
      </table>,
    );
    table = null;
  };
  const closeImportant = () => {
    if (!important) return;
    const b = important;
    important = null;
    out.push(
      <div className={styles.important} key={key()}>
        <h3>{withLinks(b.title, key())}</h3>
        {b.children}
      </div>,
    );
  };

  for (const raw of text.split("\n")) {
    const t = raw.trim();
    if (t.startsWith("|")) {
      flushList();
      (table ??= []).push(t);
      continue;
    }
    flushTable();
    if (t.startsWith("- ")) {
      (list ??= []).push(t.slice(2));
      continue;
    }
    flushList();
    if (!t) continue;
    if (t.startsWith("### ")) {
      closeImportant();
      important = { kind: "important", title: t.slice(4), children: [] };
      continue;
    }
    if (important && (t.startsWith("## ") || t === "---")) closeImportant();
    if (t.startsWith("# ")) push(<h1 key={key()}>{withLinks(t.slice(2), key())}</h1>);
    else if (t.startsWith("## ")) push(<h2 key={key()}>{withLinks(t.slice(3), key())}</h2>);
    else if (t === "---") push(<hr key={key()} />);
    else push(<p key={key()}>{withLinks(t, key())}</p>);
  }
  flushList();
  flushTable();
  closeImportant();
  return <div className={styles.md}>{out}</div>;
}
