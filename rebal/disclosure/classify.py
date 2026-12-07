"""공시 분류 (SPEC 24장).

1. 제목에서 [기재정정] 같은 접두어를 떼고 정정 여부를 표시한다.
2. config/disclosure_rules.yaml 키워드로 범주를 정한다 (classified_by=rule).
3. 규칙에 안 걸린 공시만 LLM에 범주 라벨을 묻는다 (classified_by=llm). 범주 밖 답은 other.
4. 중요도는 언제나 범주가 정한다. LLM은 중요도를 정하지 않는다.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from pydantic import BaseModel, Field

from ..core import paths


def load_rules() -> dict:
    return paths.load_yaml("disclosure_rules.yaml")


def _compact(s: str) -> str:
    return "".join(s.split())


def strip_title(title: str, rules: dict) -> tuple[str, bool]:
    t = title.strip()
    corrected = False
    changed = True
    while changed:
        changed = False
        for p in rules["strip_prefixes"]:
            if t.startswith(p):
                corrected = corrected or p in rules["correction_prefixes"]
                t = t[len(p):].strip()
                changed = True
    return t, corrected


def match_rule(title: str, rules: dict) -> dict | None:
    c = _compact(title)
    for cat in rules["categories"]:
        if any(_compact(k) in c for k in cat["keywords"]):
            return cat
    return None


def category_by_id(rules: dict) -> dict:
    return {c["id"]: c for c in rules["categories"]}


class Label(BaseModel):
    rcept_no: str
    category: str = Field(description="주어진 범주 id 중 하나. 모르면 other")


class Labels(BaseModel):
    labels: list[Label]


LABEL_SYSTEM = """당신은 자산운용사 리서치 보조입니다. 한국 상장사 공시 제목을 보고 주어진 범주 id 중 하나를 고릅니다.
- 반드시 주어진 id 중에서만 고르고, 확실하지 않으면 other.
- 중요도는 판단하지 마세요. 범주만 고릅니다."""

# llm_label(system, user) -> (응답 dict 또는 None, 메타)
LabelFn = Callable[[str, str], tuple[dict | None, dict]]


def default_label_fn(system: str, user: str):
    from ..core import llm

    r = llm.generate(system, user, Labels)
    return (r.parsed.model_dump() if r.parsed else None), {"status": r.status, "detail": r.detail}


def classify(items: list[dict], label_fn: LabelFn | None = None) -> tuple[list[dict], dict]:
    """items: list.json 의 공시 dict 목록. 반환: (분류가 붙은 목록, 메타)."""
    rules = load_rules()
    cats = category_by_id(rules)
    out, unmatched = [], []
    for it in items:
        title, corrected = strip_title(it["report_nm"], rules)
        cat = match_rule(title, rules)
        rec = {**it, "title": title, "corrected": corrected}
        if cat:
            rec.update(category=cat["id"], category_name=cat["name"], importance=cat["importance"],
                       classified_by="rule")
        else:
            unmatched.append(rec)
        out.append(rec)

    meta = {"n_rule": len(items) - len(unmatched), "n_llm": 0, "n_unclassified": 0, "llm_status": None}
    if unmatched:
        choices = [{"id": c["id"], "name": c["name"]} for c in rules["categories"]]
        user = ("범주 목록:\n" + json.dumps(choices, ensure_ascii=False) + "\n\n공시 제목:\n"
                + json.dumps([{"rcept_no": r["rcept_no"], "corp_name": r["corp_name"], "title": r["title"]}
                              for r in unmatched], ensure_ascii=False))
        raw, lmeta = (label_fn or default_label_fn)(LABEL_SYSTEM, user)
        meta["llm_status"] = lmeta.get("status")
        got = {}
        if raw:
            got = {lb["rcept_no"]: lb["category"] for lb in raw.get("labels", [])}
        for rec in unmatched:
            cid = got.get(rec["rcept_no"])
            if cid is None:
                cid, by = "other", "unclassified"
                meta["n_unclassified"] += 1
            elif cid not in cats:
                cid, by = "other", "llm"  # 범주 밖 답은 other 로
                meta["n_llm"] += 1
            else:
                by = "llm"
                meta["n_llm"] += 1
            cat = cats[cid]
            rec.update(category=cid, category_name=cat["name"], importance=cat["importance"], classified_by=by)
    return out, meta
