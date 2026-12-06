from dataclasses import replace
from types import SimpleNamespace

from test_advice_grounding import document
from test_risk_not_swallowed import agent

from app.agent import Reply
from app.case import Case
from app.knowledge import Hit
from app.privacy import contains_personal_phone, filter_text
from app.response import ResponseGenerator, Sentence, template_reply
from app.schemas import Extraction, MessageIntent


PRIVATE = "ศูนย์แปดเก้าหนึ่งสองสามสี่ห้าหกเจ็ด"


def test_template_suppresses_document_with_private_phone():
    doc = document("medical", f"โทร {PRIVATE}")
    result = template_reply("กำลังฟังอยู่ค่ะ", [doc])
    assert result.text.startswith("กำลังฟังอยู่ค่ะ")
    assert not contains_personal_phone(result.text)
    assert not result.kb_doc_ids


def test_retry_does_not_expose_phone_from_model_or_fallback():
    doc = document("safety", f"ห้ามลุยน้ำไหลเชี่ยว โทร {PRIVATE}")
    generator = ResponseGenerator()
    calls = []

    def predict(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(sentences=[Sentence(kind="advice", text=doc.text, kb_doc_id=doc.kb_doc_id)])

    generator.predict = predict
    result = generator("ข้อความจำลอง", need_empathy=True, docs=[doc], allowed_numbers=set(),
                       empathy_template="กำลังฟังอยู่ค่ะ")
    assert len(calls) == 2 and result.used_template
    assert not contains_personal_phone(result.text) and not result.kb_doc_ids


def test_consultation_fallback_suppresses_private_phone():
    a = agent()
    doc = document("medical", f"โทร {PRIVATE} " + "ข้อความสำหรับทดสอบ " * 20)
    a.kb = SimpleNamespace(search=lambda *_args, **_kwargs: [Hit(doc, 1)])
    case = Case(case_id="test", user_ref="u", consultation_active=True)
    reply = Reply()
    a._support(reply, case, Extraction(intents=[MessageIntent.QUESTION]), filter_text("ทำไงดี"))
    assert not contains_personal_phone(" ".join(reply.parts))
    assert not contains_personal_phone(case.conversation_context.last_support)
    assert not reply.kb_doc_ids


def test_seizure_shortcut_suppresses_private_phone():
    a = agent()
    doc = replace(document("medical", f"โทร {PRIVATE}"), kb_doc_id="medical_seizure_first_aid")
    a.kb = SimpleNamespace(by_id={doc.kb_doc_id: doc}, search=lambda *_args, **_kwargs: [])
    reply = Reply()
    a._support(reply, None, Extraction(), filter_text("ตอนนี้ลูกกำลังชัก"))
    assert not contains_personal_phone(" ".join(reply.parts))
    assert not reply.kb_doc_ids


def test_channel_card_preserves_approved_short_number_without_private_phone():
    a = agent()
    reply = Reply()
    doc = replace(document("emergency", f"สายด่วน 1669 หรือ {PRIVATE}"), hotline="1669")
    a._add_channels(reply, [doc])
    assert "1669" in " ".join(reply.parts)
    assert not contains_personal_phone(" ".join(reply.parts))


def test_trusted_quotation_preserves_hypothetical_language_and_hotline():
    source = "หากตรวจสอบว่าปลอดภัยแล้ว จึงทำตามคำแนะนำของเจ้าหน้าที่ และโทร 1669 หากมีเหตุฉุกเฉิน"
    doc = document("safety", source)
    result = template_reply(None, [doc])
    assert source in result.text and result.kb_doc_ids == [doc.kb_doc_id]
