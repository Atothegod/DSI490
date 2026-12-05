"""Owner, HTML chat 2026-12-06 01:59: after confirming the elderly grandfather, the bot was
asking for the pin and "มีคนอีกหนึ่งคน" was ignored. One more person with no group named is
recorded only after the user says which group, then the earlier question resumes."""
import pytest

from app.agent import Agent1
from app.extraction import added_people_unknown
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction, MessageIntent
from app.store import Store
from kb_fixtures import APPROVED, kb_file


@pytest.mark.parametrize("text,n", [("มีคนอีกหนึ่งคน", 1), ("มีคนอีก 1 คน", 1), ("มีคนเพิ่มอีก 2 คน", 2),
                                    ("เพิ่มอีกหนึ่งคนค่ะ", 1), ("มีอีกคนนึง", 1), ("มีคนอยู่ด้วยอีกสองคน", 2)])
def test_one_more_person_is_read(text, n):
    assert added_people_unknown(text) == n


@pytest.mark.parametrize("text", ["มีผู้ใหญ่อีก 1 คน", "ถ้ามีคนอีกหนึ่งคน", "มีคนอีกหนึ่งคนไหม", "น้ำท่วมอีกหนึ่งบ้าน"])
def test_other_messages_are_not(text):
    assert added_people_unknown(text) is None


def model(text, *args):
    return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                      risk_facts={"needs_evacuation": True}, risk_fact_evidence={"needs_evacuation": "ขอเรืออพยพ"},
                      help_status="known", help_evidence="ขอเรืออพยพ", context_complete=True)


def started(tmp_path):
    a = Agent1(Store("sqlite:///:memory:"), KnowledgeBase(str(kb_file(tmp_path, APPROVED))),
               extractor=model, generator=ResponseGenerator(use_llm=False))
    a.handle("u", postback="consent=yes")
    a.handle("u", text="น้ำท่วมบ้าน ตาติดเตียง 1 คน ขอเรืออพยพ")
    out = a.handle("u", text="ใช่")
    assert out.pending_question == "location"
    return a, out


def test_one_more_person_asks_which_group_then_adds_and_resumes(tmp_path):
    a, _ = started(tmp_path)
    out = a.handle("u", text="มีคนอีกหนึ่งคน")
    assert out.pending_question == "people_group"
    labels = [q.label for q in out.quick_replies]
    assert {"ผู้ใหญ่", "เด็ก", "ผู้สูงอายุ"} <= set(labels)
    button = next(q.data for q in out.quick_replies if q.label == "ผู้ใหญ่")
    out = a.handle("u", postback=button)
    people = a.store.load_case(out.case_id).incident.affected_people
    assert (people.elderly, people.other) == (1, 1)
    assert "รวม 2 คน" in out.output_text and out.pending_question == "location"


def test_typing_the_group_works_too(tmp_path):
    a, _ = started(tmp_path)
    a.handle("u", text="มีคนอีกหนึ่งคน")
    out = a.handle("u", text="เด็กค่ะ")
    people = a.store.load_case(out.case_id).incident.affected_people
    assert (people.elderly, people.children) == (1, 1)


# Owner, HTML chat 2026-12-06 02:11: "มีอีกคนนึงด้วย" and "มีอีกคน" while the bot was still
# asking "มีผู้สูงอายุ 1 คน ใช่ไหมคะ? มีใครเพิ่มเติมไหมคะ?" got the same question again.
def at_confirmation(tmp_path):
    a = Agent1(Store("sqlite:///:memory:"), KnowledgeBase(str(kb_file(tmp_path, APPROVED))),
               extractor=model, generator=ResponseGenerator(use_llm=False))
    a.handle("u", postback="consent=yes")
    out = a.handle("u", text="น้ำท่วมบ้าน มีตาติดเตียง 1 คน ขอเรืออพยพ")
    assert out.pending_question == "affected_people_confirmation"
    return a


@pytest.mark.parametrize("text", ["มีอีกคนนึงด้วย", "มีอีกคน", "มีอีกคนนึงค่ะ", "มีคนอีกหนึ่งคนด้วยค่ะ"])
def test_one_more_person_while_confirming_keeps_the_elderly_and_asks_the_group(tmp_path, text):
    a = at_confirmation(tmp_path)
    out = a.handle("u", text=text)
    assert out.pending_question == "people_group"
    assert "ใช่ไหมคะ" not in out.output_text  # not the same confirmation again
    button = next(q.data for q in out.quick_replies if q.label == "ผู้ใหญ่")
    out = a.handle("u", postback=button)
    people = a.store.load_case(out.case_id).incident.affected_people
    assert (people.elderly, people.other) == (1, 1)
    assert "รวม 2 คน" in out.output_text
    assert out.pending_question != "affected_people_confirmation"


def test_another_person_answer_to_same_or_another_is_unchanged(tmp_path):
    """"อีกคนค่ะ" answers "same person or another?"; it has no มี, so it is not an addition."""
    assert added_people_unknown("อีกคนค่ะ") is None


def test_an_adult_is_named_as_an_adult_in_every_reply(tmp_path):
    """Owner 02:13 "มันควรแยกได้ว่าเป็นกลุ่มไหน": the bot said "เพิ่มผู้ประสบภัยอื่น 1 คน"
    after the user chose ผู้ใหญ่. Every reply names the group the user chose."""
    from app.case import people_text
    a = at_confirmation(tmp_path)
    out = a.handle("u", text="มีอีกคน")
    out = a.handle("u", postback=next(q.data for q in out.quick_replies if q.label == "ผู้ใหญ่"))
    assert "ผู้ใหญ่ 1 คน" in out.output_text and "ผู้ประสบภัยอื่น" not in out.output_text
    case = a.store.load_case(out.case_id)
    assert case.incident.affected_people.other == 1  # stored as before
    assert people_text(case) == "ผู้สูงอายุ 1 คน, ผู้ใหญ่ 1 คน"
