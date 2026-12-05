"""Owner bug 2026-12-05 18:01: "ควรเตรียมอะไรใส่กระเป๋าฉุกเฉิน น้ำยังไม่เข้าบ้าน" opened a
case and asked for details, although the KB has the emergency-bag document. A preparation
question with no incident is answered from the KB without a case."""
from pathlib import Path

import pytest

from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import Composed
from app.schemas import Extraction, MessageIntent
from app.store import Store

KB = Path(__file__).resolve().parents[1] / "app/knowledge_th.csv"
TEXT = "ควรเตรียมอะไรใส่กระเป๋าฉุกเฉิน น้ำยังไม่เข้าบ้าน"


def cite_first(text, *, docs, **kwargs):
    """Stand-in for the reply model: answers from the first document it is given."""
    return Composed(docs[0].text, [docs[0].kb_doc_id], False) if docs else Composed("", [], False)


def agent(extractor):
    a = Agent1(Store("sqlite:///:memory:"), KnowledgeBase(str(KB), allow_unreviewed=True),
               extractor=extractor, generator=cite_first)
    a.handle("u", postback="consent=yes")
    return a


def question_only(text, *args):
    return Extraction(intents=[MessageIntent.QUESTION], question=text)


def question_with_status(text, *args):
    # What a model may also return: the "not flooded yet" clause as the problem.
    return Extraction(intents=[MessageIntent.QUESTION], question=text,
                      problem="น้ำยังไม่เข้าบ้าน", problem_evidence="น้ำยังไม่เข้าบ้าน")


@pytest.mark.parametrize("extractor", [question_only, question_with_status])
def test_preparation_question_is_answered_without_a_case(extractor):
    a = agent(extractor)
    out = a.handle("u", text=TEXT)
    assert out.case_id is None
    assert "safety_emergency_bag" in out.kb_doc_ids


def test_a_question_inside_a_real_report_still_opens_a_case():
    def report(text, *args):
        return Extraction(intents=[MessageIntent.INCIDENT, MessageIntent.QUESTION], question=text,
                          problem="น้ำท่วมบ้าน ยายติดอยู่", problem_evidence="น้ำท่วมบ้าน ยายติดอยู่")
    out = agent(report).handle("u", text="น้ำท่วมบ้าน ยายติดอยู่ ควรทำยังไง")
    assert out.case_id is not None
