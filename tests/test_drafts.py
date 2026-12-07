"""메일 초안: placeholder, 숫자 대조, 템플릿 대체 (SPEC 8-2)."""

import json
from decimal import Decimal

from conftest import run_until_sheet

from rebal.core import drafts, runs
from rebal.rebalancing import service


def fake_llm(*responses):
    """미리 정한 응답을 차례로 돌려주는 가짜 LLM. 호출 횟수를 기록한다."""
    calls = []

    def fn(system, user):
        calls.append(user)
        r = responses[min(len(calls) - 1, len(responses) - 1)]
        return r, {"status": "ok" if r else "no_credentials", "model": "fake"}

    fn.calls = calls
    return fn


GOOD = {"greeting": "안녕하세요, {broker_name} 담당자님.",
        "summary": "{fund_id} 주문 {n_orders}건, 매수 합계 {total_buy_krw}원입니다.",
        "requests": "{order_instruction} 집행 후 체결내역 회신 부탁드립니다."}
HALLUCINATED = {**GOOD, "summary": "{fund_id} 주문을 약 2.4억 원 규모로 요청드립니다."}
UNKNOWN_KEY = {**GOOD, "summary": "{fund_id} 목표 수익률 {expected_return} 입니다."}


def test_extract_numbers_normalizes_units():
    vals = dict(drafts.extract_numbers("매수 1.2억 원, 매도 120만 원, 수량 4,038주"))
    assert vals["1.2억"] == Decimal(120_000_000)
    assert vals["120만"] == Decimal(1_200_000)
    assert vals["4,038"] == Decimal(4038)


def test_number_attached_to_korean_is_caught():
    assert drafts.check_numbers("총3억원", allowed=set()) == ["3억"]


def _draft(run_id, llm):
    return service.draft_order_email(run_id, llm_fn=llm)


def test_good_llm_response_is_accepted(home):
    run_id, _ = run_until_sheet("FUND-B")
    llm = fake_llm(GOOD)
    r = _draft(run_id, llm)
    assert r["source"] == "llm" and r["rejections"] == 0
    body = (runs.run_dir(run_id) / "order_email.md").read_text(encoding="utf-8")
    assert "FUND-B 주문 3건" in body  # placeholder가 코드 값으로 채워짐


def test_hallucinated_number_is_rejected_then_regenerated(home):
    run_id, _ = run_until_sheet("FUND-B")
    llm = fake_llm(HALLUCINATED, GOOD)
    r = _draft(run_id, llm)
    assert r["source"] == "llm" and r["rejections"] == 1
    assert "표에 없는 숫자" in llm.calls[1]  # 재생성 요청에 반려 사유가 전달됨


def test_persistent_hallucination_falls_back_to_template(home):
    run_id, _ = run_until_sheet("FUND-B")
    llm = fake_llm(HALLUCINATED)
    r = _draft(run_id, llm)
    assert r["source"] == "template_fallback" and r["rejections"] == 3
    assert len(llm.calls) == 3  # 최초 1회 + 재생성 2회
    meta = json.loads((runs.run_dir(run_id) / "draft_meta.json").read_text(encoding="utf-8"))
    assert all(a["result"] == "rejected" for a in meta["attempts"])


def test_unknown_placeholder_is_rejected(home):
    run_id, _ = run_until_sheet("FUND-B")
    r = _draft(run_id, fake_llm(UNKNOWN_KEY, GOOD))
    assert r["rejections"] == 1


def test_no_api_key_uses_template(home):
    run_id, _ = run_until_sheet("FUND-A")
    r = service.draft_order_email(run_id)  # 기본 LLM 경로, REBAL_LLM_DISABLED=1
    assert r["source"] == "template_fallback"
    meta = json.loads((runs.run_dir(run_id) / "draft_meta.json").read_text(encoding="utf-8"))
    assert meta["attempts"][0]["status"] == "no_credentials"


def test_eml_has_attachment_and_draft_header(home):
    import email
    from email import policy

    run_id, _ = run_until_sheet("FUND-A")
    service.draft_order_email(run_id)
    msg = email.message_from_bytes((runs.run_dir(run_id) / "order_email.eml").read_bytes(), policy=policy.default)
    assert msg["X-Rebal-Status"] == "DRAFT"
    att = [p.get_filename() for p in msg.iter_attachments()]
    assert att == ["FUND-A_주문지_20261210.xlsx"]


def test_draft_requires_order_sheet(home):
    r = service.compute_rebalance("FUND-C")  # 한도 위반이라 주문지 없음
    d = service.draft_order_email(r["run_id"])
    assert d["refused"] and "주문지" in d["reason"]
