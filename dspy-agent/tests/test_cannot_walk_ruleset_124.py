"""Ruleset 1.2.4 (owner bug 2026-12-05 18:01): "น้ำท่วมบ้าน ยายเดินเองไม่ได้ ขอเรืออพยพ"
was M2 (needs evacuation only) instead of H2 (someone who cannot self-evacuate), because
the cannot_self_evacuate anchor had "เดินไม่ได้" but not "เดินเองไม่ได้"."""
import pytest

from app.priority import RULESET_VERSION, evaluate_priority, merge_facts
from app.schemas import Extraction, MessageIntent, RiskFacts

TEXT = "น้ำท่วมบ้าน ยายเดินเองไม่ได้ ขอเรืออพยพ"


def level(text, quote):
    ex = Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                    risk_facts={"cannot_self_evacuate": True, "needs_evacuation": True},
                    risk_fact_evidence={"cannot_self_evacuate": quote, "needs_evacuation": "ขอเรืออพยพ"})
    facts, evidence = merge_facts(RiskFacts(), {}, ex, text)
    return evaluate_priority(facts, evidence).rule_id


@pytest.mark.parametrize("quote", ["ยายเดินเองไม่ได้", "เดินเองไม่ไหว"] )
def test_walking_unaided_impossible_is_h2(quote):
    text = TEXT.replace("ยายเดินเองไม่ได้", quote)
    assert level(text, quote) == "H2"


def test_the_reported_message_is_h2():
    assert level(TEXT, TEXT) == "H2"


def test_walking_unaided_is_not_cannot_self_evacuate():
    text = "น้ำท่วมบ้าน ยายเดินเองได้ ขอเรืออพยพ"
    assert level(text, "ยายเดินเองได้") == "M2"


def test_version_bumped():
    assert RULESET_VERSION >= "1.2.4"  # 1.2.5 (needs met) came later
