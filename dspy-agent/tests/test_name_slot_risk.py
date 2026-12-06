"""A message that reports a danger is read as a report, never as a contact answer.

Bug (2026-12-06): while the bot waited for a name, "ยายติดเตียง" was saved as the reporter's
first name and never reached extraction, so the case stayed M2 instead of H2. While it waited
for a pin or a name, "ยายเดินไม่ได้" was taken as "I can't give this". The fix keeps any message
for which priority.mentions_risk() is true out of those shortcuts; the priority rules are unchanged.

    cd dspy-agent && python -m pytest tests/test_name_slot_risk.py -q
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.priority import mentions_risk
from app.response import ResponseGenerator
from app.schemas import Extraction, IntakeStatus, MessageIntent, PriorityLevel
from app.store import Store

APP = Path(__file__).resolve().parents[1] / "app"

# What a model would report, keyed by the user's words (the evidence). "ติดเตียง" is left out on
# purpose: Ruleset 1.2.7's code rule must find it when the message reaches extraction.
MODEL_FACTS = [("ไฟดูด", "life_threat"), ("หมดสติ", "life_threat"), ("ติดอยู่", "trapped"), ("ติดค้าง", "trapped"),
               ("ออกจากบ้านไม่ได้", "trapped"), ("หายตัว", "missing_person"), ("หายไป", "missing_person"),
               ("ติดต่อลูกไม่ได้", "missing_person"), ("บ้านพัง", "imminent_danger"), ("บ้านทรุด", "imminent_danger"),
               ("อยู่คนเดียว", "unaccompanied_child"), ("ขอเรือ", "needs_evacuation")]
FLOOD = "น้ำท่วมบ้าน ขอเรือ มีผู้ใหญ่ 2 คน"


class Model:
    def __init__(self):
        self.calls = []

    def __call__(self, text, draft, pending, context):
        self.calls.append(text)
        facts = {name: True for word, name in MODEL_FACTS if word in text}
        if "ฟื้นแล้ว" in text:
            facts["life_threat"] = False
        evidence = {name: text for name in facts}  # the whole message as the quote
        return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                          risk_facts=facts, risk_fact_evidence=evidence, context_complete=True,
                          help_status="known" if "ขอเรือ" in text else "missing",
                          help_evidence="ขอเรือ" if "ขอเรือ" in text else None)


def agent():
    model = Model()
    a = Agent1(Store("sqlite:///:memory:"), KnowledgeBase(APP / "knowledge_th.csv"),
               extractor=model, generator=ResponseGenerator(use_llm=False))
    a.model = model
    a.handle("u", text="สวัสดี")
    a.handle("u", postback="consent=yes")
    return a


def reach(a, pending, *messages):
    out = None
    for m in messages:
        out = a.handle("u", text=m)
    assert out.pending_question == pending, out.pending_question
    a.model.calls.clear()
    return out


def asked(a, pending):
    """The bot is waiting for this item (set directly: the slot order is not under test)."""
    out = reach(a, "location", *WAIT_LOCATION)
    case = a.store.load_case(out.case_id)
    case.pending_question = pending
    if pending == "last_name":
        case.personal.first_name = "สมชาย"
    a.store.save_case(case)
    return case


def send(a, text):
    out = a.handle("u", text=text)
    return out, a.store.load_case(out.case_id)


WAIT_LOCATION = (FLOOD, "ทางออกปลอดภัย")
WAIT_FIRST_NAME = (*WAIT_LOCATION, "ส่งหมุดไม่ได้")


# ---- 1. waiting for the first name -------------------------------------------------------------

# The rule is whatever Ruleset 1.2.7 gives for the fact (e.g. a collapsing house alone stays M2:
# C2 needs no escape route as well). The point is that the fact reaches the rules at all.
@pytest.mark.parametrize("text, fact, rule", [
    ("ยายติดเตียง", "cannot_self_evacuate", "H2"),
    ("ยายติดอยู่", "trapped", "M2"),
    ("ไฟดูด", "life_threat", "C1"),
    ("บ้านพัง", "imminent_danger", "M2"),
    ("ลูกหายตัว", "missing_person", "H7"),
    ("ลูกอยู่คนเดียว", "unaccompanied_child", "H6"),
])
def test_risk_while_waiting_for_first_name_is_a_report(text, fact, rule):
    a = agent()
    reach(a, "first_name", *WAIT_FIRST_NAME)
    out, case = send(a, text)
    assert a.model.calls == [text]
    assert case.personal.first_name is None
    assert getattr(case.priority_facts, fact) is True
    assert case.priority.rule_id == rule
    assert "first_name" in [s.value for s in out.missing_slots]
    assert a.store.events(case.case_id, "priority_evaluated")[-1]["rule_id"] == rule


def test_bedridden_grandmother_raises_the_level_to_h2():
    a = agent()
    reach(a, "first_name", *WAIT_FIRST_NAME)
    _, case = send(a, "ยายติดเตียง")
    assert case.priority.rule_id == "H2"
    assert case.risk_fact_evidence["cannot_self_evacuate"] == "ยายติดเตียง"
    assert [e["fact"] for e in a.store.events(case.case_id, "risk_fact_rule_fallback")] == ["cannot_self_evacuate"]


def test_vulnerable_condition_is_not_a_name():
    a = agent()
    reach(a, "first_name", *WAIT_FIRST_NAME)
    _, case = send(a, "แม่ท้องแก่")
    assert a.model.calls == ["แม่ท้องแก่"]
    assert case.personal.first_name is None


def test_critical_report_while_waiting_for_a_name_shows_the_numbers():
    a = agent()
    reach(a, "first_name", *WAIT_FIRST_NAME)
    out, case = send(a, "ไฟดูด")
    assert case.priority.level == PriorityLevel.CRITICAL
    assert "🚑 1669" in out.output_text


def test_unconscious_report_while_waiting_for_a_name_stays_critical():
    a = agent()
    reach(a, "first_name", *WAIT_FIRST_NAME)
    out, case = send(a, "ตาหมดสติ")
    assert case.priority.rule_id == "C1" and "🚑 1669" in out.output_text
    assert case.personal.first_name is None


# ---- 2. waiting for the surname, 3. two words, 4. unprompted, 5. awaiting input --------------

def test_risk_while_waiting_for_the_surname_is_a_report():
    a = agent()
    asked(a, "last_name")
    _, case = send(a, "ตาติดเตียง")
    assert a.model.calls == ["ตาติดเตียง"]
    assert case.personal.first_name == "สมชาย" and case.personal.last_name is None
    assert case.priority.rule_id == "H2"


def test_two_words_are_not_split_into_first_and_last_name():
    a = agent()
    reach(a, "first_name", *WAIT_FIRST_NAME)
    _, case = send(a, "ยาย ติดเตียง")
    assert (case.personal.first_name, case.personal.last_name) == (None, None)
    assert case.priority_facts.cannot_self_evacuate is True


@pytest.mark.parametrize("text, fact", [("ยาย ติดเตียง", "cannot_self_evacuate"), ("แม่ ติดอยู่", "trapped")])
def test_unprompted_two_words_are_not_offered_as_a_name(text, fact):
    a = agent()
    reach(a, "location", *WAIT_LOCATION)
    out, case = send(a, text)
    assert out.pending_question != "contact_name_confirmation"
    assert case.pending_contact_name is None
    assert a.model.calls == [text]
    assert getattr(case.priority_facts, fact) is True


def test_consultation_with_a_wound_is_not_offered_as_a_name():
    a = agent()
    reach(a, "location", *WAIT_LOCATION)
    out, _ = send(a, "อยากปรึกษาก่อน แผลบวม")
    assert out.pending_question != "contact_name_confirmation"
    assert a.model.calls[0] == "อยากปรึกษาก่อน แผลบวม"  # a second call is the usual clarifying question


def test_risk_while_awaiting_user_input_is_not_taken_as_the_missing_name():
    a = agent()
    out = reach(a, "first_name", *WAIT_FIRST_NAME)
    case = a.store.load_case(out.case_id)
    case.intake_status, case.pending_question = IntakeStatus.AWAITING_USER_INPUT, None
    a.store.save_case(case)
    _, case = send(a, "ยายติดเตียง")
    assert case.personal.first_name is None
    assert case.priority.rule_id == "H2"


# ---- "I can't give this" and the phone question ----------------------------------------------

@pytest.mark.parametrize("wait, text, fact", [
    (WAIT_LOCATION, "ยายเดินไม่ได้", "cannot_self_evacuate"),
    (WAIT_LOCATION, "ออกจากบ้านไม่ได้", "trapped"),
    (WAIT_LOCATION, "ติดต่อลูกไม่ได้", "missing_person"),
    (WAIT_FIRST_NAME, "ยายเดินไม่ได้", "cannot_self_evacuate"),
])
def test_risk_with_a_negative_word_is_not_i_cannot_give_this(wait, text, fact):
    a = agent()
    out = reach(a, "location" if wait is WAIT_LOCATION else "first_name", *wait)
    asked = out.pending_question
    _, case = send(a, text)
    assert a.model.calls == [text]
    assert getattr(case.priority_facts, fact) is True
    slot = next(s for name, s in case.slots.items() if name.value == asked)
    assert slot.unable is False
    if asked == "first_name":
        assert case.slots[next(n for n in case.slots if n.value == "last_name")].unable is False


def test_cannot_send_the_pin_and_trapped_reads_the_danger_first():
    a = agent()
    reach(a, "location", *WAIT_LOCATION)
    _, case = send(a, "ส่งหมุดไม่ได้ ติดอยู่ในบ้าน")
    assert a.model.calls == ["ส่งหมุดไม่ได้ ติดอยู่ในบ้าน"]
    assert case.priority_facts.trapped is True


def test_plain_cannot_give_this_still_works():
    a = agent()
    reach(a, "location", *WAIT_LOCATION)
    out, case = send(a, "ส่งหมุดไม่ได้")
    assert a.model.calls == []
    assert next(s for n, s in case.slots.items() if n.value == "location").unable is True
    assert out.pending_question == "first_name"


def test_phone_with_a_risk_keeps_both():
    a = agent()
    asked(a, "phone_number")
    _, case = send(a, "0812345678 ยายติดเตียง")
    assert a.model.calls, "the message must reach extraction"
    assert case.personal.phone_number == "0812345678"
    assert case.priority.rule_id == "H2"


def test_phone_alone_is_still_a_direct_answer():
    a = agent()
    asked(a, "phone_number")
    _, case = send(a, "0812345678")
    assert a.model.calls == []
    assert case.personal.phone_number == "0812345678"


# ---- negations, hedges, and a name with a risk in one message --------------------------------

def test_negated_condition_is_read_and_does_not_raise_the_level():
    a = agent()
    reach(a, "location", *WAIT_LOCATION)
    _, case = send(a, "ยายไม่ได้ติดเตียง")
    assert a.model.calls == ["ยายไม่ได้ติดเตียง"]
    assert case.priority_facts.cannot_self_evacuate is not True
    assert next(s for n, s in case.slots.items() if n.value == "location").unable is False


def test_recovery_while_waiting_for_a_name_asks_to_confirm_the_downgrade():
    a = agent()
    out = reach(a, "location", "น้ำท่วมบ้าน แม่หมดสติ ขอเรือ")
    case = a.store.load_case(out.case_id)
    assert case.priority.level == PriorityLevel.CRITICAL
    case.pending_question = "first_name"  # the name question, as asked later in the intake
    a.store.save_case(case)
    out, case = send(a, "แม่ฟื้นแล้ว")
    assert case.personal.first_name is None
    assert out.pending_question == "downgrade_confirm"
    assert case.priority.level == PriorityLevel.CRITICAL  # unchanged until the reporter confirms


@pytest.mark.parametrize("text", ["ยายอาจจะติดเตียง", "ไม่แน่ใจว่ายายติดอยู่ไหม"])
def test_hedged_reports_are_read_but_set_nothing(text):
    a = agent()
    reach(a, "first_name", *WAIT_FIRST_NAME)
    _, case = send(a, text)
    assert a.model.calls == [text]
    assert case.personal.first_name is None
    assert case.priority_facts.cannot_self_evacuate is not True and case.priority_facts.trapped is not True


def test_introduced_name_with_a_risk_keeps_the_name_and_the_risk():
    a = agent()
    reach(a, "first_name", *WAIT_FIRST_NAME)
    _, case = send(a, "ผมชื่อสมชาย ยายติดเตียง")
    assert case.personal.first_name == "สมชาย"
    assert case.priority.rule_id == "H2"


# ---- real names are still names ---------------------------------------------------------------

@pytest.mark.parametrize("text, first, last", [
    ("สมชาย", "สมชาย", None), ("มาลี", "มาลี", None), ("ตาล", "ตาล", None), ("ยายี", "ยายี", None),
    ("แม่นวล", "แม่นวล", None), ("ลูกจันทร์", "ลูกจันทร์", None), ("พ่อใหญ่", "พ่อใหญ่", None),
    ("สมชาย ใจดี", "สมชาย", "ใจดี"), ("ผมชื่อวิชัย", "วิชัย", None), ("นางสาวมาลี ใจงาม", "มาลี", "ใจงาม"),
])
def test_real_names_are_kept_locally_and_saved_after_confirmation_if_needed(text, first, last):
    a = agent()
    reach(a, "first_name", *WAIT_FIRST_NAME)
    out, case = send(a, text)
    if text.startswith(("ผมชื่อ", "นางสาว")):
        assert out.pending_question != "contact_name_confirmation"
    else:
        assert out.pending_question == "contact_name_confirmation"
        assert case.personal.first_name is None and case.personal.last_name is None
        a.handle("u", postback=out.quick_replies[0].data)
        case = a.store.load_case(out.case_id)
    assert a.model.calls == []
    assert (case.personal.first_name, case.personal.last_name) == (first, last)


FIRST_NAMES = """สมชาย สมศักดิ์ สมหญิง สมพร สมบัติ สมปอง สมใจ สมจิต สมคิด สมศรี วิชัย วิทยา วิไล วิมล วันชัย ประเสริฐ ประยุทธ
ประภา ประพันธ์ ประสิทธิ์ สุชาติ สุนทร สุภาพ สุดา สุรชัย สุวิทย์ สุพัตรา สุภาวดี มาลี มานพ มานะ ชัยวัฒน์ ชาญ ชูชาติ ณรงค์
ธนา ธนพล ธีรวัฒน์ ธิดา นงลักษณ์ นพดล นภา นิพนธ์ นิตยา บุญมี บุญชู บุญเรือน ปราณี ปัทมา พรทิพย์ พิมพ์ใจ พิไลพร เพ็ญศรี
ไพโรจน์ ภานุ มยุรี รัตนา รุ่งโรจน์ ลำดวน วรรณา วีระ ศิริพร ศักดิ์ชัย สายสุนีย์ อนันต์ อรุณ อัมพร อำนาจ อุไร เอกชัย กมล
กัญญา กาญจนา กิตติ เกศินี จันทร์เพ็ญ จิราพร เฉลิม ชไมพร ดวงใจ ทองใบ ทองสุข นิภา บัวผัน ปิยะ พัชรี ยุพิน ละเอียด วาสนา
ศรีสุดา สมัย สำราญ อภิชาติ อารีย์ ชุติมา ภัทรา ณัฐวุฒิ ธนวัฒน์ ปิยวัฒน์ จักรพันธ์ ณัฐพล พงศกร กิตติพงษ์ ศุภชัย ชนิดา
ต้น ต่าย ตาล ตั้ม แต๋ว นุ้ย ปู ปุ๊ก ฝน ฟ้า มด แหม่ม เอ๋ อ้อย อ๋อ จ๋า แจ๋ว เจี๊ยบ ติ๊ก ยายี แม่นวล พ่อใหญ่ ลูกจันทร์ ลูกน้ำ""".split()  # noqa: SIM905 (a word list reads better than 150 quoted strings)
SURNAMES = """ใจดี รักดี ศรีสุข แสงทอง ทองดี บุญมา มั่นคง ใจงาม สุขสวัสดิ์ ศรีสวัสดิ์ วงศ์ใหญ่ แก้วมณี ทองคำ พรหมมา จันทร์แก้ว
สุวรรณ ศรีทอง เพชรรัตน์ บุญเรือง ทองประเสริฐ แสงอรุณ รัตนพันธ์ ชัยมงคล ศักดิ์สิทธิ์ ประเสริฐวงศ์ สุขเจริญ พงษ์พานิช
วงศ์สวัสดิ์ บุญประเสริฐ จันทร์หอม แก้วประเสริฐ ทองมา สีดา ใจเย็น ดีมาก มีสุข สายทอง คงดี ยิ่งยง พึ่งบุญ ศรีวิไล
อินทร์แก้ว ปัญญาดี เรืองศรี นาคสุข ขำคม ทิพย์มณี เกตุแก้ว ชูศรี สิงห์ทอง""".split()  # noqa: SIM905


@pytest.mark.parametrize("name", FIRST_NAMES + SURNAMES)
def test_common_thai_names_are_not_risk_reports(name):
    assert not mentions_risk(name)


@pytest.mark.parametrize("text", ["ยายติดเตียง", "ยายเดินไม่ได้", "ยายติดอยู่", "ไฟดูด", "บ้านพัง", "ลูกหายตัว",
                                  "ลูกอยู่คนเดียว", "แม่ท้องแก่", "ยาย อัมพาต", "แม่ฟื้นแล้ว", "ยายไม่ได้ติดเตียง",
                                  "ขาดยา", "ไม่มีอาหาร", "แผลบวม", "ติดต่อลูกไม่ได้", "ออกจากบ้านไม่ได้"])
def test_risk_reports_are_recognized(text):
    assert mentions_risk(text)
