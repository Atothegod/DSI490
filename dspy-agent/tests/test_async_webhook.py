"""Blocker #4 (approved 2026-12-05): the LINE webhook acknowledges within 2 s,
keeps every accepted event in a durable inbox, never runs a turn twice, keeps
each user's events in order, and recovers events after a worker or process crash."""
import base64
import hashlib
import hmac
import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction
from app.store import Store


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


@pytest.fixture
def line(monkeypatch):
    for k, v in {"APP_ENV": "development", "LINE_CHANNEL_SECRET": "secret",
                 "LINE_CHANNEL_ACCESS_TOKEN": "t", "LINE_USER_HMAC_SECRET": "salt"}.items():
        monkeypatch.setenv(k, v)
    store = Store("sqlite:///:memory:")
    agent = Agent1(store, KnowledgeBase(), extractor=lambda *a: Extraction(), generator=ResponseGenerator(use_llm=False))
    queues = []

    def use_queue(**kw):
        q = main.UserQueues(**kw)
        queues.append(q)
        main.app.state.line_queue = q
        return q
    for k, v in dict(store=store, agent=agent, model="test").items():
        monkeypatch.setattr(main.app.state, k, v, raising=False)
    use_queue(inline=True)
    sent, replies = [], {"status": 200}

    def post(url, **kw):
        if url.endswith("/reply") and replies["status"] != 200:
            return httpx.Response(replies["status"], request=httpx.Request("POST", url))
        if replies.get("raise"):
            raise httpx.ConnectError("down")
        sent.append((url.rsplit("/", 1)[-1], kw["json"]))
        return httpx.Response(200, request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx, "post", post)
    yield TestClient(main.app), store, agent, sent, replies, use_queue
    for q in queues:
        q.shutdown()
    store.close()


def event(eid, user="Ua", text="สวัสดี", token="r"):
    return {"type": "message", "webhookEventId": eid, "replyToken": token,
            "source": {"type": "user", "userId": user}, "message": {"type": "text", "id": eid, "text": text}}


def deliver(client, *events):
    body = json.dumps({"events": list(events)}).encode()
    sig = base64.b64encode(hmac.new(b"secret", body, hashlib.sha256).digest()).decode()
    return client.post("/line/webhook", content=body, headers={"x-line-signature": sig})


def inbox(store, eid):
    with store.transaction() as c:
        row = store._exec(c, "SELECT status, attempts, payload FROM webhook_inbox WHERE event_id=?", (eid,)).fetchone()
    return row


def test_ack_is_fast_and_the_event_is_stored_before_processing(line, monkeypatch):
    client, store, agent, sent, _, use_queue = line
    use_queue(workers=2)
    gate = threading.Event()
    original = agent.handle
    monkeypatch.setattr(agent, "handle", lambda *a, **k: gate.wait(5) and original(*a, **k))
    start = time.monotonic()
    assert deliver(client, event("e1")).status_code == 200
    assert time.monotonic() - start < 2
    assert inbox(store, "e1")[0] in {"queued", "processing"} and not sent
    gate.set()
    assert wait_for(lambda: len(sent) == 1)
    assert wait_for(lambda: inbox(store, "e1")[0] == "done")
    assert inbox(store, "e1")[2] is None  # message text is not kept after delivery


def test_duplicate_delivery_runs_the_turn_once(line, monkeypatch):
    client, store, agent, sent, _, _ = line
    calls = []
    original = agent.handle
    monkeypatch.setattr(agent, "handle", lambda *a, **k: calls.append(1) or original(*a, **k))
    for _ in range(3):
        assert deliver(client, event("dup")).status_code == 200
    assert len(calls) == 1 and len(sent) == 1


def test_duplicate_while_in_flight_runs_once(line, monkeypatch):
    client, store, agent, sent, _, use_queue = line
    use_queue(workers=4)
    gate, calls = threading.Event(), []
    original = agent.handle
    monkeypatch.setattr(agent, "handle", lambda *a, **k: calls.append(1) or (gate.wait(5) and original(*a, **k)))
    deliver(client, event("fly"))
    deliver(client, event("fly"))
    gate.set()
    assert wait_for(lambda: inbox(store, "fly")[0] == "done")
    time.sleep(0.2)
    assert len(calls) == 1 and len(sent) == 1


def test_worker_crash_is_recovered_without_a_second_turn(line, monkeypatch):
    client, store, agent, sent, _, _ = line
    calls, boom = [], {"left": 1}
    original = agent.handle
    monkeypatch.setattr(agent, "handle", lambda *a, **k: calls.append(1) or original(*a, **k))
    real_record = store.record_receipt

    def crash_once(eid, response):
        real_record(eid, response)
        if boom["left"] and not response["delivered"]:
            boom["left"] -= 1
            raise RuntimeError("worker died")
    monkeypatch.setattr(store, "record_receipt", crash_once)
    assert deliver(client, event("crash")).status_code == 200
    assert inbox(store, "crash")[0] == "queued" and not sent
    main.recover_inbox(stale_after_seconds=0)
    assert inbox(store, "crash")[0] == "done"
    assert len(calls) == 1 and len(sent) == 1


def test_restart_recovers_queued_and_processing_events_with_push(line):
    client, store, agent, sent, replies, _ = line
    for eid, status in (("q1", "queued"), ("p1", "processing")):
        payload = {"user_id": "u_" + eid, "line_user_id": "U" + eid, "kind": "text", "reply_token": "old",
                   "event_id": eid, "text": "สวัสดี", "location": None, "postback": None}
        assert store.inbox_add(eid, payload["user_id"], payload)
        if status == "processing":
            store.inbox_claim(eid)
    replies["status"] = 400  # reply tokens have expired after the restart
    main.recover_inbox(stale_after_seconds=0)
    assert [inbox(store, e)[0] for e in ("q1", "p1")] == ["done", "done"]
    assert sorted(kind for kind, _ in sent) == ["push", "push"]
    assert {body["to"] for _, body in sent} == {"Uq1", "Up1"}


def test_expired_reply_token_falls_back_to_push(line):
    client, store, agent, sent, replies, _ = line
    replies["status"] = 400
    assert deliver(client, event("late", user="Ulate")).status_code == 200
    assert [kind for kind, _ in sent] == ["push"] and sent[0][1]["to"] == "Ulate"


def test_undeliverable_event_stops_after_max_attempts(line):
    client, store, agent, sent, replies, _ = line
    replies["raise"] = True
    deliver(client, event("lost"))
    for _ in range(main.MAX_INBOX_ATTEMPTS + 1):
        main.recover_inbox(stale_after_seconds=0)
    status, attempts, payload = inbox(store, "lost")
    assert status == "failed" and attempts == main.MAX_INBOX_ATTEMPTS and payload is None


def test_same_user_in_order_other_users_in_parallel(line, monkeypatch):
    client, store, agent, sent, _, use_queue = line
    use_queue(workers=3)
    order, gate = [], threading.Event()

    def handle(user, **kw):
        if kw.get("text") == "a1":
            gate.wait(5)
        order.append((user, kw.get("text")))
        return main.TurnOutput(output_text="ok")
    monkeypatch.setattr(agent, "handle", handle)
    deliver(client, event("a1", user="UA", text="a1"))
    deliver(client, event("a2", user="UA", text="a2"))
    deliver(client, event("b1", user="UB", text="b1"))
    assert wait_for(lambda: any(t == "b1" for _, t in order))  # B is not blocked by A
    assert not any(t == "a2" for _, t in order)  # A's second event waits for its first
    gate.set()
    assert wait_for(lambda: len(order) == 3)
    assert [t for _, t in order if t.startswith("a")] == ["a1", "a2"]


def test_reminders_take_the_user_lock(line):
    _, store, agent, _, _, _ = line
    from datetime import timedelta
    from app.schemas import now_bkk
    agent.handle("u_r", postback="consent=yes")
    case = agent._open_case(store.user("u_r"))
    case.last_user_at = now_bkk() - timedelta(days=2)
    store.save_case(case)
    held = []
    from contextlib import contextmanager

    @contextmanager
    def hold(user_ref):
        held.append(user_ref)
        yield
    due = agent.due_reminders(hold=hold)
    assert held == ["u_r"] and [d[0] for d in due] == ["u_r"]


def test_line_api_base_can_point_at_a_mock_for_verification(line, monkeypatch):
    # Phase 3 runs the production image against a local LINE mock, never the real API.
    client, _, _, _, _, _ = line
    urls = []

    def post(url, **kw):
        urls.append(url)
        return httpx.Response(200, request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setenv("LINE_API_BASE", "http://line-mock:8080/v2/bot/message/")
    deliver(client, event("mock1"))
    assert urls == ["http://line-mock:8080/v2/bot/message/reply"]
    monkeypatch.delenv("LINE_API_BASE")
    deliver(client, event("mock2"))
    assert urls[-1] == "https://api.line.me/v2/bot/message/reply"
