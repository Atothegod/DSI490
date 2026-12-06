import os
from uuid import uuid4

import pytest

from test_risk_not_swallowed import APP, Model, agent, send

from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import CaseStatus
from app.store import Store


def two_questions(a):
    first_out, first = send(a, "ยายอาจจะหมดสติ")
    send(a, postback="new_case")
    second_out, second = send(a, "ไม่แน่ใจว่าลูกถูกน้ำพัดหายไปหรือเปล่า")
    assert first.case_id != second.case_id
    assert first_out.pending_question == "assessment:life_threat"
    assert second_out.pending_question == "assessment:missing_in_danger"
    return first_out, first, second_out, second


@pytest.mark.parametrize("answer", ["ใช่", "ไม่"])
def test_ambiguous_answer_leaves_both_cases_untouched(answer):
    a = agent()
    first_out, first, _, second = two_questions(a)
    out, _ = send(a, answer)
    assert "หมายถึงเคสไหน" in out.output_text
    assert {button.label for button in out.quick_replies} == {first.case_id, second.case_id}
    for case in (first, second):
        assert a.store.load_case(case.case_id) == case
        assert not a.store.events(case.case_id, "risk_confirmation_resolved")
    review, _ = send(a, postback=out.quick_replies[0].data)
    assert first.case_id in review.output_text and "ยายอาจจะหมดสติ" in review.output_text
    assert review.quick_replies == first_out.quick_replies
    assert a.store.user("u")["current_case_id"] == second.case_id


@pytest.mark.parametrize("via", ["button", "text"])
def test_explicit_answer_targets_other_case_without_switching(via):
    a = agent()
    first_out, first, _, second = two_questions(a)
    if via == "button":
        out, resolved = send(a, postback=first_out.quick_replies[0].data)
    else:
        out, resolved = send(a, f"ใช่ค่ะ เคส {first.case_id}")
    assert resolved.case_id == first.case_id and resolved.priority.rule_id == "C1"
    assert "1669" in out.output_text
    assert a.store.user("u")["current_case_id"] == second.case_id
    assert a.store.load_case(second.case_id) == second


@pytest.mark.parametrize("invalid", ["revision", "question", "closed", "foreign", "consumed"])
def test_invalid_confirmation_button_does_not_update_facts(invalid):
    a = agent()
    out, case = send(a, "ยายอาจจะหมดสติ")
    button = out.quick_replies[0].data
    user_ref = "u"
    if invalid == "revision":
        case.touch(changed=True)
    elif invalid == "question":
        case.risk_confirmation.question_id = uuid4().hex
    elif invalid == "closed":
        case.case_status = CaseStatus.INACTIVE
    elif invalid == "foreign":
        user_ref = "other"
        a.handle(user_ref, postback="consent=yes")
    else:
        send(a, postback=button)
        case = a.store.load_case(case.case_id)
    a.store.save_case(case)
    events = a.store.events(case.case_id, "risk_confirmation_resolved")
    result = a.handle(user_ref, postback=button)
    assert a.t["stale_button"] in result.output_text
    assert a.store.load_case(case.case_id) == case
    assert a.store.events(case.case_id, "risk_confirmation_resolved") == events


def test_denial_does_not_downgrade_existing_critical_for_another_person():
    a = agent()
    _, critical = send(a, "แม่หมดสติ")
    send(a, postback="new_case")
    out, suspected = send(a, "ยายอาจจะหมดสติ")
    _, resolved = send(a, postback=out.quick_replies[1].data)
    assert resolved.case_id == suspected.case_id and resolved.priority_facts.life_threat is False
    assert a.store.load_case(critical.case_id).priority.rule_id == "C1"
    assert a.store.load_case(critical.case_id).risk_fact_evidence["life_threat"] == critical.risk_fact_evidence["life_threat"]


def test_denial_preserves_an_established_fact_in_same_case():
    a = agent()
    out, case = send(a, "ยายอาจจะหมดสติ")
    # Simulate an established risk in the draft while a question is still outstanding.
    case.priority_facts.life_threat = True
    case.risk_fact_evidence["life_threat"] = "แม่หมดสติ"
    a._refresh_priority(case)
    a.store.save_case(case)
    _, resolved = send(a, postback=out.quick_replies[1].data)
    assert resolved.priority.rule_id == "C1"
    assert resolved.risk_fact_evidence["life_threat"] == "แม่หมดสติ"
    assert not a.store.events(case.case_id, "risk_confirmation_resolved")[0]["fact_updated"]


def test_ambiguous_yes_does_not_confirm_a_competing_downgrade():
    a = agent()
    _, suspected = send(a, "ยายอาจจะหมดสติ")
    send(a, postback="new_case")
    _, critical = send(a, "แม่หมดสติ")
    critical.pending_question = "downgrade_confirm"
    critical.pending_downgrade = {"life_threat": "แม่ฟื้นแล้ว"}
    a.store.save_case(critical)
    out, _ = send(a, "ใช่")
    assert "หมายถึงเคสไหน" in out.output_text
    assert a.store.load_case(critical.case_id).priority.rule_id == "C1"
    assert a.store.load_case(suspected.case_id).priority_facts.life_threat is None


def test_expired_case_review_cannot_reissue_confirmation_buttons():
    a = agent()
    _, first, _, _ = two_questions(a)
    out, _ = send(a, "ใช่")
    review = out.quick_replies[0].data
    first.touch(changed=True)
    a.store.save_case(first)
    result, _ = send(a, postback=review)
    assert a.t["stale_button"] in result.output_text and not result.quick_replies


def test_multiple_houses_preserve_original_message_and_selected_clause():
    a = agent()
    text = "บ้านแม่ยายอาจจะหมดสติ บ้านพ่อน้ำท่วมถึงเอว"
    choices, _ = send(a, text)
    assert "1669" in choices.output_text
    out, case = send(a, postback=choices.quick_replies[0].data)
    assert a.store.raw(case.risk_confirmation.source_message_id) == text
    assert "ยายอาจจะหมดสติ" in case.risk_confirmation.clause
    assert "บ้านพ่อ" not in case.risk_confirmation.clause
    assert "1669" not in out.output_text


def test_legacy_pending_question_requires_source_to_be_reported_again():
    a = agent()
    _, case = send(a, "ยายอาจจะหมดสติ")
    case.risk_confirmation = None
    a.store.save_case(case)
    out, _ = send(a, "ใช่")
    assert "แจ้งคนกับอาการอีกครั้ง" in out.output_text
    assert a.store.load_case(case.case_id).priority_facts.life_threat is None
    out, case = send(a, "ยายอาจจะหมดสติ")
    assert case.risk_confirmation and out.quick_replies


@pytest.mark.parametrize("backend", ["sqlite", "postgresql"])
def test_confirmation_survives_store_reopen(tmp_path, backend):
    url = f"sqlite:///{tmp_path / 'risk.sqlite3'}" if backend == "sqlite" else os.getenv("HANDOFF_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("isolated PostgreSQL test database not configured")
    user_ref = uuid4().hex
    statement = "ยายอาจจะหมดสติ"
    for stage in ("ask", "answer", "verify"):
        store = Store(url)
        try:
            a = Agent1(store, KnowledgeBase(APP / "knowledge_th.csv"), extractor=Model(),
                       generator=ResponseGenerator(use_llm=False))
            if stage == "ask":
                a.handle(user_ref, postback="consent=yes")
                out = a.handle(user_ref, text=statement)
                assert "1669" in out.output_text and "1784" in out.output_text
                case_id, button = out.case_id, out.quick_replies[0].data
            elif stage == "answer":
                pending = store.load_case(case_id).risk_confirmation
                assert store.raw(pending.source_message_id) == statement
                a.handle(user_ref, postback=button)
            else:
                case = store.load_case(case_id)
                assert case.priority.rule_id == "C1" and case.risk_confirmation is None
                assert statement in case.risk_fact_evidence["life_threat"]
                event, = store.events(case_id, "risk_confirmation_resolved")
                assert event["question_id"] == pending.question_id
                assert store.raw(event["source_message_id"]) == statement
                assert store.raw(event["response_message_id"]) == button
                assert event["answer"] == "ใช่"
        finally:
            store.close()
