"""Owner bug 2026-12-05 17:57: after a person correction the summary named father but the
C1 reason still cited mother, so mother recovering could still lower father's case."""
from test_wrong_person_downgrade import agent, level


def test_after_correcting_mother_to_father_the_reason_names_father(tmp_path):
    a = agent(tmp_path)
    a.handle("u", text="แม่หมดสติ น้ำท่วมบ้าน ขอเรือ")
    out = a.handle("u", text="แก้จากแม่เป็นพ่อ")
    reason = level(a, out).reason
    assert "พ่อหมดสติ" in reason


def test_after_the_correction_mother_recovering_does_not_lower_father(tmp_path):
    a = agent(tmp_path)
    a.handle("u", text="แม่หมดสติ น้ำท่วมบ้าน ขอเรือ")
    a.handle("u", text="แก้จากแม่เป็นพ่อ")
    out = a.handle("u", text="แม่ฟื้นแล้ว")
    assert out.pending_question != "downgrade_confirm"
    out = a.handle("u", text="ใช่")
    assert level(a, out).rule_id == "C1"


import pytest  # noqa: E402

from app.schemas import Extraction, MessageIntent  # noqa: E402


def partial_rendering(text, *args):
    """A model that renders only the corrected fragment and re-emits no unchanged facts."""
    if "ไม่ใช่แม่" in text:
        return Extraction(intents=[MessageIntent.INCIDENT], problem="พ่อหมดสติ", problem_evidence=text)
    return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                      risk_facts={"life_threat": True, "needs_evacuation": True},
                      risk_fact_evidence={"life_threat": text, "needs_evacuation": "ขอเรือ"},
                      help_status="known", help_evidence="ขอเรือ", context_complete=True)


@pytest.mark.parametrize("correction", ["ขอแก้เป็นพ่อ ไม่ใช่แม่", "ไม่ใช่แม่ค่ะ เป็นพ่อ"])
def test_correction_keeps_the_other_details_and_both_summary_and_reason_name_father(tmp_path, correction):
    a = agent(tmp_path)
    a.extract = partial_rendering
    a.handle("u", text="แม่หมดสติ น้ำท่วมบ้าน ขอเรือ")
    out = a.handle("u", text=correction)
    case = a.store.load_case(out.case_id)
    assert "พ่อหมดสติ" in case.priority.reason and "แม่หมดสติ" not in case.priority.reason
    assert "พ่อหมดสติ" in case.problem_text and "น้ำท่วมบ้าน" in case.problem_text
    assert case.priority.rule_id == "C1"


def test_mother_river_is_not_a_person():
    from app.agent import swap_person
    assert swap_person("แม่น้ำล้นตลิ่ง แม่หมดสติ", "แม่", "พ่อ") == "แม่น้ำล้นตลิ่ง พ่อหมดสติ"
    assert swap_person("ตาหมดสติ ยายตามหาอยู่", "ตา", "ยาย") == "ยายหมดสติ ยายตามหาอยู่"
