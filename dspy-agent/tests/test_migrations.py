"""High #12 (approved 2026-12-05): the schema is applied as numbered, recorded
migrations under a lock, and the Pipeline's read role gets SELECT on the contract
objects (views v1-v4, pipeline_case_contacts, case_events) without changing them.
PostgreSQL tests run only against the disposable `verification` database."""
import os
import uuid

import pytest

from app.store import MIGRATIONS, PIPELINE_GRANTS, PIPELINE_OBJECTS, Store


def applied(store):
    with store.transaction() as c:
        return [r[0] for r in store._exec(c, "SELECT version FROM schema_migrations ORDER BY version").fetchall()]


def test_sqlite_records_every_migration_once():
    store = Store("sqlite:///:memory:")
    assert applied(store) == [m[0] for m in MIGRATIONS]
    store.close()


def test_sqlite_reopen_is_idempotent(tmp_path):
    url = f"sqlite:///{tmp_path / 'a.db'}"
    Store(url).close()
    store = Store(url)
    assert applied(store) == [m[0] for m in MIGRATIONS]
    store.close()


def test_contract_objects_are_unchanged():
    assert set(PIPELINE_OBJECTS) == {"pipeline_confirmed_cases", "pipeline_confirmed_cases_v2",
                                     "pipeline_confirmed_cases_v3", "pipeline_confirmed_cases_v4",
                                     "pipeline_case_contacts", "case_events"}


@pytest.fixture
def pg(monkeypatch):
    url = os.getenv("VERIFICATION_POSTGRES_URL")
    if not url:
        pytest.skip("Set VERIFICATION_POSTGRES_URL for isolated PostgreSQL integration tests")
    import psycopg
    from psycopg import sql
    admin = psycopg.connect(url, autocommit=True)
    assert admin.info.dbname == "verification", "Use a disposable verification DB only"
    schema, role = "verify_" + uuid.uuid4().hex, "reader_" + uuid.uuid4().hex[:12]
    admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    stores = []

    def make(**kw):
        s = Store(url + "?options=-csearch_path%3D" + schema, application_name=schema, **kw)
        stores.append(s)
        return s
    yield make, admin, schema, role
    for s in stores:
        s.close()
    admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
    admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
    admin.close()


def test_contacts_go_to_their_own_role():
    grants = {env: objects for env, _, objects in PIPELINE_GRANTS}
    assert "pipeline_case_contacts" not in grants["PIPELINE_DB_ROLE"]
    assert grants["PIPELINE_CONTACTS_ROLE"] == ("pipeline_case_contacts",)
    assert set(grants["PIPELINE_DB_ROLE"]) | set(grants["PIPELINE_CONTACTS_ROLE"]) == set(PIPELINE_OBJECTS)


def can_read(admin, role, schema, name):
    return admin.execute("SELECT has_table_privilege(%s, %s, 'SELECT')", (role, f"{schema}.{name}")).fetchone()[0]


def test_postgres_grants_select_to_existing_pipeline_roles(pg, monkeypatch):
    make, admin, schema, role = pg
    from psycopg import sql
    contacts = role + "_c"
    for r in (role, contacts):
        admin.execute(sql.SQL("CREATE ROLE {} NOLOGIN").format(sql.Identifier(r)))
    monkeypatch.setenv("PIPELINE_DB_ROLE", role)
    monkeypatch.setenv("PIPELINE_CONTACTS_ROLE", contacts)
    try:
        store = make()
        assert applied(store) == [m[0] for m in MIGRATIONS]
        for name in PIPELINE_OBJECTS:
            assert can_read(admin, role, schema, name) == (name != "pipeline_case_contacts"), name
            assert can_read(admin, contacts, schema, name) == (name == "pipeline_case_contacts"), name
        # read-only access to views and events only: no raw messages or personal data
        for name in ("case_raw_messages", "case_personal_data", "case_version_contacts", "webhook_inbox"):
            assert not can_read(admin, role, schema, name) and not can_read(admin, contacts, schema, name)
    finally:
        admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(contacts)))


def test_postgres_starts_without_the_role_and_twice_concurrently(pg, monkeypatch):
    import threading
    make, _, _, role = pg
    monkeypatch.setenv("PIPELINE_DB_ROLE", role)  # does not exist: a warning, not a failure
    errors = []

    def start():
        try:
            make()
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)
    threads = [threading.Thread(target=start) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert applied(make()) == [m[0] for m in MIGRATIONS]
