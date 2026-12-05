"""Blocker #5 (approved 2026-12-05): the store survives a dropped PostgreSQL
connection, and /health reports the database's real state.

PostgreSQL tests run only against the disposable `verification` database."""
import os
import threading
import uuid

import pytest
from fastapi.testclient import TestClient

from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction
from app.store import Store


@pytest.fixture
def pg():
    url = os.getenv("VERIFICATION_POSTGRES_URL")
    if not url:
        pytest.skip("Set VERIFICATION_POSTGRES_URL for isolated PostgreSQL integration tests")
    import psycopg
    from psycopg import sql
    admin = psycopg.connect(url, autocommit=True)
    assert admin.info.dbname == "verification", "Use a disposable verification DB only"
    schema = "verify_" + uuid.uuid4().hex
    admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    store = Store(url + "?options=-csearch_path%3D" + schema)
    yield store, admin
    store.close()
    admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
    admin.close()


def kill_backend(store, admin):
    admin.execute("SELECT pg_terminate_backend(%s)", (store.db.info.backend_pid,))


def test_store_reconnects_after_postgres_drops_the_connection(pg):
    store, admin = pg
    store.user("before")
    kill_backend(store, admin)
    assert store.user("after")["user_ref"] == "after"  # no error on the next request
    assert store.ping()


def test_store_recovers_after_a_failed_request(pg):
    store, admin = pg
    store.user("before")
    kill_backend(store, admin)
    store.ping()
    kill_backend(store, admin)
    assert store.user("again")["user_ref"] == "again"


def test_ping_reports_sqlite_state():
    store = Store("sqlite:///:memory:")
    assert store.ping()
    store.db.close()
    assert not store.ping()


@pytest.fixture
def api(monkeypatch):
    from app.main import app
    store = Store("sqlite:///:memory:")
    agent = Agent1(store, KnowledgeBase(), extractor=lambda *a: Extraction(), generator=ResponseGenerator(use_llm=False))
    for k, v in dict(store=store, agent=agent, lock=threading.Lock(), model="test").items():
        monkeypatch.setattr(app.state, k, v, raising=False)
    yield TestClient(app), store


def test_health_checks_the_database(api):
    client, store = api
    ok = client.get("/health")
    assert ok.status_code == 200 and ok.json()["database"] == "ok"
    store.db.close()
    down = client.get("/health")
    assert down.status_code == 503 and down.json()["database"] == "unavailable"


def test_health_after_postgres_reconnect(pg, monkeypatch):
    from app.main import app
    store, admin = pg
    monkeypatch.setattr(app.state, "store", store, raising=False)
    monkeypatch.setattr(app.state, "model", "test", raising=False)
    kill_backend(store, admin)
    assert TestClient(app).get("/health").status_code == 200
