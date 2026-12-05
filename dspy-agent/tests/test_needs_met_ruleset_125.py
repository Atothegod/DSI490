"""Ruleset 1.2.5 (owner bug 2026-12-05 18:01): after "ได้รับอาหารแล้ว", or after switching
from food to a boat, the level stayed M1 and its reason still quoted the old food request,
because these phrases were not accepted as evidence that the need had ended."""
import pytest

from app.priority import RULESET_VERSION, evaluate_priority, merge_facts
from app.schemas import Extraction, MessageIntent, RiskFacts

FIRST = "น้ำท่วมบ้าน ขาดอาหาร ขออาหารกับน้ำดื่ม"


def after(second, facts, evidence):
    start = Extraction(intents=[MessageIntent.INCIDENT], problem=FIRST, problem_evidence=FIRST,
                       risk_facts={"basic_needs_unmet": True}, risk_fact_evidence={"basic_needs_unmet": "ขาดอาหาร"})
    f, e = merge_facts(RiskFacts(), {}, start, FIRST)
    assert evaluate_priority(f, e).rule_id == "M1"
    ex = Extraction(intents=[MessageIntent.INCIDENT], problem=second, problem_evidence=second,
                    risk_facts=facts, risk_fact_evidence=evidence)
    f, e = merge_facts(f, e, ex, second)
    return evaluate_priority(f, e)


@pytest.mark.parametrize("text", ["ได้รับอาหารแล้ว", "ได้รับอาหารกับน้ำดื่มแล้วค่ะ", "อาหารมาถึงแล้ว",
                                  "ไม่ต้องการอาหารแล้ว"])
def test_need_met_leaves_m1(text):
    p = after(text, {"basic_needs_unmet": False}, {"basic_needs_unmet": text})
    assert p.rule_id != "M1" and "อาหาร" not in p.reason


@pytest.mark.parametrize("text", ["เปลี่ยนจากขออาหารเป็นขอเรือ", "ไม่เอาอาหารแล้ว ขอเรือแทน"])
def test_switch_from_food_to_boat_is_m2_with_the_boat_reason(text):
    p = after(text, {"basic_needs_unmet": False, "needs_evacuation": True},
              {"basic_needs_unmet": text, "needs_evacuation": text})
    assert p.rule_id == "M2" and "อาหาร" not in p.reason


@pytest.mark.parametrize("text", ["ยังไม่ได้รับอาหารเลย", "อาหารยังไม่มาถึง ขอเรือด้วย"])
def test_not_yet_received_keeps_m1(text):
    p = after(text, {"basic_needs_unmet": False}, {"basic_needs_unmet": text})
    assert p.rule_id == "M1"


def test_version_bumped():
    assert RULESET_VERSION >= "1.2.5"  # 1.2.6 (wrong-person downgrade) came later


def test_one_need_met_another_still_missing_stays_m1():
    text = "ได้รับน้ำดื่มแล้ว แต่ยังขาดอาหาร"
    p = after(text, {"basic_needs_unmet": True}, {"basic_needs_unmet": text})
    assert p.rule_id == "M1" and p.reason.endswith(text)
