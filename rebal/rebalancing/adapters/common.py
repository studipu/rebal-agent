"""어댑터 공통: 종목코드·숫자 정규화."""

from __future__ import annotations

import math
import re


class AdapterError(ValueError):
    """원본 파일 형식 오류. 메시지에 파일명과 행 번호를 담는다."""


def normalize_ticker(value) -> str:
    """'A001230', '001230', 1230, 1230.0 -> '001230'.

    엑셀은 '001230'을 숫자 1230으로 저장해 앞자리 0을 지우는 일이 흔하다. 6자리로 다시 채운다.
    """
    if value is None or (isinstance(value, float) and math.isnan(value)):
        raise ValueError("종목코드가 비어 있음")
    s = str(value).strip()
    if s.endswith(".0"):
        s = s[:-2]
    if s[:1] in ("A", "a"):
        s = s[1:]
    if not re.fullmatch(r"\d{1,6}", s):
        raise ValueError(f"종목코드 형식 오류: {value!r}")
    return s.zfill(6)


def to_int(value) -> int:
    """'12,345' / 12345 / 12345.0 -> 12345. 소수가 남으면 오류."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        raise ValueError("숫자가 비어 있음")
    if isinstance(value, int):
        return value
    s = str(value).strip().replace(",", "")
    try:
        f = float(s)
    except ValueError as e:
        raise ValueError(f"숫자 형식 오류: {value!r}") from e
    if f != int(f):
        raise ValueError(f"정수가 아님: {value!r}")
    return int(f)
