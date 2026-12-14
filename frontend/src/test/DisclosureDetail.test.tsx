// 공시 원문 화면: 저장된 조각(제목·문단·표)을 글자로만 그리고, 길면 이어서 받고, 원문이 없으면 이유를 알린다.
import { fireEvent, screen, within } from "@testing-library/react";
import { Route, Routes } from "react-router-dom";
import { DisclosureDetail } from "../pages/DisclosureDetail";
import { json, mockFetch, problem, renderApp } from "./utils";

const NO = "20261207000001";
const disclosure = {
  rcept_no: NO, rcept_dt: "2026-12-07", corp_name: "가상전자", title: "유상증자결정", report_nm: "유상증자결정", corrected: false,
  flr_nm: "가상전자", rm: null, category: "rights_offering", category_name: "유상증자", importance: "high", classified_by: "rule",
  url: `https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${NO}`, document_status: "ok",
};
const doc = { n_blocks: 3, n_chars: 1234, sha256: "a".repeat(64), fetched_at: "2026-12-08T07:31:00" };
const page = (over: object) => ({ disclosure, stock_code: "111110", document: doc, blocks: [], next_offset: null, ...over });
const open = () => renderApp(<Routes><Route path="/disclosures/:rceptNo" element={<DisclosureDetail />} /></Routes>, { route: `/disclosures/${NO}?fund=TEST` });

test("제목·문단·표(합친 칸)를 그리고, 원문에 든 태그는 글자로만 보인다", async () => {
  mockFetch({ [`GET /api/v1/disclosures/${NO}?offset=0`]: () => json(200, page({ blocks: [
    { id: "b0", type: "h", text: "유상증자 결정" },
    { id: "b1", type: "table", rows: [[{ t: "구분", cs: 2, rs: 1, h: true }], [{ t: "신주", cs: 1, rs: 1, h: false }, { t: "1,000,000", cs: 1, rs: 1, h: false }]] },
    { id: "b2", type: "p", text: "<img src=x onerror=alert(1)>" },
  ] })) });
  const { container } = open();
  const region = await screen.findByRole("region", { name: "저장된 원문" });
  expect(within(region).getByRole("heading", { name: "유상증자 결정" })).toHaveAttribute("id", "b0");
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
