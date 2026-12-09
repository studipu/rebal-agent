// 브리핑 원문: 정해진 형식만 요소로 바꾸고, 나머지 글자는 HTML 로 해석하지 않는다. 링크는 DART 주소만
import { render } from "@testing-library/react";
import { Briefing } from "../lib/Briefing";

test("제목·목록·표·DART 링크는 요소로, 위험한 글자는 그대로 글자로", () => {
  const md = [
    "# 아침 브리핑",
    "## 중요",
    "### 유상증자 <script>alert(1)</script>",
    "- 원문 https://dart.fss.or.kr/dsaf001/main.do?rcpNo=1",
    "- 가짜 https://evil.example/x",
    "| 항목 | 값 |",
    "|---|---|",
    "| 신주 | 1,000 |",
    "<img src=x onerror=alert(1)>",
  ].join("\n");
  const { container } = render(<Briefing text={md} />);
  expect(container.querySelector("h1")).toHaveTextContent("아침 브리핑");
  expect(container.querySelector("script")).toBeNull();
  expect(container.querySelector("img")).toBeNull();
  expect(container.textContent).toContain("<script>alert(1)</script>");
  const links = [...container.querySelectorAll("a")].map((a) => a.getAttribute("href"));
  expect(links).toEqual(["https://dart.fss.or.kr/dsaf001/main.do?rcpNo=1"]);
  expect(container.querySelector("td")).toHaveTextContent("신주");
});
