import pytest

from test_name_slot_risk import WAIT_FIRST_NAME, agent, asked, reach, send


@pytest.mark.parametrize("text", ["ฝนตกต่อ", "น้ำขึ้นอีกแล้ว", "ไฟดับ", "ข้าวหมด", "หนาวมาก", "ยายเริ่มไม่สบาย"])
@pytest.mark.parametrize("slot", ["first_name", "last_name"])
def test_situation_update_reaches_extraction_without_filling_name(slot, text):
    a = agent()
    initial = asked(a, slot)
    a.model.calls.clear()
    _, case = send(a, text)
    assert a.model.calls[0] == text
    assert case.personal == initial.personal
    assert text in case.incident.problem


@pytest.mark.parametrize("name", ["สมชาย", "ฝน"])
def test_bare_name_requires_local_confirmation(name):
    a = agent()
    reach(a, "first_name", *WAIT_FIRST_NAME)
    out, case = send(a, name)
    assert not a.model.calls
    assert not case.personal.first_name
    assert out.pending_question == "contact_name_confirmation"
    a.handle("u", postback=out.quick_replies[0].data)
    assert a.store.load_case(case.case_id).personal.first_name == name


def test_name_and_situation_are_both_kept_without_sending_name_to_model():
    a = agent()
    reach(a, "first_name", *WAIT_FIRST_NAME)
    _, case = send(a, "ผมชื่อสมชาย ตอนนี้น้ำขึ้นอีกแล้ว")
    assert case.personal.first_name == "สมชาย" and case.personal.last_name is None
    assert "น้ำขึ้นอีกแล้ว" in case.incident.problem
    assert a.model.calls and all("สมชาย" not in call for call in a.model.calls)


@pytest.mark.parametrize("slot", ["affected_people", "phone_number", "location"])
def test_pure_situation_is_not_a_count_phone_or_pin(slot):
    a = agent()
    initial = asked(a, slot)
    a.model.calls.clear()
    _, case = send(a, "ไฟดับ")
    assert a.model.calls[0] == "ไฟดับ"
    assert case.incident.affected_people == initial.incident.affected_people
    assert case.personal.phone_number == initial.personal.phone_number
    assert case.personal.location == initial.personal.location


def test_combined_phone_and_situation_still_reaches_extraction():
    a = agent()
    asked(a, "phone_number")
    a.model.calls.clear()
    _, case = send(a, "0891234567 ไฟดับ")
    assert a.model.calls == ["[PHONE] ไฟดับ"]
    assert case.personal.phone_number == "0891234567"
    assert "ไฟดับ" in case.incident.problem


def test_name_confirmation_is_invalidated_by_new_incident_information():
    a = agent()
    reach(a, "first_name", *WAIT_FIRST_NAME)
    pending, case = send(a, "ฝน")
    send(a, "ไฟดับ")
    result = a.handle("u", postback=pending.quick_replies[0].data)
    assert a.t["stale_button"] in result.output_text
    assert not a.store.load_case(case.case_id).personal.first_name
