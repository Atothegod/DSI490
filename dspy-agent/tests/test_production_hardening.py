"""Highs #7-#11 from the Phase 1 audit (approved 2026-12-05): production is the
default, /dev/* and the API docs are closed in production, the compose file keeps
the database private, the container is not root, and dependencies are pinned."""
import re
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction
from app.store import Store

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "dspy-agent"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("AGENT_ADMIN_TOKEN", "admin")
    store = Store("sqlite:///:memory:")
    agent = Agent1(store, KnowledgeBase(), extractor=lambda *a: Extraction(), generator=ResponseGenerator(use_llm=False))
    for k, v in dict(store=store, agent=agent, lock=threading.Lock(), model="test", local_inspector_token=None).items():
        monkeypatch.setattr(main.app.state, k, v, raising=False)
    yield TestClient(main.app, client=("127.0.0.1", 55000))
    store.close()


ADMIN = {"Authorization": "Bearer admin"}


@pytest.mark.parametrize("value", [None, "", "prod", "Production", "staging"])
def test_anything_but_development_is_production(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("APP_ENV", raising=False)
    else:
        monkeypatch.setenv("APP_ENV", value)
    assert main.is_production()


@pytest.mark.parametrize("value", ["development", " Development "])
def test_development_must_be_named(monkeypatch, value):
    monkeypatch.setenv("APP_ENV", value)
    assert not main.is_production()


def test_missing_app_env_closes_chat_and_dev_pages(client, monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    assert client.post("/chat", json={"user_id": "u", "input_text": "สวัสดี"}).status_code == 403
    assert client.get("/dev/chat").status_code == 404


def test_dev_database_is_closed_in_production_even_with_admin_token(client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    assert client.get("/dev/database", params={"user_id": "u"}, headers=ADMIN).status_code == 404


def test_dev_database_still_works_in_development(client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    assert client.get("/dev/database", params={"user_id": "u"}, headers=ADMIN).status_code == 200


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_api_docs_are_closed_in_production(client, monkeypatch, path):
    monkeypatch.setenv("APP_ENV", "production")
    assert client.get(path).status_code == 404


@pytest.mark.parametrize("path", ["/docs", "/openapi.json"])
def test_api_docs_open_in_development(client, monkeypatch, path):
    monkeypatch.setenv("APP_ENV", "development")
    assert client.get(path).status_code == 200


def service(text, name):
    match = re.search(rf"^  {name}:\n(.*?)(?=^  \S|^\S|\Z)", text, re.S | re.M)
    assert match, name
    return match.group(1)


def test_compose_runs_production_and_keeps_the_database_private():
    text = (ROOT / "docker-compose.yml").read_text()
    agent, db = service(text, "agent"), service(text, "db")
    assert re.search(r"APP_ENV:\s*production", agent)
    assert "agentpass" not in text  # no password in the file
    assert "${POSTGRES_PASSWORD:?" in db and "${POSTGRES_PASSWORD:?" in agent
    assert "ports:" not in db  # 5432 is not published on the host
    assert "healthcheck:" in agent


def test_dev_compose_override_is_separate():
    text = (ROOT / "docker-compose.dev.yml").read_text()
    assert re.search(r"APP_ENV:\s*development", text)


def test_container_is_not_root_and_has_a_healthcheck():
    text = (AGENT / "dockerfile").read_text()
    users = re.findall(r"^USER\s+(\S+)", text, re.M)
    assert users and users[-1] not in {"root", "0"}
    assert re.search(r"^HEALTHCHECK\b.*?/health", text, re.M | re.S)
    assert "--require-hashes" in text and "requirements.lock" in text


def test_dependencies_are_pinned():
    lines = [l.split("#")[0].strip() for l in (AGENT / "requirements.txt").read_text().splitlines()]
    reqs = [l for l in lines if l]
    assert reqs and all("==" in l for l in reqs), reqs
    lock = (AGENT / "requirements.lock").read_text()
    for req in reqs:
        name = re.split(r"[\[=]", req)[0].lower()
        assert re.search(rf"^{re.escape(name)}==", lock, re.M | re.I), name
    assert "--hash=sha256:" in lock


def test_dspy_disk_cache_is_off(monkeypatch):
    # diskcache has PYSEC-2026-2447 with no fixed release, and a disk cache would keep
    # people's messages on disk. Only DSPy's in-memory cache stays.
    from types import SimpleNamespace
    calls = {}
    fake = SimpleNamespace(settings=SimpleNamespace(lm=None), LM=lambda **kw: object(),
                           configure=lambda **kw: None, configure_cache=lambda **kw: calls.update(kw))
    monkeypatch.setattr(main, "dspy", fake)
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    main.configure_dspy()
    assert calls.get("enable_disk_cache") is False
