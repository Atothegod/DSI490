"""Ruleset 1.2.2 (approved 2026-12-05, reports/h4-life-risk-proposal.md): medicine or a
device that runs out or is about to, where going without it endangers life, is H4
without naming the medicine; a life-threatening symptom that has already happened is C1."""
import pytest

from app.extraction import ground
from app.priority import RULESET_VERSION, evaluate_priority
from app.schemas import Extraction, RiskFacts


def rule(text):
    ex = Extraction(risk_facts=RiskFacts(essential_medication_risk=True),
                    risk_fact_evidence={"essential_medication_risk": text})
    g = ground(ex, text)
    return evaluate_priority(g.risk_facts, g.risk_fact_evidence).rule_id


PROPOSED_H4 = [
    "ยาหมด ถ้าไม่ได้ยาจะอันตรายถึงชีวิต",
    "ขาดยาความดัน อันตรายต่อชีวิต",
    "เครื่องช่วยหายใจไม่มีไฟ ถ้าดับนานอาจถึงตาย",
    "ออกซิเจนจะหมดคืนนี้ ถึงแก่ชีวิตได้",
    "ยาใกล้หมดแล้ว ถ้าขาดยาจะอันตรายถึงชีวิต",
    "ยาประจำตัวหมด ขาดยาอันตรายต่อชีวิต",
]


@pytest.mark.parametrize("text", PROPOSED_H4)
def test_life_endangering_medicine_or_device_is_h4(text):
    assert rule(text) == "H4"


@pytest.mark.parametrize("text", [
    "ยาหมด ถ้าไม่ได้ยาจะอันตรายร้ายแรง",
    "ยาหมด ถ้าไม่ได้ยาจะเสียชีวิต",
    "ยาอินซูลินหมด เป็นยาที่ขาดไม่ได้",
])
def test_current_anchors_stay_h4(text):
    assert rule(text) == "H4"


@pytest.mark.parametrize("text", [
    "ยาหมด ไม่อันตรายถึงชีวิต",
    "ขาดยาแก้แพ้ ไม่มีอันตรายต่อชีวิต",
    "ได้ยาแล้ว ไม่ถึงตาย",
    "ถ้ายาหมดจะอันตรายถึงชีวิตไหม",
])
def test_negated_or_asked_life_risk_is_not_h4(text):
    assert rule(text) != "H4"


def rule_with(text, **facts):
    ex = Extraction(risk_facts=RiskFacts(**facts), risk_fact_evidence={k: text for k in facts})
    g = ground(ex, text)
    return evaluate_priority(g.risk_facts, g.risk_fact_evidence).rule_id


@pytest.mark.parametrize("text", [
    "ยาหมด ถ้าไม่ได้ยาจะอันตรายถึงชีวิต ตอนนี้แม่หมดสติแล้ว",
    "ยาใกล้หมด ขาดยาอันตรายถึงชีวิต พ่อเริ่มหายใจไม่ออก",
    "ยาหมด ไม่อันตรายถึงชีวิต แต่ยายหมดสติ",
])
def test_symptom_already_happening_is_critical(text):
    assert rule_with(text, essential_medication_risk=True, life_threat=True) == "C1"


@pytest.mark.parametrize("text,rule", [
    ("ยาหมด ถ้าขาดยาจะอันตรายถึงชีวิต ลูกมีไข้ด้วย", "H4"),
    ("ยาหมด ถ้าขาดยาจะอันตรายถึงชีวิต ขาดน้ำดื่มด้วย", "H4"),
])
def test_several_problems_keep_h4(text, rule):
    assert rule_with(text, essential_medication_risk=True, basic_needs_unmet=True) == rule


@pytest.mark.parametrize("text", [
    "ยาหมด แต่หมอบอกว่าไม่อันตรายถึงชีวิต",
    "ยาหมดแล้ว ไม่ถึงตาย รอได้",
    "ยาหมด อาจจะอันตรายถึงชีวิตไหม",
])
def test_negated_or_unsure_life_risk_is_not_h4(text):
    assert rule(text) != "H4"


def test_ruleset_bumped_for_h4_grounding():
    assert RULESET_VERSION >= "1.2.2"  # 1.2.3 (seizure) came later
