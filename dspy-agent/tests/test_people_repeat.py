"""Owner bug 2026-12-05 17:57: "มีผู้สูงอายุเพิ่มอีก 1 คน" sent twice was counted twice
(3 -> 4 -> 5). The bot now asks whether it is the same person or another one."""
import pytest

from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction, MessageIntent
from app.store import Store


def extract(text, *args):
    return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text, context_complete=True)


@pytest.fixture
def a():
    a = Agent1(Store("sqlite:///:memory:"), KnowledgeBase(), extractor=extract, generator=ResponseGenerator(use_llm=False))
    a.handle("u", postback="consent=yes")
    out = a.handle("u", text="น้ำท่วมบ้าน มีผู้ใหญ่ 2 คน ต้องการอาหาร")
    first = a.handle("u", text="มีผู้สูงอายุเพิ่มอีก 1 คน")
    assert a.store.load_case(out.case_id).incident.affected_people.elderly == 1
    a.case_id = out.case_id
    return a


def people(a):
    p = a.store.load_case(a.case_id).incident.affected_people
    return p.other, p.elderly


def test_the_same_addition_again_is_not_counted_and_the_bot_asks(a):
    out = a.handle("u", text="มีผู้สูงอายุเพิ่มอีก 1 คน")
    assert people(a) == (2, 1)
    assert out.pending_question == "affected_people_confirmation"
    assert a.t["people_repeat"].split("“")[0] in out.output_text
    assert {q.label for q in out.quick_replies} == {a.labels["people_same"], a.labels["people_another"]}


@pytest.mark.parametrize("answer,expected", [("คนเดิมค่ะ", (2, 1)), ("อีกคนค่ะ", (2, 2))])
def test_the_answer_decides(a, answer, expected):
    a.handle("u", text="มีผู้สูงอายุเพิ่มอีก 1 คน")
    out = a.handle("u", text=answer)
    assert people(a) == expected
    assert out.pending_question != "affected_people_confirmation"


@pytest.mark.parametrize("button,expected", [("no", (2, 1)), ("yes", (2, 2))])
def test_the_buttons_decide(a, button, expected):
    out = a.handle("u", text="มีผู้สูงอายุเพิ่มอีก 1 คน")
    data = next(q.data for q in out.quick_replies if q.data.startswith(f"people_confirm={button}:"))
    a.handle("u", postback=data)
    assert people(a) == expected


def test_a_different_addition_is_still_added(a):
    a.handle("u", text="มีเด็กเพิ่มอีก 1 คน")
    p = a.store.load_case(a.case_id).incident.affected_people
    assert (p.other, p.elderly, p.children) == (2, 1, 1)
