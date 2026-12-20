"""정정 공시의 "정정 전 → 정정 후"를 코드가 읽는다 (에이전트 A 단계, docs/agent_design.md 3-1).

실제 정정 공시는 두 모양이다 (2026-12-20 시장 정정 공시 14건으로 확인).
- 거래소 공시: 위에 "1. 정정관련 공시서류 / 2. 정정관련 공시서류제출일 / 3. 정정사유", 아래에 "정정항목 | 정정전 | 정정후" 행들
- DART 서식: "항 목 | (정정요구ㆍ명령관련 여부) | 정정사유 | 정 정 전 | 정 정 후" 행들
머리 행에서 "정정전"·"정정후"(공백 무시) 칸의 열 위치를 찾고, 그 아래 행에서 같은 열의 값을 읽는다.

변화량은 양쪽이 **숫자 하나 + 같은 단위**일 때만 코드가 계산한다 (예: 62,500백만원 → 75,743백만원).
단위가 다르거나 글이면 계산하지 않고 그대로 보여 준다. 숫자를 지어내지 않는다.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from . import document

ONE_NUMBER = re.compile(r"^\s*([+-]?\d[\d,]*(?:\.\d+)?)\s*([^\d\s][^\d]{0,9})?\s*$")


def _norm(s: str) -> str:
    return re.sub(r"\s", "", s)


def _number(text: str) -> tuple[Decimal, str] | None:
    """'62,500백만원' → (62500, '백만원'). 숫자 하나와 짧은 단위만 있는 글일 때만."""
    m = ONE_NUMBER.match(text or "")
    if not m:
        return None
    try:
        return Decimal(m[1].replace(",", "")), (m[2] or "").strip()
    except InvalidOperation:
        return None


DATE = re.compile(r"^\s*(\d{4})\s*(?:[-./]|년)\s*(\d{1,2})\s*(?:[-./]|월)\s*(\d{1,2})\s*일?\s*\.?\s*$")


def _date(text: str):
    from datetime import date

    m = DATE.match(text or "")
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def change(before: str, after: str) -> dict | None:
    """양쪽이 같은 단위의 숫자 하나일 때 변화량·변화율(%), 양쪽이 날짜 하나일 때 며칠 바뀌었나."""
    d1, d2 = _date(before), _date(after)
    if d1 and d2:
        return {"unit": "일", "delta": str((d2 - d1).days), "pct": None}
    a, b = _number(before), _number(after)
    if not a or not b or a[1] != b[1]:
        return None
    diff = b[0] - a[0]
    pct = (diff / a[0] * 100).quantize(Decimal("0.01")) if a[0] else None
    return {"unit": a[1], "delta": str(diff), "pct": str(pct) if pct is not None else None}


def _top_reason(blocks: list[dict]) -> str | None:
    """거래소 공시 모양의 '3. 정정사유 | …' 값."""
    for b in blocks:
        if b["type"] != "table":
            continue
        for row in b["rows"]:
            cells = [c["t"] for c in row if c["t"]]
            if len(cells) >= 2 and _norm(cells[0]).endswith("정정사유"):
                return cells[1]
    return None


def _at(block: dict, line: dict, col: int) -> tuple[str, str | None]:
    """격자의 한 행(line)에서 col 열에 걸린 칸의 글자와 자리 번호."""
    owner = line.get(col)
    if not owner:
        return "", None
    return block["rows"][owner[0]][owner[1]]["t"], f"{block['id']}.r{owner[0]}.c{owner[1]}"


def correction_diff(blocks: list[dict]) -> dict | None:
    """정정 공시 원문에서 정정 항목들. 표를 못 찾으면 None."""
    for b in blocks:
        if b["type"] != "table":
            continue
        rows, g = b["rows"], document.grid(b["rows"])
        for hr, row in enumerate(rows):
            heads = {_norm(c["t"]): c for c in row}
            if "정정전" not in heads or "정정후" not in heads:
                continue
            col = {}  # 머리 칸 → 열 번호
            for c_idx, cell in enumerate(row):
                cols = [k for k, owner in g[hr].items() if owner == (hr, c_idx)]
                if cols:
                    col[_norm(cell["t"])] = cols[0]
            before_c, after_c = col["정정전"], col["정정후"]
            reason_c = col.get("정정사유")
            # 항목 이름은 "정정사유·정정전·정정후·정정요구ㆍ명령관련 여부" 같은 머리 칸보다 왼쪽 열에서만 읽는다
            stop = min(c for h, c in col.items() if h in ("정정사유", "정정전", "정정후") or "정정요구" in h)
            items = []
            for r in range(hr + 1, len(rows)):
                line = g[r]
                (before, before_ref), (after, after_ref) = _at(b, line, before_c), _at(b, line, after_c)
                if not before and not after:
                    continue
                if before_ref == after_ref:  # 표 너비를 가로지르는 안내 줄 (예: "※ 본 [기재정정] …")
                    continue
                label_cols = sorted(c for c in line if c < stop)
                seen, label = set(), []
                for c in label_cols:
                    o = line[c]
                    if o not in seen and rows[o[0]][o[1]]["t"]:
                        seen.add(o)
                        label.append(rows[o[0]][o[1]]["t"])
                item = {"item": " › ".join(label) or "(항목 없음)",
                        "reason": _at(b, line, reason_c)[0] if reason_c is not None else None,
                        "before": before, "after": after, "refs": {"before": before_ref, "after": after_ref},
                        "change": change(before, after)}
                items.append(item)
            if items:
                return {"reason": _top_reason(blocks), "items": items}
    return None
