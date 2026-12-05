"""Proposal (awaiting the owner's approval, reports/h4-life-risk-proposal.md):
a medicine or device reported as life-endangering must ground essential_medication_risk.

Today "อันตรายถึงชีวิต" is not an anchor, so the case falls to P1 instead of H4.
The positive cases are strict xfail: once the proposal is approved and implemented
they start passing, and strict mode then forces this marker to be removed."""
import pytest

from app.extraction import ground
from app.priority import evaluate_priority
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
]


@pytest.mark.xfail(strict=True, reason="H4 vocabulary proposal not yet approved")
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
