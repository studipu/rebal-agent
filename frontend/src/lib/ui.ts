/* 화면 여러 곳에서 쓰는 작은 도우미 (컴포넌트가 아닌 함수). 컴포넌트 파일과 나눈 이유: 개발 중 빠른 새로 고침(HMR)은
   컴포넌트만 내보내는 파일에서 상태를 유지한다 (ESLint react-refresh 규칙). */
import type { RunItem } from "../api/types";

/** 클래스 이름 여러 개를 이어 붙인다 (빈 값은 건너뜀) */
export const cx = (...xs: (string | false | null | undefined)[]) => xs.filter(Boolean).join(" ");

// 결재 대기 중이고, 서버가 "이 사람이 결재할 수 있다"고 한 문서인가
export const mineToDecide = (r: Pick<RunItem, "status" | "can_decide">) =>
  r.status === "pending_review" && r.can_decide?.allowed === true;

// 권한이 없을 때 버튼 옆에 보여 줄 한 줄 설명
const PERM_WORD: Record<string, string> = { run: "초안을 만들", export: "보관함으로 내보낼", decide: "결재할" };
export const noPermText = (roleLabel: string | null | undefined, perm: string) =>
  `${roleLabel || "현재"} 역할은 ${PERM_WORD[perm] ?? "이 일을 할"} 권한이 없습니다.`;
