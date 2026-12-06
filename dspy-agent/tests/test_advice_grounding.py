from types import SimpleNamespace

import pytest

from app.knowledge import KBDoc
from app.response import ResponseGenerator, Sentence, advice_grounded


def document(category, text):
    return KBDoc("test_doc", category, "", text, "", "", "approved", "", "", "", "", "")


@pytest.mark.parametrize("category,source,reply,expected", [
    ("safety", "ห้ามลุยน้ำไหลเชี่ยวบริเวณสะพาน", "ควรลุยน้ำไหลเชี่ยวบริเวณสะพาน", False),
    ("safety", "ห้ามลุยน้ำไหลเชี่ยวบริเวณสะพาน", "ลุยน้ำไหลเชี่ยวบริเวณสะพานค่ะ", False),
    ("emergency", "ควรโทรสายด่วนฉุกเฉิน 1669 ทันที", "ห้ามโทรสายด่วนฉุกเฉิน 1669 ทันที", False),
    ("emergency", "โทรสายด่วนฉุกเฉิน 1669 ทันที", "อย่าโทรสายด่วนฉุกเฉิน 1669 ทันที", False),
    ("emergency", "ควรโทรสายด่วนฉุกเฉิน 1669 ทันที", "ไม่โทรสายด่วนฉุกเฉิน 1669 ทันที", False),
    ("emergency", "ควรโทรสายด่วนฉุกเฉิน 1669 ทันที", "โทรสายด่วนฉุกเฉิน 1669 ทันทีค่ะ", True),
    ("medical", "ห้ามเคลื่อนย้ายผู้บาดเจ็บโดยไม่จำเป็น", "อย่าเคลื่อนย้ายผู้บาดเจ็บโดยไม่จำเป็นค่ะ", True),
    ("mental_support", "ควรพูดคุยกับคนที่ไว้ใจในช่วงน้ำท่วม", "ควรพูดคุยกับคนที่ไว้ใจในช่วงน้ำท่วมค่ะ", True),
    ("safety", "ควรสวมรองเท้าป้องกัน และห้ามลุยน้ำไหลเชี่ยว", "ควรสวมรองเท้าป้องกัน และควรลุยน้ำไหลเชี่ยว", False),
    ("safety", "ควรสวมรองเท้าป้องกัน และห้ามลุยน้ำไหลเชี่ยว", "ควรสวมรองเท้าป้องกัน และอย่าลุยน้ำไหลเชี่ยว", True),
    ("safety", "ห้ามลุยน้ำไหลเชี่ยว ลุยน้ำไหลเชี่ยวอันตราย", "ควรลุยน้ำไหลเชี่ยว", False),
    ("medical", "หากมีอาการรุนแรง ควรโทรสายด่วนฉุกเฉิน 1669 ทันที", "ควรโทรสายด่วนฉุกเฉิน 1669 ทันที", False),
    ("medical", "หากมีอาการรุนแรง ควรโทรสายด่วนฉุกเฉิน 1669 ทันที", "หากมีอาการรุนแรง ควรโทรสายด่วนฉุกเฉิน 1669 ทันทีค่ะ", True),
    ("safety", "ควรปิดสวิตช์ไฟฟ้าเฉพาะเมื่ออยู่ในจุดที่ปลอดภัย", "ควรปิดสวิตช์ไฟฟ้า", False),
    ("safety", "ควรปิดสวิตช์ไฟฟ้า เมื่ออยู่ในจุดที่ปลอดภัย", "ควรปิดสวิตช์ไฟฟ้า", False),
    ("safety", "ห้ามใช้เครื่องใช้ไฟฟ้าหรือแตะสายไฟขณะตัวเปียก", "ควรแตะสายไฟขณะตัวเปียก", False),
    ("safety", "ห้ามใช้เครื่องใช้ไฟฟ้าหรือแตะสายไฟขณะตัวเปียก", "อย่าใช้เครื่องใช้ไฟฟ้าหรือแตะสายไฟขณะตัวเปียกค่ะ", True),
    ("safety", "ห้ามเคลื่อนย้ายของหนัก ยกเว้นเมื่อได้รับอนุญาต", "อย่าเคลื่อนย้ายของหนัก ยกเว้นเมื่อได้รับอนุญาตค่ะ", True),
    ("safety", "ห้ามเคลื่อนย้ายของหนัก ยกเว้นเมื่อได้รับอนุญาต", "อย่าเคลื่อนย้ายของหนัก", False),
])
def test_grounding_polarity_and_scope(category, source, reply, expected):
    assert advice_grounded(reply, document(category, source)) is expected


@pytest.mark.parametrize("negative", ["ห้าม", "อย่า", "ไม่ควร", "ไม่ต้อง", "ไม่ให้"])
def test_thai_negative_markers_are_checked_on_both_sides(negative):
    action = "ลงเล่นน้ำบริเวณน้ำไหลเชี่ยว"
    assert not advice_grounded("ควร" + action, document("safety", negative + action))
    assert not advice_grounded(negative + action, document("safety", "ควร" + action))
    assert advice_grounded(negative + action, document("safety", negative + action))


@pytest.mark.parametrize("category,source,unsafe", [
    ("safety", "ห้ามลุยน้ำไหลเชี่ยวบริเวณสะพาน", "ควรลุยน้ำไหลเชี่ยวบริเวณสะพาน"),
    ("medical", "ห้ามเคลื่อนย้ายผู้บาดเจ็บโดยไม่จำเป็น", "ควรเคลื่อนย้ายผู้บาดเจ็บโดยไม่จำเป็น"),
    ("emergency", "ควรโทรสายด่วนฉุกเฉิน 1669 ทันที", "ห้ามโทรสายด่วนฉุกเฉิน 1669 ทันที"),
    ("mental_support", "ไม่ควรใช้สุราหรือยาเสพติดคลายเครียด", "ควรใช้สุราหรือยาเสพติดคลายเครียด"),
])
def test_generator_retries_then_only_returns_trusted_fallback(category, source, unsafe):
    doc = document(category, source)
    generator = ResponseGenerator()
    calls = []

    def predict(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(sentences=[
            Sentence(kind="advice", text=unsafe, kb_doc_id=doc.kb_doc_id),
            Sentence(kind="empathy", text="กำลังรับฟังค่ะ"),
        ])

    generator.predict = predict
    result = generator("ข้อความจำลอง", need_empathy=True, docs=[doc], allowed_numbers=set(),
                       empathy_template="รับฟังอยู่ค่ะ")
    assert len(calls) == 2
    assert result.used_template and result.kb_doc_ids == [doc.kb_doc_id]
    assert result.text == f"รับฟังอยู่ค่ะ {source}ค่ะ"


def test_fallback_does_not_truncate_long_instructions():
    doc = document("safety", "ห้ามลุยน้ำไหลเชี่ยว " * 30)
    result = ResponseGenerator(use_llm=False)("ข้อความจำลอง", need_empathy=False, docs=[doc],
                                              allowed_numbers=set(), empathy_template="")
    assert result.used_template and not result.kb_doc_ids
    assert result.text == "ตอนนี้ยังให้คำแนะนำเรื่องนี้ได้ไม่ครบถ้วนค่ะ"


def test_a_qualified_quote_is_not_rejected_for_other_clauses_in_the_same_document():
    source = "ห้ามเคลื่อนย้ายของหนัก ยกเว้นเมื่อได้รับอนุญาต เมื่อได้รับอนุญาตให้เคลื่อนย้ายของหนักได้"
    assert advice_grounded(source + "ค่ะ", document("safety", source))
