import os
from statistics import median
from time import perf_counter
from uuid import uuid4

import pytest

from test_risk_not_swallowed import agent, send

from app.case import refresh_slots
from app.schemas import AffectedPeople, CaseStatus, IntakeStatus, Location, now_bkk
from app.store import Store


REVISION_BUTTONS = {
    "contact_name": "contact_name=yes:{case}:{rev}",
    "people_group": "people_group=other:2:{case}:{rev}",
    "request_help": "request_help=boat:{case}:{rev}",
    "case_intent": "case_intent=no:{case}:{rev}:{held}",
    "people_confirm": "people_confirm=yes:{case}:{rev}",
    "downgrade": "downgrade=yes:{case}:{rev}",
    "reuse_contact": "reuse_contact=yes:{case}:{source}:{rev}",
    "confirm": "confirm={case}:{rev}",
    "edit": "edit={case}:{rev}",
}

CASE_LOCAL = set(REVISION_BUTTONS) - {"confirm", "edit"}
INVALID_BUTTONS = [(kind, defect) for kind in REVISION_BUTTONS for defect in ("revision", "foreign", "missing")]
INVALID_BUTTONS += [(kind, "different_current") for kind in sorted(CASE_LOCAL)]


@pytest.mark.parametrize("kind,defect", INVALID_BUTTONS)
def test_revision_buttons_reject_stale_or_foreign_targets(kind, defect):
    a = agent()
    _, case = send(a, "น้ำท่วมบ้าน ขอเรือ มีผู้ใหญ่ 2 คน")
    source = a.store.new_case("u")
    source.draft_rev = case.draft_rev
    a.store.save_case(source)
    held = a.store.add_raw("u", case.case_id, "in", "text", "น้ำท่วมอีกบ้าน")
    case.pending_question = {
        "contact_name": "contact_name_confirmation", "people_group": "people_group",
        "request_help": "requested_help", "people_confirm": "affected_people_confirmation",
        "downgrade": "downgrade_confirm", "reuse_contact": "reuse_contact",
    }.get(kind)
    case.pending_contact_name = ["ทดสอบ", "จำลอง"]
    case.pending_people_confirmation = AffectedPeople(other=2)
    case.pending_downgrade = {"life_threat": "ฟื้นแล้ว"}
    case.reuse_contact_source = source.case_id
    case.intake_status = IntakeStatus.AWAITING_CONFIRMATION
    case.personal.first_name = "ทดสอบ"
    case.personal.last_name = "จำลอง"
    case.personal.phone_number = "0800000000"
    case.personal.location = Location(latitude=13.7, longitude=100.5)
    refresh_slots(case)
    a.store.save_case(case)
    user = a.store.user("u")
    if kind == "case_intent":
        user["pending_question"] = "case_intent_confirmation"
        user["held_message_id"] = held
        a.store.save_user(user)
    target_id, revision, actor = case.case_id, case.draft_rev, "u"
    if defect == "revision":
        case.touch(changed=True)
        a.store.save_case(case)
    elif defect == "foreign":
        actor = "other"
        a.handle(actor, postback="consent=yes")
        a.handle(actor, postback="new_case")
    elif defect == "missing":
        target_id = "INC-999999"
    else:
        user["current_case_id"] = source.case_id
        a.store.save_user(user)
    before = [a.store.load_case(item.case_id) for item in (case, source)]
    current_id = a.store.user(actor)["current_case_id"]
    button = REVISION_BUTTONS[kind].format(case=target_id, rev=revision, held=held, source=source.case_id)
    out = a.handle(actor, postback=button)
    assert a.t["stale_button"] in out.output_text
    assert a.store.user(actor)["current_case_id"] == current_id
    assert [a.store.load_case(item.case_id) for item in (case, source)] == before


@pytest.mark.parametrize("kind", ["case_select", "intake", "incident_focus", "location_choice"])
def test_reference_only_buttons_reject_foreign_references(kind):
    a = agent()
    _, case = send(a, "น้ำท่วมบ้าน ขอเรือ")
    a.handle("other", postback="consent=yes")
    foreign = a.store.new_case("other")
    foreign_pin = a.store.add_raw("other", foreign.case_id, "in", "location", "13.7,100.5")
    local_pin = a.store.add_raw("u", case.case_id, "in", "location", "13.8,100.4")
    held = a.store.add_raw("u", case.case_id, "in", "text", "บ้านแม่น้ำท่วม บ้านพ่อน้ำท่วม")
    case.pending_location = Location(latitude=13.8, longitude=100.4)
    a.store.save_case(case)
    user = a.store.user("u")
    if kind == "incident_focus":
        user["pending_question"] = "multiple_incidents"
        user["held_message_id"] = held
        a.store.save_user(user)
    button = {
        "case_select": f"case_select={foreign.case_id}",
        "intake": f"intake={foreign.case_id}",
        "incident_focus": f"incident_focus=0:{foreign_pin}",
        "location_choice": f"location_choice=relocate:{foreign_pin}",
    }[kind]
    out = a.handle("u", postback=button)
    assert a.t["stale_button"] in out.output_text
    assert a.store.load_case(case.case_id) == case
    if kind == "location_choice":
        out = a.handle("u", postback=f"location_choice=relocate:{local_pin}")
        assert a.t["stale_button"] not in out.output_text
        out = a.handle("u", postback=f"location_choice=relocate:{local_pin}")
        assert a.t["stale_button"] in out.output_text


def test_case_select_rejects_inactive_case():
    a = agent()
    case = a.store.new_case("u")
    case.case_status = CaseStatus.INACTIVE
    a.store.save_case(case)
    assert a.t["stale_button"] in a.handle("u", postback=f"case_select={case.case_id}").output_text


def test_older_location_button_still_uses_the_pin_it_names():
    a = agent()
    a.handle("u", location=(13.7, 100.5))
    old = a.handle("u", location=(13.8, 100.6))
    latest = a.handle("u", location=(13.9, 100.7))
    assert old.quick_replies[0].data != latest.quick_replies[0].data
    out = a.handle("u", postback=old.quick_replies[0].data)
    assert a.store.load_case(out.case_id).personal.location == Location(latitude=13.8, longitude=100.6)


def test_older_house_choice_cannot_select_from_a_newer_report():
    a = agent()
    old, _ = send(a, "บ้านแม่น้ำท่วม ยายหมดสติ บ้านพ่อน้ำท่วมถึงเอว")
    latest, _ = send(a, "บ้านแม่น้ำท่วมถึงเอว บ้านพ่อน้ำท่วมถึงหลังคา")
    assert old.pending_question == latest.pending_question == "multiple_incidents"
    assert old.quick_replies[0].data != latest.quick_replies[0].data
    out, _ = send(a, postback=old.quick_replies[0].data)
    assert a.t["stale_button"] in out.output_text
    assert not a.store.active_cases("u")


def test_latest_version_postgres_contract_and_query_work():
    url = os.getenv("HANDOFF_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("isolated PostgreSQL test database not configured")
    store = Store(url)
    try:
        # Seed the existing v4 projection with two versions per confirmed case.
        owner = uuid4().hex
        timestamp = now_bkk().isoformat()
        with store.transaction() as conn:
            start = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM cases").fetchone()[0]
            conn.execute(
                """INSERT INTO cases (case_id, seq, user_ref, case_status, intake_status, priority_reason,
                   current_version, created_at, updated_at, confirmed_at)
                   SELECT %s || '-' || n, %s + n, %s, 'active', 'confirmed', '', 2, %s, %s, %s
                   FROM generate_series(1, 1000) AS n""", (owner, start, owner, timestamp, timestamp, timestamp))
            conn.execute(
                """INSERT INTO case_versions (case_id, version, schema_version, confirmed_at,
                   incident, latitude, longitude, priority_level, priority_reason)
                   SELECT case_id, version, '4.0', %s, '{}', 13.7, 100.5, 'high', 'test reason'
                   FROM cases CROSS JOIN generate_series(1, 2) AS version WHERE user_ref=%s""", (timestamp, owner))
            conn.execute("ANALYZE cases")
            conn.execute("ANALYZE case_versions")
            full = conn.execute("EXPLAIN (ANALYZE, FORMAT JSON) SELECT * FROM pipeline_confirmed_cases_v4").fetchone()[0][0]
            filtered = conn.execute(
                "EXPLAIN (ANALYZE, FORMAT JSON) SELECT * FROM pipeline_confirmed_cases_v4 WHERE case_id=%s",
                (f"{owner}-500",)).fetchone()[0][0]
        target = f"{owner}-500"

        def old_query():
            return next(row for row in store.pipeline_rows() if row["case_id"] == target)

        expected = old_query()
        actual = store.latest_version(target)
        assert actual == expected and actual["version"] == 2
        assert actual["incident_priority"] == {"level": "high", "reason": "test reason"}
        assert store.latest_version("absent") is None
        assert filtered["Plan"]["Actual Rows"] == 1
        assert full["Plan"]["Actual Rows"] >= 1000

        def ms(query):
            start_time = perf_counter()
            query()
            return (perf_counter() - start_time) * 1000

        samples = [(ms(old_query), ms(lambda: store.latest_version(target))) for _ in range(15)]
        print(f"PostgreSQL rows full/filtered: {full['Plan']['Actual Rows']}/1")
        print(f"PostgreSQL median ms full/filtered: {median(a for a, _ in samples):.3f}/{median(b for _, b in samples):.3f}")
    finally:
        store.close()
