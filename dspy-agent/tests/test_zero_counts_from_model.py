"""Owner's live run 2026-12-06 02:19-02:21 (09 multi-person, twice): Gemini answered
"น้ำท่วมบ้าน มีผู้ใหญ่ 2 คน เด็ก 1 คน ตาติดเตียง 1 คน ขอเรืออพยพ" with
"elderly": 0 and "pregnant_women": 0 for groups not mentioned. A zero count is invalid,
so the whole answer failed to parse (AdapterParseError) and the message went to the
outage path. A zero from the model now means "not reported" (null); AffectedPeople
itself still rejects 0 (tests/test_rules.py)."""
import json

import dspy
import pytest
from pydantic import ValidationError

from app.extraction import ExtractIncident
from app.schemas import AffectedPeople, Extraction

RAW_09 = {  # the shape of the answer captured with one real call, 2026-12-06
    "intents": ["incident"], "problem": "น้ำท่วมบ้าน มีผู้ใหญ่ 2 คน เด็ก 1 คน ตาติดเตียง 1 คน ขอเรืออพยพ",
    "problem_evidence": "น้ำท่วมบ้าน มีผู้ใหญ่ 2 คน เด็ก 1 คน ตาติดเตียง 1 คน ขอเรืออพยพ",
    "affected_people": {"children": 1, "elderly": 0, "disabled": 1, "pregnant_women": 0, "other": 2},
    "affected_people_evidence": {}, "count_unclear": False, "context_complete": True,
    "context_missing": [], "context_question": None, "correction_acknowledgement": None,
    "help_status": "known", "help_evidence": "ขอเรืออพยพ", "question": None,
}


def test_zero_from_the_model_is_not_reported():
    ex = Extraction.model_validate(RAW_09)
    people = ex.affected_people
    assert (people.children, people.elderly, people.pregnant_women, people.other) == (1, None, None, 2)


def test_the_json_adapter_parses_the_captured_answer():
    out = dspy.JSONAdapter().parse(ExtractIncident, json.dumps({"result": RAW_09}, ensure_ascii=False))
    ex = Extraction.model_validate(out["result"])
    assert ex.affected_people.elderly is None and ex.affected_people.children == 1


def test_zero_evidence_is_dropped_with_the_zero():
    ex = Extraction.model_validate({**RAW_09, "affected_people_evidence": {"elderly": "ไม่มี", "children": "เด็ก 1 คน"}})
    assert ex.affected_people_evidence == {"children": "เด็ก 1 คน"}


@pytest.mark.parametrize("value", [-1, 1.5, True, "abc"])
def test_other_bad_counts_still_fail(value):
    with pytest.raises(ValidationError):
        Extraction.model_validate({**RAW_09, "affected_people": {"children": value}})


def test_affected_people_itself_is_unchanged():
    with pytest.raises(ValidationError):
        AffectedPeople(children=0)


def test_the_09_message_opens_a_case_and_asks_next(tmp_path):
    from app.agent import Agent1
    from app.knowledge import KnowledgeBase
    from app.response import ResponseGenerator
    from app.store import Store
    from kb_fixtures import APPROVED, kb_file
    a = Agent1(Store("sqlite:///:memory:"), KnowledgeBase(str(kb_file(tmp_path, APPROVED))),
               extractor=lambda *args: Extraction.model_validate(RAW_09), generator=ResponseGenerator(use_llm=False))
    a.handle("u", postback="consent=yes")
    out = a.handle("u", text=RAW_09["problem"])
    case = a.store.load_case(out.case_id)
    assert case is not None and out.pending_question == "affected_people_confirmation"
    proposed = case.pending_people_confirmation
    assert (proposed.other, proposed.children, proposed.elderly, proposed.disabled) == (2, 1, 1, None)
