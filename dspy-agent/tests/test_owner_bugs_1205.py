"""Bugs from the owner's own testing, 2026-12-05 17:57. One test per bug, written first."""
import pytest

from app.schemas import Extraction, SlotName
from test_one_process import FULL, agent, case_at


# Bug 4: "หลังตอบว่าไม่สะดวกบอกชื่อ พิมพ์ “ฝนตกต่อ” แล้วระบบบันทึกเป็นชื่อจริง"
def test_incident_text_after_declining_a_name_is_not_saved_as_the_name(tmp_path):
    a, store = agent(tmp_path, extractor=lambda *args: Extraction())
    c = case_at(a, store, "medium", FULL.model_copy(update={"first_name": None}))
    c.pending_question = "first_name"
    store.save_case(c)
    a.handle("u", text="ไม่สะดวกบอก")
    a.handle("u", text="ฝนตกต่อ")
    assert store.load_case(c.case_id).personal.first_name is None


def test_a_name_given_later_with_an_intro_is_still_taken(tmp_path):
    a, store = agent(tmp_path, extractor=lambda *args: Extraction())
    c = case_at(a, store, "medium", FULL.model_copy(update={"first_name": None}))
    c.pending_question = "first_name"
    store.save_case(c)
    a.handle("u", text="ไม่สะดวกบอก")
    a.handle("u", text="ชื่อสมหญิงค่ะ")
    assert store.load_case(c.case_id).personal.first_name == "สมหญิง"


def test_declining_the_name_also_covers_the_surname(tmp_path):
    # Found by the webhook end-to-end harness: with both names missing, the decline paused
    # only the first name, the bot asked the surname next and "ฝนตกต่อ" became the surname.
    a, store = agent(tmp_path, extractor=lambda *args: Extraction())
    c = case_at(a, store, "medium", FULL.model_copy(update={"first_name": None, "last_name": None}))
    c.pending_question = "first_name"
    store.save_case(c)
    out = a.handle("u", text="ไม่สะดวกบอกชื่อ")
    assert out.pending_question != "last_name"
    a.handle("u", text="ฝนตกต่อ")
    personal = store.load_case(c.case_id).personal
    assert personal.first_name is None and personal.last_name is None
    a.handle("u", text="ชื่อสมหญิง ใจดีค่ะ")
    personal = store.load_case(c.case_id).personal
    assert (personal.first_name, personal.last_name) == ("สมหญิง", "ใจดี")


# Bug 3: "ส่งหมุดใหม่สองครั้งแล้วกดปุ่มใต้หมุดแรก ระบบใช้พิกัดจากหมุดที่สอง"
def test_the_button_under_a_pin_uses_that_pin(tmp_path):
    a, store = agent(tmp_path)
    c = case_at(a, store, "medium", FULL)
    first = a.handle("u", location=(14.1, 100.1))
    a.handle("u", location=(14.2, 100.2))
    relocate = next(q.data for q in first.quick_replies if q.data and q.data.startswith("location_choice=relocate"))
    a.handle("u", postback=relocate)
    loc = store.load_case(c.case_id).personal.location
    assert (loc.latitude, loc.longitude) == (14.1, 100.1)


def test_a_pin_button_from_another_user_is_refused(tmp_path):
    a, store = agent(tmp_path)
    c = case_at(a, store, "medium", FULL)
    first = a.handle("u", location=(14.1, 100.1))
    data = next(q.data for q in first.quick_replies if q.data and q.data.startswith("location_choice=relocate"))
    a.handle("v", postback="consent=yes")
    a._open_case(store.user("v"))
    out = a.handle("v", postback=data)
    assert out.output_text == a.t["stale_button"]


# Bug 5: "ส่งข้อความ LINE ล้มเหลวแล้วไม่ลองใหม่ ... ทั้งสองงานถูกบันทึกว่าเสร็จแล้วแม้ส่งไม่สำเร็จ"
from datetime import timedelta  # noqa: E402

from app.schemas import now_bkk  # noqa: E402


class Line:
    """Stand-in for the LINE push API: fails until switched on."""
    def __init__(self):
        self.up, self.sent = False, []

    def __call__(self, line_id, output):
        if not self.up:
            raise ConnectionError("LINE down")
        self.sent.append((line_id, output.output_text))


@pytest.fixture
def line(monkeypatch):
    from app import main
    fake = Line()
    monkeypatch.setenv("LINE_CHANNEL_ACCESS_TOKEN", "t")
    monkeypatch.setattr(main, "push_line", fake)
    return main, fake


def stale_draft(a, store, user="u"):
    c = case_at(a, store, "medium", FULL.model_copy(update={"phone_number": None}))
    c.last_user_at = now_bkk() - timedelta(hours=1)
    store.save_case(c)
    return c


def test_a_failed_reminder_push_is_kept_and_sent_later(tmp_path, line, monkeypatch):
    main, fake = line
    a, store = agent(tmp_path)
    monkeypatch.setattr(store, "line_id", lambda user_ref: "U" + user_ref)
    stale_draft(a, store)
    main.send_reminders(a, store)
    assert fake.sent == []
    fake.up = True
    main.retry_pushes(store, now=now_bkk() + timedelta(minutes=5))
    assert [s[0] for s in fake.sent] == ["Uu"] and a.t["draft_reminder"] in fake.sent[0][1]
    main.retry_pushes(store, now=now_bkk() + timedelta(minutes=60))
    assert len(fake.sent) == 1  # once only


def test_a_failed_replay_push_is_kept_and_sent_later(tmp_path, line, monkeypatch):
    main, fake = line
    up = {"model": False}
    def gemini(text, *args):
        if not up["model"]:
            raise ConnectionError("Gemini down")
        return Extraction(intents=["incident"], problem=text, problem_evidence=text)
    a, store = agent(tmp_path, extractor=gemini)
    monkeypatch.setattr(store, "line_id", lambda user_ref: "U" + user_ref)
    a.handle("u", text="น้ำท่วมบ้าน")
    up["model"] = True
    main.drain_held(a, store, now=now_bkk() + timedelta(minutes=30))
    assert fake.sent == []
    fake.up = True
    main.retry_pushes(store, now=now_bkk() + timedelta(minutes=35))
    assert len(fake.sent) == 1 and a.t["replayed_prefix"] in fake.sent[0][1]


def test_push_retries_are_limited(tmp_path, line, monkeypatch):
    main, fake = line
    a, store = agent(tmp_path)
    monkeypatch.setattr(store, "line_id", lambda user_ref: "U" + user_ref)
    stale_draft(a, store)
    main.send_reminders(a, store)
    for minutes in range(1, 300, 7):
        main.retry_pushes(store, now=now_bkk() + timedelta(minutes=minutes))
    fake.up = True
    main.retry_pushes(store, now=now_bkk() + timedelta(minutes=600))
    assert fake.sent == []  # gave up after the limit; logged as failed


def test_one_failing_user_does_not_stop_the_others(tmp_path, monkeypatch):
    from app import main
    a, store = agent(tmp_path)
    a.handle("v", postback="consent=yes")
    monkeypatch.setenv("LINE_CHANNEL_ACCESS_TOKEN", "t")
    monkeypatch.setattr(store, "line_id", lambda user_ref: "U" + user_ref)
    sent = []
    def push(line_id, output):
        if line_id == "Uu":
            raise ConnectionError("blocked")
        sent.append(line_id)
    monkeypatch.setattr(main, "push_line", push)
    stale_draft(a, store)
    user = store.user("v")
    c = a._open_case(user)
    store.save_user(user)
    c.incident.problem = "น้ำท่วม"
    c.last_user_at = now_bkk() - timedelta(hours=1)
    a._data_changed(c)
    store.save_case(c)
    main.send_reminders(a, store)
    assert sent == ["Uv"]
