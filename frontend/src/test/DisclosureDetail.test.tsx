// 공시 원문 화면: 저장된 조각(제목·문단·표)을 글자로만 그리고, 길면 이어서 받고, 원문이 없으면 이유를 알린다.
import { fireEvent, screen, within } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import { DisclosureDetail } from "../pages/DisclosureDetail";
import { json, mockFetch, problem, renderApp } from "./utils";

const NO = "20261207000001";
const disclosure = {
  rcept_no: NO, rcept_dt: "2026-12-07", corp_name: "가상전자", title: "유상증자결정", report_nm: "유상증자결정", corrected: false,
  flr_nm: "가상전자", rm: null, category: "rights_offering", category_name: "유상증자", importance: "high", classified_by: "rule",
  url: `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${NO}`, document_status: "ok", summary_status: null, summary_head: null, correction_of: null, corrected_by: [],
};
const doc = { n_blocks: 3, n_chars: 1234, sha256: "a".repeat(64), fetched_at: "2026-12-08T07:31:00" };
const page = (over: object) => ({ disclosure, stock_code: "111110", document: doc, summary: null, context: null, blocks: [], next_offset: null, ...over });
const open = () => renderApp(<Routes><Route path="/disclosures/:rceptNo" element={<DisclosureDetail />} /></Routes>, { route: `/disclosures/${NO}?fund=TEST` });

test("제목·문단·표(합친 칸)를 그리고, 원문에 든 태그는 글자로만 보인다", async () => {
  mockFetch({ [`GET /api/v1/disclosures/${NO}?offset=0`]: () => json(200, page({ blocks: [
    { id: "b0", type: "h", text: "유상증자 결정" },
    { id: "b1", type: "table", rows: [[{ t: "구분", cs: 2, rs: 1, h: true }], [{ t: "신주", cs: 1, rs: 1, h: false }, { t: "1,000,000", cs: 1, rs: 1, h: false }]] },
    { id: "b2", type: "p", text: "<img src=x onerror=alert(1)>" },
  ] })) });
  const { container } = open();
  const region = await screen.findByRole("region", { name: "저장된 원문" });
  expect(within(region).getByRole("heading", { name: "유상증자 결정" })).toHaveAttribute("id", "ref-b0");
  expect(within(region).getByRole("columnheader", { name: "구분" })).toHaveAttribute("colspan", "2");
  expect(within(region).getByRole("row", { name: "신주 1,000,000" })).toBeInTheDocument();
  expect(within(region).getByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
  expect(container.querySelector("img")).toBeNull();
  expect(screen.getByRole("link", { name: /공시 목록/ })).toHaveAttribute("href", "/disclosures?fund=TEST&stock=111110");
  expect(screen.getByRole("link", { name: /DART 원문 보기/ })).toHaveAttribute("href", disclosure.url);
});

test("긴 원문은 이어서 받는다", async () => {
  mockFetch({
    [`GET /api/v1/disclosures/${NO}?offset=0`]: () => json(200, page({ blocks: [{ id: "b0", type: "p", text: "앞부분" }], next_offset: 200 })),
    [`GET /api/v1/disclosures/${NO}?offset=200`]: () => json(200, page({ blocks: [{ id: "b200", type: "p", text: "뒷부분" }] })),
  });
  open();
  fireEvent.click(await screen.findByRole("button", { name: /원문 이어서 보기/ }));
  expect(await screen.findByText("뒷부분")).toBeInTheDocument();
  expect(screen.getByText("앞부분")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /원문 이어서 보기/ })).not.toBeInTheDocument();
});

test.each([["unavailable", "DART 에 원문 파일이 없는 공시입니다"], ["failed", "원문을 읽지 못했습니다"], [null, "아직 저장된 원문이 없습니다"]])(
  "원문이 없으면 이유를 알린다: %s", async (st, text) => {
    mockFetch({ [`GET /api/v1/disclosures/${NO}?offset=0`]: () => json(200, page({ document: null, disclosure: { ...disclosure, document_status: st } })) });
    open();
    expect(await screen.findByRole("note")).toHaveTextContent(text);
    expect(screen.getByRole("link", { name: /DART 원문 보기/ })).toBeInTheDocument();
  });

test("없는 공시면 오류를 보여 준다", async () => {
  mockFetch({ [`GET /api/v1/disclosures/${NO}?offset=0`]: () => problem(404, "저장된 공시가 없습니다") });
  open();
  expect(await screen.findByText(/저장된 공시가 없습니다/)).toBeInTheDocument();
});

describe("요약과 근거", () => {
  const scroll = vi.fn();
  beforeEach(() => { scroll.mockClear(); Element.prototype.scrollIntoView = scroll; });
  const table = { id: "b1", type: "table", rows: [[{ t: "보통주식 (주)", cs: 1, rs: 1, h: false }, { t: "총 1,000,000", cs: 1, rs: 1, h: false }]] };
  const summary = { n_dropped: 1, model: "claude-x", created_at: "2026-12-08T07:31:00", sentences: [
    { text: "보통주식 1,000,000주를 발행합니다.", evidence: [{ ref: "b1.r0.c1", quote: "1,000,000", start: 2, end: 11, labels: ["보통주식 (주)"] }] },
    { text: "목적은 시설자금입니다.", evidence: [{ ref: "b200", quote: "시설자금", start: 0, end: 4, labels: ["자금 목적"] }] },
  ] };

  test("근거를 누르면 원문의 그 칸으로 가서 인용 구절만 칠하고, 요약으로 돌아올 수 있다", async () => {
    mockFetch({ [`GET /api/v1/disclosures/${NO}?offset=0`]: () => json(200, page({ summary, blocks: [{ id: "b0", type: "p", text: "1,000,000" }, table] })) });
    const { container } = open();
    const box = await screen.findByRole("region", { name: "요약" });
    expect(box).toHaveTextContent("AI(claude-x)가 쓴 요약입니다");
    expect(box).toHaveTextContent("근거를 확인하지 못한 문장 1개는 뺐습니다");
    expect(container.querySelector("mark")).toBeNull();
    const btn = within(box).getByRole("button", { name: /보통주식 \(주\).*1,000,000.*원문에서 보기/ });
    fireEvent.click(btn);
    const marks = container.querySelectorAll("mark");
    expect(marks).toHaveLength(1);  // 같은 숫자가 다른 곳(b0)에 있어도 근거 자리만
    expect(marks[0]).toHaveTextContent(/^1,000,000$/);
    expect(marks[0]!.closest("td")).toHaveTextContent("총 1,000,000");
    expect(marks[0]!.closest("td")).toHaveFocus();
    expect(btn).toHaveAttribute("aria-pressed", "true");
    expect(scroll).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "요약으로 돌아가기" }));
    expect(container.querySelector("mark")).toBeNull();
    expect(screen.getByRole("heading", { name: "요약" })).toHaveFocus();
  });

  test("근거가 아직 받지 않은 뒷부분에 있으면 이어 받아서 보여 준다", async () => {
    mockFetch({
      [`GET /api/v1/disclosures/${NO}?offset=0`]: () => json(200, page({ summary, blocks: [table], next_offset: 200 })),
      [`GET /api/v1/disclosures/${NO}?offset=200`]: () => json(200, page({ summary, blocks: [{ id: "b200", type: "p", text: "시설자금 조달" }] })),
    });
    const { container } = open();
    fireEvent.click(await screen.findByRole("button", { name: /시설자금/ }));
    expect(await screen.findByText("시설자금", { selector: "mark" })).toBeInTheDocument();
    expect(container.querySelector("#ref-b200")).toHaveFocus();
  });

  test.each([["periodic", "정기보고서"], ["too_long", "문서가 길어"], ["failed", "근거를 원문에서 확인할 수 있는 요약을 만들지 못했습니다"], [null, "아직 요약이 없습니다"]])(
    "요약이 없으면 이유를 알린다: %s", async (st, text) => {
      mockFetch({ [`GET /api/v1/disclosures/${NO}?offset=0`]: () => json(200, page({ disclosure: { ...disclosure, summary_status: st }, blocks: [table] })) });
      open();
      expect(await screen.findByRole("region", { name: "요약" })).toHaveTextContent(text);
    });
});

describe("정정 관계", () => {
  const ref = { rcept_no: "20261209000475", rcept_dt: "2026-12-09", title: "임원 보고서" };
  const one = (d: object) => mockFetch({ [`GET /api/v1/disclosures/${NO}?offset=0`]: () => json(200, page({ disclosure: { ...disclosure, ...d } })) });

  test("나중에 정정된 공시는 정정 전 내용이라고 알리고 정정 공시로 이어 준다", async () => {
    one({ corrected_by: [ref, { ...ref, rcept_no: "20261209000400" }] });
    open();
    const note = await screen.findByRole("note");
    expect(note).toHaveTextContent("이 공시는 나중에 정정되었습니다");
    expect(note).toHaveTextContent("정정 2번");
    expect(within(note).getByRole("link")).toHaveAttribute("href", `/disclosures/${ref.rcept_no}?fund=TEST`);
  });

  test("정정 공시는 원래 공시로 이어 준다", async () => {
    one({ corrected: true, correction_of: { first_filed: "2026-12-09", original: ref, n_candidates: 1 } });
    open();
    expect(within(await screen.findByRole("note")).getByRole("link", { name: /임원 보고서/ })).toBeInTheDocument();
  });

  test.each([[2, "여러 건이라 하나로 정하지 않았습니다"], [0, "저장된 기간 밖이라"]])(
    "원래 공시를 하나로 정할 수 없으면 날짜와 이유만 알린다 (후보 %i건)", async (n, text) => {
      one({ corrected: true, correction_of: { first_filed: "2026-12-01", original: null, n_candidates: n } });
      open();
      const note = await screen.findByRole("note");
      expect(note).toHaveTextContent("2026-12-01");
      expect(note).toHaveTextContent(text);
      expect(within(note).queryByRole("link")).toBeNull();
    });
});

describe("이 공시의 맥락", () => {
  const ctx = (c: object) => mockFetch({ [`GET /api/v1/disclosures/${NO}?offset=0`]: () => json(200, page({ context: c })) });

  test("정정이면 찾아본 범위·원래 공시·정정 전후 값과 코드가 계산한 변화를 보여 준다", async () => {
    ctx({ kind: "correction", label: "정정 (이미 발표한 내용 변경)", history_since: "2025-12-09", history_days: 364,
      prior: [{ rcept_no: "20261207000007", rcept_dt: "2026-12-07", title: "단일판매ㆍ공급계약체결", relation: "정정 대상 (원래 공시)" }],
      correction_diff: { reason: "계약금액 변경", items: [
        { item: "계약금액", reason: null, before: "1,000", after: "1,200", refs: {}, change: { unit: "", delta: "200", pct: "20.00" } },
        { item: "종료일", reason: null, before: "2026-12-21", after: "2026-12-19", refs: {}, change: { unit: "일", delta: "-2", pct: null } },
        { item: "상대방", reason: null, before: "가", after: "나", refs: {}, change: null },
      ] } });
    open();
    const box = await screen.findByRole("region", { name: "이 공시의 맥락" });
    expect(box).toHaveTextContent("정정 (이미 발표한 내용 변경)");
    expect(box).toHaveTextContent("2025-12-09부터 받아 두고 찾아봤습니다 (364일)");
    expect(within(box).getByRole("link", { name: /단일판매/ })).toHaveAttribute("href", "/disclosures/20261207000007?fund=TEST");
    const t = within(box).getByRole("table", { name: "정정 전후 값" });
    expect(within(t).getByRole("row", { name: /계약금액/ })).toHaveTextContent("+200 (+20.00%)");
    expect(within(t).getByRole("row", { name: /종료일/ })).toHaveTextContent("-2일");
    expect(within(t).getByRole("row", { name: /상대방/ })).toHaveTextContent("—");
  });

  test("앞선 공시가 없으면 목록 없이 분류와 범위만", async () => {
    ctx({ kind: "unknown", label: "판단 근거 부족 (과거 이력이 짧음)", history_since: null, history_days: 0, prior: [], correction_diff: null });
    open();
    const box = await screen.findByRole("region", { name: "이 공시의 맥락" });
    expect(box).toHaveTextContent("앞선 공시를 받아 두지 않았습니다");
    expect(within(box).queryByRole("list")).toBeNull();
  });
});
