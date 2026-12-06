from datetime import timedelta

from test_name_slot_risk import agent, send

from app.schemas import CaseStatus, Extraction, MessageIntent, now_bkk


SAFE = "ย้ายออกจากบ้านแล้ว ตอนนี้ทุกคนอยู่ที่ศูนย์พักพิงปลอดภัย ไม่ต้องการความช่วยเหลือแล้ว"
CRITICAL = "แม่หมดสติ ไม่ต้องการความช่วยเหลือเพิ่มเติม"


def setup_agent():
    a = agent()
    def extract(text, *_):
        facts = {}
        if "ศูนย์พักพิง" in text:
            facts["in_safe_place"] = True
        if "หมดสติ" in text:
            facts["life_threat"] = True
        if "น้ำกำลังสูงขึ้น" in text:
            facts["water_rising"] = True
        evidence = dict.fromkeys(facts, text)
        if "in_safe_place" in evidence:
            evidence["in_safe_place"] = "ทุกคนอยู่ที่ศูนย์พักพิงปลอดภัย"
        declined = "ไม่ต้องการความช่วยเหลือ" in text
        if declined:
            evidence["needs_answer"] = "ไม่ต้องการความช่วยเหลือ"
        return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                          risk_facts=facts, risk_fact_evidence=evidence,
                          needs_answer="none" if declined else "unknown",
                          context_complete=True)
    a.extract = extract
    return a


def test_explicit_low_decline_pauses_intake_and_reminders():
    a = setup_agent()
    out, c = send(a, SAFE)
    assert c.priority.rule_id == "L1" and c.case_status == CaseStatus.ACTIVE
    assert out.pending_question is None and c.pending_question is None
    assert "ยังไม่ต้องการความช่วยเหลือเพิ่ม" in out.output_text
    assert c.incident.problem and not any(s.ask_count for s in c.slots.values())
    assert not a.due_reminders(now=now_bkk()+timedelta(hours=1))


def test_new_emergency_after_pause_is_reassessed():
    a = setup_agent()
    _, original = send(a, SAFE)
    out, c = send(a, CRITICAL)
    assert c.case_id == original.case_id
    assert c.priority.rule_id == "C1"
    assert "1669" in out.output_text and out.pending_question == "location"


def test_decline_during_emergency_does_not_pause():
    a = setup_agent()
    out, c = send(a, CRITICAL)
    assert c.priority.rule_id == "C1"
    assert "1669" in out.output_text and out.pending_question == "location"


def test_new_case_is_assessed_without_closing_the_paused_case():
    a = setup_agent()
    _, original = send(a, SAFE)
    a.handle("u", postback="new_case")
    out, c = send(a, CRITICAL)
    assert c.case_id != original.case_id and c.priority.rule_id == "C1"
    assert "1669" in out.output_text
    assert a.store.load_case(original.case_id).case_status == CaseStatus.ACTIVE


def test_unresolved_risk_does_not_pause_even_if_ruleset_returns_low():
    a = setup_agent()
    out, c = send(a, SAFE + " แต่น้ำกำลังสูงขึ้น")
    assert c.priority_facts.water_rising is True
    assert out.pending_question is not None
