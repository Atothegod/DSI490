"""Owner bug 2026-12-05 17:57 (Blocker), Ruleset 1.2.6: father still unconscious, the reporter
says mother recovered and answers "ใช่"; the case dropped from C1 to M2 although the summary
still said father was unconscious."""
from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.priority import RULESET_VERSION
from app.response import ResponseGenerator
from app.schemas import Extraction, MessageIntent
from app.store import Store
from kb_fixtures import APPROVED, kb_file


def model(text, *args):
    """Stand-in for Gemini: life_threat True on a symptom, False on a recovery, quoted."""
    facts, ev = {}, {}
    if "ฟื้น" in text:
        facts["life_threat"], ev["life_threat"] = False, text
    elif "หมดสติ" in text:
        facts["life_threat"], ev["life_threat"] = True, text
    if "ขอเรือ" in text:
        facts["needs_evacuation"], ev["needs_evacuation"] = True, "ขอเรือ"
    return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                      risk_facts=facts, risk_fact_evidence=ev, context_complete=True)


def agent(tmp_path):
    a = Agent1(Store("sqlite:///:memory:"), KnowledgeBase(str(kb_file(tmp_path, APPROVED))),
               extractor=model, generator=ResponseGenerator(use_llm=False))
    a.handle("u", postback="consent=yes")
    return a


def level(a, out):
    return a.store.load_case(out.case_id).priority


def test_one_person_recovered_another_still_unconscious_stays_c1(tmp_path):
    a = agent(tmp_path)
    a.handle("u", text="พ่อหมดสติ แม่ก็หมดสติ น้ำท่วมบ้าน ขอเรือ")
    out = a.handle("u", text="แม่ฟื้นแล้ว")
    assert out.pending_question != "downgrade_confirm"
    assert level(a, out).rule_id == "C1"
    out = a.handle("u", text="ใช่")
    assert level(a, out).rule_id == "C1"


def test_the_same_person_recovering_still_asks_and_lowers(tmp_path):
    a = agent(tmp_path)
    a.handle("u", text="แม่หมดสติ น้ำท่วมบ้าน ขอเรือ")
    out = a.handle("u", text="แม่ฟื้นแล้ว")
    assert out.pending_question == "downgrade_confirm" and level(a, out).rule_id == "C1"
    out = a.handle("u", text="ใช่")
    assert level(a, out).rule_id == "M2"


def test_version_bumped():
    assert RULESET_VERSION >= "1.2.6"  # 1.2.7 (fallback) came later
