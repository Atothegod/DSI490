"""Owner decisions of 2026-12-05, 17:53-17:54.

- "ยังไงทุกคนต้องแชร์ตำแหน่ง และตอบครบ": a relative's number does not stand in for the
  reporter's number, and the problem-detail question follows the same rule as every
  other item (no fixed limit of three; paused when the user adds nothing new).
- "เก็บใน problem": a typed landmark or address is kept in the problem text. House
  number, หมู่, ซอย and ถนน stay masked as [ADDRESS]. The pin is still required.
"""
import pytest

from app.agent import Agent1
from app.case import refresh_slots
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction, IntakeStatus, Location, PersonalData, SlotName
from app.store import Store
from kb_fixtures import APPROVED, kb_file
from test_one_process import FULL, case_at


def agent(tmp_path, extractor=None):
    store = Store("sqlite:///:memory:")
    a = Agent1(store, KnowledgeBase(str(kb_file(tmp_path, APPROVED))),
               extractor=extractor or (lambda *a: Extraction()), generator=ResponseGenerator(use_llm=False))
    a.handle("u", postback="consent=yes")
    return a, store


# ---------------------------------------------------------------- relative's number

@pytest.mark.parametrize("text", ["เบอร์ลูกสาว 0812345678", "นี่เบอร์ญาติค่ะ 0812345678",
                                  "0812345678 เบอร์เพื่อนบ้าน", "ใช้เบอร์ของแม่ได้ไหม 0812345678"])
def test_a_relatives_number_does_not_fill_the_phone_item(tmp_path, text):
    a, store = agent(tmp_path)
    c = case_at(a, store, "medium", FULL.model_copy(update={"phone_number": None}))
    c.pending_question = "phone_number"
    store.save_case(c)
    out = a.handle("u", text=text)
    c = store.load_case(c.case_id)
    assert c.personal.phone_number is None
    assert c.intake_status != IntakeStatus.AWAITING_CONFIRMATION
    assert a.t["phone_not_reporter"] in out.output_text
    assert "0812345678" not in (c.incident.problem or "") and "0812345678" not in (c.problem_display or "")


def test_the_reporters_own_number_is_still_taken(tmp_path):
    a, store = agent(tmp_path)
    c = case_at(a, store, "medium", FULL.model_copy(update={"phone_number": None}))
    c.pending_question = "phone_number"
    store.save_case(c)
    a.handle("u", text="0812345678")
    assert store.load_case(c.case_id).personal.phone_number == "0812345678"


# ---------------------------------------------------------------- problem detail

def detail_case(a, store):
    c = case_at(a, store, "medium", FULL)
    # A medical account, so the flood shortcut (agent.py, "น้ำท่วม|น้ำเข้า|ติดอยู่") does not mark it complete.
    c.incident.problem = "ลูกป่วย มีไข้ ต้องการความช่วยเหลือ"
    c.context_complete = False
    store.save_case(c)
    return c


def test_problem_detail_has_no_fixed_limit_of_three_when_the_user_keeps_adding(tmp_path):
    a, store = agent(tmp_path)
    c = detail_case(a, store)
    asked = 0
    for i in range(6):
        t = f"ลูกยังมีไข้ วัดได้ครั้งที่ {i} ครับ"
        a.extract = lambda *args, t=t: Extraction(intents=["incident"], problem="ลูกป่วย " + t, problem_evidence=t,
                                                   context_complete=False, context_missing=["รายละเอียด"])
        if a.handle("u", text=t).pending_question == "problem":
            asked += 1
    assert asked > 3  # the old cap was three
    assert store.load_case(c.case_id).intake_status != IntakeStatus.AWAITING_CONFIRMATION


def test_problem_detail_is_paused_when_the_user_adds_nothing_new(tmp_path):
    a, store = agent(tmp_path)
    c = detail_case(a, store)
    outs = [a.handle("u", text="ขอบคุณค่ะ") for _ in range(8)]
    assert sum(o.pending_question == "problem" for o in outs) <= 3
    assert outs[-1].pending_question != "problem" and outs[-1].output_text
    t = "ตอนนี้ลูกไข้สูงขึ้น ตัวร้อนมาก"
    a.extract = lambda *args: Extraction(intents=["incident"], problem="ลูกป่วย " + t, problem_evidence=t,
                                         context_complete=False, context_missing=["รายละเอียด"])
    assert a.handle("u", text=t).pending_question == "problem"  # new information: asked again


# ---------------------------------------------------------------- landmark in problem

def pin_case(a, store):
    c = case_at(a, store, "medium", FULL.model_copy(update={"location": None}))
    c.pending_question = "location"
    store.save_case(c)
    return c


def test_short_cannot_send_pin_keeps_the_landmark_in_problem(tmp_path):
    a, store = agent(tmp_path, extractor=lambda *args: pytest.fail("no model needed"))
    c = pin_case(a, store)
    a.handle("u", text="ส่งหมุดไม่ได้ ใกล้วัดบางพูด")
    c = store.load_case(c.case_id)
    assert "ใกล้วัดบางพูด" in c.incident.problem and "ใกล้วัดบางพูด" in c.problem_text
    assert c.personal.location is None and c.slots[SlotName.LOCATION].unable  # still required
    assert "ใกล้วัดบางพูด" in c.display_incident().problem  # what a confirmed snapshot stores


def test_house_number_moo_soi_and_road_stay_masked(tmp_path):
    a, store = agent(tmp_path, extractor=lambda *args: Extraction(intents=["incident"]))
    c = pin_case(a, store)
    a.handle("u", text="ส่งหมุดไม่ได้ บ้านเลขที่ 12 หมู่ 3")
    c = store.load_case(c.case_id)
    assert "[ADDRESS]" in c.incident.problem
    assert "12" not in c.incident.problem and "หมู่ 3" not in c.incident.problem


def test_plain_cannot_send_pin_adds_nothing_to_problem(tmp_path):
    a, store = agent(tmp_path, extractor=lambda *args: pytest.fail("no model needed"))
    c = pin_case(a, store)
    before = c.incident.problem
    a.handle("u", text="ส่งหมุดไม่ได้ค่ะ")
    assert store.load_case(c.case_id).incident.problem == before


def test_longer_typed_address_while_pin_is_asked_is_kept_masked(tmp_path):
    seen = []
    def gemini(text, *args):
        seen.append(text)
        return Extraction(intents=["incident"])  # the model does not quote the place
    a, store = agent(tmp_path, extractor=gemini)
    c = pin_case(a, store)
    out = a.handle("u", text="อยู่ซอยวัดบางพูด ถนนติวานนท์ ตรงข้ามเซเว่น หน้าโรงเรียนค่ะ")
    c = store.load_case(c.case_id)
    assert "ตรงข้ามเซเว่น" in c.incident.problem and "ตรงข้ามเซเว่น" in c.problem_text
    assert "ติวานนท์" not in c.incident.problem and "ติวานนท์" not in seen[0]  # Gemini never saw it either
    assert c.personal.location is None and out.pending_question == "location"  # the pin is still asked
