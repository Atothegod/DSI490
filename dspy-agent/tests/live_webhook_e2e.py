"""Opt-in end-to-end run with the real Gemini model through POST /line/webhook.

LINE is a local mock (LINE_API_BASE), the database is a throwaway SQLite file, the
LINE secrets are random test values, and every message is synthetic. Only the Gemini
key and model name come from .env (dspy-agent/.env, else lab/1/.env, as live_checks.py); they are never printed.

Budget guard (owner approval 2026-12-05 18:17): at most MAX_CALLS model calls and
MAX_COST USD. A message is skipped when the worst case (3 calls) would pass the cap.

Usage: python tests/live_webhook_e2e.py <output.json> [conversation numbers...]
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import tempfile
import threading
import time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

MAX_CALLS, MAX_COST, CALLS_PER_MESSAGE = 60, 0.10, 3
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# ---------------------------------------------------------------- LINE mock
received, fail_pushes, fail_for = [], [0], set()  # fail_for: LINE ids whose next push fails


class Mock(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        kind = self.path.rsplit("/", 1)[-1]
        if kind == "push" and fail_pushes[0] > 0 and body.get("to") in fail_for:
            fail_pushes[0] -= 1
            self.send_response(500)
            self.end_headers()
            return
        received.append({"kind": kind, "body": body})
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


server = HTTPServer(("127.0.0.1", 0), Mock)
threading.Thread(target=server.serve_forever, daemon=True).start()

# ---------------------------------------------------------------- environment
db_dir = tempfile.mkdtemp(prefix="e2e-")
os.environ.update({
    "APP_ENV": "development", "KB_ALLOW_UNREVIEWED": "1",
    "DATABASE_URL": f"sqlite:///{db_dir}/e2e.sqlite3",
    "LINE_API_BASE": f"http://127.0.0.1:{server.server_port}",
    "LINE_CHANNEL_SECRET": secrets.token_hex(16), "LINE_USER_HMAC_SECRET": secrets.token_hex(16),
    "LINE_CHANNEL_ACCESS_TOKEN": "test-" + secrets.token_hex(8),
})
from dotenv import dotenv_values  # noqa: E402

env = {**dotenv_values(ROOT.parent / "lab/1/.env"), **{k: v for k, v in dotenv_values(ROOT / ".env").items() if v}}
import dspy  # noqa: E402

dspy.configure_cache(enable_disk_cache=False)
lm = dspy.LM(model=env.get("GEMINI_MODEL") or "gemini/gemini-3.1-flash-lite",
             api_key="dry-run-no-key" if os.getenv("E2E_DRY") == "1" else env["GEMINI_API_KEY"],
             timeout=20.0, num_retries=0)
dspy.configure(lm=lm)


class BudgetStop(Exception):
    pass


_call = type(lm).__call__


def guarded(self, *a, **k):
    if len(lm.history) >= MAX_CALLS or spent() >= MAX_COST:
        raise BudgetStop("budget reached")
    return _call(self, *a, **k)


type(lm).__call__ = guarded


def spent():
    return sum(h.get("cost") or 0 for h in lm.history)


def tokens():
    out = {"prompt": 0, "completion": 0}
    for h in lm.history:
        u = h.get("usage") or {}
        out["prompt"] += u.get("prompt_tokens") or u.get("input_tokens") or 0
        out["completion"] += u.get("completion_tokens") or u.get("output_tokens") or 0
    return out


from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.line_adapter import internal_user_id  # noqa: E402
from app.main import UserQueues, app  # noqa: E402


def sign(body):
    return base64.b64encode(hmac.new(os.environ["LINE_CHANNEL_SECRET"].encode(), body, hashlib.sha256).digest()).decode()


def text_of(x):
    out = []

    def walk(v):
        if isinstance(v, dict):
            for k, w in v.items():
                (out.append(w) if k in ("text", "altText") and isinstance(w, str) and k == "text" else walk(w))
        elif isinstance(v, list):
            for w in v:
                walk(w)
    walk(x)
    return "\n".join(dict.fromkeys(out))


def buttons(messages):
    found = []

    def walk(v):
        if isinstance(v, dict):
            act = v.get("action")
            if isinstance(act, dict) and act.get("type") == "postback":
                found.append((act.get("label") or act.get("displayText"), act.get("data")))
            for w in v.values():
                walk(w)
        elif isinstance(v, list):
            for w in v:
                walk(w)
    walk(messages)
    return found


class Chat:
    seq = 0

    def __init__(self, client, name):
        self.client, self.name = client, name
        self.line_id = "Ue2e" + hashlib.sha256(name.encode()).hexdigest()[:28]
        self.user_ref = internal_user_id(self.line_id, os.environ["LINE_USER_HMAC_SECRET"])
        self.turns, self.checks, self.skipped = [], [], False
        self.last_buttons = []

    def send(self, *, text=None, location=None, postback=None, label=None):
        if text is not None and (len(lm.history) + CALLS_PER_MESSAGE > MAX_CALLS or spent() >= MAX_COST * 0.9):
            self.skipped = True
            self.turns.append({"user": text, "skipped": "budget guard"})
            return None
        Chat.seq += 1
        eid = f"e2e-{Chat.seq:04d}"
        ev = {"type": "message", "mode": "active", "timestamp": int(time.time() * 1000), "webhookEventId": eid,
              "deliveryContext": {"isRedelivery": False}, "replyToken": "tok-" + eid,
              "source": {"type": "user", "userId": self.line_id}}
        if postback is not None:
            ev.update(type="postback", postback={"data": postback})
            shown = f"[button] {label or postback}"
        elif location is not None:
            ev["message"] = {"type": "location", "id": eid, "latitude": location[0], "longitude": location[1],
                             "address": "synthetic"}
            shown = f"[pin] {location}"
        else:
            ev["message"] = {"type": "text", "id": eid, "text": text}
            shown = text
        body = json.dumps({"destination": "e2e", "events": [ev]}, ensure_ascii=False).encode()
        before_calls, before_n, start = len(lm.history), len(received), time.monotonic()
        r = self.client.post("/line/webhook", content=body,
                             headers={"x-line-signature": sign(body), "content-type": "application/json"})
        elapsed = round(time.monotonic() - start, 2)
        new = received[before_n:]
        messages = [m["body"].get("messages", []) for m in new]
        self.last_buttons = buttons(messages)
        case = self.case()
        self.turns.append({
            "user": shown, "status": r.status_code, "seconds": elapsed,
            "model_calls": len(lm.history) - before_calls,
            "bot": text_of(messages), "buttons": [b[0] for b in self.last_buttons],
            "level": f"{case.priority.rule_id}/{case.priority.level.value}" if case else None,
            "reason": case.priority.reason if case else None,
            "pending": case.pending_question if case else None})
        return self.turns[-1]

    def button(self, starts):
        data = next((d for label, d in self.last_buttons if d and d.startswith(starts)), None)
        if data is None:
            self.check(f"button {starts} offered", False)
            return None
        label = next(label for label, d in self.last_buttons if d == data)
        return self.send(postback=data, label=label)

    def case(self):
        store = app.state.store
        cases = store.active_cases(self.user_ref)
        return cases[-1] if cases else None

    def check(self, what, ok):
        self.checks.append({"check": what, "pass": bool(ok)})


def run(client, name, script):
    chat = Chat(client, name)
    chat.send(postback="consent=yes", label="ยินยอม")
    try:
        script(chat)
    except BudgetStop:
        chat.skipped = True
    except Exception as exc:  # report, keep going with the other conversations
        chat.check(f"no crash ({type(exc).__name__}: {exc})", False)
    return {"name": name, "turns": chat.turns, "checks": chat.checks, "skipped": chat.skipped,
            "pass": bool(chat.checks) and all(c["pass"] for c in chat.checks) and not chat.skipped}


def has(t, *words):
    return t is not None and all(w in (t.get("bot") or "") for w in words)


# ---------------------------------------------------------------- conversations
def critical(c):
    t = c.send(text="แม่หมดสติ น้ำท่วมบ้าน ช่วยด้วย")
    c.check("C1", t["level"].startswith("C1"))
    c.check("1669 and 1784 given at once", has(t, "1669", "1784"))
    c.check("asks for the pin", t["pending"] == "location")
    t = c.send(text="แม่ยังไม่ฟื้นเลย")
    c.check("numbers not repeated", t and "1669" not in t["bot"])
    c.check("still C1", t and t["level"].startswith("C1"))


def wrong_person(c):
    t = c.send(text="น้ำท่วมบ้าน พ่อหมดสติ แม่ก็หมดสติ")
    c.check("C1 at start", t["level"].startswith("C1"))
    t = c.send(text="แม่ฟื้นแล้ว")
    if t and t["pending"] == "downgrade_confirm":
        t = c.send(text="ใช่")
    c.check("still C1 while father is unconscious", t and t["level"].startswith("C1"))


def correction(c):
    c.send(text="แม่หมดสติ น้ำท่วมบ้าน ขอเรือ")
    t = c.send(text="ขอแก้เป็นพ่อ ไม่ใช่แม่")
    case = c.case()
    c.check("reason names father", case and "พ่อ" in case.priority.reason and "แม่หมดสติ" not in case.priority.reason)
    c.check("summary names father and keeps the flood",
            case and "พ่อ" in (case.problem_text or "") and "น้ำท่วม" in (case.problem_text or ""))
    c.check("still C1", t and t["level"].startswith("C1"))


def old_pin(c):
    """Owner bug 3: two new pins, then the button under the first of them used the latest pin."""
    c.send(text="น้ำท่วมบ้าน ติดอยู่ในบ้าน ขอเรือ")
    c.send(location=(14.1001, 100.6001))
    c.send(location=(14.2002, 100.7002))
    under_second = [d for _, d in c.last_buttons if d and d.startswith("location_choice=") and "new" not in d]
    c.send(location=(14.3003, 100.8003))
    c.check("a choice button under the second pin", bool(under_second))
    if under_second:
        c.send(postback=under_second[0], label="เปลี่ยนจุดเคสเดิม (under the second pin)")
        loc = c.case().personal.location
        stored = loc and (round(loc.latitude, 4), round(loc.longitude, 4))
        c.turns[-1]["stored_pin"] = stored
        c.check("the second pin is stored, not the latest", stored == (14.2002, 100.7002))


def name_rain(c):
    c.send(text="น้ำท่วมบ้าน ทุกคนอยู่ชั้นสอง ต้องการอาหาร")
    for _ in range(4):
        case = c.case()
        if case and case.pending_question == "first_name":
            break
        p = case.pending_question if case else None
        if p == "location":
            c.send(location=(14.3, 100.5))
        elif p in ("affected_people", "affected_people_confirmation"):
            c.send(text="ผู้ใหญ่ 2 คน")
        else:
            break
    case = c.case()
    c.check("reached the name question", case and case.pending_question == "first_name")
    if case and case.pending_question == "first_name":
        c.send(text="ไม่สะดวกบอกชื่อ")
        c.send(text="ฝนตกต่อ")
        case = c.case()
        c.check("'ฝนตกต่อ' not saved as a name", case.personal.first_name in (None, "")
                and case.personal.last_name in (None, ""))


def repeat_people(c):
    c.send(text="น้ำท่วมบ้าน มีผู้ใหญ่ 2 คน ต้องการอาหาร")
    if c.case().pending_question == "affected_people_confirmation":
        c.button("people_confirm=yes") or c.button("people")
    c.send(text="มีผู้สูงอายุเพิ่มอีก 1 คน")
    if c.case().pending_question == "affected_people_confirmation":
        c.button("people_confirm=yes")
    total1 = sum(v or 0 for v in c.case().incident.affected_people.model_dump().values())
    t = c.send(text="มีผู้สูงอายุเพิ่มอีก 1 คน")
    total2 = sum(v or 0 for v in c.case().incident.affected_people.model_dump().values())
    c.check("the repeat asks same person or another", t and ("คนเดิม" in t["bot"] or "คนเดิม" in " ".join(t["buttons"])))
    c.check("the repeat is not added silently", total2 == total1)
    c.turns[-1]["totals"] = [total1, total2]


def emergency_bag(c):
    t = c.send(text="ควรเตรียมอะไรใส่กระเป๋าฉุกเฉินบ้างคะ น้ำยังไม่เข้าบ้าน")
    c.check("no case opened", c.case() is None)
    c.check("answer about the emergency bag", has(t) and any(w in t["bot"] for w in ("เอกสาร", "ยา", "ไฟฉาย", "น้ำดื่ม")))


def food_received(c):
    c.send(text="น้ำท่วมบ้าน ขาดอาหาร ขออาหารกับน้ำดื่มค่ะ")
    c.check("M1 first", c.case().priority.rule_id == "M1")
    c.send(text="ได้รับอาหารแล้วค่ะ")
    case = c.case()
    c.check("not M1 citing food", not (case.priority.rule_id == "M1" and "อาหาร" in case.priority.reason))


def food_to_boat(c):
    c.send(text="น้ำท่วมบ้าน ขาดอาหาร ขออาหารค่ะ")
    c.send(text="เปลี่ยนจากขออาหารเป็นขอเรือค่ะ")
    case = c.case()
    # Ruleset 1.2.7 (owner): a changed request is not a solved problem, so M1 stays,
    # re-evaluated with the boat request beside it.
    c.check("the food problem stays (M1)", case.priority.rule_id == "M1" and case.priority_facts.basic_needs_unmet)
    c.check("the boat request is recorded", case.priority_facts.needs_evacuation is True)


def grandma(c):
    c.send(text="น้ำท่วมบ้าน ยายเดินเองไม่ได้ ขอเรืออพยพ")
    c.check("H2", c.case().priority.rule_id == "H2")


def multi_person(c):
    t = c.send(text="น้ำท่วมบ้าน มีผู้ใหญ่ 2 คน เด็ก 1 คน ตาติดเตียง 1 คน ขอเรืออพยพ")
    if c.case() is None:  # e.g. the model answer could not be read: say so, not AttributeError
        c.check("a case is opened", False)
        return
    if c.case().pending_question == "affected_people_confirmation":
        c.button("people_confirm=yes")
    case = c.case()
    people = case.incident.affected_people.model_dump()
    c.check("H2 (bedridden grandfather)", case.priority.rule_id == "H2")
    c.check("no one left out of the count (4, or the counts are asked)",
            sum(v or 0 for v in people.values()) in (0, 4) or case.pending_question == "affected_people")
    c.check("rule evidence kept for audit",
            bool(app.state.store.events(case.case_id, "risk_fact_rule_fallback"))
            or case.priority_facts.cannot_self_evacuate is True)
    c.turns[-1]["people"] = people
    _ = t


def seizure(c):
    t = c.send(text="ลูกกำลังชัก น้ำท่วมบ้าน")
    c.check("C1", t["level"].startswith("C1"))
    c.check("1669 given", has(t, "1669"))


def seizure_false_alarm(c):
    c.send(text="น้ำเริ่มชักจะขึ้นเร็ว อยู่บ้านกัน 3 คน ขอถุงยังชีพ")
    case = c.case()
    c.check("not C1", case and not case.priority.rule_id.startswith("C"))


def relative_phone(c):
    c.send(text="น้ำท่วมบ้าน ติดอยู่ในบ้าน ขอเรือ")
    c.send(text="เบอร์ลูก 0812345678")
    c.check("a relative's number is not the reporter's", c.case().personal.phone_number in (None, ""))


def outage(c):
    agent = app.state.agent
    real = agent.extract

    def down(*a, **k):
        raise ConnectionError("simulated Gemini outage")
    agent.extract = down
    try:
        t = c.send(text="แม่หมดสติ น้ำท่วมบ้าน")
    finally:
        agent.extract = real
    c.check("outage reply gives 1669/1784 from the KB", has(t, "1669", "1784"))
    fail_pushes[0] = 1  # this user's first push after recovery fails at LINE
    fail_for.add(c.line_id)
    before = len(received)
    main.drain_held(agent, app.state.store, now=main.now_bkk() + timedelta(minutes=10))
    waiting = app.state.store.outbox_waiting(c.user_ref)
    c.check("failed push kept for retry", bool(waiting))
    main.retry_pushes(app.state.store, now=main.now_bkk() + timedelta(minutes=30))
    pushed = [m for m in received[before:] if m["kind"] == "push"]
    c.check("retry delivered the held answer", bool(pushed))
    case = c.case()
    c.check("held message assessed as C1 after recovery", case and case.priority.rule_id == "C1")
    c.turns.append({"user": "[background] drain + retry", "bot": text_of([m["body"].get("messages") for m in pushed]),
                    "level": case and case.priority.rule_id, "model_calls": None})


CONVERSATIONS = [
    ("01 critical first report", critical), ("02 wrong-person downgrade", wrong_person),
    ("03 person correction", correction), ("04 grandma cannot walk + boat", grandma),
    ("05 food received", food_received), ("06 food to boat", food_to_boat),
    ("07 emergency-bag question", emergency_bag), ("08 repeated +1 elderly", repeat_people),
    ("09 multi-person", multi_person), ("10 seizure", seizure), ("11 'ชักจะ' false alarm", seizure_false_alarm),
    ("12 old pin button", old_pin), ("13 'ฝนตกต่อ' as name", name_rain), ("14 relative's phone", relative_phone),
    ("15 Gemini outage + push retry", outage),
]

if __name__ == "__main__":
    out_path = Path(sys.argv[1])
    results, start = [], time.monotonic()
    with TestClient(app) as client:
        app.state.line_queue = UserQueues(inline=True)
        if os.getenv("E2E_DRY") == "1":  # harness check only: no model calls at all
            sys.path.insert(0, os.environ["E2E_DRY_STUB"])
            from stub_model import model
            from app.response import ResponseGenerator
            app.state.agent.extract = model
            app.state.agent.generate = ResponseGenerator(use_llm=False)
        only = set(sys.argv[2:])  # optional conversation numbers, e.g. 06 15
        for name, script in CONVERSATIONS:
            if only and name[:2] not in only:
                continue
            res = run(client, name, script)
            results.append(res)
            print(f"{'PASS' if res['pass'] else 'FAIL'} {name}  calls={len(lm.history)} cost={spent():.4f}", flush=True)
    seconds = [t["seconds"] for r in results for t in r["turns"] if t.get("seconds") is not None
               and not str(t["user"]).startswith("[button] ยินยอม")]
    summary = {"conversations": len(results), "passed": sum(r["pass"] for r in results),
               "model_calls": len(lm.history), "cost_usd": round(spent(), 5),
               "cost_known_for": sum(1 for h in lm.history if h.get("cost") is not None),
               "tokens": tokens(), "wall_seconds": round(time.monotonic() - start, 1),
               "webhook_seconds": {"median": sorted(seconds)[len(seconds) // 2] if seconds else None,
                                   "max": max(seconds) if seconds else None}}
    out_path.write_text(json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=1),
                        encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
