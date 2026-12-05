"""Found by the webhook end-to-end run with Gemini (2026-12-06): in "น้ำท่วมบ้าน มีผู้ใหญ่ 2 คน
เด็ก 1 คน ตาติดเตียง 1 คน ขอเรืออพยพ" the grandfather was not counted (3 instead of 4) and the
bot moved on without asking. A count phrase the parser cannot place makes the counts unclear."""
from app.extraction import _counts_in_incident

TEXT = "น้ำท่วมบ้าน มีผู้ใหญ่ 2 คน เด็ก 1 คน ตาติดเตียง 1 คน ขอเรืออพยพ"


def test_an_uncounted_role_count_leaves_the_counts_to_be_asked():
    assert _counts_in_incident(TEXT) == {}


def test_plain_group_counts_are_still_read():
    assert _counts_in_incident("น้ำท่วมบ้าน มีผู้ใหญ่ 2 คน เด็ก 1 คน ขอเรือ") == {
        "other": (2, "ผู้ใหญ่ 2 คน"), "children": (1, "เด็ก 1 คน")}
