"""거절 사유 문장: 규칙 이름을 사람이 읽는 모양("C1, C2")으로 쓴다. 파이썬 목록 표기(['C1'])가 화면에 나오지 않게."""

from __future__ import annotations

from rebal.jobs.pipeline import _refusal
from rebal.rebalancing import service


def test_pipeline_refusal_lists_rule_names_plainly():
    assert _refusal("compliance", {"passed": False, "blocked_by": ["C1", "C2"]}).startswith("한도 위반 C1, C2: ")
    assert _refusal("validation", {"passed": False, "failed": ["V3"]}).startswith("검증 실패 V3: ")
    assert _refusal("compliance", {"passed": True, "blocked_by": []}) is None


def test_order_sheet_refusal_names_rule_and_keeps_details(home):
    r = service.compute_rebalance("FUND-C")  # 단일 종목 한도(C1) 위반
    reason = service.write_order_sheet(r["run_id"])["reason"]
    assert reason.startswith("한도 위반 C1: ")
    assert "068440" in reason  # 어떤 종목인지 등 상세는 그대로 남는다
