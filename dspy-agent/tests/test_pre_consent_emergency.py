"""High #6 (approved 2026-12-05): someone whose first message is an emergency gets
the approved 1669/1784 channels with the privacy notice, before consent. The notice
does not read or keep the message, so no personal data is processed."""
from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction
from app.store import Store
from kb_fixtures import APPROVED, kb_file, row


def agent(tmp_path, rows):
    calls = []

    def extractor(*a):
        calls.append(a)
        return Extraction()
    store = Store("sqlite:///:memory:")
    return Agent1(store, KnowledgeBase(str(kb_file(tmp_path, rows))), extractor=extractor,
                  generator=ResponseGenerator(use_llm=False)), store, calls


def test_first_message_emergency_gets_approved_numbers_before_consent(tmp_path):
    a, store, calls = agent(tmp_path, APPROVED)
    out = a.handle("u1", text="แม่หมดสติ ช่วยด้วย")
    assert out.output_text == "\n\n".join((
        a.t["privacy_greeting"],
        a.t["privacy_notice_emergency"],
        "🚑 1669 — เจ็บป่วยหรือบาดเจ็บฉุกเฉิน\n🆘 1784 — แจ้งเหตุภัยพิบัติและขอความช่วยเหลือ",
        a.t["privacy_notice"],
    ))
    assert {q.data for q in out.quick_replies} == {"consent=yes", "consent=no"}
    assert not calls  # the message is not sent to the model before consent
    assert store.user("u1")["consent"] != "granted"


def test_numbers_come_only_from_approved_documents(tmp_path):
    a, _, _ = agent(tmp_path, [row("e1669", "1669", status="mock_unreviewed"), row("e1784", "1784")])
    out = a.handle("u2", text="สวัสดี")
    assert "1784" in out.output_text and "1669" not in out.output_text


def test_without_approved_numbers_shows_greeting_and_privacy_notice(tmp_path):
    a, _, _ = agent(tmp_path, [])
    out = a.handle("u3", text="สวัสดี")
    assert out.output_text == "\n\n".join((a.t["privacy_greeting"], a.t["privacy_notice"]))
