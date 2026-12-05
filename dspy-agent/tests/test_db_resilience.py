"""Blocker #5 (approved 2026-12-05): a PostgreSQL connection pool that survives
dropped connections, bounded waits and statement timeouts, never leaks
connections, and a /health that reports the database's real state.

PostgreSQL tests run only against the disposable `verification` database."""
import os
import threading
import time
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
    made = []

    def make(**kw):
        store = Store(url + "?options=-csearch_path%3D" + schema, application_name=schema, **kw)
        made.append(store)
        return store
    yield make, admin, url
    for store in made:
        store.close()
    admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
    admin.close()


def kill_backend(store, admin):
    """Terminate every server connection this store's pool holds."""
    admin.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE application_name=%s",
                  (store.application_name,))


def no_leak(store):
    stats = store.pool.get_stats()
    return stats.get("requests_waiting", 0) == 0 and stats["pool_available"] == stats["pool_size"]


def test_store_reconnects_after_postgres_drops_the_connection(pg):
    make, admin, _ = pg
    store = make()
    store.user("before")
    kill_backend(store, admin)
    assert store.user("after")["user_ref"] == "after"  # no error on the next request
    assert store.ping()


def test_store_recovers_after_a_failed_request(pg):
    make, admin, _ = pg
    store = make()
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
    make, admin, _ = pg
    store = make()
    store.user("warm")
    monkeypatch.setattr(app.state, "store", store, raising=False)
    monkeypatch.setattr(app.state, "model", "test", raising=False)
    kill_backend(store, admin)
    assert TestClient(app).get("/health").status_code == 200


def test_pool_wait_is_bounded_and_health_reports_it(pg, monkeypatch):
    from app.main import app
    make, _, _ = pg
    store = make(pool_size=2, pool_timeout=0.5)
    release, held = threading.Event(), threading.Barrier(3)

    def hold():
        with store.transaction():
            held.wait()
            release.wait(5)
    workers = [threading.Thread(target=hold) for _ in range(2)]
    for w in workers:
        w.start()
    held.wait()
    from psycopg_pool import PoolTimeout
    start = time.monotonic()
    with pytest.raises(PoolTimeout):
        store.user("starved")
    assert time.monotonic() - start < 2
    monkeypatch.setattr(app.state, "store", store, raising=False)
    monkeypatch.setattr(app.state, "model", "test", raising=False)
    start = time.monotonic()
    assert TestClient(app).get("/health").status_code == 503
    assert time.monotonic() - start < 3
    release.set()
    for w in workers:
        w.join()
    assert store.ping() and no_leak(store)


def test_statement_timeout_cancels_a_slow_query_and_frees_the_connection(pg):
    import psycopg
    make, _, _ = pg
    store = make(statement_timeout_ms=300)
    with pytest.raises(psycopg.errors.QueryCanceled):
        with store.transaction() as c:
            c.execute("SELECT pg_sleep(3)")
    assert store.ping() and no_leak(store)


def test_unreachable_database_fails_fast_instead_of_hanging():
    from psycopg_pool import PoolTimeout
    start = time.monotonic()
    with pytest.raises((PoolTimeout, Exception)):
        Store("postgresql://nobody:x@127.0.0.1:1/verification", pool_timeout=1)
    assert time.monotonic() - start < 10


def test_no_connection_leak_after_errors_and_concurrency(pg):
    make, _, _ = pg
    store = make(pool_size=3, pool_timeout=5)

    def work(i):
        store.user(f"u{i}")
        try:
            with store.transaction() as c:
                c.execute("SELECT * FROM no_such_table")
        except Exception:
            pass
        store.add_event(None, "probe", {"i": i})
    threads = [threading.Thread(target=work, args=(i,)) for i in range(30)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(store.events(event="probe")) == 30
    assert no_leak(store) and store.pool.get_stats()["pool_size"] <= 3


def test_concurrent_new_cases_get_unique_ids(pg):
    make, _, _ = pg
    store = make(pool_size=5)
    ids = []
    threads = [threading.Thread(target=lambda i=i: ids.append(store.new_case(f"u{i}").case_id)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(ids)) == 20


def test_inbox_claim_has_one_winner_on_postgres(pg):
    make, _, _ = pg
    store = make(pool_size=5)
    assert store.inbox_add("ev", "u", {"text": "x"}) and not store.inbox_add("ev", "u", {"text": "x"})
    wins = []
    threads = [threading.Thread(target=lambda: wins.append(store.inbox_claim("ev"))) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(w is not None for w in wins) == 1
    assert store.inbox_recoverable("9999") == [("ev", "u")]  # a stale claim is queued again
    store.inbox_finish("ev", "done")
    assert store.inbox_status("ev") == ("done", 1)
