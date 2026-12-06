import pytest

from test_name_slot_risk import agent, asked, send


def test_companion_count_with_status_reaches_model_then_clarifies_total():
    a = agent()
    before = asked(a, "affected_people")
    a.model.calls.clear()
    out, case = send(a, "มีคนอยู่ด้วย 3 คน ไฟดับ")
    assert a.model.calls == ["มีคนอยู่ด้วย 3 คน ไฟดับ"]
    assert "ไฟดับ" in case.incident.problem
    assert "รวมตัวคุณแล้วหรือยัง" in out.output_text
    assert case.incident.affected_people == before.incident.affected_people
    _, case = send(a, "รวมทั้งหมด 4 คน")
    assert case.incident.affected_people.other == 4


def test_model_paraphrase_cannot_make_an_uncertain_companion_count_a_total():
    a = agent()
    asked(a, "affected_people")

    def paraphrase(*args):
        result = a.model(*args)
        result.problem = "มีคนอยู่รวม 3 คน และไฟดับ"
        return result

    a.extract = paraphrase
    _, case = send(a, "มีคนอยู่ด้วย 3 คน ไฟดับ")
    assert "มีคนอยู่ด้วย 3 คน ไฟดับ" in case.problem_display
    assert "รวม 3 คน" not in case.problem_display


def test_explicit_total_in_same_turn_does_not_reask_or_add_again():
    a = agent()
    asked(a, "affected_people")
    a.model.calls.clear()
    out, case = send(a, "มีคนอยู่ด้วย 3 คน รวมทั้งหมด 4 คน ไฟดับ")
    assert a.model.calls
    assert case.incident.affected_people.other == 4 and "ไฟดับ" in case.incident.problem
    assert "รวมตัวคุณแล้วหรือยัง" not in out.output_text


@pytest.mark.parametrize("pending", ["affected_people", "first_name", "phone_number", "location"])
def test_name_phone_count_and_incident_are_kept_separately(pending):
    a = agent()
    asked(a, pending)
    a.model.calls.clear()
    msg = "ผมชื่อสมชาย เบอร์ 0891234567 มีผู้ใหญ่ 3 คน ตอนนี้ประตูเปิดไม่ออก"
    _, case = send(a, msg)
    assert len(a.model.calls) == 1 and "ประตูเปิดไม่ออก" in a.model.calls[0]
    assert "สมชาย" not in a.model.calls[0] and "0891234567" not in a.model.calls[0]
    assert case.personal.first_name == "สมชาย" and case.personal.phone_number == "0891234567"
    assert case.incident.affected_people.other == 3
    assert "ประตูเปิดไม่ออก" in case.incident.problem


def test_phone_with_unclassified_detail_is_not_a_phone_only_answer():
    a = agent()
    asked(a, "phone_number")
    a.model.calls.clear()
    _, case = send(a, "เบอร์ 0891234567 ประตูชำรุด")
    assert a.model.calls == ["เบอร์ [PHONE] ประตูชำรุด"]
    assert case.personal.phone_number == "0891234567"
    assert "ประตูชำรุด" in case.incident.problem


def test_declared_name_does_not_consume_an_unlabelled_incident_as_surname():
    a = agent()
    asked(a, "first_name")
    a.model.calls.clear()
    _, case = send(a, "ผมชื่อสมชาย ประตูชำรุด")
    assert a.model.calls == ["ผมชื่อ[NAME] ประตูชำรุด"]
    assert case.personal.first_name == "สมชาย" and case.personal.last_name is None
    assert "ประตูชำรุด" in case.incident.problem


def test_another_rise_is_not_another_group_of_people():
    a = agent()
    asked(a, "affected_people")
    _, case = send(a, "มีผู้ใหญ่ 3 คน ตอนนี้น้ำขึ้นอีกแล้ว")
    assert case.incident.affected_people.other == 3
    _, case = send(a, "มีผู้ใหญ่เพิ่มอีก 2 คน ไฟดับ")
    assert case.incident.affected_people.other == 5


def test_unknown_group_addition_is_counted_once_after_the_incident_is_read():
    a = agent()
    initial = asked(a, "affected_people")
    a.model.calls.clear()
    out, case = send(a, "มีคนเพิ่มอีก 2 คน ประตูชำรุด")
    assert a.model.calls == ["มีคนเพิ่มอีก 2 คน ประตูชำรุด"]
    assert "ประตูชำรุด" in case.incident.problem
    assert out.pending_question == "people_group"
    assert case.incident.affected_people == initial.incident.affected_people
    button = next(q.data for q in out.quick_replies if q.data.startswith("people_group=other:"))
    a.handle("u", postback=button)
    a.handle("u", postback=button)
    assert a.store.load_case(case.case_id).incident.affected_people.other == 4


def test_generic_negative_clause_is_not_a_slot_refusal():
    a = agent()
    asked(a, "first_name")
    a.model.calls.clear()
    _, case = send(a, "ไม่มีไฟ ประตูชำรุด")
    assert a.model.calls == ["ไม่มีไฟ ประตูชำรุด"]
    assert not case.slots["first_name"].unable
    assert "ไม่มีไฟ" in case.incident.problem


def test_pin_refusal_with_landmark_and_update_does_not_discard_rest():
    a = agent()
    asked(a, "location")
    a.model.calls.clear()
    _, case = send(a, "ส่งหมุดไม่ได้ ใกล้วัด ไฟดับ")
    assert a.model.calls == ["ส่งหมุดไม่ได้ ใกล้วัด ไฟดับ"]
    assert case.personal.location is None and case.slots["location"].unable
    assert "ใกล้วัด" in case.incident.problem and "ไฟดับ" in case.incident.problem
