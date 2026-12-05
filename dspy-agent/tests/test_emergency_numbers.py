"""Owner decision 2026-12-05 18:10 ("ได้ๆ" to the coordinator's proposal):
- Critical: give 1669/1784 at once, briefly and once, then keep asking.
- Other levels: give them once, after the symptom questions, not before.
Numbers appear only when an approved KB document for that number exists."""
from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction, MessageIntent
from app.store import Store
from kb_fixtures import APPROVED, kb_file, row

LINE_1669 = "🚑 1669"
LINE_1784 = "🆘 1784"


def critical(text, *args):
    return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                      risk_facts={"life_threat": True}, risk_fact_evidence={"life_threat": "แม่หมดสติ"},
                      context_complete=True)


def agent(tmp_path, extractor, rows=APPROVED):
    a = Agent1(Store("sqlite:///:memory:"), KnowledgeBase(str(kb_file(tmp_path, rows))),
               extractor=extractor, generator=ResponseGenerator(use_llm=False))
    a.handle("u", postback="consent=yes")
    return a


def test_critical_gets_both_numbers_at_once_then_the_pin_question(tmp_path):
    a = agent(tmp_path, critical)
    out = a.handle("u", text="แม่หมดสติ น้ำท่วมบ้าน")
    assert LINE_1669 in out.output_text and LINE_1784 in out.output_text
    assert out.output_text.index(LINE_1669) < out.output_text.index("หมุด")  # numbers before the question
    assert out.pending_question == "location"
    assert "• สายด่วน" not in out.output_text  # the short form, not the long KB cards


def test_critical_numbers_are_given_once(tmp_path):
    a = agent(tmp_path, critical)
    a.handle("u", text="แม่หมดสติ น้ำท่วมบ้าน")
    later = [a.handle("u", text="แม่ยังหมดสติ"), a.handle("u", text="ส่งหมุดไม่ได้")]
    for out in later:
        assert "1669" not in out.output_text and "1784" not in out.output_text


def test_cannot_send_pin_in_a_critical_case_leaves_no_dangling_sentence(tmp_path):
    a = agent(tmp_path, critical)
    a.handle("u", text="แม่หมดสติ น้ำท่วมบ้าน")
    out = a.handle("u", text="ส่งหมุดไม่ได้")
    assert "ทันทีที่\n" not in out.output_text + "\n" and "ทันทีที่\n\n" not in out.output_text


def test_numbers_come_only_from_approved_documents(tmp_path):
    a = agent(tmp_path, critical, rows=[row("e1784", "1784")])
    out = a.handle("u", text="แม่หมดสติ น้ำท่วมบ้าน")
    assert LINE_1784 in out.output_text and "1669" not in out.output_text


def medium(complete):
    def extract(text, *args):
        return Extraction(intents=[MessageIntent.INCIDENT], problem="ลูกป่วย มีไข้ " + text, problem_evidence=text,
                          risk_facts={"basic_needs_unmet": True}, risk_fact_evidence={"basic_needs_unmet": "ขาดอาหาร"},
                          help_status="known", help_evidence="ขอข้าวกับน้ำ",
                          context_complete=complete, context_missing=[] if complete else ["อาการ"],
                          context_question=None if complete else "ลูกมีไข้มากี่วันแล้วคะ?")
    return extract


def test_other_levels_get_no_numbers_while_the_symptoms_are_still_asked(tmp_path):
    a = agent(tmp_path, medium(False))
    out = a.handle("u", text="ลูกป่วย มีไข้ ขาดอาหาร ต้องการอาหารและน้ำดื่ม")
    assert out.pending_question == "problem"
    assert "1669" not in out.output_text and "1784" not in out.output_text


def test_other_levels_get_the_numbers_once_after_the_symptom_questions(tmp_path):
    a = agent(tmp_path, medium(False))
    a.handle("u", text="ลูกป่วย มีไข้ ขาดอาหาร ต้องการอาหารและน้ำดื่ม")
    a.extract = medium(True)
    out = a.handle("u", text="มีไข้มาสองวันแล้ว")
    assert out.pending_question != "problem"
    assert LINE_1669 in out.output_text and LINE_1784 in out.output_text
    again = a.handle("u", text="ตอนนี้ฝนยังตกอยู่")
    assert "1669" not in again.output_text and "1784" not in again.output_text


def test_a_case_that_becomes_critical_later_gets_the_numbers_as_critical(tmp_path):
    a = agent(tmp_path, medium(True))
    a.handle("u", text="ลูกป่วย มีไข้ ขาดอาหาร ต้องการอาหารและน้ำดื่ม")
    a.extract = critical
    out = a.handle("u", text="แม่หมดสติ")
    assert a.t["emergency_now"] in out.output_text and LINE_1669 in out.output_text
