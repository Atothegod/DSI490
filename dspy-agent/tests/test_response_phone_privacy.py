import pytest

from app.knowledge import KBDoc
from app.privacy import filter_text
from app.response import Sentence, validate


@pytest.mark.parametrize("phone", [
    "0891234567", "089-123-4567", "089 123 4567", "089  123  4567", "๐๘๙๑๒๓๔๕๖๗",
    "ศูนย์แปดเก้าหนึ่งสองสามสี่ห้าหกเจ็ด", "089-หนึ่งสองสาม-4567",
    "ศูนย์ 8 เก้า 1 2 3 สี่ 5 6 เจ็ด", "ศูนย์แปดเก้า  หนึ่งสองสาม  สี่ห้าหกเจ็ด", "+66 89-หนึ่งสองสาม-4567",
])
def test_inbound_masks_phone_and_outbound_rejects_it(phone):
    text = f"เบอร์ติดต่อ {phone} ค่ะ"
    assert validate([Sentence(kind="empathy", text=text)], [], set()) == ([], False)
    filtered = filter_text(text)
    assert filtered.phones == ["0891234567"]
    assert phone not in filtered.text


@pytest.mark.parametrize("number", ["1669", "1784", "191", "1323", "๐๙", "2", "120", "INC-000123"])
def test_authorized_advice_does_not_treat_short_numbers_as_phone(number):
    text = f"โทร {number}" if number in {"1669", "1784", "191", "1323"} else f"ข้อมูลที่ระบุ {number}"
    doc = KBDoc("test", "emergency", "", text, "", "", "approved", "", "", "", "", "")
    assert not filter_text(text).phones
    assert validate([Sentence(kind="advice", text=text, kb_doc_id="test")], [doc], set())[1]


def test_multiple_inbound_identifiers_are_masked_and_outbound_phone_rejected():
    text = "ชื่อสมชาย นามสกุลใจดี บ้านเลขที่ 12/3 เบอร์ติดต่อ ศูนย์แปดเก้าหนึ่งสองสามสี่ห้าหกเจ็ด"
    filtered = filter_text(text)
    assert filtered.first_names == ["สมชาย"] and filtered.last_names == ["ใจดี"]
    assert filtered.address_masked
    assert filtered.phones == ["0891234567"]
    doc = KBDoc("test", "medical", "", text, "", "", "approved", "", "", "", "", "")
    assert validate([Sentence(kind="advice", text=text, kb_doc_id="test")], [doc], set()) == ([], False)


def test_inbound_keeps_numeric_contact_preference_when_both_forms_are_present():
    filtered = filter_text("ศูนย์แปดเก้าหนึ่งสองสามสี่ห้าหกเจ็ด หรือ 0812345678")
    assert filtered.text == "[PHONE] หรือ [PHONE]"
    assert filtered.phones == ["0812345678", "0891234567"]
