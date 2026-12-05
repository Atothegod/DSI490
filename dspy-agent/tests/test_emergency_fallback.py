"""Blocker #3 (approved 2026-12-05): when Gemini is down, times out or errors,
the bot still answers with the emergency channels, taken only from approved
configuration (never from the LLM)."""
import json
import threading

import dspy
import httpx
import pytest
from dspy.utils import DummyLM
from dspy.utils.exceptions import LMProviderError, LMTransportError
from fastapi.testclient import TestClient

from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction
from app.store import Store
from kb_fixtures import APPROVED, kb_file, row


class GeminiDown(Exception):
    pass


def failing_extractor(exc):
    def extract(*_args):
        raise exc
    return extract


def agent_with(tmp_path, rows, extractor):
    return Agent1(Store("sqlite:///:memory:"), KnowledgeBase(kb_file(tmp_path, rows)),
                  extractor=extractor, generator=ResponseGenerator(use_llm=False))


@pytest.mark.parametrize("exc", [GeminiDown("503"), TimeoutError("timed out"), RuntimeError("api error"),
                                 LMTransportError("connection reset"), LMProviderError("503 unavailable")])
def test_gemini_failure_still_gives_approved_emergency_numbers(tmp_path, exc):
    agent = agent_with(tmp_path, APPROVED, failing_extractor(exc))
    agent.handle("u1", postback="consent=yes")
    out = agent.handle("u1", text="แม่หมดสติ น้ำท่วมบ้าน")
    assert "1669" in out.output_text and "1784" in out.output_text
    assert set(out.kb_doc_ids) == {"e1669", "e1784"}


def test_fallback_mid_case_keeps_case_and_records_event(tmp_path):
    calls = {"n": 0}

    def flaky(text, *_args):
        calls["n"] += 1
        if calls["n"] > 1:
            raise TimeoutError
        return Extraction(intents=["incident"], problem=text, problem_evidence=text)
    agent = agent_with(tmp_path, APPROVED, flaky)
    agent.handle("u2", postback="consent=yes")
    first = agent.handle("u2", text="น้ำท่วมบ้าน")
    before = agent.store.load_case(first.case_id)
    out = agent.handle("u2", text="ติดอยู่ในบ้าน")
    after = agent.store.load_case(first.case_id)
    assert out.case_id == first.case_id and "1669" in out.output_text
    assert after.priority.rule_id == before.priority.rule_id  # nothing invented without the model
    assert agent.store.events(first.case_id, "extractor_unavailable")


def test_fallback_numbers_never_come_from_the_model(tmp_path):
    # Only approved configuration supplies numbers; an unapproved or unreviewed row is ignored.
    rows = [row("e1669", "1669"), row("fake", "1784", status="mock_unreviewed"),
            row("noreviewer", "1784", reviewer="")]
    agent = agent_with(tmp_path, rows, failing_extractor(GeminiDown()))
    agent.handle("u3", postback="consent=yes")
    out = agent.handle("u3", text="ช่วยด้วย")
    assert "1669" in out.output_text and "1784" not in out.output_text
    assert out.kb_doc_ids == ["e1669"]


def test_fallback_without_any_approved_contact_does_not_invent_numbers(tmp_path):
    agent = agent_with(tmp_path, [], failing_extractor(GeminiDown()))
    agent.handle("u4", postback="consent=yes")
    out = agent.handle("u4", text="ช่วยด้วย")
    assert out.output_text and not any(n in out.output_text for n in ("1669", "1784", "191", "199"))


def test_webhook_unexpected_error_replies_with_emergency_channels(tmp_path, monkeypatch):
    import base64, hashlib, hmac
    from app.main import app
    for k, v in {"APP_ENV": "development", "LINE_CHANNEL_SECRET": "secret",
                 "LINE_CHANNEL_ACCESS_TOKEN": "t", "LINE_USER_HMAC_SECRET": "salt"}.items():
        monkeypatch.setenv(k, v)
    agent = agent_with(tmp_path, APPROVED, failing_extractor(GeminiDown()))
    monkeypatch.setattr(agent, "handle", lambda *a, **k: (_ for _ in ()).throw(KeyError("bug")))
    from app.main import UserQueues
    for k, v in dict(store=agent.store, agent=agent, lock=threading.Lock(), model="test",
                     line_queue=UserQueues(inline=True)).items():
        monkeypatch.setattr(app.state, k, v, raising=False)
    sent = []
    monkeypatch.setattr(httpx, "post", lambda url, **kw: sent.append(kw["json"]) or
                        httpx.Response(200, request=httpx.Request("POST", url)))
    body = json.dumps({"events": [{"type": "message", "webhookEventId": "ev1", "replyToken": "r",
                                   "source": {"type": "user", "userId": "U1"}, "message": {"type": "text", "id": "m1", "text": "x"}}]}).encode()
    sig = base64.b64encode(hmac.new(b"secret", body, hashlib.sha256).digest()).decode()
    r = TestClient(app).post("/line/webhook", content=body, headers={"x-line-signature": sig})
    assert r.status_code == 200
    assert "1669" in json.dumps(sent, ensure_ascii=False)


class TransportDownLM(DummyLM):
    """A real DSPy LM whose every request fails at the transport layer."""

    def __init__(self):
        super().__init__([{}])
        self.num_retries = 0  # production uses num_retries=0 (main.configure_dspy)

    def _format_answer_fields(self, _fields):
        raise LMTransportError("connection reset by peer")


def test_real_extractor_transport_error_gives_emergency_numbers(tmp_path):
    from app.extraction import Extractor
    agent = agent_with(tmp_path, APPROVED, Extractor())
    agent.handle("u5", postback="consent=yes")
    with dspy.context(lm=TransportDownLM()):
        out = agent.handle("u5", text="น้ำท่วมถึงหลังคา มีคนหมดสติ")
    assert "1669" in out.output_text and "1784" in out.output_text
    assert set(out.kb_doc_ids) == {"e1669", "e1784"}
