"""Owner decision of 2026-12-05 (14:23), item 4: a message that arrives while Gemini is
down is kept (as raw messages already are, under the data policy) and assessed
automatically once the model works again: in the order sent, once per message, and with
a limited number of retries. Emergency channels are never held back."""
from datetime import timedelta

import pytest

from app.agent import MAX_REPLAY_ATTEMPTS, Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction, now_bkk
from app.store import Store
from kb_fixtures import APPROVED, kb_file


class Gemini:
    """Stand-in extractor: down until switched on; records what it was asked, in order."""

    def __init__(self):
        self.up, self.calls = False, []

    def __call__(self, text, *args):
        if not self.up:
            raise ConnectionError("Gemini down")
        self.calls.append(text)
        if "หมดสติ" in text:
            return Extraction(intents=["incident"], problem=text, problem_evidence=text,
                              risk_facts={"life_threat": True}, risk_fact_evidence={"life_threat": "แม่หมดสติ"})
        return Extraction(intents=["incident"], problem=text, problem_evidence=text)


@pytest.fixture
def setup(tmp_path):
    store = Store("sqlite:///:memory:")
    gemini = Gemini()
    a = Agent1(store, KnowledgeBase(str(kb_file(tmp_path, APPROVED))), extractor=gemini,
               generator=ResponseGenerator(use_llm=False))
    a.handle("u", postback="consent=yes")
    yield a, store, gemini
    store.close()


def later(minutes):
    return now_bkk() + timedelta(minutes=minutes)


def rows(store):
    with store.transaction() as c:
        return store._exec(c, "SELECT message_id, status, attempts FROM pending_turns ORDER BY created_at").fetchall()


def test_outage_keeps_the_message_and_still_gives_emergency_numbers(setup):
    a, store, gemini = setup
    out = a.handle("u", text="แม่หมดสติ น้ำท่วมบ้าน")
    assert "1669" in out.output_text and "1784" in out.output_text
    assert a.t["service_unavailable_queued"].split("\n")[0] in out.output_text
    assert [(r[1], r[2]) for r in rows(store)] == [("queued", 1)]


def test_queue_holds_no_message_text(setup):
    a, store, _ = setup
    a.handle("u", text="แม่หมดสติ")
    with store.transaction() as c:
        cols = [d[0] for d in store._exec(c, "SELECT * FROM pending_turns").description]
    assert "content" not in cols and "text" not in cols and "payload" not in cols


def test_recovered_messages_are_assessed_in_order_once_and_pushed(setup):
    a, store, gemini = setup
    a.handle("u", text="แม่หมดสติ น้ำท่วมบ้าน")
    a.handle("u", text="อยู่ชั้นสอง ต้องการเรือ")
    assert len(rows(store)) == 2
    gemini.up = True
    pushed = a.drain_due(now=later(30))
    assert gemini.calls == ["แม่หมดสติ น้ำท่วมบ้าน", "อยู่ชั้นสอง ต้องการเรือ"]
    assert [r[1] for r in rows(store)] == ["done", "done"]
    (user_ref, output), = pushed
    assert user_ref == "u" and output.pending_question == "location"
    assert "• สายด่วน" not in output.output_text
    case = store.load_case(output.case_id)
    assert case.priority.level.value == "critical"
    assert a.drain_due(now=later(60)) == [] and len(gemini.calls) == 2  # never twice


def test_new_message_after_recovery_goes_after_the_held_ones(setup):
    a, store, gemini = setup
    a.handle("u", text="แม่หมดสติ น้ำท่วมบ้าน")
    gemini.up = True
    out = a.handle("u", text="ตอนนี้อยู่ชั้นสอง")
    assert gemini.calls == ["แม่หมดสติ น้ำท่วมบ้าน", "ตอนนี้อยู่ชั้นสอง"]
    assert a.t["replayed_prefix"] in out.output_text and out.pending_question == "location"
    assert "• สายด่วน" not in out.output_text
    assert [r[1] for r in rows(store)] == ["done"]


def test_new_message_while_still_down_waits_behind_the_held_ones(setup):
    a, store, gemini = setup
    a.handle("u", text="แม่หมดสติ")
    out = a.handle("u", text="น้ำขึ้นเร็ว")
    assert "1669" in out.output_text
    assert [r[1] for r in rows(store)] == ["queued", "queued"]
    gemini.up = True
    a.drain_due(now=later(30))
    assert gemini.calls == ["แม่หมดสติ", "น้ำขึ้นเร็ว"]


def test_retry_waits_for_its_time(setup):
    a, store, gemini = setup
    a.handle("u", text="แม่หมดสติ")
    gemini.up = True
    assert a.drain_due(now=now_bkk()) == [] and gemini.calls == []  # backoff not reached yet


def test_retries_are_limited_and_the_user_is_told_once(setup):
    a, store, gemini = setup
    a.handle("u", text="แม่หมดสติ")
    notices = []
    for minutes in range(1, 200, 5):
        notices += a.drain_due(now=later(minutes))
    status, attempts = rows(store)[0][1:]
    assert status == "failed" and attempts == MAX_REPLAY_ATTEMPTS
    assert len(notices) == 1 and "1669" in notices[0][1].output_text
    gemini.up = True
    assert a.drain_due(now=later(500)) == [] and gemini.calls == []


def test_two_users_are_independent(setup):
    a, store, gemini = setup
    a.handle("v", postback="consent=yes")
    a.handle("u", text="แม่หมดสติ")
    a.handle("v", text="น้ำท่วมบ้าน")
    gemini.up = True
    pushed = dict(a.drain_due(now=later(30)))
    assert set(pushed) == {"u", "v"}


def test_background_job_pushes_recovered_answers_over_line(setup, monkeypatch):
    from app import main
    a, store, gemini = setup
    a.handle("u", text="แม่หมดสติ")
    gemini.up = True
    sent = []
    monkeypatch.setenv("LINE_CHANNEL_ACCESS_TOKEN", "t")
    monkeypatch.setattr(store, "line_id", lambda user_ref: "U" + user_ref)
    monkeypatch.setattr(main, "push_line", lambda line_id, output: sent.append((line_id, output.output_text)))
    main.drain_held(a, store, now=later(30))
    assert [s[0] for s in sent] == ["Uu"]
    assert a.t["replayed_prefix"] in sent[0][1]
