"""Owner 2026-12-05 14:42 "ไม่นับ เก็บเป็น problem": a relative's number does not count as the
reporter's number, so the second phone question must not say one is fine."""
import json
from pathlib import Path

TEMPLATES = json.loads((Path(__file__).resolve().parents[1] / "app/templates_th.json").read_text(encoding="utf-8"))


def test_the_alternate_phone_question_does_not_offer_a_relative_number():
    for text in TEMPLATES["ask_alt"]["phone_number"]:
        assert "ญาติ" not in text and "คนที่อยู่ด้วย" not in text
        assert "ติดต่อคุณ" in text
