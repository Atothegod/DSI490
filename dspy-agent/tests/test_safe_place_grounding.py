"""Ruleset 1.2.1 (approved 2026-12-05): "ปลอดภัยดี" grounds in_safe_place=True,
but a negated, hedged, conditional or asked "ปลอดภัยดี" never does."""
import pytest

from app.extraction import ground
from app.priority import RULESET_VERSION, evaluate_priority
from app.schemas import Extraction, RiskFacts


def safe_value(text, quote=None):
    ex = Extraction(risk_facts=RiskFacts(in_safe_place=True), risk_fact_evidence={"in_safe_place": quote or text})
    return ground(ex, text).risk_facts.in_safe_place


@pytest.mark.parametrize("text", [
    "อยู่ชั้นสองปลอดภัยดี",
    "ตอนนี้ปลอดภัยดีแล้ว",
    "ย้ายมาอยู่บ้านญาติ ปลอดภัยดีค่ะ",
])
def test_safe_and_sound_grounds_true(text):
    assert safe_value(text) is True


@pytest.mark.parametrize("text", [
    "ยังไม่ปลอดภัยดี",
    "ไม่ค่อยปลอดภัยดี",
    "ทุกคนไม่ค่อยปลอดภัยดี",
    "ที่นี่ไม่ปลอดภัยดีเลย",
    "ไม่ได้ปลอดภัยดีอย่างที่คิด",
    "ปลอดภัยดีไหม",
    "น่าจะปลอดภัยดี",
    "ถ้าขึ้นชั้นสองก็ปลอดภัยดี",
])
def test_negated_hedged_or_asked_safe_does_not_ground_true(text):
    assert safe_value(text) is not True


def test_live_false_positive_case_is_now_l1():
    text = "ไม่มีคนหมดสติ ทุกคนหายใจปกติ อยู่ชั้นสองปลอดภัยดี ไม่ต้องการความช่วยเหลือ"
    ex = Extraction(risk_facts=RiskFacts(in_safe_place=True, life_threat=False), needs_answer="none",
                    risk_fact_evidence={"in_safe_place": "อยู่ชั้นสองปลอดภัยดี", "life_threat": "ไม่มีคนหมดสติ",
                                        "needs_answer": "ไม่ต้องการความช่วยเหลือ"})
    g = ground(ex, text)
    assert evaluate_priority(g.risk_facts, g.risk_fact_evidence).rule_id == "L1"


def test_ruleset_bumped_for_safe_place_grounding():
    assert RULESET_VERSION >= "1.2.1"
