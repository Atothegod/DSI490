"""
Persistent Memory + Versioning  — PostgreSQL ตอนใช้งาน, SQLite ตอนรันในเครื่อง/ทดสอบ
ข้อมูลส่วนบุคคลอยู่ใน case_personal_data, case_version_contacts และ user_line_ids เท่านั้น
case_versions และ case_events เขียนเพิ่มอย่างเดียว ไม่แก้ย้อนหลัง
Pipeline อ่านผ่าน View pipeline_confirmed_cases (ไม่มีชื่อ/เบอร์) และ pipeline_case_contacts (Role จำกัด)
กำหนดสิทธิ์ PostgreSQL ผ่าน views แยกข้อมูลเหตุและข้อมูลติดต่อ
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from uuid import uuid4

from .case import Case
from .priority import INSUFFICIENT_REASON
from .schemas import SCHEMA_VERSION, CaseStatus, Location, PersonalData, SlotState, now_bkk

log = logging.getLogger(__name__)

TABLES = (
    """CREATE TABLE IF NOT EXISTS users (
        user_ref TEXT PRIMARY KEY, consent TEXT, consent_at TEXT, current_case_id TEXT,
        pending_question TEXT, held_message_id TEXT, created_at TEXT NOT NULL)""",
    "CREATE TABLE IF NOT EXISTS user_line_ids (user_ref TEXT PRIMARY KEY, line_user_id TEXT NOT NULL)",
    """CREATE TABLE IF NOT EXISTS cases (
        case_id TEXT PRIMARY KEY, seq INTEGER NOT NULL, user_ref TEXT NOT NULL, case_status TEXT NOT NULL,
        intake_status TEXT NOT NULL, priority_level TEXT, priority_reason TEXT NOT NULL, current_version INTEGER NOT NULL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, confirmed_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS case_personal_data (
        case_id TEXT PRIMARY KEY, first_name TEXT, last_name TEXT, phone_number TEXT,
        latitude DOUBLE PRECISION, longitude DOUBLE PRECISION, pending_latitude DOUBLE PRECISION, pending_longitude DOUBLE PRECISION)""",
    """CREATE TABLE IF NOT EXISTS case_raw_messages (
        message_id TEXT PRIMARY KEY, user_ref TEXT NOT NULL, case_id TEXT, direction TEXT NOT NULL,
        kind TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL)""",
    "CREATE TABLE IF NOT EXISTS case_drafts (case_id TEXT PRIMARY KEY, draft_rev INTEGER NOT NULL, payload TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS case_slots (case_id TEXT PRIMARY KEY, pending_question TEXT, payload TEXT NOT NULL)",
    """CREATE TABLE IF NOT EXISTS case_versions (
        case_id TEXT NOT NULL, version INTEGER NOT NULL, schema_version TEXT NOT NULL, confirmed_at TEXT NOT NULL,
        incident TEXT NOT NULL, latitude DOUBLE PRECISION NOT NULL, longitude DOUBLE PRECISION NOT NULL,
        priority_level TEXT, priority_reason TEXT NOT NULL, priority_evaluated_at TEXT, priority_rules_version TEXT,
        PRIMARY KEY (case_id, version))""",
    """CREATE TABLE IF NOT EXISTS case_version_contacts (
        case_id TEXT NOT NULL, version INTEGER NOT NULL, first_name TEXT NOT NULL, last_name TEXT NOT NULL,
        phone_number TEXT NOT NULL, PRIMARY KEY (case_id, version))""",
    """CREATE TABLE IF NOT EXISTS case_events (
        event_id TEXT PRIMARY KEY, case_id TEXT, event TEXT NOT NULL, payload TEXT NOT NULL, created_at TEXT NOT NULL)""",
    "CREATE TABLE IF NOT EXISTS webhook_receipts (event_id TEXT PRIMARY KEY, response TEXT)",
    # Durable LINE inbox: an event is stored before the webhook answers 200 and
    # its payload (which may hold message text) is cleared once it is finished.
    """CREATE TABLE IF NOT EXISTS webhook_inbox (
        event_id TEXT PRIMARY KEY, user_ref TEXT NOT NULL, payload TEXT, status TEXT NOT NULL,
        attempts INTEGER NOT NULL, received_at TEXT NOT NULL, updated_at TEXT NOT NULL, last_error TEXT)""",
)

_LATEST = """SELECT v.case_id, v.version, v.schema_version, c.case_status, v.confirmed_at, v.incident,
    v.latitude, v.longitude, v.priority_level, v.priority_reason
    FROM case_versions v JOIN cases c ON c.case_id = v.case_id
    WHERE v.version = (SELECT MAX(v2.version) FROM case_versions v2 WHERE v2.case_id = v.case_id)"""
# Keep the old SQL view/columns for existing installations; the v2 contract
# omits priority altogether. Physical legacy columns are not assessed or dropped.
_LATEST_V2 = _LATEST.replace(
    "v.latitude, v.longitude, v.priority_level, v.priority_reason", "v.latitude, v.longitude")
# v3 (schema 3.0) เพิ่ม priority รายเคส ให้ Pipeline อ่านเมื่อพร้อมเท่านั้น v2 ไม่เปลี่ยนคอลัมน์
_LATEST_V3 = _LATEST.replace("v.priority_level, v.priority_reason",
                         "v.priority_level, v.priority_reason, v.priority_evaluated_at, v.priority_rules_version")
# v4 is the current public contract: no audit metadata or raw risk facts.
_LATEST_V4 = _LATEST.replace("v.priority_level, v.priority_reason", "COALESCE(v.priority_level, 'medium') AS incident_priority_level, v.priority_reason AS incident_priority_reason")
# คอลัมน์ที่เพิ่มหลังสร้างตารางแล้ว ฐานข้อมูลเดิมต้องเติมให้ครบ (CREATE TABLE IF NOT EXISTS ไม่เพิ่มคอลัมน์ให้)
_ADDED_COLUMNS = (
    ("case_versions", "priority_evaluated_at", "TEXT"),
    ("case_versions", "priority_rules_version", "TEXT"),
    ("users", "hotlines_shown_at", "TEXT"),  # 0005
)
_CONTACTS = """SELECT k.case_id, k.version, k.first_name, k.last_name, k.phone_number FROM case_version_contacts k
    WHERE k.version = (SELECT MAX(k2.version) FROM case_version_contacts k2 WHERE k2.case_id = k.case_id)"""


# The Pipeline data contract. These are read by the Pipeline and are never changed or
# dropped; a new shape is added as a new view (v5) by a new migration.
PIPELINE_OBJECTS = ("pipeline_confirmed_cases", "pipeline_confirmed_cases_v2", "pipeline_confirmed_cases_v3",
                    "pipeline_confirmed_cases_v4", "pipeline_case_contacts", "case_events")
# Who may read what: incident data and the contacts (names, phones) go to separate roles.
PIPELINE_GRANTS = (
    ("PIPELINE_DB_ROLE", "pipeline_reader", tuple(o for o in PIPELINE_OBJECTS if o != "pipeline_case_contacts")),
    ("PIPELINE_CONTACTS_ROLE", "pipeline_contacts_reader", ("pipeline_case_contacts",)),
)
# Numbered migrations. Each is idempotent and runs on every start (so a role created
# later still gets its grant); schema_migrations records when each was first applied.
MIGRATIONS = (
    ("0001", "baseline tables and pipeline views v1-v4"),
    ("0002", "SELECT on the pipeline contract for the pipeline roles that exist"),
    ("0003", "pending_turns: messages received during a model outage, assessed later in order"),
    ("0004", "push_outbox: LINE pushes that failed, retried later in order"),
    ("0005", "users.hotlines_shown_at: when the greeting last showed 1669/1784, so a new case does not repeat them"),
)
# Holds references only (message_id); the text stays in case_raw_messages under the data policy.
_PENDING_TURNS = """CREATE TABLE IF NOT EXISTS pending_turns (
    message_id TEXT PRIMARY KEY, user_ref TEXT NOT NULL, seq INTEGER NOT NULL, status TEXT NOT NULL,
    attempts INTEGER NOT NULL, next_at TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    last_error TEXT)"""
# A push that LINE did not accept. The row is deleted once sent; failed rows stay for review.
_PUSH_OUTBOX = """CREATE TABLE IF NOT EXISTS push_outbox (
    push_id TEXT PRIMARY KEY, user_ref TEXT NOT NULL, seq INTEGER NOT NULL, payload TEXT NOT NULL,
    status TEXT NOT NULL, attempts INTEGER NOT NULL, next_at TEXT NOT NULL, created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL, last_error TEXT)"""


class _Outbox:
    """push_outbox operations, mixed into Store. Statuses: queued, failed."""

    def outbox_add(self, user_ref: str, payload: str, *, attempts: int, next_at: str, error: str | None) -> None:
        now = now_bkk().isoformat()
        with self.transaction() as c:
            seq = self._exec(c, "SELECT COALESCE(MAX(seq), 0) + 1 FROM push_outbox WHERE user_ref=?",
                             (user_ref,)).fetchone()[0]
            self._exec(c, "INSERT INTO push_outbox VALUES (?,?,?,?,?,?,?,?,?,?)",
                       ("push_" + uuid4().hex[:16], user_ref, seq, payload, "queued", attempts, next_at, now, now, error))

    def outbox_waiting(self, user_ref: str) -> bool:
        with self.transaction() as c:
            return self._exec(c, "SELECT 1 FROM push_outbox WHERE user_ref=? AND status='queued' LIMIT 1",
                              (user_ref,)).fetchone() is not None

    def outbox_due(self, now: str) -> list[tuple[str, str, str, int]]:
        """Every user's oldest queued push, when its retry time has come."""
        with self.transaction() as c:
            return [tuple(r) for r in self._exec(
                c, "SELECT p.push_id, p.user_ref, p.payload, p.attempts FROM push_outbox p "
                   "WHERE p.status='queued' AND p.next_at<=? AND p.seq=(SELECT MIN(q.seq) FROM push_outbox q "
                   "WHERE q.user_ref=p.user_ref AND q.status='queued') ORDER BY p.created_at", (now,)).fetchall()]

    def outbox_sent(self, push_id: str) -> None:
        with self.transaction() as c:
            self._exec(c, "DELETE FROM push_outbox WHERE push_id=?", (push_id,))

    def outbox_retry(self, push_id: str, *, status: str, attempts: int, next_at: str, error: str) -> None:
        with self.transaction() as c:
            self._exec(c, "UPDATE push_outbox SET status=?, attempts=?, next_at=?, last_error=?, updated_at=? "
                          "WHERE push_id=?", (status, attempts, next_at, error, now_bkk().isoformat(), push_id))


class _Pending:
    """pending_turns operations, mixed into Store. Statuses: queued, processing, done, failed."""

    def pending_add(self, message_id: str, user_ref: str, *, attempts: int, next_at: str, error: str | None) -> None:
        now = now_bkk().isoformat()
        with self.transaction() as c:
            seq = self._exec(c, "SELECT COALESCE(MAX(seq), 0) + 1 FROM pending_turns WHERE user_ref=?",
                             (user_ref,)).fetchone()[0]
            self._exec(c, "INSERT INTO pending_turns VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(message_id) DO NOTHING",
                       (message_id, user_ref, seq, "queued", attempts, next_at, now, now, error))

    def pending_queued(self, user_ref: str) -> list[tuple[str, int]]:
        with self.transaction() as c:
            return [tuple(r) for r in self._exec(
                c, "SELECT message_id, attempts FROM pending_turns WHERE user_ref=? AND status IN ('queued','processing') "
                   "ORDER BY seq", (user_ref,)).fetchall()]

    def pending_due_users(self, now: str, stale_before: str) -> list[str]:
        """Users whose oldest held message is due. A claim left by a crashed worker is queued again."""
        with self.transaction() as c:
            self._exec(c, "UPDATE pending_turns SET status='queued' WHERE status='processing' AND updated_at<=?",
                       (stale_before,))
            return [r[0] for r in self._exec(
                c, "SELECT p.user_ref FROM pending_turns p WHERE p.status='queued' AND p.next_at<=? AND p.seq="
                   "(SELECT MIN(q.seq) FROM pending_turns q WHERE q.user_ref=p.user_ref AND q.status='queued') "
                   "ORDER BY p.created_at", (now,)).fetchall()]

    def pending_claim(self, message_id: str) -> bool:
        with self.transaction() as c:
            return self._exec(c, "UPDATE pending_turns SET status='processing', updated_at=? "
                                 "WHERE message_id=? AND status='queued'",
                              (now_bkk().isoformat(), message_id)).rowcount == 1

    def pending_set(self, message_id: str, status: str, *, attempts: int | None = None,
                    next_at: str | None = None, error: str | None = None) -> None:
        with self.transaction() as c:
            self._exec(c, "UPDATE pending_turns SET status=?, attempts=COALESCE(?, attempts), "
                          "next_at=COALESCE(?, next_at), last_error=COALESCE(?, last_error), updated_at=? "
                          "WHERE message_id=?",
                       (status, attempts, next_at, error, now_bkk().isoformat(), message_id))


class _Inbox:
    """webhook_inbox operations, mixed into Store."""

    def inbox_add(self, event_id: str, user_ref: str, payload: dict) -> bool:
        now = now_bkk().isoformat()
        with self.transaction() as c:
            cur = self._exec(c, "INSERT INTO webhook_inbox VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(event_id) DO NOTHING",
                             (event_id, user_ref, json.dumps(payload, ensure_ascii=False), "queued", 0, now, now, None))
            return cur.rowcount == 1

    def inbox_claim(self, event_id: str) -> dict | None:
        """queued -> processing; only one worker can win the claim."""
        with self.transaction() as c:
            cur = self._exec(c, "UPDATE webhook_inbox SET status='processing', attempts=attempts+1, updated_at=? "
                                "WHERE event_id=? AND status='queued'", (now_bkk().isoformat(), event_id))
            if cur.rowcount != 1:
                return None
            payload, attempts = self._exec(c, "SELECT payload, attempts FROM webhook_inbox WHERE event_id=?",
                                           (event_id,)).fetchone()
        return {"payload": json.loads(payload), "attempts": attempts}

    def inbox_finish(self, event_id: str, status: str, error: str | None = None) -> None:
        with self.transaction() as c:
            self._exec(c, "UPDATE webhook_inbox SET status=?, payload=NULL, last_error=?, updated_at=? WHERE event_id=?",
                       (status, error, now_bkk().isoformat(), event_id))

    def inbox_release(self, event_id: str, error: str) -> None:
        with self.transaction() as c:
            self._exec(c, "UPDATE webhook_inbox SET status='queued', last_error=?, updated_at=? "
                          "WHERE event_id=? AND status='processing'", (error, now_bkk().isoformat(), event_id))

    def inbox_status(self, event_id: str) -> tuple[str, int] | None:
        with self.transaction() as c:
            return self._exec(c, "SELECT status, attempts FROM webhook_inbox WHERE event_id=?", (event_id,)).fetchone()

    def inbox_recoverable(self, stale_before: str) -> list[tuple[str, str]]:
        """Events to run again, oldest first: queued ones not touched since stale_before,
        and processing ones left behind by a crashed worker or process."""
        with self.transaction() as c:
            self._exec(c, "UPDATE webhook_inbox SET status='queued', last_error='stale' "
                          "WHERE status='processing' AND updated_at<=?", (stale_before,))
            return [tuple(r) for r in self._exec(
                c, "SELECT event_id, user_ref FROM webhook_inbox WHERE status='queued' AND updated_at<=? "
                   "ORDER BY received_at, event_id", (stale_before,)).fetchall()]


class Store(_Inbox, _Pending, _Outbox):
    def __init__(self, url: str = "sqlite:///:memory:", *, pool_size: int | None = None,
                 pool_timeout: float | None = None, statement_timeout_ms: int | None = None,
                 application_name: str = "dsi490-agent1"):
        self.lock = threading.RLock()
        self.url = url
        self.application_name = application_name
        self.postgres = url.startswith(("postgresql://", "postgres://"))
        self.pool = None
        if self.postgres:
            from psycopg_pool import ConnectionPool
            self.statement_timeout_ms = int(statement_timeout_ms or os.getenv("DB_STATEMENT_TIMEOUT_MS", "10000"))
            # check_connection pings each connection on checkout and replaces a dropped one,
            # so a database restart costs at most the request in flight.
            self.pool = ConnectionPool(
                url, min_size=1, max_size=int(pool_size or os.getenv("DB_POOL_SIZE", "5")),
                timeout=float(pool_timeout or os.getenv("DB_POOL_TIMEOUT_SECONDS", "5")),
                kwargs={"connect_timeout": 5, "application_name": application_name},
                configure=self._configure, check=ConnectionPool.check_connection, open=True)
        else:
            self.db = sqlite3.connect(url.removeprefix("sqlite:///"), check_same_thread=False)
        try:
            with self.transaction() as c:
                if self.postgres:
                    # One process at a time, so replicas starting together do not race.
                    self._exec(c, "SELECT pg_advisory_xact_lock(490002)")
                self._exec(c, "CREATE TABLE IF NOT EXISTS schema_migrations "
                              "(version TEXT PRIMARY KEY, description TEXT NOT NULL, applied_at TEXT NOT NULL)")
                self._migrate_0001(c)
                self._migrate_0002(c)
                self._exec(c, _PENDING_TURNS)  # 0003
                self._exec(c, _PUSH_OUTBOX)  # 0004
                for version, description in MIGRATIONS:
                    self._exec(c, "INSERT INTO schema_migrations VALUES (?,?,?) ON CONFLICT(version) DO NOTHING",
                               (version, description, now_bkk().isoformat()))
        except Exception:
            self.close()
            raise

    def _migrate_0001(self, c) -> None:
        for sql in TABLES:
            self._exec(c, sql)
        self._add_missing_columns(c)
        create = "CREATE OR REPLACE VIEW" if self.postgres else "CREATE VIEW IF NOT EXISTS"
        self._exec(c, f"{create} pipeline_confirmed_cases AS {_LATEST}")
        self._exec(c, f"{create} pipeline_case_contacts AS {_CONTACTS}")
        self._exec(c, f"{create} pipeline_confirmed_cases_v2 AS {_LATEST_V2}")
        self._exec(c, f"{create} pipeline_confirmed_cases_v3 AS {_LATEST_V3}")
        if not self.postgres:
            self._exec(c, "DROP VIEW IF EXISTS pipeline_confirmed_cases_v4")
        self._exec(c, f"{create} pipeline_confirmed_cases_v4 AS {_LATEST_V4}")

    def _migrate_0002(self, c) -> None:
        if not self.postgres:
            return
        from psycopg import sql
        schema = self._exec(c, "SELECT current_schema()").fetchone()[0]
        for env, default, objects in PIPELINE_GRANTS:
            role = os.getenv(env, default)
            if not self._exec(c, "SELECT 1 FROM pg_roles WHERE rolname=?", (role,)).fetchone():
                # Creating roles is the DBA's job (see migrations/pipeline_roles.sql).
                log.warning("Pipeline role %s does not exist; no grant made", role)
                continue
            c.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), sql.Identifier(role)))
            for name in objects:
                c.execute(sql.SQL("GRANT SELECT ON {} TO {}").format(sql.Identifier(name), sql.Identifier(role)))

    def _configure(self, conn) -> None:
        conn.execute(f"SET statement_timeout = {self.statement_timeout_ms}")
        conn.commit()

    def _add_missing_columns(self, c) -> None:
        for table, column, kind in _ADDED_COLUMNS:
            if self.postgres:
                self._exec(c, f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {kind}")
            else:
                existing = {row[1] for row in self._exec(c, f"PRAGMA table_info({table})").fetchall()}
                if column not in existing:
                    self._exec(c, f"ALTER TABLE {table} ADD COLUMN {column} {kind}")

    def ping(self, timeout: float = 2.0) -> bool:
        try:
            with self.transaction(timeout=timeout) as c:
                self._exec(c, "SELECT 1").fetchone()
            return True
        except Exception:
            return False

    @contextmanager
    def transaction(self, timeout: float | None = None):
        if self.postgres:
            # One pooled connection per transaction: commit on success, roll back on
            # error, and always return it to the pool (a broken one is discarded).
            with self.pool.connection(timeout=timeout) as conn, conn.cursor() as c:
                yield c
            return
        with self.lock:
            c = self.db.cursor()
            try:
                yield c
                self.db.commit()
            except Exception:
                self.db.rollback()
                raise
            finally:
                c.close()

    def _exec(self, c, sql, args=()):
        return c.execute(sql.replace("?", "%s") if self.postgres else sql, args)

    def close(self):
        if self.pool is not None:
            self.pool.close()
        else:
            self.db.close()

    # ---- users -------------------------------------------------------------

    def user(self, user_ref: str) -> dict:
        with self.transaction() as c:
            row = self._exec(c, "SELECT consent, consent_at, current_case_id, pending_question, held_message_id, "
                                "hotlines_shown_at FROM users WHERE user_ref=?", (user_ref,)).fetchone()
            if row is None:
                self._exec(c, "INSERT INTO users (user_ref, created_at) VALUES (?,?)", (user_ref, now_bkk().isoformat()))
                row = (None,) * 6
        keys = ("consent", "consent_at", "current_case_id", "pending_question", "held_message_id", "hotlines_shown_at")
        return dict(user_ref=user_ref, **dict(zip(keys, row)))

    def save_user(self, user: dict) -> None:
        with self.transaction() as c:
            self._exec(c, "UPDATE users SET consent=?, consent_at=?, current_case_id=?, pending_question=?, held_message_id=?, "
                          "hotlines_shown_at=? WHERE user_ref=?",
                       (user["consent"], user["consent_at"], user["current_case_id"], user["pending_question"],
                        user["held_message_id"], user.get("hotlines_shown_at"), user["user_ref"]))

    def set_line_id(self, user_ref: str, line_user_id: str) -> None:
        with self.transaction() as c:
            self._exec(c, "INSERT INTO user_line_ids VALUES (?,?) ON CONFLICT(user_ref) DO UPDATE SET line_user_id=excluded.line_user_id",
                       (user_ref, line_user_id))

    def line_id(self, user_ref: str) -> str | None:
        with self.transaction() as c:
            row = self._exec(c, "SELECT line_user_id FROM user_line_ids WHERE user_ref=?", (user_ref,)).fetchone()
        return row[0] if row else None

    # ---- cases -------------------------------------------------------------

    def new_case(self, user_ref: str) -> Case:
        with self.transaction() as c:
            if self.postgres:  # pooled connections run in parallel: serialize numbering
                self._exec(c, "SELECT pg_advisory_xact_lock(490001)")
            seq = self._exec(c, "SELECT COALESCE(MAX(seq), 0) + 1 FROM cases").fetchone()[0]
            case = Case(case_id=f"INC-{seq:06d}", user_ref=user_ref)
            self._write_case(c, case, seq=seq)
        return case

    def load_case(self, case_id: str) -> Case | None:
        with self.transaction() as c:
            row = self._exec(c, "SELECT user_ref, case_status, intake_status, priority_level, priority_reason, current_version, "
                                "created_at, updated_at, confirmed_at FROM cases WHERE case_id=?", (case_id,)).fetchone()
            if row is None:
                return None
            p = self._exec(c, "SELECT first_name, last_name, phone_number, latitude, longitude, pending_latitude, pending_longitude "
                              "FROM case_personal_data WHERE case_id=?", (case_id,)).fetchone()
            draft = self._exec(c, "SELECT draft_rev, payload FROM case_drafts WHERE case_id=?", (case_id,)).fetchone()
            slots = self._exec(c, "SELECT pending_question, payload FROM case_slots WHERE case_id=?", (case_id,)).fetchone()
        d, s = json.loads(draft[1]), json.loads(slots[1])
        return Case(
            case_id=case_id, user_ref=row[0], case_status=row[1], intake_status=row[2],
            current_version=row[5],
            created_at=row[6], updated_at=row[7], confirmed_at=row[8], draft_rev=draft[0],
            personal=PersonalData(first_name=p[0], last_name=p[1], phone_number=p[2],
                                  location=Location(latitude=p[3], longitude=p[4]) if p[3] is not None else None),
            pending_location=Location(latitude=p[5], longitude=p[6]) if p[5] is not None else None,
            pending_question=slots[0], slots={k: SlotState.model_validate(v) for k, v in s.pop("slots").items() if k != "needs"},
            **d, **s,
        )

    def save_case(self, case: Case) -> None:
        with self.transaction() as c:
            self._write_case(c, case)

    def _write_case(self, c, case: Case, seq: int | None = None) -> None:
        iso = lambda t: t.isoformat() if t else None  # noqa: E731
        level, reasons = case.priority.level.value, case.priority.reason
        if seq is not None:
            self._exec(c, "INSERT INTO cases VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (case.case_id, seq, case.user_ref, case.case_status.value, case.intake_status.value,
                        level, reasons, 0, iso(case.created_at), iso(case.updated_at), None))
        else:
            self._exec(c, "UPDATE cases SET case_status=?, intake_status=?, priority_level=?, priority_reason=?, current_version=?, "
                          "updated_at=?, confirmed_at=? WHERE case_id=?",
                       (case.case_status.value, case.intake_status.value, level,
                        reasons, case.current_version, iso(case.updated_at), iso(case.confirmed_at), case.case_id))
        p, loc, pend = case.personal, case.personal.location, case.pending_location
        personal = (p.first_name, p.last_name, p.phone_number, loc and loc.latitude, loc and loc.longitude,
                    pend and pend.latitude, pend and pend.longitude)
        draft = case.model_dump(mode="json", include={
            "problem_display", "editing", "draft_round", "reminder_sent",
            "last_user_at", "address_masked", "priority", "priority_facts", "risk_fact_evidence", "emergency_notified", "hotlines_given", "pending_downgrade"})
        # Draft and confirmed views use the same current account. Original turns are in case_raw_messages.
        draft["incident"] = case.display_incident().model_dump(mode="json")
        slots = case.model_dump(mode="json", include={
            "slots", "missing_notice_sent", "expect_relocation", "reuse_contact_asked", "reuse_contact_source", "reuse_contact_source_rev", "last_intents", "conversation_summary", "conversation_context", "context_complete", "context_question", "context_paused", "pending_contact_name", "pending_people_confirmation", "pending_people_label", "people_repeat", "last_people_added", "context_subject", "consultation_active", "help_status", "help_evidence", "help_ask_count", "help_asked_rev", "help_ignored", "help_paused_rev"})
        upsert = "INSERT INTO {t} VALUES ({q}) ON CONFLICT(case_id) DO UPDATE SET {s}"
        if case.risk_confirmation is not None:
            slots["risk_confirmation"] = case.risk_confirmation.model_dump(mode="json")
        self._exec(c, upsert.format(t="case_personal_data", q="?,?,?,?,?,?,?,?", s=", ".join(
            f"{k}=excluded.{k}" for k in ("first_name", "last_name", "phone_number", "latitude", "longitude",
                                          "pending_latitude", "pending_longitude"))), (case.case_id, *personal))
        self._exec(c, upsert.format(t="case_drafts", q="?,?,?", s="draft_rev=excluded.draft_rev, payload=excluded.payload"),
                   (case.case_id, case.draft_rev, json.dumps(draft, ensure_ascii=False)))
        self._exec(c, upsert.format(t="case_slots", q="?,?,?", s="pending_question=excluded.pending_question, payload=excluded.payload"),
                   (case.case_id, case.pending_question, json.dumps(slots, ensure_ascii=False)))

    def active_cases(self, user_ref: str) -> list[Case]:
        with self.transaction() as c:
            ids = [r[0] for r in self._exec(c, "SELECT case_id FROM cases WHERE user_ref=? AND case_status=? ORDER BY seq",
                                            (user_ref, CaseStatus.ACTIVE.value)).fetchall()]
        return [self.load_case(i) for i in ids]

    def previous_contact_case(self, user_ref: str, exclude_case_id: str) -> Case | None:
        """Latest complete contact for this reporter, including closed cases."""
        with self.transaction() as cursor:
            row = self._exec(cursor,
                "SELECT c.case_id FROM cases c JOIN case_personal_data p ON p.case_id=c.case_id "
                "WHERE c.user_ref=? AND c.case_id<>? AND COALESCE(p.first_name,'')<>'' "
                "AND COALESCE(p.last_name,'')<>'' AND COALESCE(p.phone_number,'')<>'' "
                "ORDER BY c.seq DESC LIMIT 1", (user_ref, exclude_case_id)).fetchone()
        return self.load_case(row[0]) if row else None

    def all_active_cases(self) -> list[Case]:
        with self.transaction() as c:
            ids = [r[0] for r in self._exec(c, "SELECT case_id FROM cases WHERE case_status=?", (CaseStatus.ACTIVE.value,)).fetchall()]
        return [self.load_case(i) for i in ids]

    # ---- versions & events -------------------------------------------------

    def add_version(self, case: Case, snapshot: dict) -> None:
        loc, p = case.personal.location, case.personal
        pr = case.priority
        with self.transaction() as c:
            self._exec(c, "INSERT INTO case_versions (case_id, version, schema_version, confirmed_at, incident, latitude, "
                          "longitude, priority_level, priority_reason, priority_evaluated_at, priority_rules_version) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (case.case_id, case.current_version, SCHEMA_VERSION, case.confirmed_at.isoformat(),
                        json.dumps(snapshot["incident"], ensure_ascii=False), loc.latitude, loc.longitude,
                        pr.level.value, pr.reason, pr.evaluated_at.isoformat(), pr.ruleset_version))
            self._exec(c, "INSERT INTO case_version_contacts VALUES (?,?,?,?,?)",
                       (case.case_id, case.current_version, p.first_name, p.last_name, p.phone_number))
            self._write_case(c, case)

    def latest_version(self, case_id: str) -> dict | None:
        rows = self.pipeline_rows(case_id)
        return rows[0] if rows else None

    def pipeline_rows(self, case_id: str | None = None) -> list[dict]:
        """Confirmed Pipeline v4: incident_priority contains only level and reason.
        With case_id, only that case is read (the same view, filtered in the database)."""
        with self.transaction() as c:
            if case_id is None:
                rows = self._exec(c, "SELECT * FROM pipeline_confirmed_cases_v4").fetchall()
            else:
                rows = self._exec(c, "SELECT * FROM pipeline_confirmed_cases_v4 WHERE case_id=?", (case_id,)).fetchall()
        return [{
            "case_id": r[0], "version": r[1], "schema_version": r[2], "case_status": r[3], "confirmed_at": r[4],
            "incident": json.loads(r[5]), "location": {"latitude": r[6], "longitude": r[7]},
            "incident_priority": {"level": r[8], "reason": priority_reason(r[9])},
        } for r in rows]

    def _write_event(self, c, case_id: str | None, event: str, payload: dict | None) -> None:
        self._exec(c, "INSERT INTO case_events VALUES (?,?,?,?,?)",
                   ("evt_" + uuid4().hex[:16], case_id, event, json.dumps(payload or {}, ensure_ascii=False),
                    now_bkk().isoformat()))

    def add_event(self, case_id: str | None, event: str, payload: dict | None = None) -> None:
        with self.transaction() as c:
            self._write_event(c, case_id, event, payload)

    def save_risk_confirmation(self, case: Case, resolution: dict) -> None:
        with self.transaction() as c:
            self._write_case(c, case)
            self._write_event(c, case.case_id, "risk_confirmation_resolved", resolution)

    def events(self, case_id: str | None = None, event: str | None = None) -> list[dict]:
        sql, args = "SELECT case_id, event, payload, created_at FROM case_events WHERE 1=1", []
        if case_id:
            sql, args = sql + " AND case_id=?", args + [case_id]
        if event:
            sql, args = sql + " AND event=?", args + [event]
        with self.transaction() as c:
            rows = self._exec(c, sql + " ORDER BY created_at", tuple(args)).fetchall()
        return [{"case_id": r[0], "event": r[1], **json.loads(r[2]), "created_at": r[3]} for r in rows]

    # ---- raw messages ------------------------------------------------------

    def add_raw(self, user_ref: str, case_id: str | None, direction: str, kind: str, content: str) -> str:
        message_id = "msg_" + uuid4().hex[:16]
        with self.transaction() as c:
            self._exec(c, "INSERT INTO case_raw_messages VALUES (?,?,?,?,?,?,?)",
                       (message_id, user_ref, case_id, direction, kind, content, now_bkk().isoformat()))
        return message_id

    def raw(self, message_id: str) -> str | None:
        with self.transaction() as c:
            row = self._exec(c, "SELECT content FROM case_raw_messages WHERE message_id=?", (message_id,)).fetchone()
        return row[0] if row else None

    def raw_location(self, message_id: str, user_ref: str, case_id: str):
        """The pin of one location message, only for its own user and case."""
        with self.transaction() as c:
            row = self._exec(c, "SELECT content FROM case_raw_messages WHERE message_id=? AND user_ref=? "
                                "AND case_id=? AND kind='location' AND direction='in'",
                             (message_id, user_ref, case_id)).fetchone()
        if not row:
            return None
        lat, _, lon = row[0].partition(",")
        return Location(latitude=float(lat), longitude=float(lon))

    def attach_raw(self, message_id: str, case_id: str) -> None:
        with self.transaction() as c:
            self._exec(c, "UPDATE case_raw_messages SET case_id=? WHERE message_id=? AND case_id IS NULL", (case_id, message_id))

    # ---- LINE webhook idempotency -----------------------------------------

    def receipt(self, event_id: str) -> dict | None:
        with self.transaction() as c:
            row = self._exec(c, "SELECT response FROM webhook_receipts WHERE event_id=?", (event_id,)).fetchone()
        return json.loads(row[0]) if row and row[0] else None

    def record_receipt(self, event_id: str, response: dict) -> None:
        with self.transaction() as c:
            self._exec(c, "INSERT INTO webhook_receipts VALUES (?,?) ON CONFLICT(event_id) DO UPDATE SET response=excluded.response",
                       (event_id, json.dumps(response, ensure_ascii=False)))


def parse_time(value: str | datetime) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(value)


def priority_reason(value) -> str:
    """Read historical JSON reasons and current plain text without rewriting rows."""
    if not value:
        return INSUFFICIENT_REASON
    try:
        parsed = json.loads(value)
    except (ValueError, TypeError):
        return value
    return "; ".join(parsed) if isinstance(parsed, list) else parsed
