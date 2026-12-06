"""Confirmed risk facts that the model's summary dropped are put back into the summary.

known-issues 1 (owner 2026-12-06): `_merge` replaces `problem_display` with the model's
paraphrase. When it drops "ยายติดเตียง", the officer sees only the level and a generic reason.
`Case.display_incident()` now adds, in the user's own words, the clause of every confirmed fact
(value True with a quote) that the summary no longer has. No extra model call; no prefix.

    cd dspy-agent && python -m pytest tests/test_summary_risk_facts.py -q
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_name_slot_risk import MODEL_FACTS, agent, reach, send

from app.case import summary_text, version_snapshot
from app.schemas import Extraction, MessageIntent

FIRST = "น้ำท่วมบ้าน ขอเรือ มีผู้ใหญ่ 2 คน ยายติดเตียงต้องกินยาความดัน"
PREFIXES = ("ข้อมูลเพิ่มเติม", "หมายเหตุ", "(", "[", "•", "- ", ":")


class Summaries:
    """The stand-in extractor of test_name_slot_risk, with a summary chosen per message."""

    def __init__(self, model, summaries):
        self.model, self.summaries = model, summaries

    def __call__(self, text, draft, pending, context):
        ex = self.model(text, draft, pending, context)
        return ex.model_copy(update={"problem": self.summaries.get(text, ex.problem)})


def officer(case):
    return version_snapshot(case)["incident"]["problem"]


def shown(case):
    return summary_text(case).split("\n")[1].removeprefix("เหตุการณ์: ")


def test_a_dropped_bedridden_grandmother_is_put_back_without_a_prefix():
    a = agent()
    a.extract = Summaries(a.model, {"น้ำเริ่มลดแล้ว": "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว ขอเรือ"})
    send(a, FIRST)
    out, case = send(a, "น้ำเริ่มลดแล้ว")
    assert case.problem_display == "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว ขอเรือ"  # the model's words are kept as they are
    text = officer(case)
    assert "ยายติดเตียงต้องกินยาความดัน" in text, text
    assert text.startswith("น้ำท่วมบ้าน น้ำเริ่มลดแล้ว ขอเรือ")
    assert not any(p in text for p in PREFIXES), text
    assert case.priority.rule_id == "H2"


def test_a_summary_that_keeps_the_fact_is_byte_for_byte_unchanged():
    a = agent()
    a.extract = Summaries(a.model, {FIRST: "น้ำท่วมบ้าน ยาย ติดเตียง ต้องกินยาความดัน ขอเรือ"})
    _, case = send(a, FIRST)
    assert officer(case) == case.problem_text == "น้ำท่วมบ้าน ยาย ติดเตียง ต้องกินยาความดัน ขอเรือ"


def test_a_fact_corrected_to_false_is_not_put_back():
    a = agent()
    a.extract = Summaries(a.model, {"ยายเดินเองได้แล้ว": "น้ำท่วมบ้าน ขอเรือ"})
    send(a, FIRST)
    _, case = send(a, "ยายเดินเองได้แล้ว")
    assert case.priority_facts.cannot_self_evacuate is False
    assert "ติดเตียง" not in officer(case)


def test_a_held_recovery_is_not_put_back():
    """"หมดสติ" then "ฟื้นแล้ว": the level stays until the reporter confirms, the words do not."""
    a = agent()
    a.extract = Summaries(a.model, {"แม่ฟื้นแล้ว": "น้ำท่วมบ้าน แม่ฟื้นแล้ว ขอเรือ"})
    reach(a, "location", "น้ำท่วมบ้าน แม่หมดสติ ขอเรือ")
    out, case = send(a, "แม่ฟื้นแล้ว")
    assert out.pending_question == "downgrade_confirm" and case.priority_facts.life_threat is True
    assert "หมดสติ" not in officer(case)


def test_a_fact_waiting_for_confirmation_is_not_put_back():
    a = agent()
    a.extract = Summaries(a.model, {"ตอนนี้ยายเหมือนจะหายใจไม่ออก": "น้ำท่วมบ้าน ขอเรือ"})
    reach(a, "location", "น้ำท่วมบ้าน ขอเรือ มีผู้ใหญ่ 2 คน", "ทางออกปลอดภัย")
    _, case = send(a, "ตอนนี้ยายเหมือนจะหายใจไม่ออก")
    assert case.risk_confirmation is not None and case.priority_facts.life_threat is not True
    assert "หายใจ" not in officer(case)


def test_a_phone_or_house_number_in_the_quote_never_reaches_the_snapshot():
    a = agent()
    a.extract = Summaries(a.model, {"น้ำเริ่มลดแล้ว": "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว"})
    send(a, "บ้านเลขที่ 12/3 ยายติดเตียงโทร0812345678 ติดอยู่ในบ้าน ขอเรือ")
    _, case = send(a, "น้ำเริ่มลดแล้ว")
    snap = json.dumps(version_snapshot(case), ensure_ascii=False)
    for secret in ("0812345678", "081", "12/3", "[PHONE]", "[ADDRESS]", "[NAME]"):
        assert secret not in snap, snap
    assert "ติดเตียง" in officer(case) and "ติดอยู่ในบ้าน" in officer(case)


def test_a_landmark_in_the_quote_keeps_its_real_name_once():
    a = agent()
    a.extract = Summaries(a.model, {"น้ำเริ่มลดแล้ว": "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว"})
    send(a, "น้ำท่วม ติดอยู่ใกล้วัดสุทธิ ขอเรือ")
    _, case = send(a, "น้ำเริ่มลดแล้ว")
    text = officer(case)
    assert "ติดอยู่ใกล้วัด" in text and text.count("สุทธิ") == 1, text
    assert "[PLACE" not in text


def test_a_landmark_the_summary_kept_is_not_repeated_by_the_risk_clause():
    a = agent()
    a.extract = Summaries(a.model, {"น้ำเริ่มลดแล้ว": "น้ำท่วมบ้านแถววัดสุทธิ น้ำเริ่มลดแล้ว"})
    send(a, "น้ำท่วม ยายติดอยู่ใกล้วัดสุทธิ ขอเรือ")
    _, case = send(a, "น้ำเริ่มลดแล้ว")
    text = officer(case)
    assert "ยายติดอยู่ใกล้วัด" in text and text.count("สุทธิ") == 1, text


def test_a_long_quote_is_skipped_and_logged(caplog):
    long = "น้ำท่วมบ้านสูงมากแล้วตอนนี้ยายติดเตียงอยู่ชั้นล่างลูกๆไม่อยู่บ้านกันเลยขอเรือด่วนที่สุดเลยค่ะช่วยด้วย"
    a = agent()
    a.extract = Summaries(a.model, {"น้ำเริ่มลดแล้ว": "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว"})
    send(a, long)
    _, case = send(a, "น้ำเริ่มลดแล้ว")
    _logged().clear()  # each skip is logged once per process
    with caplog.at_level("WARNING", logger="agent1"):
        text = officer(case)
    assert case.priority_facts.cannot_self_evacuate is True
    assert "ติดเตียง" not in text and "ชั้นล่าง" not in text, text
    assert any("risk clause not added" in r.getMessage() and "cannot_self_evacuate" in r.getMessage()
               for r in caplog.records)


def test_an_anchor_word_alone_is_not_added():
    """A quote of only "ติดอยู่" says nothing of who; after "ยายติดเตียง" it would mislead."""
    a = agent()
    a.extract = Summaries(a.model, {"น้ำเริ่มลดแล้ว": "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว"})
    send(a, "น้ำท่วม ติดอยู่")
    _, case = send(a, "น้ำเริ่มลดแล้ว")
    assert case.priority_facts.trapped is True
    assert "ติดอยู่" not in officer(case)


def _logged():
    from app import case as case_module
    return case_module._LOGGED


def test_facts_that_share_one_quote_are_added_once():
    a = agent()
    a.extract = Summaries(a.model, {"น้ำเริ่มลดแล้ว": "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว"})
    send(a, "น้ำท่วม ยายติดอยู่หมดสติ ขอเรือ")  # trapped and life_threat from one clause
    _, case = send(a, "น้ำเริ่มลดแล้ว")
    assert case.priority_facts.trapped and case.priority_facts.life_threat
    assert officer(case).count("ยายติดอยู่หมดสติ") == 1, officer(case)


def test_the_user_sees_what_the_officer_gets():
    a = agent()
    a.extract = Summaries(a.model, {"น้ำเริ่มลดแล้ว": "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว"})
    send(a, FIRST)
    _, case = send(a, "น้ำเริ่มลดแล้ว")
    assert shown(case) == officer(case)
    assert "ยายติดเตียง" in shown(case)


def test_no_extra_model_call():
    plain, filled = agent(), agent()
    for a in (plain, filled):
        a.extract = Summaries(a.model, {"น้ำเริ่มลดแล้ว": "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว"})
        send(a, FIRST)
        _, case = send(a, "น้ำเริ่มลดแล้ว")
        officer(case), summary_text(case)
    assert filled.model.calls == plain.model.calls == [FIRST, "น้ำเริ่มลดแล้ว"]


def test_the_known_issues_scenario():
    """known-issues 1: "…ยายติดเตียงต้องกินยาความดัน" then "น้ำเริ่มลดแล้ว"."""
    a = agent()
    a.extract = Summaries(a.model, {"น้ำเริ่มลดแล้ว": "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว ขอเรือ"})
    send(a, FIRST)
    out, case = send(a, "น้ำเริ่มลดแล้ว")
    assert case.personal.first_name is None  # the case is still in intake; nothing else moved
    assert officer(case) == "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว ขอเรือ ยายติดเตียงต้องกินยาความดัน"
    assert case.incident.affected_people.other == 2
    assert case.priority.rule_id == "H2"


def test_the_help_phrase_is_not_repeated_after_a_risk_clause():
    a = agent()
    a.extract = Summaries(a.model, {"น้ำเริ่มลดแล้ว": "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว"})
    send(a, "น้ำท่วม ติดอยู่ในบ้าน ขอเรือ")
    _, case = send(a, "น้ำเริ่มลดแล้ว")
    text = officer(case)
    assert "ติดอยู่ในบ้าน" in text and text.count("เรือ") == 1, text


def test_a_fact_of_the_other_household_is_never_added():
    """Two cases of one user: B's bedridden grandmother must not reach A's summary (and vice versa)."""
    a = agent()
    a.extract = Summaries(a.model, {"น้ำเริ่มลดแล้ว": "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว"})
    out_a, case_a = send(a, "น้ำท่วมบ้าน ขอเรือ")
    assert not case_a.priority_facts.cannot_self_evacuate
    a.handle("u", postback="new_case")
    out_b, case_b = send(a, "น้ำท่วมอีกบ้าน ยายติดเตียงต้องกินยาความดัน")
    assert out_b.case_id != out_a.case_id and case_b.priority_facts.cannot_self_evacuate is True
    a_now = a.store.load_case(out_a.case_id)
    assert "ติดเตียง" not in officer(a_now) and "ยาย" not in summary_text(a_now), officer(a_now)
    assert "ยายติดเตียง" in officer(case_b)
    for case in (a_now, case_b):
        assert shown(case) == officer(case)


def test_the_model_never_sees_the_clauses_added_for_the_officer():
    a = agent()
    sent = []
    inner = Summaries(a.model, {"น้ำเริ่มลดแล้ว": "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว"})
    a.extract = lambda text, draft, pending, context: (sent.append((text, draft.problem)), inner(text, draft, pending, context))[1]
    send(a, FIRST)
    _, case = send(a, "น้ำเริ่มลดแล้ว")
    assert "ยายติดเตียง" in officer(case)  # the officer copy has it ...
    send(a, "ตอนนี้น้ำลดลงมากแล้ว")
    # ... the model's draft does not: after its own summary dropped the words, they are not handed back
    assert all("ยายติดเตียง" not in (draft or "") for _, draft in sent[2:]), sent


def test_a_fact_corrected_to_false_leaves_no_trace_in_the_next_draft_or_summary():
    a = agent()
    sent = []
    inner = Summaries(a.model, {"น้ำเริ่มลดแล้ว": "น้ำท่วมบ้าน น้ำเริ่มลดแล้ว",
                                "ยายเดินเองได้แล้ว": "น้ำท่วมบ้าน ยายเดินเองได้แล้ว"})
    a.extract = lambda text, draft, pending, context: (sent.append((text, draft.problem)), inner(text, draft, pending, context))[1]
    send(a, FIRST)
    _, case = send(a, "น้ำเริ่มลดแล้ว")
    assert "ยายติดเตียง" in officer(case)
    _, case = send(a, "ยายเดินเองได้แล้ว")
    assert case.priority_facts.cannot_self_evacuate is False
    assert "ติดเตียง" not in officer(case) and "ติดเตียง" not in summary_text(case)
    send(a, "ขอบคุณค่ะ น้ำลดแล้ว")
    assert all("ติดเตียง" not in (draft or "") for text, draft in sent[2:]), sent
    _, case = send(a, "น้ำลดแล้วจริงๆ")
    assert "ติดเตียง" not in officer(case)
