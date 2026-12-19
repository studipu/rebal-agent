// 펀드 공시 화면: 보유 종목 탭을 고르면 그 종목 공시가 최신순으로, 원문 링크와 함께 보인다.
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { FundDisclosures } from "../pages/FundDisclosures";
import { json, mockFetch, renderApp, users } from "./utils";

const fund = {
  fund_id: "TEST", name: "시험 펀드", asof: "2026-12-01", cash_krw: 100, nav_krw: 1000, is_demo: true, source: "시험",
  positions: [
    { stock_code: "111110", name: "가상전자", quantity: 10, valuation_price_krw: 50, value_krw: 500, weight: 0.5 },
    { stock_code: "222220", name: "가상바이오", quantity: 4, valuation_price_krw: 100, value_krw: 400, weight: 0.4 },
  ],
};
const ingest = { status: "ok", actor: "scheduler", bgn: "2026-12-06", end: "2026-12-08", n_listed: 5, n_new: 5,
  n_sector_pending: 0, n_docs_saved: 0, n_docs_pending: 0, n_summaries_made: 0, n_summaries_pending: 0, error: null, started_at: "2026-12-08T07:30:00", finished_at: "2026-12-08T07:31:00" };
const status = { last: ingest, last_success: ingest, n_stored: 5, stored_from: "2026-12-07", stored_to: "2026-12-08" };
const item = (no: string, title: string, extra = {}) => ({
  rcept_no: no, rcept_dt: `${no.slice(0, 4)}-${no.slice(4, 6)}-${no.slice(6, 8)}`, corp_name: "가상전자", title,
  report_nm: title, corrected: false, flr_nm: "가상전자", rm: null, category: "other", category_name: "기타",
  importance: "low", classified_by: "rule", document_status: "ok", summary_status: null, summary_head: null, correction_of: null, corrected_by: [], url: `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${no}`, ...extra,
});

function server(over: Record<string, () => Response> = {}) {
  return mockFetch({
    "GET /api/v1/disclosure-funds": () => json(200, [fund]),
    "GET /api/v1/disclosures/status": () => json(200, status),
    "GET /api/v1/disclosures/companies?codes=111110,222220": () => json(200, {
      "111110": { corp_code: "1", corp_name: "가상전자", market: "유가증권", sector_code: "26", sector_name: "전자부품·컴퓨터·영상·음향·통신장비 제조업", induty_code: "264" },
    }),
    "GET /api/v1/disclosures?stock_code=111110&limit=30": () => json(200, { stock_code: "111110", next_before: "20261207000001", items: [
      item("20261208000003", "단일판매ㆍ공급계약체결", { corrected: true, corrected_by: [{ rcept_no: "20261209000001", rcept_dt: "2026-12-09", title: "단일판매ㆍ공급계약체결" }], category_name: "공급계약", importance: "medium" }),
      item("20261207000002", "유상증자결정", { category_name: "유상증자", importance: "high", summary_status: "ok", summary_head: "보통주식 1,000,000주를 새로 발행합니다." }),
    ] }),
    "GET /api/v1/disclosures?stock_code=111110&limit=30&before=20261207000001": () => json(200, { stock_code: "111110", next_before: null, items: [
      item("20261207000001", "임원ㆍ주요주주특정증권등소유상황보고서"),
    ] }),
    "GET /api/v1/disclosures?stock_code=222220&limit=30": () => json(200, { stock_code: "222220", next_before: null, items: [] }),
    ...over,
  });
}

test("첫 종목의 공시가 최신순으로, 원문 링크·분류·정정 표시와 함께 보인다 (열람자도)", async () => {
  server();
  renderApp(<FundDisclosures />, { user: users.viewer });
  const list = await screen.findByRole("list", { name: "가상전자 공시, 최신순" });
  const rows = within(list).getAllByRole("listitem");
  expect(rows.map((r) => r.textContent)).toEqual([
    expect.stringContaining("2026-12-08단일판매ㆍ공급계약체결"),
    expect.stringContaining("2026-12-07유상증자결정"),
  ]);
  expect(rows[0]).toHaveTextContent("정정");
  expect(rows[0]).toHaveTextContent("나중에 정정됨");
  expect(rows[1]).not.toHaveTextContent("나중에 정정됨");
  expect(rows[1]).toHaveTextContent("중요유상증자");
  // 제목 → 앱 안의 저장된 원문, 옆의 "DART 원문" → DART 사이트 새 창
  expect(within(rows[1]!).getByRole("link", { name: "유상증자결정" })).toHaveAttribute("href", "/disclosures/20261207000002?fund=TEST");
  expect(rows[1]).not.toHaveTextContent("저장된 원문 없음");
  expect(rows[1]).toHaveTextContent("보통주식 1,000,000주를 새로 발행합니다.");  // 요약 첫 문장
  const link = within(rows[1]!).getByRole("link", { name: /DART 원문/ });
  expect(link).toHaveAttribute("href", "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261207000002");
  expect(link).toHaveAttribute("target", "_blank");
  expect(screen.getByText(/저장된 공시 5건/)).toHaveTextContent("마지막 업데이트 12-08 07:31 (완료)");
  // 탭에 시장·업종
  const tab = screen.getByRole("tab", { name: /가상전자/ });
  expect(tab).toHaveAttribute("aria-selected", "true");
  await waitFor(() => expect(tab).toHaveTextContent("유가증권 · 전자부품"));
});

test("더 보기로 이전 공시를 이어 받는다", async () => {
  server();
  renderApp(<FundDisclosures />);
  await screen.findByRole("list", { name: "가상전자 공시, 최신순" });
  fireEvent.click(screen.getByRole("button", { name: "이전 공시 더 보기" }));
  expect(await screen.findByText("임원ㆍ주요주주특정증권등소유상황보고서")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "이전 공시 더 보기" })).not.toBeInTheDocument();
});

test("다른 종목 탭을 누르거나 화살표로 옮기면 그 종목 공시로 바뀐다", async () => {
  server();
  renderApp(<FundDisclosures />);
  await screen.findByRole("list", { name: "가상전자 공시, 최신순" });
  const first = screen.getByRole("tab", { name: /가상전자/ });
  first.focus();
  fireEvent.keyDown(first, { key: "ArrowDown" });
  const second = screen.getByRole("tab", { name: /가상바이오/ });
  await waitFor(() => expect(second).toHaveAttribute("aria-selected", "true"));
  expect(second).toHaveFocus();
  expect(await screen.findByText("저장된 기간에 가상바이오 공시가 없습니다.")).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: /가상바이오/ })).toHaveTextContent("업종 정보 없음");
  fireEvent.click(first);
  expect(await screen.findByRole("list", { name: "가상전자 공시, 최신순" })).toBeInTheDocument();
});

test("저장된 공시가 없으면 채우는 방법을, 최근 수집이 실패했으면 그 사실을 알린다", async () => {
  server({ "GET /api/v1/disclosures/status": () => json(200, { last: null, last_success: null, n_stored: 0, stored_from: null, stored_to: null }) });
  const { unmount } = renderApp(<FundDisclosures />);
  expect(await screen.findByText("아직 저장된 공시가 없습니다")).toBeInTheDocument();
  unmount();
  const failed = { ...ingest, status: "failed", error: "ConnectError: 연결 실패", started_at: "2026-12-08T18:30:00" };
  server({ "GET /api/v1/disclosures/status": () => json(200, { ...status, last: failed }) });
  renderApp(<FundDisclosures />);
  const note = await screen.findByRole("note");
  expect(note).toHaveTextContent("최근 공시 수집이 실패했습니다");
  expect(note).toHaveTextContent("ConnectError: 연결 실패");
});

test("요약 같은 일부 단계가 멈췄으면 이유를 알린다", async () => {
  const partial = { ...ingest, status: "partial", error: "공시 요약 중단: Claude API 사용 잔액 부족" };
  server({ "GET /api/v1/disclosures/status": () => json(200, { ...status, last: partial, last_success: partial }) });
  renderApp(<FundDisclosures />);
  expect(await screen.findByRole("note")).toHaveTextContent("Claude API 사용 잔액 부족");
});
