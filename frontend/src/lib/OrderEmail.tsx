import type { ReactNode } from "react";
import ui from "../components/ui.module.css";
import s from "../pages/RunDetail.module.css";

const cells = (line: string) => line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());

/** 메일 본문의 표만 표시용으로 변환한다. 저장된 본문과 수치는 변경하지 않는다. */
export function OrderEmail({ text }: { text: string }) {
  const lines = text.split(/\r?\n/);
  const blocks: ReactNode[] = [];
  let plain: string[] = [];
  const flush = () => {
    if (plain.length) blocks.push(<pre className={s.mail} key={blocks.length}>{plain.join("\n")}</pre>);
    plain = [];
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i] ?? "";
    const head = cells(line);
    const separator = cells(lines[i + 1] ?? "");
    if (head.length < 2 || separator.length !== head.length || !separator.every((cell) => /^:?-{3,}:?$/.test(cell))) {
      plain.push(line);
      continue;
    }
    flush();
    const rows: string[][] = [];
    i += 2;
    while (i < lines.length && (lines[i] ?? "").includes("|") && cells(lines[i] ?? "").length === head.length) {
      rows.push(cells(lines[i++] ?? ""));
    }
    i--;
    blocks.push(
      <div className={ui.tableWrap} key={blocks.length}>
        <table aria-label="메일 주문 내역">
          <thead><tr>{head.map((cell, j) => <th scope="col" key={j}>{cell}</th>)}</tr></thead>
          <tbody>{rows.map((row, j) => <tr key={j}>{row.map((cell, k) => <td key={k}>{cell}</td>)}</tr>)}</tbody>
        </table>
      </div>,
    );
  }
  flush();
  return <div>{blocks}</div>;
}
