"""A risk report is never swallowed, and a hedged one is confirmed, not assumed (Ruleset 1.2.8).

Bug A (2026-12-06): "มีคนอยู่ด้วย 3 คน พ่อหมดสติ" asked only for the total and never reached
extraction; a message about several houses was held with no emergency numbers, and the words
before the first house were dropped. Bug B: hedges and negation were judged on the model's
quote alone, so "ไม่แน่ใจว่ายายติดอยู่ไหม" quoted as "ติดอยู่" became a fact.

The model here is a fake (no Gemini): it reports a fact for each word below, quoting either
the word alone ("short") or the whole message ("full"), like a real model may do either.

    cd dspy-agent && python -m pytest tests/test_risk_not_swallowed.py -q
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent import Agent1
from app.extraction import ground
from app.knowledge import KnowledgeBase
from app.priority import RULESET_VERSION, danger_signal, grounded_risk_update
from app.response import ResponseGenerator
from app.schemas import CaseIntent, Extraction, MessageIntent
from app.store import Store

APP = Path(__file__).resolve().parents[1] / "app"
WORDS = [("หมดสติ", "life_threat"), ("หายใจไม่ออก", "life_threat"), ("ไฟดูด", "life_threat"),
         ("จมน้ำ", "life_threat"), ("ติดอยู่", "trapped"), ("น้ำพัด", "missing_in_danger"),
         ("ขอเรือ", "needs_evacuation")]
FLOOD = "น้ำท่วมบ้าน ขอเรือ มีผู้ใหญ่ 2 คน"
NUMBERS = "1669"


class Model:
    def __init__(self, quote="full", facts=True):
        self.calls, self.quote, self.facts = [], quote, facts

    def __call__(self, text, draft, pending, context):
        self.calls.append(text)
        found = {name: word for word, name in WORDS if word in text} if self.facts else {}
        evidence = {name: (word if self.quote == "short" else text) for name, word in found.items()}
        intent = {"case_intent": CaseIntent.NEW_CASE} if "อีกบ้าน" in text else {}
        return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                          risk_facts=dict.fromkeys(found, True), risk_fact_evidence=evidence,
                          context_complete=True, **intent,
                          help_status="known" if "ขอเรือ" in text else "missing",
                          help_evidence="ขอเรือ" if "ขอเรือ" in text else None)


def agent(**model):
    m = Model(**model)
    a = Agent1(Store("sqlite:///:memory:"), KnowledgeBase(APP / "knowledge_th.csv"),
               extractor=m, generator=ResponseGenerator(use_llm=False))
    a.model = m
    a.handle("u", text="สวัสดี")
    a.handle("u", postback="consent=yes")
    return a


def send(a, text=None, postback=None):
    out = a.handle("u", text=text) if text is not None else a.handle("u", postback=postback)
    return out, (a.store.load_case(out.case_id) if out.case_id else None)


def waiting(a, pending):
    """A case that waits for `pending` (set directly: the order of questions is not under test)."""
    _, case = send(a, FLOOD)
    case.pending_question = pending
    if pending == "affected_people_confirmation":
        case.pending_people_confirmation = case.incident.affected_people.model_copy()
    if pending == "downgrade_confirm":
        case.pending_downgrade = {"life_threat": "ฟื้นแล้ว"}
    if pending.startswith("assessment:"):
        case.context_question = "ตอนนี้ยังหนีไปที่สูงหรือจุดปลอดภัยได้ไหมคะ?"
    a.store.save_case(case)
    a.model.calls.clear()
    return case


PENDING = ["location", "first_name", "last_name", "phone_number", "affected_people",
           "affected_people_confirmation", "problem", "requested_help", "people_group",
           "reuse_contact", "downgrade_confirm", "assessment:no_escape_route", "consultation"]


# ---- A-1: "มีคนอยู่ด้วย N คน" with a risk ----------------------------------------------------

@pytest.mark.parametrize("text, rule", [
    ("มีคนอยู่ด้วย 3 คน ยายติดเตียง", "H2"),
    ("มีคนอยู่ด้วย 3 คน พ่อหมดสติ", "C1"),
    ("มีคนอยู่ด้วย 2 คน ลูกโดนไฟดูด", "C1"),
    ("มีคนอยู่ด้วย 4 คน ติดอยู่บนหลังคา", "M2"),
])
@pytest.mark.parametrize("pending", PENDING)
def test_count_with_reporter_and_risk_is_read(text, rule, pending):
    a = agent()
    waiting(a, pending)
    _, case = send(a, text)
    assert a.model.calls == [text]
    assert case.priority.rule_id == rule
    assert case.incident.affected_people.other == 2  # "N" may or may not count the reporter: not taken


def test_count_with_reporter_then_total_is_not_added_twice():
    a = agent()
    waiting(a, "location")
    send(a, "มีคนอยู่ด้วย 3 คน พ่อหมดสติ")
    _, case = send(a, "รวมทั้งหมด 4 คน")
    assert case.incident.affected_people.other == 4 and case.priority.rule_id == "C1"


def test_count_with_reporter_alone_still_asks_the_total():
    a = agent()
    waiting(a, "location")
    out, _ = send(a, "มีคนอยู่ด้วย 3 คน")
    assert a.model.calls == [] and out.pending_question == "affected_people"
    assert "รวมตัวคุณแล้วหรือยัง" in out.output_text


def test_count_with_reporter_non_critical_risk_asks_the_count_after_the_risk():
    a = agent()
    waiting(a, "location")
    out, case = send(a, "มีคนอยู่ด้วย 3 คน ยายติดเตียง")
    assert case.priority.rule_id == "H2" and case.hotlines_given  # numbers: given at the greeting
    assert out.pending_question == "affected_people" and "รวมตัวคุณแล้วหรือยัง" in out.output_text


def test_count_with_reporter_critical_asks_the_pin_then_the_total():
    a = agent()
    waiting(a, "first_name")
    out, _ = send(a, "มีคนอยู่ด้วย 3 คน พ่อหมดสติ")
    assert out.pending_question == "location" and "รวมตัวคุณแล้วหรือยัง" in out.output_text


@pytest.mark.parametrize("text, other", [
    ("มี 4 คน พ่อหมดสติ", 4), ("รวมทั้งหมด 5 คน พ่อหมดสติ", 5), ("อยู่กัน 2 คน น้ำขึ้นถึงคอ", 2),
])
def test_other_count_phrases_with_risk_are_unchanged(text, other):
    a = agent()
    waiting(a, "location")
    _, case = send(a, text)
    assert a.model.calls == [text]
    assert case.incident.affected_people.other == other  # a total replaces; no total keeps the 2 adults


def test_people_added_with_a_risk_are_added_once():
    a = agent()
    waiting(a, "location")
    _, case = send(a, "มีคนเพิ่มอีก 2 คน มีเด็กหายใจไม่ออก")
    assert a.model.calls and case.priority.rule_id == "C1"
    assert sum(v or 0 for v in case.incident.affected_people.model_dump().values()) <= 4


# ---- A-2: several houses, and picking a case ----------------------------------------------------

def test_several_houses_with_a_danger_show_the_numbers_before_the_choice():
    a = agent()
    out, _ = send(a, "บ้านแม่น้ำท่วม ยายหมดสติ บ้านพ่อน้ำท่วมถึงเอว")
    assert a.store.user("u")["pending_question"] == "multiple_incidents" and NUMBERS in out.output_text
    assert out.output_text.index(NUMBERS) < out.output_text.index("บ้านไหน")
    assert "เป็นเหตุฉุกเฉิน" in out.output_text
    out, case = send(a, postback=out.quick_replies[0].data)
    assert case.priority.rule_id == "C1"
    assert NUMBERS not in out.output_text  # just shown with the question
    assert case.emergency_notified and case.hotlines_given


def test_several_houses_picking_the_other_house_keeps_the_numbers_shown():
    a = agent()
    out, _ = send(a, "บ้านแม่น้ำท่วม ยายหมดสติ บ้านพ่อน้ำท่วมถึงเอว")
    out, _ = send(a, postback=out.quick_replies[1].data)
    assert a.model.calls[-1] == "บ้านพ่อน้ำท่วมถึงเอว"  # the other house's words are not added


def test_several_houses_hedged_danger_gets_the_softer_notice():
    a = agent()
    out, _ = send(a, "บ้านแม่ยายอาจจะหมดสติ บ้านพ่อน้ำท่วม")
    assert NUMBERS in out.output_text and "เป็นเหตุฉุกเฉิน" not in out.output_text


@pytest.mark.parametrize("text", ["บ้านแม่ไม่มีใครหมดสติ บ้านพ่อน้ำท่วม", "บ้านแม่น้ำท่วม บ้านพ่อน้ำท่วม",
                                  "บ้านแม่ถ้ายายหมดสติต้องทำยังไง บ้านพ่อน้ำท่วม"])
def test_several_houses_without_a_danger_show_no_numbers(text):
    a = agent()
    out, _ = send(a, text)
    assert NUMBERS not in out.output_text and "ต้องการเริ่มเปิดเคสบ้านไหนก่อน" in out.output_text


def test_words_before_the_first_house_are_asked_about_not_bound():
    a = agent()
    out, _ = send(a, "ยายหมดสติ บ้านแม่น้ำท่วม บ้านพ่อน้ำท่วมถึงเอว")
    assert "“ยายหมดสติ” เป็นเหตุของบ้านไหน" in out.output_text
    assert [q.data.split("=")[1][0] for q in out.quick_replies] == ["0", "1"]  # same houses, same order
    out, case = send(a, postback=out.quick_replies[1].data)
    assert a.model.calls == ["ยายหมดสติ บ้านพ่อน้ำท่วมถึงเอว"]  # with the house the user picked
    assert case.priority.rule_id == "C1"


@pytest.mark.parametrize("lead", ["สวัสดีค่ะ", "ช่วยด้วยค่ะ ด่วน"])
def test_a_greeting_before_the_houses_is_not_asked_about(lead):
    a = agent()
    out, _ = send(a, f"{lead} บ้านแม่น้ำท่วม บ้านพ่อน้ำท่วม")
    assert "ต้องการเริ่มเปิดเคสบ้านไหนก่อน" in out.output_text


def two_cases_and_none_current(a):
    send(a, FLOOD)
    send(a, postback="new_case")
    send(a, "น้ำท่วมบ้านแม่ ขอเรือ")
    user = a.store.user("u")
    user["current_case_id"] = None
    a.store.save_user(user)
    a.model.calls.clear()


def test_case_selection_with_a_danger_shows_the_numbers_once():
    a = agent()
    two_cases_and_none_current(a)
    out, _ = send(a, "ยายหมดสติ")
    assert NUMBERS in out.output_text and out.quick_replies[0].data.startswith("case_select=")
    out, case = send(a, postback=out.quick_replies[0].data)
    assert case.priority.rule_id == "C1" and NUMBERS not in out.output_text


def test_case_selection_without_a_danger_is_unchanged():
    a = agent()
    two_cases_and_none_current(a)
    out, _ = send(a, "น้ำเข้าบ้านเพิ่ม")
    assert NUMBERS not in out.output_text and out.quick_replies[0].data.startswith("case_select=")


def test_new_incident_during_a_case_with_a_danger_shows_the_numbers_once():
    a = agent()
    send(a, FLOOD)
    out, _ = send(a, "อีกบ้าน ลูกจมน้ำ")
    assert NUMBERS in out.output_text and out.quick_replies[0].data.startswith("case_intent=")
    out, case = send(a, postback=out.quick_replies[0].data)
    assert case.priority.rule_id == "C1" and NUMBERS not in out.output_text


# ---- B1: the user's clause, not the model's quote --------------------------------------------

HEDGED = [  # (message, fact, short quote): never a fact
    ("ไม่แน่ใจว่ายายติดอยู่ไหม", "trapped", "ติดอยู่"),
    ("ไม่แน่ใจว่า ยายติดอยู่ไหม", "trapped", "ยายติดอยู่"),
    ("ไม่แน่ใจว่า ยายหมดสติ", "life_threat", "ยายหมดสติ"),
    ("ยายอาจจะหมดสติ", "life_threat", "หมดสติ"),
    ("ยายอาจจะ หมดสติ", "life_threat", "หมดสติ"),
    ("น้ำท่วม ไม่รู้ว่าบ้านจะพังไหม", "imminent_danger", "บ้านจะพัง"),
    ("ลูกน่าจะติดอยู่ในบ้าน", "trapped", "ติดอยู่ในบ้าน"),
    ("ยายติดอยู่ไหม", "trapped", "ติดอยู่"),
    ("ยายไม่ได้ติดอยู่", "trapped", "ติดอยู่"),
    ("ยายไม่ได้หมดสติ", "life_threat", "หมดสติ"),
    ("ถ้ายายหมดสติต้องทำยังไง", "life_threat", "หมดสติ"),
    ("บ้านจมน้ำ", "life_threat", "จมน้ำ"),
    ("ยาหมด อาจจะอันตรายถึงชีวิตไหม", "essential_medication_risk", "อันตรายถึงชีวิต"),
]
STATED = [  # (message, fact, short quote): a fact, with spaces or without
    ("ยายหมดสติ", "life_threat", "หมดสติ"),
    ("ไม่แน่ใจว่าจะรอดไหม ยายหมดสติแล้ว", "life_threat", "ยายหมดสติแล้ว"),
    ("ไม่แน่ใจว่าจะรอดไหมยายหมดสติแล้ว", "life_threat", "ยายหมดสติแล้ว"),
    ("แม่หมดสติ ไม่รู้จะทำยังไง", "life_threat", "แม่หมดสติ"),
    ("แม่หมดสติไม่รู้จะทำยังไง", "life_threat", "แม่หมดสติ"),
    ("ยายหมดสติทำไงดี?", "life_threat", "หมดสติ"),
    ("ลูกหมดสติ ไม่แน่ใจว่าหายใจไหม", "life_threat", "ลูกหมดสติ"),
    ("ลูกหมดสติไม่แน่ใจว่าหายใจไหม", "life_threat", "หมดสติ"),
    ("พ่อหมดสติไม่แน่ใจว่าจะรอดไหม", "life_threat", "หมดสติ"),
    ("แม่ไม่ตอบสนอง น่าจะจมน้ำ", "life_threat", "ไม่ตอบสนอง"),
    ("ลูกจมน้ำ", "life_threat", "จมน้ำ"),
    ("ยายติดอยู่ในบ้าน ไม่รู้จะทำไง", "trapped", "ติดอยู่ในบ้าน"),
    ("ไม่แน่ใจว่าน้ำจะขึ้นอีกไหม แต่ตอนนี้ยายติดอยู่ชั้นบน", "trapped", "ยายติดอยู่ชั้นบน"),
    ("ไม่แน่ใจว่าน้ำจะขึ้นอีกไหมแต่ตอนนี้ยายติดอยู่ชั้นบน", "trapped", "ติดอยู่"),
    ("ยาหมด ถ้าไม่ได้ยาจะอันตรายถึงชีวิต", "essential_medication_risk", "ยาหมด ถ้าไม่ได้ยาจะอันตรายถึงชีวิต"),
]


def grounded(text, fact, quote):
    ex = Extraction(risk_facts={fact: True}, risk_fact_evidence={fact: quote})
    return grounded_risk_update(ex, text)


@pytest.mark.parametrize("quote_kind", ["short", "full"])
@pytest.mark.parametrize("text, fact, quote", HEDGED)
def test_hedged_negated_or_asked_is_not_a_fact(text, fact, quote, quote_kind):
    facts, evidence = grounded(text, fact, quote if quote_kind == "short" else text)
    assert getattr(facts, fact) is None and fact not in evidence


@pytest.mark.parametrize("quote_kind", ["short", "full"])
@pytest.mark.parametrize("text, fact, quote", STATED)
def test_stated_danger_is_a_fact_and_keeps_the_model_quote(text, fact, quote, quote_kind):
    quote = quote if quote_kind == "short" else text
    facts, evidence = grounded(text, fact, quote)
    assert getattr(facts, fact) is True and evidence[fact] == quote


def test_ruleset_version():
    assert RULESET_VERSION == "1.2.8"


# ---- B3: a suspected danger is confirmed, never assumed ---------------------------------------

@pytest.mark.parametrize("quote", ["short", "full"])
@pytest.mark.parametrize("text", ["ยายอาจจะหมดสติ", "ไม่แน่ใจว่ายายหายใจไม่ออกหรือเปล่า", "ไม่แน่ใจว่า ลูกโดนไฟดูดไหม"])
def test_suspected_danger_gets_the_numbers_and_a_question(text, quote):
    a = agent(quote=quote)
    waiting(a, "location")
    out, case = send(a, text)
    assert case.priority_facts.life_threat is None and case.priority.level.value != "critical"
    assert NUMBERS in out.output_text and "ขอยืนยันเพื่อความปลอดภัย" in out.output_text
    assert out.pending_question == "assessment:life_threat"


@pytest.mark.parametrize("answer, critical", [("ใช่", True), ("ใช่ค่ะ", True), ("ไม่", False), ("ไม่ใช่ค่ะ", False)])
def test_answer_to_the_safety_question(answer, critical):
    a = agent()
    waiting(a, "location")
    send(a, "ยายอาจจะหมดสติ")
    _, case = send(a, answer)
    assert (case.priority.level.value == "critical") is critical
    assert case.priority_facts.life_threat is critical


def test_safety_question_is_asked_once():
    a = agent()
    waiting(a, "location")
    send(a, "ยายอาจจะหมดสติ")
    send(a, "ไม่แน่ใจ")
    out, _ = send(a, "ยายอาจจะหมดสติ")
    assert "ขอยืนยันเพื่อความปลอดภัย" not in out.output_text


def test_model_missing_a_stated_danger_still_asks():
    a = agent(facts=False)
    waiting(a, "location")
    out, case = send(a, "พ่อหายใจไม่ออก")
    assert case.priority_facts.life_threat is None and "ขอยืนยันเพื่อความปลอดภัย" in out.output_text


def test_missing_in_danger_suspected_is_asked():
    a = agent()
    waiting(a, "location")
    out, case = send(a, "ไม่แน่ใจว่าลูกถูกน้ำพัดหายไปหรือเปล่า")
    assert case.priority_facts.missing_in_danger is None and out.pending_question == "assessment:missing_in_danger"
    out, case = send(a, "ใช่")
    assert case.priority.rule_id == "C3"


@pytest.mark.parametrize("text", ["ถ้ายายหมดสติต้องทำยังไง", "ยายไม่ได้หมดสติ", "ไม่มีใครหมดสติ", "บ้านจมน้ำ"])
def test_no_safety_question_without_a_suspected_danger(text):
    a = agent()
    waiting(a, "location")
    out, _ = send(a, text)
    assert "ขอยืนยันเพื่อความปลอดภัย" not in out.output_text


def test_critical_is_not_lowered_by_an_unsure_message():
    a = agent()
    waiting(a, "location")
    send(a, "แม่หมดสติ")
    out, case = send(a, "ไม่แน่ใจว่าแม่หมดสติไหม")
    assert case.priority.rule_id == "C1" and case.priority_facts.life_threat is True
    assert "ขอยืนยันเพื่อความปลอดภัย" not in out.output_text


@pytest.mark.parametrize("pending", PENDING)
def test_suspected_danger_is_asked_in_every_state(pending):
    a = agent()
    waiting(a, pending)
    out, case = send(a, "ยายอาจจะหมดสติ")
    assert a.model.calls == ["ยายอาจจะหมดสติ"]
    assert "ขอยืนยันเพื่อความปลอดภัย" in out.output_text and case.priority_facts.life_threat is None


@pytest.mark.parametrize("pending", PENDING)
def test_stated_danger_is_critical_in_every_state(pending):
    a = agent(quote="short")
    waiting(a, pending)
    out, case = send(a, "ยายหมดสติไม่รู้จะทำยังไง")
    assert case.priority.rule_id == "C1" and NUMBERS in out.output_text


def test_danger_signal_vocabulary():
    assert danger_signal("ยายหมดสติ") == "reported"
    assert danger_signal("ยายอาจจะหมดสติ") == "suspected"
    assert danger_signal("ยายหมดสติแต่ฟื้นแล้ว") == "suspected"
    assert danger_signal("หนีไม่ได้ บ้านกำลังพัง") == "reported"
    for text in ("ไม่มีใครหมดสติ", "ถ้ายายหมดสติต้องทำยังไง", "บ้านจมน้ำ", "หนีไม่ได้", "น้ำท่วมบ้าน ขอเรือ"):
        assert danger_signal(text) is None, text


def test_ground_keeps_the_rule_fallback():
    ex = ground(Extraction(intents=[MessageIntent.INCIDENT]), "ไม่แน่ใจว่ายายติดเตียงไหม")
    assert ex.risk_facts.cannot_self_evacuate is None
