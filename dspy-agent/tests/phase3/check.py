"""Phase 3 checks, run inside the agent container (python - PHASE < check.py).
Prints one JSON line per check. Secrets are read from the environment, never printed."""
import base64, hashlib, hmac, json, os, sys, time
import httpx

APP, MOCK = "http://127.0.0.1:8000", "http://line-mock:8080"
ADMIN = {"Authorization": "Bearer " + os.environ["AGENT_ADMIN_TOKEN"]}


def report(name, ok, **info):
    print(json.dumps({"check": name, "pass": bool(ok), **info}, ensure_ascii=False), flush=True)


def received():
    return httpx.get(MOCK + "/_received").json()


def text_of(msg):
    """Flatten a LINE message (text or flex) to its text."""
    out = []
    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ("text", "altText") and isinstance(v, str):
                    out.append(v)
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(msg)
    return " ".join(out)


def webhook(events, sign=True):
    body = json.dumps({"destination": "verify", "events": events}, ensure_ascii=False).encode()
    sig = base64.b64encode(hmac.new(os.environ["LINE_CHANNEL_SECRET"].encode(), body, hashlib.sha256).digest()).decode()
    start = time.monotonic()
    r = httpx.post(APP + "/line/webhook", content=body,
                   headers={"x-line-signature": sig if sign else "bad", "content-type": "application/json"}, timeout=10)
    return r, time.monotonic() - start


def msg(eid, text, user="Uverify1", token=None):
    return {"type": "message", "mode": "active", "timestamp": int(time.time() * 1000), "webhookEventId": eid,
            "deliveryContext": {"isRedelivery": False}, "replyToken": token or "tok-" + eid,
            "source": {"type": "user", "userId": user}, "message": {"type": "text", "id": eid, "text": text}}


def postback(eid, data, user="Uverify1"):
    return {"type": "postback", "mode": "active", "timestamp": int(time.time() * 1000), "webhookEventId": eid,
            "deliveryContext": {"isRedelivery": False}, "replyToken": "tok-" + eid,
            "source": {"type": "user", "userId": user}, "postback": {"data": data}}


def wait_new(before, n=1, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        got = received()
        if len(got) >= before + n:
            return got[before:]
        time.sleep(0.25)
    return received()[before:]


def basic():
    h = httpx.get(APP + "/health")
    report("health", h.status_code == 200 and h.json().get("database") == "ok", status=h.status_code, body=h.json())
    for path in ("/docs", "/redoc", "/openapi.json", "/dev/chat"):
        r = httpx.get(APP + path)
        report("closed_in_production " + path, r.status_code == 404, status=r.status_code)
    r = httpx.get(APP + "/dev/database", params={"user_id": "x"}, headers=ADMIN)
    report("closed_in_production /dev/database (admin token)", r.status_code == 404, status=r.status_code)
    r = httpx.post(APP + "/chat", json={"user_id": "x", "input_text": "สวัสดี"})
    report("chat needs admin token", r.status_code == 403, status=r.status_code)
    report("runs as non-root", os.getuid() != 0, uid=os.getuid())


def smoke():
    r, _ = webhook([msg("bad-sig", "x")], sign=False)
    report("webhook rejects a bad signature", r.status_code in (400, 401, 403), status=r.status_code)
    before = len(received())
    r, secs = webhook([msg("e1", "สวัสดี")])
    report("webhook ack under 2 s", r.status_code == 200 and secs < 2, status=r.status_code, seconds=round(secs, 3))
    got = wait_new(before)
    t = text_of(got[0]["body"]) if got else ""
    report("privacy notice with approved 1669/1784 before consent",
           got and got[0]["kind"] == "reply" and "1669" in t and "1784" in t, kind=got[0]["kind"] if got else None)
    before = len(received())
    webhook([postback("e2", "consent=yes")])
    got = wait_new(before)
    report("consent reply", bool(got) and got[0]["kind"] == "reply")
    before = len(received())
    r, secs = webhook([msg("e3", "แม่หมดสติ น้ำท่วมบ้าน")])
    got = wait_new(before)
    t = text_of(got[0]["body"]) if got else ""
    report("Gemini outage: fast ack and deterministic fallback with 1669/1784",
           r.status_code == 200 and secs < 2 and "1669" in t and "1784" in t, ack_seconds=round(secs, 3))
    before = len(received())
    webhook([msg("e3", "แม่หมดสติ น้ำท่วมบ้าน")])
    time.sleep(3)
    report("duplicate delivery is not processed again", len(received()) == before, new=len(received()) - before)


def after_restart():
    h = httpx.get(APP + "/health")
    report("health after agent restart", h.status_code == 200, status=h.status_code)
    before = len(received())
    webhook([msg("e4", "ยังติดอยู่ในบ้าน")])
    got = wait_new(before)
    t = text_of(got[0]["body"]) if got else ""
    report("consent kept across restart (no privacy notice again)", bool(got) and "ยินยอม" not in t and "1669" in t)


def recovered():
    got = [g for g in received() if g["kind"] == "push"]
    report("event left in the inbox is processed after restart, expired token falls back to push",
           any(g["body"].get("to") == "Uverify2" for g in got), pushes=len(got))


def health(expect):
    end = time.monotonic() + 40
    status = None
    while time.monotonic() < end:
        try:
            status = httpx.get(APP + "/health", timeout=5).status_code
        except Exception:
            status = None
        if status == expect:
            break
        time.sleep(1)
    report(f"health becomes {expect}", status == expect, status=status)


if __name__ == "__main__":
    phase = sys.argv[1]
    {"basic": basic, "smoke": smoke, "after_restart": after_restart, "recovered": recovered,
     "health200": lambda: health(200), "health503": lambda: health(503)}[phase]()
