"""
FastAPI ของ Agent 1 (Flood Incident Intake & Support)

POST /chat                  ส่งข้อความ / ตำแหน่ง / การกดปุ่ม ของผู้ใช้ 1 ครั้ง (ใช้ทดสอบโดยไม่ผ่าน LINE)
GET  /dev/chat              หน้าแชตจำลอง LINE เรียก /chat (ปุ่ม Quick Reply, ส่งตำแหน่ง, ดูสถานะเคส)
POST /line/webhook          LINE Messaging API ตอบผ่าน Reply API
POST /cases/{case_id}/close เจ้าหน้าที่หลังบ้านปิดเคส (ต้องใช้ admin token) — Agent 1 ไม่ปิดเคสเอง
GET  /health

Pipeline ไม่เรียก API นี้ แต่อ่าน Confirmed Version จาก View pipeline_confirmed_cases ใน PostgreSQL โดยตรง
Background job ส่งข้อความเตือน Draft 1 ครั้งผ่าน LINE Push เมื่อผู้ใช้เงียบครบ 30 นาที
"""

import hmac
import json
import logging
import os
import secrets
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, contextmanager
from dataclasses import asdict
from datetime import timedelta
from pathlib import Path

import dspy
import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator

from .agent import Agent1
from .knowledge import DEFAULT_THRESHOLD, KnowledgeBase, missing_emergency_contacts
from .response import ResponseGenerator
from .schemas import TurnOutput, now_bkk
from .store import Store

load_dotenv()
log = logging.getLogger("agent1")

APP_DIR = Path(__file__).resolve().parent
DEFAULT_MODEL = "gemini/gemini-3.1-flash-lite"
LINE_API = "https://api.line.me/v2/bot/message"


def line_api() -> str:
    """LINE_API_BASE points the bot at a local LINE mock for verification runs."""
    return os.getenv("LINE_API_BASE", LINE_API).rstrip("/")


class EventLocks:
    """Serialize duplicate webhook IDs through delivery, and release unused locks."""
    def __init__(self):
        self.guard = threading.Lock()
        self.entries = {}

    @contextmanager
    def hold(self, key):
        with self.guard:
            entry = self.entries.setdefault(key, [threading.Lock(), 0])
            entry[1] += 1
        try:
            with entry[0]:
                yield
        finally:
            with self.guard:
                entry[1] -= 1
                if entry[1] == 0:
                    del self.entries[key]


line_event_locks = EventLocks()
user_locks = EventLocks()  # one turn at a time per user; different users run in parallel

MAX_INBOX_ATTEMPTS = 3
STALE_INBOX_SECONDS = 120  # longer than any turn, including model timeouts


class UserQueues:
    """Run each user's LINE events in arrival order on a worker pool, so users
    do not wait for one another. inline=True runs them in the caller (tests)."""

    def __init__(self, workers: int | None = None, inline: bool = False):
        self.inline = inline
        self.guard = threading.Lock()
        self.queues: dict[str, deque] = {}
        self.scheduled: set[str] = set()
        self.pool = None if inline else ThreadPoolExecutor(
            max_workers=workers or int(os.getenv("LINE_WORKERS", "4")), thread_name_prefix="line")

    def submit(self, user_ref: str, event_id: str) -> None:
        with self.guard:
            if event_id in self.scheduled:
                return
            self.scheduled.add(event_id)
            if user_ref in self.queues:
                self.queues[user_ref].append(event_id)
                return
            self.queues[user_ref] = deque([event_id])
        if self.inline:
            self._drain(user_ref)
        else:
            self.pool.submit(self._drain, user_ref)

    def _drain(self, user_ref: str) -> None:
        while True:
            with self.guard:
                queue = self.queues[user_ref]
                if not queue:
                    del self.queues[user_ref]
                    return
                event_id = queue.popleft()
            try:
                process_inbox_event(event_id)
            except Exception as exc:  # never let one event stop the user's queue
                log.error("LINE event failed: %s", type(exc).__name__)
            finally:
                with self.guard:
                    self.scheduled.discard(event_id)

    def shutdown(self) -> None:
        if self.pool is not None:
            self.pool.shutdown(wait=True)


class LocationPayload(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class ChatRequest(BaseModel):
    """ส่งอย่างใดอย่างหนึ่ง: input_text, location หรือ postback (data ของปุ่ม เช่น consent=yes)"""

    user_id: str = Field(min_length=1, description="reporter_ref ห้ามใช้ LINE User ID ตรง ๆ")
    input_text: str | None = Field(default=None, min_length=1)
    location: LocationPayload | None = None
    postback: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _exactly_one(self) -> "ChatRequest":
        if sum(x is not None for x in (self.input_text, self.location, self.postback)) != 1:
            raise ValueError("ส่ง input_text, location หรือ postback อย่างใดอย่างหนึ่ง")
        return self

    def agent_kwargs(self) -> dict:
        if self.location is not None:
            return {"location": (self.location.latitude, self.location.longitude)}
        if self.postback is not None:
            return {"postback": self.postback}
        return {"text": self.input_text}


class CloseRequest(BaseModel):
    actor: str = Field(min_length=1)
    reason: str = Field(min_length=1)


def is_production() -> bool:
    """Fail closed: only APP_ENV=development turns the development features on."""
    return os.getenv("APP_ENV", "production").strip().lower() != "development"


def configure_dspy() -> str:
    if dspy.settings.lm is not None:  # ตั้งไว้แล้ว เช่น ตอนทดสอบ
        return getattr(dspy.settings.lm, "model", "configured")
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("Missing Gemini API key. Set GEMINI_API_KEY or GOOGLE_API_KEY.")
    model = os.getenv("GEMINI_MODEL", DEFAULT_MODEL)
    # No disk cache: diskcache has PYSEC-2026-2447 with no fixed release, and the cache
    # would keep people's messages on disk. DSPy's in-memory cache is unchanged.
    dspy.configure_cache(enable_disk_cache=False)
    dspy.configure(lm=dspy.LM(model=model, api_key=api_key,
                             timeout=float(os.getenv("GEMINI_TIMEOUT_SECONDS", "20")), num_retries=0))
    return model


def push_line(line_user_id: str, output: TurnOutput) -> None:
    from .line_adapter import build_messages
    token = os.environ["LINE_CHANNEL_ACCESS_TOKEN"]
    httpx.post(f"{line_api()}/push", headers={"Authorization": "Bearer " + token},
               json={"to": line_user_id, "messages": build_messages(output, style=os.getenv("LINE_MESSAGE_STYLE", "flex"))},
               timeout=10).raise_for_status()


MAX_PUSH_ATTEMPTS = 6
PUSH_BACKOFF = (1, 2, 4, 8, 16)  # minutes before the 2nd, 3rd, ... attempt


def _push_later(attempts: int, now) -> str:
    return (now + timedelta(minutes=PUSH_BACKOFF[min(attempts, len(PUSH_BACKOFF)) - 1])).isoformat()


def deliver(store: Store, user_ref: str, output: TurnOutput, now=None) -> None:
    """Push one background message. A failure is kept in push_outbox and retried later;
    a newer message waits behind an older one that has not gone out yet."""
    line_user_id = store.line_id(user_ref)
    if not (line_user_id and os.getenv("LINE_CHANNEL_ACCESS_TOKEN")):
        return
    now = now or now_bkk()
    if store.outbox_waiting(user_ref):
        store.outbox_add(user_ref, output.model_dump_json(), attempts=0, next_at=now.isoformat(), error=None)
        return
    try:
        push_line(line_user_id, output)
    except Exception as exc:
        log.warning("LINE push failed, kept for retry: %s", type(exc).__name__)
        store.outbox_add(user_ref, output.model_dump_json(), attempts=1, next_at=_push_later(1, now),
                         error=type(exc).__name__)


def retry_pushes(store: Store, now=None) -> None:
    now = now or now_bkk()
    for push_id, user_ref, payload, attempts in store.outbox_due(now.isoformat()):
        line_user_id = store.line_id(user_ref)
        try:
            push_line(line_user_id, TurnOutput.model_validate_json(payload))
        except Exception as exc:
            attempts += 1
            gave_up = attempts >= MAX_PUSH_ATTEMPTS
            store.outbox_retry(push_id, status="failed" if gave_up else "queued", attempts=attempts,
                               next_at=_push_later(attempts, now), error=type(exc).__name__)
            if gave_up:
                log.error("LINE push given up after %d attempts: %s", attempts, push_id)
            continue
        store.outbox_sent(push_id)


def send_reminders(agent: Agent1, store: Store) -> None:
    for user_ref, case_id, text in agent.due_reminders(hold=user_locks.hold):
        deliver(store, user_ref, TurnOutput(output_text=text, case_id=case_id))


def drain_held(agent: Agent1, store: Store, now=None) -> None:
    """Messages held during a Gemini outage are assessed when due; answers go out by push."""
    for user_ref, output in agent.drain_due(now=now, hold=user_locks.hold):
        deliver(store, user_ref, output, now=now)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if is_production():
        missing = [name for name in ("LINE_CHANNEL_SECRET", "LINE_USER_HMAC_SECRET", "LINE_CHANNEL_ACCESS_TOKEN")
                   if not os.getenv(name)]
        if missing:
            raise RuntimeError("Missing production LINE settings: " + ", ".join(missing))
        if os.getenv("KB_ALLOW_UNREVIEWED") == "1":
            raise RuntimeError("KB_ALLOW_UNREVIEWED=1 is not allowed in production")
    if os.getenv("LINE_API_BASE"):
        log.warning("LINE_API_BASE is set: LINE messages go to %s, not to LINE", line_api())
    app.state.model = configure_dspy()
    database_url = os.getenv("DATABASE_URL", "sqlite:///agent1.sqlite3")
    app.state.store = Store(database_url)
    app.state.local_inspector_token = (
        secrets.token_urlsafe(32)
        if not is_production() and os.getenv("LOCAL_CHAT_INSPECTOR") == "1" and database_url == "sqlite:///:memory:"
        else None
    )
    knowledge = KnowledgeBase(os.getenv("KNOWLEDGE_PATH", str(APP_DIR / "knowledge_th.csv")),
                              threshold=float(os.getenv("RAG_THRESHOLD", str(DEFAULT_THRESHOLD))),
                              allow_unreviewed=os.getenv("KB_ALLOW_UNREVIEWED") == "1")
    if is_production() and (absent := missing_emergency_contacts(knowledge)):
        # Emergency numbers come only from approved KB documents; without them the
        # bot could not give 1669/1784 to a critical case or during a Gemini outage.
        raise RuntimeError("No approved emergency contact in the Knowledge Base for: " + ", ".join(absent))
    if not knowledge.docs:
        log.warning("Knowledge Base ว่าง: ยังไม่มีเอกสารที่ผ่านผู้ตรวจ (ตั้ง KB_ALLOW_UNREVIEWED=1 เฉพาะตอนพัฒนา)")
    app.state.agent = Agent1(app.state.store, knowledge,
                             generator=ResponseGenerator(use_llm=os.getenv("ENABLE_RESPONSE_GENERATOR", "1") != "0"))
    app.state.line_queue = UserQueues()
    recover_inbox(stale_after_seconds=0)  # events left by a previous process
    stop = threading.Event()

    def background():
        tick = 0
        while not stop.wait(15):
            tick += 1
            try:
                recover_inbox()
            except Exception as exc:
                log.error("inbox recovery failed: %s", type(exc).__name__)
            try:
                retry_pushes(app.state.store)
            except Exception as exc:
                log.error("push retry job failed: %s", type(exc).__name__)
            try:
                drain_held(app.state.agent, app.state.store)
            except Exception as exc:
                log.error("held message job failed: %s", type(exc).__name__)
            if tick % 4:
                continue
            try:
                send_reminders(app.state.agent, app.state.store)
            except Exception as exc:
                log.error("reminder job failed: %s", type(exc).__name__)

    worker = threading.Thread(target=background, daemon=True)
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join(timeout=65)
        app.state.line_queue.shutdown()
        app.state.store.close()


app = FastAPI(title="DSI490 Flood Agent 1 API", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


def require_development():
    if is_production():
        raise HTTPException(status_code=404, detail="Not found")


@app.get("/openapi.json", include_in_schema=False, dependencies=[Depends(require_development)])
def openapi_schema() -> dict:
    return app.openapi()


@app.get("/docs", include_in_schema=False, dependencies=[Depends(require_development)])
def api_docs():
    return get_swagger_ui_html(openapi_url="/openapi.json", title=app.title)


@app.get("/redoc", include_in_schema=False, dependencies=[Depends(require_development)])
def api_redoc():
    return get_redoc_html(openapi_url="/openapi.json", title=app.title)


@app.get("/health")
def health(response: Response) -> dict[str, str]:
    # Checks the database for real; 503 lets Docker or a load balancer act on it.
    db_ok = app.state.store.ping()
    if not db_ok:
        response.status_code = 503
    return {"status": "ok" if db_ok else "degraded", "model": app.state.model,
            "database": "ok" if db_ok else "unavailable"}


def require_test_access(authorization: str | None = Header(default=None)):
    if is_production():
        require_admin(authorization)


@app.post("/chat", response_model=TurnOutput, dependencies=[Depends(require_test_access)])
def chat(payload: ChatRequest) -> TurnOutput:
    with user_locks.hold(payload.user_id):
        try:
            return app.state.agent.handle(payload.user_id, **payload.agent_kwargs())
        except Exception as exc:
            # ไม่ใส่ข้อความผู้ใช้ใน log เพราะอาจมีข้อมูลส่วนบุคคล
            log.error("chat failed: %s", type(exc).__name__)
            raise HTTPException(status_code=502, detail=f"Agent failed: {type(exc).__name__}") from exc


@app.get("/dev/chat", include_in_schema=False)
def dev_chat(request: Request) -> FileResponse:
    """หน้าแชตจำลอง LINE สำหรับทดสอบ เรียก POST /chat เหมือนกัน"""
    if is_production():
        raise HTTPException(status_code=404, detail="Not found")
    response = FileResponse(APP_DIR / "static" / "chat.html")
    response.headers["Cache-Control"] = "no-store"
    token = getattr(app.state, "local_inspector_token", None)
    if token and request.client and request.client.host in {"127.0.0.1", "::1"}:
        response.set_cookie("local_chat_inspector", token, httponly=True, samesite="strict", path="/dev")
    return response


def require_local_inspector(request: Request):
    if is_production():
        raise HTTPException(status_code=404, detail="Not found")
    token = getattr(app.state, "local_inspector_token", None)
    if not token:
        raise HTTPException(status_code=404, detail="Local inspector is disabled")
    supplied = request.cookies.get("local_chat_inspector", "")
    if (not request.client or request.client.host not in {"127.0.0.1", "::1"}
            or not hmac.compare_digest(supplied, token)):
        raise HTTPException(status_code=403, detail="Forbidden")


def inspection_priority(payload: str) -> dict | None:
    priority = json.loads(payload).get("priority")
    if priority and priority.get("rule_id") == "P1":
        return {**{k: v for k, v in priority.items() if k != "level"}, "status": "pending_assessment"}
    return priority


@app.get("/dev/inspector", dependencies=[Depends(require_local_inspector)], include_in_schema=False)
def local_inspector(user_id: str, response: Response):
    """Read actual draft/confirmed rows from the disposable localhost test DB."""
    response.headers["Cache-Control"] = "no-store"
    with user_locks.hold(user_id):
        store = app.state.store
        with store.transaction() as cursor:
            rows = store._exec(cursor,
                "SELECT d.case_id, d.draft_rev, c.intake_status, d.payload, s.payload FROM case_drafts d "
                "JOIN cases c ON c.case_id=d.case_id JOIN case_slots s ON s.case_id=c.case_id "
                "WHERE c.user_ref=? ORDER BY c.seq", (user_id,)).fetchall()
            drafts = [{"case_id": row[0], "draft_rev": row[1], "intake_status": row[2],
                       "incident": json.loads(row[3])["incident"],
                       "problem_display": json.loads(row[3]).get("problem_display"),
                       "priority": inspection_priority(row[3]),
                       "risk_facts": json.loads(row[3]).get("priority_facts"),
                       "risk_fact_evidence": json.loads(row[3]).get("risk_fact_evidence", {}),
                       "context_subject": json.loads(row[4]).get("context_subject"),
                       "context_complete": json.loads(row[4]).get("context_complete", False),
                       "help_status": json.loads(row[4]).get("help_status", "missing"),
                       "consultation_active": json.loads(row[4]).get("consultation_active", False),
                       "pending_people_confirmation": json.loads(row[4]).get("pending_people_confirmation")} for row in rows]
            contacts = store._exec(cursor,
                "SELECT p.case_id,p.first_name,p.last_name,p.phone_number FROM case_personal_data p "
                "JOIN cases c ON c.case_id=p.case_id WHERE c.user_ref=? ORDER BY c.seq", (user_id,)).fetchall()
            confirmed_contacts = store._exec(cursor,
                "SELECT p.case_id,p.version,p.first_name,p.last_name,p.phone_number FROM pipeline_case_contacts p "
                "JOIN cases c ON c.case_id=p.case_id WHERE c.user_ref=? ORDER BY c.seq", (user_id,)).fetchall()
        ids = {draft["case_id"] for draft in drafts}
        pipeline = [row for row in store.pipeline_rows() if row["case_id"] in ids]
        return {"user_id": user_id, "database": "SQLite (temporary)", "drafts": drafts,
                "pipeline": pipeline,
                "draft_contacts": [dict(zip(("case_id", "first_name", "last_name", "phone_number"), row)) for row in contacts],
                "confirmed_contacts": [dict(zip(("case_id", "version", "first_name", "last_name", "phone_number"), row)) for row in confirmed_contacts]}


def require_admin(authorization: str | None = Header(default=None)):
    token = os.getenv("AGENT_ADMIN_TOKEN")
    if not token:
        raise HTTPException(status_code=503, detail="Admin access is not configured")
    if not authorization or not hmac.compare_digest(authorization, "Bearer " + token):
        raise HTTPException(status_code=403, detail="Forbidden")


@app.get("/dev/database", dependencies=[Depends(require_development), Depends(require_admin)], include_in_schema=False)
def dev_database(user_id: str):
    """อ่านแถวที่บันทึกจริง เฉพาะผู้ใช้ที่เลือก สำหรับผู้ดูแลหน้าทดสอบ"""
    with user_locks.hold(user_id):
        store = app.state.store
        tables = {}
        with store.transaction() as c:
            queries = {
                "users": ("SELECT * FROM users WHERE user_ref=?", (user_id,)),
                "cases": ("SELECT * FROM cases WHERE user_ref=?", (user_id,)),
                "case_raw_messages": ("SELECT * FROM case_raw_messages WHERE user_ref=? ORDER BY created_at", (user_id,)),
            }
            for name in ("case_personal_data", "case_drafts", "case_slots", "case_versions",
                         "case_version_contacts", "case_events", "pipeline_confirmed_cases", "pipeline_confirmed_cases_v2",
                         "pipeline_confirmed_cases_v3", "pipeline_confirmed_cases_v4", "pipeline_case_contacts"):
                queries[name] = (f"SELECT * FROM {name} WHERE case_id IN (SELECT case_id FROM cases WHERE user_ref=?)", (user_id,))
            for name, (sql, args) in queries.items():
                cursor = store._exec(c, sql, args)
                columns = [column[0] for column in cursor.description]
                tables[name] = [dict(zip(columns, row)) for row in cursor.fetchall()]
        return {"database": "PostgreSQL" if store.postgres else "SQLite", "user_id": user_id, "tables": tables}


@app.post("/cases/{case_id}/close", dependencies=[Depends(require_admin)])
def close_case(case_id: str, payload: CloseRequest):
    case = app.state.store.load_case(case_id)
    if case is None:
        raise HTTPException(status_code=404, detail="Unknown or already closed case")
    with user_locks.hold(case.user_ref):
        if not app.state.agent.close_case(case_id, actor=payload.actor, reason=payload.reason):
            raise HTTPException(status_code=404, detail="Unknown or already closed case")
    return {"closed": True}


def _run_turn(event) -> TurnOutput | None:
    """The agent turn for one event, at most once: its output is kept in
    webhook_receipts, so a retry reuses it instead of running the turn again."""
    store, agent = app.state.store, app.state.agent
    with user_locks.hold(event.user_id):
        cached = store.receipt(event.event_id)
        if cached and cached.get("delivered"):
            return None
        store.set_line_id(event.user_id, event.line_user_id)
        if cached:
            output = TurnOutput.model_validate(cached["output"])
        elif event.kind == "unsupported":
            output = TurnOutput(output_text=agent.t["unsupported_message"])
        else:
            try:
                output = agent.handle(event.user_id, **event.agent_kwargs())
            except Exception as exc:
                log.error("LINE processing failed: %s", type(exc).__name__)
                # Deterministic reply with approved emergency channels; a fresh
                # user message can retry. Never log message content.
                output = agent.fallback_output()
        store.record_receipt(event.event_id, {"output": output.model_dump(mode="json"), "delivered": False})
    return output


def _send_line(event, output: TurnOutput) -> None:
    """Reply with the event's token; if LINE rejects it (expired after a delay or a
    restart), push to the user instead. Network errors raise so the event is retried."""
    from .line_adapter import build_messages
    token = os.environ["LINE_CHANNEL_ACCESS_TOKEN"]
    messages = build_messages(output, style=os.getenv("LINE_MESSAGE_STYLE", "flex"))
    if event.reply_token:
        response = httpx.post(f"{line_api()}/reply", headers={"Authorization": "Bearer " + token},
                              json={"replyToken": event.reply_token, "messages": messages}, timeout=10)
        if response.status_code != 400 or not event.line_user_id:
            response.raise_for_status()
            return
    push_line(event.line_user_id, output)


def process_inbox_event(event_id: str) -> None:
    from .line_adapter import LineInput
    store = app.state.store
    with line_event_locks.hold(event_id):
        status = store.inbox_status(event_id)
        if status and status[0] == "queued" and status[1] >= MAX_INBOX_ATTEMPTS:
            log.error("LINE event dropped after %s attempts", status[1])
            store.inbox_finish(event_id, "failed", "max attempts")
            return
        claim = store.inbox_claim(event_id)
        if claim is None:
            return  # done, failed, or another worker has it
        payload = claim["payload"]
        event = LineInput(**{**payload, "location": tuple(payload["location"]) if payload.get("location") else None})
        try:
            output = _run_turn(event)
            if output is not None:
                _send_line(event, output)
                store.record_receipt(event_id, {"output": output.model_dump(mode="json"), "delivered": True})
            store.inbox_finish(event_id, "done")
        except Exception as exc:
            log.error("LINE event will be retried: %s", type(exc).__name__)
            store.inbox_release(event_id, type(exc).__name__)


def recover_inbox(stale_after_seconds: float = STALE_INBOX_SECONDS) -> None:
    """Queue again events that a crashed worker or process left behind."""
    cutoff = (now_bkk() - timedelta(seconds=stale_after_seconds)).isoformat()
    for event_id, user_ref in app.state.store.inbox_recoverable(cutoff):
        app.state.line_queue.submit(user_ref, event_id)


@app.post("/line/webhook")
async def line_webhook(request: Request, x_line_signature: str | None = Header(default=None)):
    """Verify, store each event durably, answer 200 at once; workers do the rest."""
    from starlette.concurrency import run_in_threadpool

    from .line_adapter import parse_webhook, verify_signature
    body = await request.body()
    secret, salt, token = (os.getenv(k) for k in ("LINE_CHANNEL_SECRET", "LINE_USER_HMAC_SECRET", "LINE_CHANNEL_ACCESS_TOKEN"))
    if not all((secret, salt, token)):
        raise HTTPException(status_code=503, detail="LINE is not configured")
    if not verify_signature(secret, body, x_line_signature):
        raise HTTPException(status_code=403, detail="Invalid signature")
    try:
        events = parse_webhook(json.loads(body), salt=salt)
    except (ValueError, KeyError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid webhook")

    def accept():
        store = app.state.store
        for event in events:
            if not event.event_id or event.kind == "unfollow" or not event.reply_token:
                continue
            store.inbox_add(event.event_id, event.user_id, asdict(event))
            status = store.inbox_status(event.event_id)
            if status and status[0] == "queued":  # new, or a redelivery of one waiting to retry
                app.state.line_queue.submit(event.user_id, event.event_id)

    await run_in_threadpool(accept)
    return {"ok": True}
