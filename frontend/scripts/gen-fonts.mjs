// 글꼴 CSS 만들기 (npm run gen:fonts) → src/styles/fonts.css
// 왜: 서버의 보안 규칙(CSP)이 외부 글꼴(Google Fonts)을 막는다 → 글꼴 파일을 이 프로젝트 안(@fontsource)에서 같은 주소로 준다.
// 쓰는 굵기만 넣고, 옛 형식(woff)은 빼고 woff2 만 남긴다 (빌드 결과 크기를 절반으로).
// 한글 글꼴은 글자 묶음(unicode-range)마다 파일이 나뉘어 있어, 브라우저는 화면에 실제로 나온 글자의 묶음만 받는다.
import { readFileSync, writeFileSync } from "node:fs";

const FONTS = [
  ["ibm-plex-sans-kr", [400, 500, 600]], // 화면 글꼴 (--ui)
  ["noto-serif-kr", [400, 600]],         // 문서 글꼴 (--doc). 700 은 넣지 않는다 → 브라우저가 600 으로 그린다
];

let out = "/* 자동 생성 파일 (scripts/gen-fonts.mjs). 직접 고치지 말 것. */\n";
for (const [pkg, weights] of FONTS) {
  for (const w of weights) {
    const css = readFileSync(`node_modules/@fontsource/${pkg}/${w}.css`, "utf8")
      .replace(/,\s*url\([^)]*\.woff\)\s*format\('woff'\)/g, "")
      .replaceAll("url(./files/", `url(../../node_modules/@fontsource/${pkg}/files/`);
    out += css + "\n";
  }
}
writeFileSync("src/styles/fonts.css", out);
console.log("src/styles/fonts.css", out.length, "bytes");
