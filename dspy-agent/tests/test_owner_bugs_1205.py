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

