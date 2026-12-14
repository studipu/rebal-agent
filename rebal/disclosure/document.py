"""공시 원문(document.xml) 해석: zip → 순서 있는 조각(block) 목록.

DART 원문은 두 형식이다: DART XML(<DOCUMENT>, 주요사항보고서·정기보고서 등)과 HTML(거래소 공시). 둘 다 표가 중심이라
글과 표를 나눠 담고, 표는 칸 단위로 둔다 → 나중에 요약의 근거를 "몇 번째 조각의 몇 번째 칸"으로 가리킬 수 있다.

조각
- {"id": "b0", "type": "h" | "p", "text": "..."}              제목 / 문단 (줄바꿈은 \\n)
- {"id": "b1", "type": "table", "rows": [[칸, ...], ...]}      칸 = {"t": 글, "cs": 가로 합침, "rs": 세로 합침, "h": 머리칸}
- {"id": "b2", "type": "img", "text": "설명"}                  그림은 저장하지 않고 자리만 표시
번호는 문서 안 순서. 해석 방법을 바꾸면 PARSER_VERSION 을 올린다 → 보관한 원본으로 다시 해석한다.

글자는 원문 그대로다 (공백만 정리). 서식·스크립트·주소는 버리므로 화면은 글자만 그리면 된다.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterator
from html.parser import HTMLParser

PARSER_VERSION = 1
MAX_FILES = 30
MAX_BYTES = 80 * 1024 * 1024  # 압축을 푼 크기 상한 (정기보고서가 약 7MB)

CELLS = {"td", "th", "te", "tu"}  # te·tu: DART XML 의 입력 칸
BREAKS = {"p", "div", "li", "ul", "ol", "dl", "dt", "dd", "section-1", "section-2", "section-3", "library", "pgbrk", "tr"}
HEADINGS = {"dart-title", "h1", "h2", "h3", "h4", "h5", "h6"}
BR = "\x00"  # 줄바꿈 자리 (원문 소스의 줄바꿈은 의미가 없어 공백으로 본다)


class DocumentError(ValueError):
    """원문을 해석할 수 없음."""


def clean(s: str) -> str:
    s = re.sub(r"\s+", " ", s)
    return "\n".join(x for x in (p.strip() for p in s.split(BR)) if x)


def _span(v: str | None) -> int:
    try:
        return min(max(int(v or 1), 1), 200)
    except ValueError:
        return 1


class _Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks: list[dict] = []
        self.buf: list[str] = []
        self.kind = "p"
        self.depth = 0  # 표 안의 표
        self.rows: list[list[dict]] = []
        self.row: list[dict] | None = None
        self.cell: dict | None = None
        self.cell_buf: list[str] = []
        self.skip: str | None = None

    def _add(self, **block):
        self.blocks.append({"id": "", **block})

    def flush(self):
        text = clean("".join(self.buf))
        self.buf = []
        if text:
            self._add(type=self.kind, text=text)
            self.kind = "p"

    def _end_cell(self):
        if self.cell is not None:
            self.cell["t"] = clean("".join(self.cell_buf))
            self.row.append(self.cell)
        self.cell, self.cell_buf = None, []

    def _end_row(self):
        self._end_cell()
        if self.row:
            self.rows.append(self.row)
        self.row = None

    def _end_table(self):
        self._end_row()
        rows, covered = [], 0  # covered: 위 행의 세로 합침이 아직 덮고 있는 행 수
        for r in self.rows:
            tallest = max(c["rs"] for c in r)
            if covered or tallest > 1 or any(c["t"] for c in r):  # 빈 행은 버린다 (세로 합침에 걸린 행은 남김)
                rows.append(r)
            covered = max(covered - 1, tallest - 1, 0)
        if any(c["t"] for r in rows for c in r):
            self._add(type="table", rows=rows)
        self.rows = []

    def _break(self):
        if self.cell is not None:
            self.cell_buf.append(BR)
        else:
            self.flush()

    def handle_starttag(self, tag, attrs):
        if self.skip:
            return
        a = dict(attrs)
        if tag in ("style", "script", "img"):
            if tag == "img":
                self._image()  # DART XML 은 <IMG>파일이름</IMG>, HTML 은 닫는 태그가 없다
                if not a.get("src"):
                    self.skip = tag
            else:
                self.skip = tag
        elif tag == "br":
            (self.cell_buf if self.cell is not None else self.buf).append(BR)
        elif tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.flush()
                self.rows, self.row = [], None
            else:
                self._break()
        elif self.depth == 1 and tag == "tr":
            self._end_row()
            self.row = []
        elif self.depth == 1 and tag in CELLS:
            self._end_cell()
            if self.row is None:
                self.row = []
            self.cell = {"t": "", "cs": _span(a.get("colspan")), "rs": _span(a.get("rowspan")), "h": tag == "th"}
        elif self.depth > 1 and tag in CELLS:
            self.cell_buf.append(" ")
        elif tag in HEADINGS or "xforms_title" in (a.get("class") or ""):
            self._break()
            self.kind = "h"
        elif tag in BREAKS:
            self._break()

    def _image(self):
        if self.cell is not None:
            self.cell_buf.append(" [그림] ")
        else:
            self.flush()
            self._add(type="img", text="그림")

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip:
                self.skip = None
            return
        if tag == "table" and self.depth:
            self.depth -= 1
            if self.depth == 0:
                self._end_table()
            else:
                self._break()
        elif self.depth == 1 and tag == "tr":
            self._end_row()
        elif self.depth == 1 and tag in CELLS:
            self._end_cell()
        elif tag in HEADINGS or tag in BREAKS:
            self._break()

    def handle_data(self, data):
        if not self.skip:
            (self.cell_buf if self.cell is not None else self.buf).append(data)

    def finish(self) -> list[dict]:
        self.close()
        if self.depth:  # 닫히지 않은 표
            self._end_table()
        self.flush()
        return self.blocks


def decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp949", "replace")


def body_of(text: str) -> str:
    """본문만 (머리말의 서식·요약 정보 제외). DART 전용 표기를 표준 파서가 읽을 수 있게 바꾼다."""
    m = re.search(r"<body\b", text, re.I)
    text = text[m.start():] if m else text
    text = re.sub(r"&cr;", "<br>", text, flags=re.I)  # DART XML 의 줄바꿈
    return re.sub(r"<(/?)title\b", r"<\1dart-title", text, flags=re.I)  # <TITLE> 은 파서가 특별 취급하므로 이름을 바꾼다


def parse_text(text: str) -> list[dict]:
    p = _Parser()
    p.feed(body_of(text))
    return p.finish()


def parse_zip(zip_bytes: bytes, rcept_no: str) -> list[dict]:
    """원문 zip 의 모든 문서를 본문 → 첨부 순서로 이어 붙인다. 글자가 하나도 없으면 DocumentError."""
    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
            infos = [i for i in z.infolist() if i.filename.lower().endswith((".xml", ".html", ".htm"))]
            if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_BYTES:
                raise DocumentError("원문이 너무 큽니다")
            infos.sort(key=lambda i: (not i.filename.startswith(f"{rcept_no}."), i.filename))
            files = [decode(z.read(i)) for i in infos]
    except (zipfile.BadZipFile, EOFError) as e:
        raise DocumentError("원문 압축 파일이 깨졌습니다") from e
    blocks: list[dict] = []
    for n, text in enumerate(files):
        part = parse_text(text)
        if n and part:
            name = re.search(r"<document-name[^>]*>(.*?)</document-name>", text, re.I | re.S)
            title = clean(re.sub(r"<[^>]+>", "", name.group(1))) if name else ""
            blocks.append({"id": "", "type": "h", "text": f"첨부: {title or n}"})
        blocks += part
    if not any(b["type"] != "img" for b in blocks):
        raise DocumentError("원문에서 글자를 찾지 못했습니다")
    for i, b in enumerate(blocks):
        b["id"] = f"b{i}"
    return blocks


def text_of(block: dict) -> str:
    if block["type"] == "table":
        return "\n".join(" | ".join(c["t"] for c in r) for r in block["rows"])
    return block["text"]


def n_chars(blocks: list[dict]) -> int:
    return sum(len(b.get("text", "")) if b["type"] != "table" else sum(len(c["t"]) for r in b["rows"] for c in r)
               for b in blocks)


# ---------------- 자리(ref) ----------------
# 글 조각은 "b3", 표의 칸은 "b5.r2.c1" (5번 조각의 2번 행, 1번 칸. 모두 0부터, 칸은 그 행에 적힌 순서).

REF = re.compile(r"b(\d+)(?:\.r(\d+)\.c(\d+))?")


def text_at(blocks: list[dict], ref: str) -> str | None:
    """그 자리의 글자. 없는 자리면 None (표에서 칸을 정하지 않은 "b5" 도 None)."""
    m = REF.fullmatch(ref)
    if not m or int(m[1]) >= len(blocks):
        return None
    b = blocks[int(m[1])]
    if b["type"] != "table":
        return b["text"] if m[2] is None and b["type"] != "img" else None
    if m[2] is None or int(m[2]) >= len(b["rows"]) or int(m[3]) >= len(b["rows"][int(m[2])]):
        return None
    return b["rows"][int(m[2])][int(m[3])]["t"]


def places(blocks: list[dict]) -> Iterator[tuple[str, str]]:
    """글자가 있는 모든 자리: (ref, 글자)."""
    for b in blocks:
        if b["type"] == "table":
            for r, row in enumerate(b["rows"]):
                for c, cell in enumerate(row):
                    if cell["t"]:
                        yield f"{b['id']}.r{r}.c{c}", cell["t"]
        elif b["type"] != "img":
            yield b["id"], b["text"]


def grid(rows: list[list[dict]]) -> list[dict[int, tuple[int, int]]]:
    """합친 칸을 펼친 격자: 행마다 {열 번호: (그 칸이 적힌 행, 그 행에서 몇 번째 칸)}."""
    out: list[dict[int, tuple[int, int]]] = [{} for _ in rows]
    for r, row in enumerate(rows):
        col = 0
        for c, cell in enumerate(row):
            while col in out[r]:
                col += 1
            for rr in range(r, min(r + cell["rs"], len(rows))):
                for cc in range(col, col + cell["cs"]):
                    out[rr].setdefault(cc, (r, c))
            col += cell["cs"]
    return out


def labels(blocks: list[dict], ref: str) -> list[str]:
    """그 자리를 읽는 데 필요한 이름표. 칸: 같은 행에서 왼쪽에 걸린 칸들(세로로 합친 칸 포함)과 그 열의 머리칸.
    글: 바로 앞 제목."""
    m = REF.fullmatch(ref)
    i = int(m[1])
    b = blocks[i]
    if b["type"] != "table":
        head = next((x["text"] for x in reversed(blocks[:i]) if x["type"] == "h"), None)
        return [head] if head and b["type"] != "h" else []
    here, rows = (int(m[2]), int(m[3])), b["rows"]
    g = grid(rows)
    line = g[here[0]]
    col = next((c for c in sorted(line) if line[c] == here), 0)
    found = [line[c] for c in sorted(line) if c < col]
    found += [o for r in range(here[0]) if (o := g[r].get(col)) and rows[o[0]][o[1]]["h"]]
    texts = [rows[r][c]["t"] for r, c in dict.fromkeys(found) if (r, c) != here]
    return [t for t in texts if t and t != "-"]
