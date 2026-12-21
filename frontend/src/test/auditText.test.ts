// 실행 기록 결과 한 줄: 아는 항목은 우리말로, 모르는 항목은 원래 이름 그대로. 거절·실패는 숨기지 않는다.
import { auditText } from "../lib/format";

test("아는 항목은 우리말로 바꾸고 빈 목록은 적지 않는다", () => {
  expect(auditText({ passed: true, blocked_by: [], warnings: [] })).toBe("통과");
  expect(auditText({ passed: false, blocked_by: ["C1"], warnings: ["C2"] })).toBe("통과하지 못함 · 위반 C1 · 경고 C2");
  expect(auditText({ n_orders: 3, scaled: true })).toBe("주문 3건 · 현금 부족으로 매수 축소");
});

test("모르는 항목과 거절 사유는 그대로 남긴다", () => {
  expect(auditText({ run_id: "R1", new_key: 7, status: "처음 보는 상태" })).toBe("new_key 7 · status 처음 보는 상태");
  expect(auditText({ refused: true, reason: "권한 없음" })).toBe("거절: 권한 없음");
});
