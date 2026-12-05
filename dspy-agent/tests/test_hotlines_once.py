"""Owner, HTML chat 2026-12-06 02:19: "อันนี้ไม่ต้องแสดงซ้ำๆ" about the 🚑 1669 / 🆘 1784 lines.
The greeting shows them before consent, and the first non-Critical reply showed them again.
A case opened soon after the greeting does not repeat them; Critical still gets them at once."""
from datetime import datetime, timedelta

from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction, MessageIntent
from app.store import Store
from kb_fixtures import APPROVED, kb_file


def model(text, *args):
    facts, ev = {"needs_evacuation": True}, {"needs_evacuation": "ขอเรือ"}
    if "หมดสติ" in text:
        facts["life_threat"], ev["life_threat"] = True, "หมดสติ"
    return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                      risk_facts=facts, risk_fact_evidence=ev,
                      help_status="known", help_evidence="ขอเรือ", context_complete=True)


def agent(tmp_path):
    return Agent1(Store("sqlite:///:memory:"), KnowledgeBase(str(kb_file(tmp_path, APPROVED))),
                  extractor=model, generator=ResponseGenerator(use_llm=False))


def test_greeting_then_first_case_shows_the_numbers_once(tmp_path):
    a = agent(tmp_path)
    texts = [a.handle("u", text="สวัสดี").output_text, a.handle("u", postback="consent=yes").output_text]
    for m in ["น้ำท่วมบ้าน ขอเรือ", "ใช่", "สมชาย", "ใจดี", "0812345678"]:
        texts.append(a.handle("u", text=m).output_text)
    assert sum(t.count("🚑 1669") for t in texts) == 1
    assert "🚑 1669" in texts[0]


def test_critical_still_gets_the_numbers_at_once(tmp_path):
    a = agent(tmp_path)
    a.handle("u", text="สวัสดี")
    a.handle("u", postback="consent=yes")
    out = a.handle("u", text="น้ำท่วมบ้าน แม่หมดสติ ขอเรือ")
    assert "🚑 1669" in out.output_text


def test_a_case_long_after_the_greeting_shows_them_again(tmp_path):
    a = agent(tmp_path)
    a.handle("u", text="สวัสดี")
    a.handle("u", postback="consent=yes")
    user = a.store.user("u")
    user["hotlines_shown_at"] = (datetime.fromisoformat(user["hotlines_shown_at"]) - timedelta(days=2)).isoformat()
    a.store.save_user(user)
    texts = [a.handle("u", text=m).output_text for m in ["น้ำท่วมบ้าน ขอเรือ", "ไม่มีค่ะ", "ไม่มีค่ะ", "ใช่"]]
    assert sum(t.count("🚑 1669") for t in texts) == 1


def test_consent_without_the_greeting_numbers_keeps_the_numbers_in_the_case(tmp_path):
    """Only a greeting that showed the numbers counts (no approved KB: none shown)."""
    a = agent(tmp_path)
    a.handle("u", postback="consent=yes")  # no greeting seen
    assert a.store.user("u")["hotlines_shown_at"] is None
