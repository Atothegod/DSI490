"""Owner decisions of 2026-12-05 (14:23) on the conversation process.

1. Critical may ask for the pin first, but uses the same process as the other levels.
2. Every level needs the same complete information before the summary and confirm buttons.
3. No fixed limit of two asks per item. The wording adapts, the bot offers another way
   when the user cannot answer, it never repeats a question on its own without end,
   and emergency advice never waits for an answer.
"""
import pytest

from app.agent import Agent1
from app.case import refresh_slots
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import (Extraction, IntakeStatus, Location, PersonalData, RiskFacts, SlotName)
from app.store import Store
from kb_fixtures import APPROVED, kb_file

LEVELS = {
    "critical": (RiskFacts(life_threat=True), {"life_threat": "แม่หมดสติ"}),
    "high": (RiskFacts(trapped=True, cannot_self_evacuate=True), {"trapped": "ติดอยู่ในบ้าน", "cannot_self_evacuate": "ยายเดินไม่ได้"}),
    "medium": (RiskFacts(basic_needs_unmet=True), {"basic_needs_unmet": "ขาดอาหาร"}),
    "low": (RiskFacts(in_safe_place=True), {"in_safe_place": "อยู่ชั้นสองปลอดภัยดี", "needs_answer": "ไม่ต้องการความช่วยเหลือ"}),
}
FULL = PersonalData(first_name="สมชาย", last_name="ใจดี", phone_number="0812345678",
                    location=Location(latitude=14.9, longitude=100.4))


def agent(tmp_path, extractor=None):
    store = Store("sqlite:///:memory:")
    a = Agent1(store, KnowledgeBase(str(kb_file(tmp_path, APPROVED))),
               extractor=extractor or (lambda *a: Extraction()), generator=ResponseGenerator(use_llm=False))
    a.handle("u", postback="consent=yes")
    return a, store


def case_at(a, store, level, personal):
    user = store.user("u")
    c = a._open_case(user)
    store.save_user(user)
    c.incident.problem = "น้ำท่วมบ้าน ต้องการความช่วยเหลือ"
    c.incident.affected_people.other = 2
    c.context_complete, c.help_status, c.help_evidence = True, "known", "ต้องการความช่วยเหลือ"
    c.emergency_notified = True
    c.priority_facts, c.risk_fact_evidence = LEVELS[level][0], dict(LEVELS[level][1])
    a._refresh_priority(c)
    c.personal = personal.model_copy(deep=True)
    refresh_slots(c)
    store.save_case(c)
    return c



@pytest.mark.parametrize("level", list(LEVELS))
def test_every_level_needs_the_same_information_to_confirm(tmp_path, level):
    a, store = agent(tmp_path)
    c = case_at(a, store, level, FULL.model_copy(update={"phone_number": None}))
    assert c.priority.level.value == level
    from app.agent import Reply
    reply = Reply()
    a._continue(c, reply)
    assert c.intake_status != IntakeStatus.AWAITING_CONFIRMATION  # phone is still missing
    c.personal.phone_number = "0812345678"
    reply = Reply()
    a._continue(c, reply)
    assert c.intake_status == IntakeStatus.AWAITING_CONFIRMATION


def test_critical_asks_for_the_pin_first_then_the_same_items(tmp_path):
    a, store = agent(tmp_path)
    c = case_at(a, store, "critical", PersonalData())
    c.incident.affected_people.other = None
    refresh_slots(c)
    from app.agent import Reply
    reply = Reply()
    a._continue(c, reply)
    assert c.pending_question == "location"
    c.personal.location = FULL.location
    reply = Reply()
    a._continue(c, reply)
    assert c.pending_question == "affected_people"  # then the usual order


def test_critical_case_asks_for_location_without_the_generic_emergency_block(tmp_path):
    ex = Extraction(intents=["incident"], problem="แม่หมดสติ", problem_evidence="แม่หมดสติ",
                    risk_facts={"life_threat": True}, risk_fact_evidence={"life_threat": "แม่หมดสติ"})
    a, store = agent(tmp_path, extractor=lambda *args: ex)
    out = a.handle("u", text="แม่หมดสติ")
    assert out.pending_question == "location"
    assert "• สายด่วน" not in out.output_text


def test_no_fixed_limit_of_two_asks_and_the_wording_changes(tmp_path):
    a, store = agent(tmp_path)
    c = case_at(a, store, "medium", FULL.model_copy(update={"phone_number": None}))
    asked = []
    for text in ("น้ำยังท่วมอยู่", "ตอนนี้ฝนตกหนัก", "บ้านข้าง ๆ ก็ท่วม"):
        a.extract = lambda *args, t=text: Extraction(intents=["incident"], problem="น้ำท่วมบ้าน " + t,
                                                      problem_evidence=t, context_complete=True)
        out = a.handle("u", text=text)
        if out.pending_question == "phone_number":
            asked.append(out.output_text)
    assert len(asked) == 3  # asked a third time, because the user kept adding information
    assert asked[0] != asked[1]  # the second ask is worded differently and offers another way


def test_ignored_question_is_not_repeated_without_end(tmp_path):
    a, store = agent(tmp_path)
    c = case_at(a, store, "medium", FULL.model_copy(update={"phone_number": None}))
    outs = [a.handle("u", text="ขอบคุณค่ะ") for _ in range(8)]
    c = store.load_case(c.case_id)
    assert c.slots[SlotName.PHONE_NUMBER].ask_count == 2  # asked, then once more in other words, then paused
    assert outs[-1].pending_question != "phone_number" and outs[-1].output_text  # LINE still gets a short answer
    # New information from the user makes the item askable again.
    a.extract = lambda *args: Extraction(intents=["incident"], problem="น้ำท่วมบ้าน น้ำขึ้นอีก",
                                         problem_evidence="น้ำขึ้นอีก", context_complete=True)
    assert a.handle("u", text="น้ำขึ้นอีก").pending_question == "phone_number"


@pytest.mark.parametrize("slot,answer", [
    ("phone_number", "ไม่มีเบอร์ค่ะ"), ("phone_number", "จำไม่ได้"),
    ("location", "ส่งหมุดไม่ได้"), ("first_name", "ไม่สะดวกบอก"),
])
def test_cannot_answer_keeps_the_item_required_and_asks_again_after_new_info(tmp_path, slot, answer):
    # Owner, 14:41 "ยังไงก็ต้องตอบครบ" and 14:42 "ไม่นับ": the item stays required (no
    # typed address or relative's number instead), the bot pauses it, gives the
    # emergency numbers, and asks again in required wording once new information arrives.
    a, store = agent(tmp_path, extractor=lambda *args: pytest.fail("no model needed for this answer"))
    personal = FULL.model_copy(update={slot: None})  # only this item is missing
    c = case_at(a, store, "medium", personal)
    c.pending_question = slot
    c.slots[SlotName(slot)].ask_count = 1
    store.save_case(c)
    out = a.handle("u", text=answer)
    c = store.load_case(c.case_id)
    assert c.slots[SlotName(slot)].unable
    assert out.pending_question != slot
    assert "1669" in out.output_text and "1784" in out.output_text
    a.extract = lambda *args: Extraction()
    assert a.handle("u", text="ขอบคุณค่ะ").pending_question != slot  # nothing new: not asked again
    asked = []
    for _ in range(4):
        a.extract = lambda *args: Extraction(intents=["incident"], problem="น้ำท่วมบ้าน ฝนตกต่อ",
                                             problem_evidence="ฝนตกต่อ", context_complete=True)
        o = a.handle("u", text="ฝนตก ต่อเนื่อง น้ำขึ้นอีก")  # three words: not taken as a name
        if o.pending_question == slot:
            asked.append(o.output_text)
    assert asked and a.t["ask_required"].split("{")[0] in asked[0]
    c = store.load_case(c.case_id)
    assert c.intake_status != IntakeStatus.AWAITING_CONFIRMATION  # never confirmed with the item missing


def test_volunteered_answer_after_cannot_answer_is_still_taken(tmp_path):
    a, store = agent(tmp_path, extractor=lambda *args: pytest.fail("no model"))
    c = case_at(a, store, "medium", FULL.model_copy(update={"phone_number": None}))
    c.pending_question = "phone_number"
    store.save_case(c)
    a.handle("u", text="ไม่มีเบอร์ค่ะ")
    a.handle("u", text="0898765432")
    c = store.load_case(c.case_id)
    assert c.personal.phone_number == "0898765432"
    assert c.intake_status == IntakeStatus.AWAITING_CONFIRMATION


def test_old_saved_slots_still_load(tmp_path):
    from app.schemas import SlotState
    assert SlotState.model_validate({"status": "missing", "ask_count": 2}).unable is False
