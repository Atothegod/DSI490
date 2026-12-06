"""Text typed while the bot waits for a pin (owner 2026-12-06).

- "ส่งหมุดไม่ได้" with only a landmark is handled locally: no model call, the pin is
  paused and the landmark is kept in the problem text for the officer.
- Anything more (situation, risk, people, help) still goes to extraction, so no
  situation or risk detail is lost.
- Landmark names never reach the model: "ใกล้วัดสุทธิ" is sent as "ใกล้วัด[PLACE1]",
  in the message, in the draft and in the conversation context. Quotes the model returns
  are restored before grounding, so the stored evidence keeps the user's own words.

    cd dspy-agent && python -m pytest tests/test_location_text_privacy.py -q
"""
import json

import pytest

from test_name_slot_risk import WAIT_LOCATION, agent, reach, send

from app.privacy import PlaceMasker


class Recorder:
    """The extractor stand-in from test_name_slot_risk, recording everything sent to it."""

    def __init__(self, model):
        self.model, self.sent = model, []

    def __call__(self, text, draft, pending, context):
        self.sent.append(json.dumps([text, draft.model_dump(mode="json"), context], ensure_ascii=False))
        return self.model(text, draft, pending, context)


def waiting_for_pin():
    a = agent()
    out = reach(a, "location", *WAIT_LOCATION)
    a.extract = Recorder(a.model)
    return a, out


@pytest.mark.parametrize("text", [
    "ส่งหมุดไม่ได้ ใกล้วัดสุทธิ",
    "ส่งหมุดไม่ได้ค่ะ ใกล้วัดสุทธิ",
    "ใกล้วัดสุทธิ ส่งหมุดไม่ได้ครับ",
    "ส่งหมุดไม่ได้ อยู่ตรงข้ามเซเว่น",
    "ส่งตำแหน่งไม่เป็น แถวตลาดบางพูด",
])
def test_cannot_send_pin_with_only_a_landmark_needs_no_model(text):
    a, _ = waiting_for_pin()
    out, case = send(a, text)
    assert a.model.calls == []
    assert case.slots["location"].unable
    assert text in case.incident.problem
    assert out.pending_question != "location"


@pytest.mark.parametrize("text,kept", [
    ("ส่งหมุดไม่ได้ ใกล้วัดสุทธิ น้ำขึ้นเร็วมาก", "น้ำขึ้นเร็วมาก"),
    ("ส่งหมุดไม่ได้ ใกล้วัดสุทธิ ยายเดินไม่ได้", "ยายเดินไม่ได้"),
    ("ส่งหมุดไม่ได้ อยู่วัดปลอดภัยแล้ว", "ปลอดภัยแล้ว"),
    ("ส่งหมุดไม่ได้ ใกล้วัดสุทธิ ขอเรือ", "ขอเรือ"),
])
def test_a_landmark_with_more_information_still_reaches_extraction(text, kept):
    a, _ = waiting_for_pin()
    send(a, text)
    assert a.model.calls, "situation, risk or help must not be dropped"
    assert kept in a.model.calls[0]


def test_landmark_names_are_masked_in_everything_sent_to_the_model():
    a, _ = waiting_for_pin()
    send(a, "ส่งหมุดไม่ได้ ใกล้วัดสุทธิ")  # local: kept in the problem text
    _, case = send(a, "ใกล้วัดสุทธิ น้ำขึ้นเร็วมาก ยายติดอยู่ชั้นสอง")
    assert a.extract.sent
    for sent in a.extract.sent:
        assert "สุทธิ" not in sent, sent
        assert "ใกล้วัด[PLACE1]" in sent
    # The quotes are restored before grounding: evidence and the stored problem keep the name.
    assert "ใกล้วัดสุทธิ" in case.incident.problem
    assert "ใกล้วัดสุทธิ" in case.risk_fact_evidence["trapped"]


def test_the_first_report_masks_a_landmark_but_keeps_it_in_the_case():
    a = agent()
    a.extract = Recorder(a.model)
    _, case = send(a, "น้ำท่วมบ้านใกล้โรงเรียนวัดบางพูด ติดอยู่ ขอเรือ")
    assert "บางพูด" not in a.extract.sent[0]
    assert "ใกล้โรงเรียน[PLACE1]" in a.extract.sent[0]
    assert "ใกล้โรงเรียนวัดบางพูด" in case.incident.problem
    assert case.priority.rule_id == "M2"


@pytest.mark.parametrize("text,masked", [
    ("ใกล้วัดสุทธิ", "ใกล้วัด[PLACE1]"),
    ("บ้านอยู่ตรงข้ามเซเว่นสาขาบางพูด", "บ้านอยู่ตรงข้ามเซเว่น[PLACE1]"),
    ("ใกล้วัดน้ำท่วมถึงเอว", "ใกล้วัดน้ำท่วมถึงเอว"),  # a name is never cut out of a situation
    ("แม่อยู่โรงพยาบาลแล้ว", "แม่อยู่โรงพยาบาลแล้ว"),  # the kind of place stays: it is context
    ("อยู่วัดปลอดภัยแล้ว", "อยู่วัดปลอดภัยแล้ว"),
    ("ใกล้วัดสุทธิ น้ำขึ้นเร็ว", "ใกล้วัด[PLACE1] น้ำขึ้นเร็ว"),
    ("ใกล้วัดสุทธิมีคนติดอยู่", "ใกล้วัด[PLACE1]มีคนติดอยู่"),
    ("น้ำท่วมถนน [ADDRESS]", "น้ำท่วมถนน [ADDRESS]"),
])
def test_place_masker(text, masked):
    m = PlaceMasker()
    assert m.mask(text) == masked
    assert m.restore(m.mask(text)) == text


def test_place_masker_reuses_tokens_and_restores_model_quotes():
    m = PlaceMasker()
    assert m.mask("ใกล้วัดสุทธิ และใกล้ตลาดบางพูด") == "ใกล้วัด[PLACE1] และใกล้ตลาด[PLACE2]"
    assert m.mask("แถววัดสุทธิ") == "แถววัด[PLACE1]"
    assert m.restore("ติดอยู่ใกล้วัด[PLACE1]") == "ติดอยู่ใกล้วัดสุทธิ"


# Mixed messages in many forms (owner 2026-12-06: "ทุกแบบ ไม่ใช่แค่ ใกล้วัดสุทธิ"): the name is
# masked and every word about the situation is still sent.
MIXED = [
    ("ใกล้วัด สุทธิ น้ำขึ้นเร็ว", "สุทธิ", "น้ำขึ้นเร็ว"),
    ("อยู่ที่วัดสุทธิ น้ำท่วมถึงเอว", "สุทธิ", "น้ำท่วมถึงเอว"),
    ("ริมคลองบางพูด น้ำขึ้นเร็ว", "บางพูด", "น้ำขึ้นเร็ว"),
    ("บริเวณตลาดปากเกร็ด มีคนติดอยู่", "ปากเกร็ด", "มีคนติดอยู่"),
    ("แถวๆวัดบางพูด ขอเรือ", "บางพูด", "ขอเรือ"),
    ("ข้างๆโรงเรียนสาธิต ไฟดับ", "สาธิต", "ไฟดับ"),
    ("ตรงข้าม 7-11 สาขาบางพูด น้ำท่วม", "บางพูด", "น้ำท่วม"),
    ("หลังรพ.ปากเกร็ด ยายเดินไม่ได้", "ปากเกร็ด", "ยายเดินไม่ได้"),
    ("บ้านอยู่ในหมู่บ้านพฤกษา น้ำเข้าบ้าน", "พฤกษา", "น้ำเข้าบ้าน"),
    ("อยู่หอพักสุขใจ ชั้น 3 น้ำล้อม", "สุขใจ", "ชั้น 3 น้ำล้อม"),
    ("ห่างจากวัดสุทธิ 200 เมตร ขอเรือ", "สุทธิ", "200 เมตร ขอเรือ"),
    ("หน้าอบต.บางพูด ขาดอาหาร", "บางพูด", "ขาดอาหาร"),
    ("คอนโดลุมพินี ไฟดับ ลิฟต์ไม่ทำงาน", "ลุมพินี", "ไฟดับ ลิฟต์ไม่ทำงาน"),
    ("ตำบลบางพูด อำเภอปากเกร็ด น้ำท่วม", "บางพูด", "น้ำท่วม"),
    ("คลองแสนแสบ น้ำเอ่อ", "แสนแสบ", "น้ำเอ่อ"),
]


@pytest.mark.parametrize("text,name,situation", MIXED)
def test_mixed_messages_mask_the_name_and_keep_the_situation(text, name, situation):
    m = PlaceMasker()
    masked = m.mask(text)
    assert name not in masked and situation in masked
    assert m.restore(masked) == text


@pytest.mark.parametrize("text", [
    "ใกล้วัด ยายติดอยู่ชั้นสอง", "ใกล้วัดยายติดอยู่", "น้ำในคลองล้นแล้ว", "น้ำในคลองแรงมาก ข้ามไม่ได้",
    "ติดอยู่บนสะพานลอย", "เด็กติดอยู่ที่โรงเรียนน้ำล้อม", "ห้างปิดหมด", "ลูกวัดไข้ได้ 39", "แม่อยู่โรงพยาบาลแล้ว",
])
def test_situation_words_after_a_place_are_never_masked(text):
    assert PlaceMasker().mask(text) == text


@pytest.mark.parametrize("text,name,situation", MIXED)
def test_mixed_messages_while_waiting_for_a_pin_reach_the_model_without_the_name(text, name, situation):
    a, _ = waiting_for_pin()
    send(a, "ส่งหมุดไม่ได้ " + text)
    assert a.model.calls and all(name not in sent for sent in a.extract.sent)
    assert situation in a.model.calls[0]


# What the model writes back reaches the user with the real name, never a placeholder.
def test_a_reply_written_with_a_placeholder_shows_the_real_name():
    from app.response import Composed

    a, _ = waiting_for_pin()
    seen = []

    def generator(text, **kw):
        seen.append((text, kw["conversation_context"]))
        token = "[PLACE1]" if "[PLACE1]" in text else ""
        return Composed(f"ถ้าอยู่ใกล้วัด{token} ให้ขึ้นที่สูงไว้ก่อนค่ะ", [], False)

    a.generate = generator
    out, _ = send(a, "ส่งหมุดไม่ได้ ใกล้วัดสุทธิ น้ำขึ้นเร็วมาก ควรทำยังไง")
    assert seen and all("สุทธิ" not in t and "สุทธิ" not in c for t, c in seen)
    assert "ถ้าอยู่ใกล้วัดสุทธิ ให้ขึ้นที่สูงไว้ก่อนค่ะ" in out.output_text
    assert "[PLACE" not in out.output_text


def test_a_question_written_with_a_placeholder_is_asked_with_the_real_name():
    from app.schemas import Extraction, MessageIntent

    a, _ = waiting_for_pin()

    def model(text, draft, pending, context):
        assert "สุทธิ" not in text
        return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                          context_question="ตอนนี้ที่ใกล้วัด[PLACE1] มีใครอยู่ด้วยบ้างคะ?")

    a.extract = model
    out, case = send(a, "ส่งหมุดไม่ได้ ใกล้วัดสุทธิ ไฟดับ")
    assert "ตอนนี้ที่ใกล้วัดสุทธิ มีใครอยู่ด้วยบ้างคะ?" in out.output_text
    assert "[PLACE" not in out.output_text
    assert all("[PLACE" not in q for q in case.conversation_context.asked_questions)
    assert "[PLACE" not in (case.context_question or "") and "[PLACE" not in case.problem_text


def test_the_summary_and_the_officer_copy_show_the_real_name():
    """Reminders are fixed templates (no model). The summary shown before confirming and the
    snapshot the Pipeline reads use the model's paraphrase, restored before it is stored."""
    from app.case import summary_text, version_snapshot
    from app.schemas import Extraction, MessageIntent

    a, _ = waiting_for_pin()

    def model(text, draft, pending, context):
        return Extraction(intents=[MessageIntent.INCIDENT], problem="น้ำท่วมบ้านใกล้วัด[PLACE1] ไฟดับ",
                          problem_evidence=text)

    a.extract = model
    _, case = send(a, "ส่งหมุดไม่ได้ ใกล้วัดสุทธิ ไฟดับ")
    officer = json.dumps(version_snapshot(case), ensure_ascii=False)
    for text in (case.problem_text, summary_text(case), officer):
        assert "ใกล้วัดสุทธิ" in text and "[PLACE" not in text, text


# A placeholder the model writes a little differently still becomes the real name (owner
# 2026-12-06: "token ที่เพี้ยนให้คืนเป็นชื่อจริง ไม่ใช่ตัดทิ้ง").
@pytest.mark.parametrize("token", ["[PLACE1]", "[PLACE 1]", "[place1]", "[ PLACE1 ]", "[Place_1]", "[PLACE_1]"])
def test_a_garbled_placeholder_is_restored_to_the_real_name(token):
    from app.schemas import Extraction, MessageIntent

    m = PlaceMasker()
    m.mask("ใกล้วัดสุทธิ")
    assert m.restore(f"ติดอยู่ใกล้วัด{token}") == "ติดอยู่ใกล้วัดสุทธิ"
    restored = m.restore_model(Extraction(intents=[MessageIntent.INCIDENT], problem=f"ใกล้วัด{token} ไฟดับ"))
    assert restored.problem == "ใกล้วัดสุทธิ ไฟดับ"
    assert restored.intents == [MessageIntent.INCIDENT]


@pytest.mark.parametrize("token", ["[PLACE 1]", "[place1]", "[ PLACE1 ]"])
def test_a_garbled_placeholder_in_a_reply_reaches_the_user_as_the_real_name(token):
    from app.response import Composed

    a, _ = waiting_for_pin()
    a.generate = lambda text, **kw: Composed(f"ถ้าอยู่ใกล้วัด{token} ให้ขึ้นที่สูงไว้ก่อนค่ะ", [], False)
    out, _ = send(a, "ส่งหมุดไม่ได้ ใกล้วัดสุทธิ น้ำขึ้นเร็วมาก ควรทำยังไง")
    assert "ถ้าอยู่ใกล้วัดสุทธิ ให้ขึ้นที่สูงไว้ก่อนค่ะ" in out.output_text
    assert "[" not in out.output_text


# A placeholder for no place the user typed is removed and logged, never shown.
def test_an_unknown_placeholder_is_removed_and_logged(caplog):
    m = PlaceMasker()
    m.mask("ใกล้วัดสุทธิ")
    with caplog.at_level("WARNING", logger="agent1"):
        assert m.restore("ใกล้วัด[PLACE1] และตลาด[PLACE3]") == "ใกล้วัดสุทธิ และตลาด"
    assert any("unknown place token" in r.getMessage() for r in caplog.records)

    empty = PlaceMasker()
    with caplog.at_level("WARNING", logger="agent1"):
        assert empty.restore("ใกล้วัด[place 2]") == "ใกล้วัด"


def test_an_unknown_placeholder_never_reaches_the_user_or_the_officer():
    from app.case import summary_text, version_snapshot
    from app.schemas import Extraction, MessageIntent

    a, _ = waiting_for_pin()
    a.extract = lambda text, draft, pending, context: Extraction(
        intents=[MessageIntent.INCIDENT], problem="น้ำท่วมใกล้วัด[PLACE1] และตลาด[PLACE7] ไฟดับ",
        problem_evidence=text, context_question="ที่ตลาด[PLACE7] มีใครอยู่ด้วยบ้างคะ?")
    out, case = send(a, "ส่งหมุดไม่ได้ ใกล้วัดสุทธิ ไฟดับ")
    officer = json.dumps(version_snapshot(case), ensure_ascii=False)
    for text in (out.output_text, case.problem_text, summary_text(case), officer):
        assert "[PLACE" not in text and "PLACE7" not in text, text
    assert "ใกล้วัดสุทธิ" in case.problem_text


# If the model's summary drops a landmark the user typed, it is added back.
def test_a_landmark_the_summary_drops_is_added_back():
    from app.case import summary_text, version_snapshot
    from app.schemas import Extraction, MessageIntent

    a, _ = waiting_for_pin()
    a.extract = lambda text, draft, pending, context: Extraction(
        intents=[MessageIntent.INCIDENT], problem="น้ำท่วมบ้าน ไฟดับ", problem_evidence=text)
    _, case = send(a, "ส่งหมุดไม่ได้ ใกล้วัดสุทธิ ไฟดับ")
    officer = json.dumps(version_snapshot(case), ensure_ascii=False)
    for text in (case.problem_text, summary_text(case), officer):
        assert "ใกล้วัดสุทธิ" in text and "น้ำท่วมบ้าน ไฟดับ" in text, text


def test_a_landmark_lost_with_an_unknown_placeholder_is_added_back():
    from app.schemas import Extraction, MessageIntent

    a, _ = waiting_for_pin()
    a.extract = lambda text, draft, pending, context: Extraction(
        intents=[MessageIntent.INCIDENT], problem="น้ำท่วมใกล้วัด[PLACE9] ไฟดับ", problem_evidence=text)
    _, case = send(a, "ส่งหมุดไม่ได้ ใกล้วัดสุทธิ ไฟดับ")
    assert "ใกล้วัดสุทธิ" in case.problem_text and "[PLACE" not in case.problem_text


def test_a_summary_that_keeps_the_landmark_is_left_as_written():
    from app.schemas import Extraction, MessageIntent

    a, _ = waiting_for_pin()
    a.extract = lambda text, draft, pending, context: Extraction(
        intents=[MessageIntent.INCIDENT], problem="น้ำท่วมบ้านใกล้วัด[PLACE1] ไฟดับ", problem_evidence=text)
    _, case = send(a, "ส่งหมุดไม่ได้ ใกล้วัดสุทธิ ไฟดับ")
    assert case.problem_display == "น้ำท่วมบ้านใกล้วัดสุทธิ ไฟดับ"
