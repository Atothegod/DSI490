"""Ruleset 1.2.3 (owner 2026-12-05 18:11 "เอาทางที่ดีที่สุด", after the review of the other
editor's active_seizure check): a current seizure report gives life_threat in code even
when the model misses it, but other uses of "ชัก" ("ชักจะ", "ชักช้า", "ชักชวน"...) do not."""
import pytest

from app.extraction import ground
from app.priority import RULESET_VERSION, active_seizure, evaluate_priority
from app.schemas import Extraction


@pytest.mark.parametrize("text", [
    "พ่อกำลังชัก", "ลูกชักเกร็ง ตัวแข็ง", "ตาชัก ยายติดเตียง", "แม่ยังชักอยู่", "เด็กชักไม่หยุด",
    "ลูกเริ่มชัก", "ยายมีอาการชัก",
])
def test_a_current_seizure_is_life_threat(text):
    assert active_seizure(text)
    ex = ground(Extraction(), text)
    assert ex.risk_facts.life_threat is True
    assert evaluate_priority(ex.risk_facts, ex.risk_fact_evidence).rule_id == "C1"


@pytest.mark.parametrize("text", [
    "น้ำเริ่มชักจะขึ้นเร็ว", "ทำไมเจ้าหน้าที่ยังชักช้า น้ำท่วมบ้าน", "ยังชักชวนกันไปศูนย์พักพิงอยู่",
    "เริ่มชักธงแดงที่หน้าบ้านแล้ว", "ยายชักผ้าห่มขึ้นชั้นสอง", "ลูกชักว่าวเล่น", "ตอนนี้ชักไม่ไหวแล้ว น้ำขึ้นทุกวัน",
    "ลูกชักเมื่อกี้ ตอนนี้หยุดชักแล้ว",
])
def test_other_uses_of_chak_are_not_a_seizure(text):
    assert not active_seizure(text)
    assert ground(Extraction(), text).risk_facts.life_threat is not True


def test_ruleset_version_bumped():
    assert RULESET_VERSION >= "1.2.3"  # 1.2.4 (เดินเองไม่ได้) came later
