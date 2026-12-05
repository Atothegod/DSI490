"""Owner, HTML chat 2026-12-06 02:02-02:03 (real Gemini):
1. Answering the help question with "เรือช่วยอพยพ" got the same question again in other words
   ("ต้องการให้ทางเราประสานงานช่วยเหลือเรื่องอะไรคะ"), from the model's context question.
2. "รวมม 2 คน" (a typo of "รวม") while confirming "ผู้สูงอายุ 1 คน" got the same question
   again; the total should keep the elderly grandfather and add one more person."""
import pytest

from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction, MessageIntent
from app.store import Store
from kb_fixtures import APPROVED, kb_file


def make(tmp_path, extractor):
    a = Agent1(Store("sqlite:///:memory:"), KnowledgeBase(str(kb_file(tmp_path, APPROVED))),
               extractor=extractor, generator=ResponseGenerator(use_llm=False))
    a.handle("u", postback="consent=yes")
    return a


def asks_help_again(text, *args):
    boat = "เรือ" in text
    return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                      help_status="known" if boat else "missing", help_evidence=text if boat else None,
                      context_complete=False, context_missing=["ความช่วยเหลือ"],
                      context_question="ต้องการให้ทางเราประสานงานช่วยเหลือเรื่องอะไรคะ")


@pytest.mark.parametrize("question", ["ต้องการให้ทางเราประสานงานช่วยเหลือเรื่องอะไรคะ",
                                      "อยากให้เจ้าหน้าที่ช่วยเหลือด้านไหนคะ?"])
def test_a_known_help_answer_is_not_asked_again(tmp_path, question):
    def extractor(text, *args):
        ex = asks_help_again(text)
        ex.context_question = question
        return ex
    a = make(tmp_path, extractor)
    out = a.handle("u", text="น้ำท่วมบ้าน มีตาติดเตียง 1 คน")
    assert out.pending_question == "requested_help"
    out = a.handle("u", text="เรือช่วยอพยพ")
    assert question not in out.output_text
    assert out.pending_question != "requested_help"
    case = a.store.load_case(out.case_id)
    assert case.context_question != question and "อพยพ" in case.help_evidence


def plain(text, *args):
    return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                      help_status="known", help_evidence="ขอเรือ", context_complete=True)


@pytest.mark.parametrize("answer", ["รวม 2 คน", "รวมม 2 คน", "ทั้งหมด 2 คนค่ะ"])
def test_a_total_while_confirming_keeps_the_proposed_people(tmp_path, answer):
    a = make(tmp_path, plain)
    out = a.handle("u", text="น้ำท่วมบ้าน มีตาติดเตียง 1 คน ขอเรือ")
    assert out.pending_question == "affected_people_confirmation"
    out = a.handle("u", text=answer)
    people = a.store.load_case(out.case_id).incident.affected_people
    assert people.elderly == 1 and sum(v or 0 for v in people.model_dump().values()) == 2
    assert out.pending_question != "affected_people_confirmation"
