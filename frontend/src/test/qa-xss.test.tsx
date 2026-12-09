// [QA 원태] 브리핑 원문(markdown) 추가 공격 사례. 원문은 DART 공시 제목 등 바깥 글자가 섞여 들어오므로
// 어떤 글자가 와도 실행되는 요소(script·img·iframe·이벤트 속성)나 DART 밖 링크가 생기면 안 된다.
import { render } from "@testing-library/react";
import { Briefing } from "../lib/Briefing";

const DANGEROUS_TAGS = "script, img, iframe, object, embed, svg, style, form, input, button, link, meta, base";

function check(md: string) {
  const { container } = render(<Briefing text={md} />);
  expect(container.querySelectorAll(DANGEROUS_TAGS)).toHaveLength(0);
  for (const el of container.querySelectorAll("*")) {
    for (const a of el.attributes) {
      expect(a.name.startsWith("on")).toBe(false); // onclick·onerror 등 이벤트 속성 없음
      expect(a.value.toLowerCase()).not.toMatch(/^\s*(javascript|data|vbscript):/);
    }
  }
  const hrefs = [...container.querySelectorAll("a")].map((a) => a.getAttribute("href") ?? "");
  for (const h of hrefs) expect(h).toMatch(/^https:\/\/dart\.fss\.or\.kr\//);
  return { container, hrefs };
}

test("javascript:·data: 링크와 markdown 링크 문법은 링크가 되지 않고 글자로 남는다", () => {
  const { container, hrefs } = check([
    "- [원문](javascript:alert(1))",
    "- javascript:alert(document.cookie)",
    "- data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==",
    "- <a href=\"javascript:alert(1)\">눌러 보세요</a>",
  ].join("\n"));
  expect(hrefs).toEqual([]);
  expect(container.textContent).toContain("[원문](javascript:alert(1))");
  expect(container.textContent).toContain('<a href="javascript:alert(1)">눌러 보세요</a>');
});

test("표 안의 HTML 은 칸의 글자로만 보인다", () => {
  const { container } = check([
    "| 종목 | 내용 |",
    "|---|---|",
    "| <img src=x onerror=alert(1)> | <script>alert(2)</script> |",
    "| <iframe src=https://evil.example></iframe> | <b onclick=alert(3)>굵게</b> |",
  ].join("\n"));
  const tds = [...container.querySelectorAll("td")].map((td) => td.textContent);
  expect(tds).toEqual([
    "<img src=x onerror=alert(1)>", "<script>alert(2)</script>",
    "<iframe src=https://evil.example></iframe>", "<b onclick=alert(3)>굵게</b>",
  ]);
});

test("DART 처럼 보이는 가짜 주소는 링크가 되지 않는다", () => {
  const { hrefs } = check([
    "- https://dart.fss.or.kr.evil.example/x",
    "- https://dart.fss.or.kr@evil.example/x",
    "- http://dart.fss.or.kr/dsaf001/main.do?rcpNo=1",
    "- https://DART.fss.or.kr/x",
  ].join("\n"));
  expect(hrefs).toEqual([]);
});

test("진짜 DART 주소 뒤에 따옴표·이벤트 글자를 붙여도 속성이 깨지지 않는다 (링크는 새 탭, opener 차단)", () => {
  const { container, hrefs } = check('- 원문 https://dart.fss.or.kr/x?rcpNo=1"onmouseover="alert(1)');
  expect(hrefs).toHaveLength(1);
  const a = container.querySelector("a")!;
  expect(a.getAttribute("onmouseover")).toBeNull();
  expect(a.getAttribute("rel")).toBe("noopener noreferrer");
  expect(a.getAttribute("target")).toBe("_blank");
});

test("제목·중요 공시 제목 줄에 HTML 을 넣어도 글자로", () => {
  const { container } = check(["# <svg onload=alert(1)>", "### <style>*{display:none}</style> 유상증자", "## <math><mi xlink:href=javascript:alert(1)>"].join("\n"));
  expect(container.querySelector("h1")).toHaveTextContent("<svg onload=alert(1)>");
  expect(container.querySelector("h3")).toHaveTextContent("<style>*{display:none}</style> 유상증자");
});
