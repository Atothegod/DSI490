"""Ruleset 1.2.7 (owner 2026-12-06 01:44 "ทำครับ แต่ขอปรับเงื่อนไข"):
1. A rule-based fallback for cannot_self_evacuate when Gemini leaves it out, judged by
   context, negation, question, hypothesis and current status, not by a keyword alone.
2. The problem (basic_needs_unmet) is separate from the request: switching from food to
   a boat does not mean the food shortage is solved.
3. The level is re-evaluated from every fact still in force; nothing jumps to H2 or M2.
4. The user's words that made the rule fire are kept for audit.
5. Regression tests: normal, negation, hypothesis, request change, several requests,
   and a later correction.
Found in the real-Gemini run (reports/live-gemini-webhook-2026-12-06.md, 06 and 09)."""
import pytest

from app.agent import Agent1
from app.extraction import ground
from app.knowledge import KnowledgeBase
from app.priority import RULESET_VERSION, stated_cannot_self_evacuate
from app.response import ResponseGenerator
from app.schemas import Extraction, MessageIntent
from app.store import Store
from kb_fixtures import APPROVED, kb_file


# ---------------------------------------------------------------- the rule itself
@pytest.mark.parametrize("text", [
    "น้ำท่วมบ้าน มีผู้ใหญ่ 2 คน เด็ก 1 คน ตาติดเตียง 1 คน ขอเรืออพยพ",  # the live-run message
    "ยายเดินเองไม่ได้ ขอเรือ",
    "แม่อพยพเองไม่ได้ค่ะ",
    "พ่อเดินไม่ไหวแล้ว น้ำเข้าบ้าน",
    "มีผู้ป่วยติดเตียงอยู่ในบ้าน",
])
def test_stated_now_fires(text):
    value, quote = stated_cannot_self_evacuate(text)
    assert value is True and quote in text


@pytest.mark.parametrize("text", [
    "ไม่มีใครติดเตียง ขอเรือ",
    "ยายไม่ได้ติดเตียง ขอเรือ",
])
def test_negated_says_false_or_nothing(text):
    found = stated_cannot_self_evacuate(text)
    assert found is None or found[0] is False


@pytest.mark.parametrize("text", [
    "ถ้ายายเดินไม่ได้จะทำยังไงดี",
    "หากน้ำขึ้นอีก แม่คงอพยพเองไม่ได้",
    "กลัวว่ายายจะเดินไม่ไหว",
    "ยายอาจจะเดินเองไม่ได้ ไม่แน่ใจ",
    "สมมติว่ามีคนติดเตียงต้องทำยังไง",
])
def test_hypothesis_or_uncertainty_does_not_fire(text):
    assert stated_cannot_self_evacuate(text) is None


@pytest.mark.parametrize("text", [
    "ต้องพาคนติดเตียงออกจากบ้านยังไง",
    "ยายเดินเองไม่ได้ ต้องขอเรือไหมคะ?",
])
def test_question_about_how_does_not_fire_but_a_statement_with_a_question_does(text):
    found = stated_cannot_self_evacuate(text)
    if text.startswith("ต้องพา"):
        assert found is None
    else:
        assert found is not None and found[0] is True  # the statement stands; only the request is asked


@pytest.mark.parametrize("text", ["ยายเคยติดเตียง แต่ตอนนี้เดินได้แล้ว", "ตาเดินไม่ได้เมื่อปีก่อน ตอนนี้เดินเองได้"])
def test_past_status_is_not_current(text):
    found = stated_cannot_self_evacuate(text)
    assert found is None or found[0] is False


def test_one_person_can_walk_another_cannot():
    value, quote = stated_cannot_self_evacuate("ยายเดินเองได้ แต่ตาติดเตียง")
    assert value is True and "ตาติดเตียง" in quote


# ---------------------------------------------------------------- grounding and the model
def omitted(text):
    """What Gemini returned in the live run: only the request."""
    return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                      risk_facts={"needs_evacuation": True}, risk_fact_evidence={})


def test_ground_fills_the_fact_the_model_left_out_and_marks_it():
    text = "น้ำท่วมบ้าน ตาติดเตียง 1 คน ขอเรืออพยพ"
    ex = ground(omitted(text), text)
    assert ex.risk_facts.cannot_self_evacuate is True
    assert ex.risk_fact_evidence["cannot_self_evacuate"] in text
    assert ex.rule_facts == {"cannot_self_evacuate": ex.risk_fact_evidence["cannot_self_evacuate"]}


def test_a_model_value_is_not_replaced_by_the_rule():
    text = "ยายเดินเองได้ ขอเรือ"
    ex = Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                    risk_facts={"cannot_self_evacuate": False, "needs_evacuation": True},
                    risk_fact_evidence={"cannot_self_evacuate": "ยายเดินเองได้", "needs_evacuation": "ขอเรือ"})
    g = ground(ex, text)
    assert g.risk_facts.cannot_self_evacuate is False and g.rule_facts == {}


# ---------------------------------------------------------------- through the agent
def make(tmp_path, extractor):
    a = Agent1(Store("sqlite:///:memory:"), KnowledgeBase(str(kb_file(tmp_path, APPROVED))),
               extractor=extractor, generator=ResponseGenerator(use_llm=False))
    a.handle("u", postback="consent=yes")
    return a


def gemini_like(text, *args):
    """Proposes food and boat requests with quotes, never cannot_self_evacuate."""
    facts, ev = {}, {}
    if "ขาดอาหาร" in text:
        facts["basic_needs_unmet"], ev["basic_needs_unmet"] = True, "ขาดอาหาร"
    if "ได้รับอาหารแล้ว" in text:
        facts["basic_needs_unmet"], ev["basic_needs_unmet"] = False, "ได้รับอาหารแล้ว"
    if "ขอเรือ" in text:
        facts["needs_evacuation"], ev["needs_evacuation"] = True, "ขอเรือ"
    help_ = "ขอเรือ" if "ขอเรือ" in text else "ขออาหาร" if "ขออาหาร" in text else None
    return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                      risk_facts=facts, risk_fact_evidence=ev, context_complete=True,
                      help_status="known" if help_ else "missing", help_evidence=help_)


def case_of(a, out):
    return a.store.load_case(out.case_id)


def test_live_run_message_is_h2_with_the_evidence_and_an_audit_event(tmp_path):
    a = make(tmp_path, gemini_like)
    out = a.handle("u", text="น้ำท่วมบ้าน ตาติดเตียง ขอเรืออพยพ")
    case = case_of(a, out)
    assert case.priority.rule_id == "H2" and case.priority.ruleset_version == "1.2.7"
    assert "ตาติดเตียง" in case.risk_fact_evidence["cannot_self_evacuate"]
    events = a.store.events(case.case_id, "risk_fact_rule_fallback")
    assert events and events[-1]["fact"] == "cannot_self_evacuate" and events[-1]["value"] is True
    assert "ตาติดเตียง" in events[-1]["evidence"] and events[-1]["ruleset_version"] == "1.2.7"


def test_negation_and_hypothesis_through_the_agent_stay_m2(tmp_path):
    for text in ("น้ำท่วมบ้าน ไม่มีใครติดเตียง ขอเรือ", "น้ำท่วมบ้าน ถ้ายายเดินไม่ได้จะลำบาก ขอเรือ"):
        a = make(tmp_path, gemini_like)
        assert case_of(a, a.handle("u", text=text)).priority.rule_id == "M2"


def test_switching_the_request_from_food_to_a_boat_keeps_the_food_problem(tmp_path):
    a = make(tmp_path, gemini_like)
    a.handle("u", text="น้ำท่วมบ้าน ขาดอาหาร ขออาหาร")
    out = a.handle("u", text="เปลี่ยนจากขออาหารเป็นขอเรือ")
    case = case_of(a, out)
    assert case.priority_facts.basic_needs_unmet is True  # the problem is not solved
    assert case.priority_facts.needs_evacuation is True  # the new request counts
    assert case.priority.rule_id == "M1"  # re-evaluated from both facts; M1 comes first
    assert "เรือ" in case.help_evidence and "อาหาร" not in case.help_evidence


def test_the_food_problem_ends_only_when_it_is_solved(tmp_path):
    a = make(tmp_path, gemini_like)
    a.handle("u", text="น้ำท่วมบ้าน ขาดอาหาร ขออาหาร")
    a.handle("u", text="เปลี่ยนจากขออาหารเป็นขอเรือ")
    out = a.handle("u", text="ได้รับอาหารแล้วค่ะ")
    case = case_of(a, out)
    assert case.priority_facts.basic_needs_unmet is False and case.priority.rule_id == "M2"


def test_several_requests_with_someone_who_cannot_walk_is_h2(tmp_path):
    a = make(tmp_path, gemini_like)
    out = a.handle("u", text="น้ำท่วมบ้าน ขาดอาหาร ยายเดินเองไม่ได้ ขอเรือและขออาหาร")
    case = case_of(a, out)
    assert case.priority_facts.basic_needs_unmet is True and case.priority.rule_id == "H2"


def test_switching_the_request_keeps_h2_while_grandma_still_cannot_walk(tmp_path):
    a = make(tmp_path, gemini_like)
    a.handle("u", text="น้ำท่วมบ้าน ยายติดเตียง ขาดอาหาร ขออาหาร")
    out = a.handle("u", text="เปลี่ยนจากขออาหารเป็นขอเรือ")
    assert case_of(a, out).priority.rule_id == "H2"


def test_a_later_correction_re_evaluates(tmp_path):
    a = make(tmp_path, gemini_like)
    a.handle("u", text="น้ำท่วมบ้าน ยายเดินเองไม่ได้ ขอเรือ")
    out = a.handle("u", text="ขอแก้ข้อมูลค่ะ ยายเดินเองได้")
    case = case_of(a, out)
    assert case.priority_facts.cannot_self_evacuate is False and case.priority.rule_id == "M2"
    assert "ยายเดินเองได้" in case.risk_fact_evidence["cannot_self_evacuate"]


def test_a_correction_about_another_person_does_not_lower(tmp_path):
    a = make(tmp_path, gemini_like)
    a.handle("u", text="น้ำท่วมบ้าน ตาติดเตียง ขอเรือ")
    out = a.handle("u", text="ส่วนยายเดินเองได้ค่ะ")
    assert case_of(a, out).priority.rule_id == "H2"


def test_version_and_changelog():
    from pathlib import Path
    assert RULESET_VERSION == "1.2.7"
    readme = (Path(__file__).resolve().parents[2] / "README.md").read_text(encoding="utf-8")
    assert "1.2.7" in readme
