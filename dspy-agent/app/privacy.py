"""
Privacy Filter (หัวข้อ 7) — ตรวจและแยก PII ก่อนข้อความใดเข้า Gemini ไม่เรียก LLM

    เบอร์โทร   → [PHONE]    ค่าจริงคืนใน phones เพื่อบันทึกลง case_personal_data
    ชื่อ        → [NAME]     ค่าจริงคืนใน first_names / last_names
    ที่อยู่      → [ADDRESS]  ไม่เก็บเป็น Field อยู่เฉพาะใน Raw Message

"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field

PHONE, NAME, ADDRESS = "[PHONE]", "[NAME]", "[ADDRESS]"
THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍﻿"), None)
_DIGIT_WORDS = {"ศูนย์": "0", "หนึ่ง": "1", "สอง": "2", "สาม": "3", "สี่": "4", "ห้า": "5",
                "หก": "6", "เจ็ด": "7", "แปด": "8", "เก้า": "9"}


def normalize_text(text: str) -> str:
    """NFC, ตัดอักขระความกว้างศูนย์, ตัวเลขไทยเป็นอารบิก"""
    return unicodedata.normalize("NFC", text).translate(_ZERO_WIDTH).translate(THAI_DIGITS)


# เบอร์ไทย มือถือ 10 หลัก เบอร์บ้าน 9 หลัก หรือ +66 คั่นด้วยช่องว่าง - . ได้ทีละหลัก
# ไม่จับเบอร์สายด่วน 3–4 หลัก เช่น 1669 1784
_SEP = r"[ \-.]*"
_PHONE_RE = re.compile(r"(?<![\d+])(?:(?:\+66|66)" + _SEP + r"[1-9](?:" + _SEP + r"\d){7,8}|0" + _SEP + r"[1-9](?:"
                       + _SEP + r"\d){7,8})(?!\d)")
_DIGIT_WORD = "|".join(_DIGIT_WORDS)
_PHONE_DIGIT = rf"(?:[0-9]|{_DIGIT_WORD})"
_NONZERO_PHONE_DIGIT = r"(?:[1-9]|" + "|".join(w for w, digit in _DIGIT_WORDS.items() if digit != "0") + ")"
_WORD_SEP = r"[\s.-]*"
_WORD_PHONE_RE = re.compile(
    rf"(?<![\d+])(?:\+?66|0|ศูนย์){_WORD_SEP}{_NONZERO_PHONE_DIGIT}(?:{_WORD_SEP}{_PHONE_DIGIT}){{7,8}}"
    rf"(?![0-9]|{_DIGIT_WORD})"
)

_NAME_STOP = r"(?=\s|$|[,.!?]|เบอร์|โทร|นามสกุล|อยู่|บ้าน|น้ำ|ค่ะ|ครับ|คะ|นะ)"
_FIRST_NAME_RE = re.compile(r"(?:ชื่อเล่น|ชื่อจริง|ชื่อ|นางสาว|นาย|นาง)\s*(?:ว่า\s*)?([ก-๙A-Za-z]{2,30}?)" + _NAME_STOP)
_LAST_NAME_RE = re.compile(r"นามสกุล\s*(?:ว่า\s*)?([ก-๙A-Za-z]{2,30}?)" + _NAME_STOP)
_NOT_NAMES = {"อะไร", "ไม่รู้", "ไม่ทราบ"}
_ADDRESS_RE = re.compile(
    r"(?:บ้านเลขที่|เลขที่)\s*\d+(?:/\d+)?"
    r"|(?:หมู่ที่|หมู่|ม\.)\s*\d+"
    r"|(?:ซอย|ซ\.)\s*[ก-๙\w\-/]+"
    r"|(?:ถนน|ถ\.)\s*(?!แล้ว|ใหญ่|หน้า|เส้น|ไหน|ครับ|ค่ะ)[ก-๙A-Za-z]+"
)


def normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("66"):
        digits = "0" + digits[2:]
    if not digits.startswith("0") or len(digits) < 2:
        return None
    if digits[1] in "689":
        return digits if len(digits) == 10 else None
    return digits if len(digits) == 9 else None


def _word_phone(raw: str) -> str | None:
    parts = re.findall(_PHONE_DIGIT, raw)
    if not any(part in _DIGIT_WORDS for part in parts):
        return None  # Digit-only forms are handled by the existing phone pattern.
    return normalize_phone("".join(_DIGIT_WORDS.get(part, part) for part in parts))


@dataclass
class FilterResult:
    text: str  # ข้อความที่ส่ง Gemini ได้
    phones: list[str] = field(default_factory=list)
    first_names: list[str] = field(default_factory=list)
    last_names: list[str] = field(default_factory=list)
    address_masked: bool = False


def _replace(regex, text, placeholder, convert=None, sink=None, group=0):
    def sub(m):
        value = m.group(group)
        if convert is not None:
            value = convert(value)
            if value is None:
                return m.group(0)
        if sink is not None:
            if group and value in _NOT_NAMES:
                return m.group(0)
            sink.append(value)
        if group:
            return m.group(0)[: m.start(group) - m.start(0)] + placeholder + m.group(0)[m.end(group) - m.start(0):]
        return placeholder
    return regex.sub(sub, text)


def _mask_phones(text: str, phones: list[str]) -> str:
    word_phones: list[str] = []
    text = _replace(_WORD_PHONE_RE, text, PHONE, _word_phone, word_phones)
    masked = _replace(_PHONE_RE, text, PHONE, normalize_phone, phones)
    phones.extend(word_phones)  # Preserve the established preference for a numeric contact number.
    return masked


def filter_text(text: str) -> FilterResult:
    out = FilterResult(text=normalize_text(text))
    out.text = _mask_phones(out.text, out.phones)
    out.text = _replace(_LAST_NAME_RE, out.text, NAME, sink=out.last_names, group=1)
    out.text = _replace(_FIRST_NAME_RE, out.text, NAME, sink=out.first_names, group=1)
    masked = _ADDRESS_RE.sub(ADDRESS, out.text)
    out.address_masked = masked != out.text
    out.text = masked
    return out


def contains_personal_phone(text: str) -> bool:
    """ใช้ใน Response Validator: คำตอบที่จะส่งต้องไม่มีเบอร์โทรส่วนบุคคล"""
    normalized = normalize_text(text)
    if _PHONE_RE.search(normalized):
        return True  # Keep blocking phone-shaped numeric strings even if not valid contact data.
    phones: list[str] = []
    _mask_phones(normalized, phones)
    return bool(phones)


# ---------------------------------------------------------------------------
# Landmark names before the model (owner 2026-12-06)
# ---------------------------------------------------------------------------
# A landmark keeps its kind ("ใกล้วัด", "อยู่โรงพยาบาล": context for the situation and the
# priority) but its proper name ("สุทธิ") is replaced by a numbered token before any text
# reaches Gemini. The local copy keeps the name for the officer. A name is cut at the first
# word that could carry situation or risk, so masking never removes what happened.
PLACE_RELATION = r"(?:ใกล้|ตรงข้าม|ข้าง|หน้า|หลัง|แถว|เยื้อง|ติด|ปาก|ฝั่ง|ถัดจาก|อยู่|ที่|ใน|ริม|บริเวณ|ตรง|ห่างจาก|จาก)"
PLACE_NOUN = (r"(?:วัด|โรงเรียน|ร้าน|ตลาด|เซเว่น|7-?11|ปั๊ม|สะพาน|คลอง|ห้าง|โรงพยาบาล|รพ\.?|อบต|เทศบาล"
              r"|หมู่บ้าน|ชุมชน|มัสยิด|โบสถ์|สถานี|แยก|ป้าย|ศาลา|โรงงาน|บริษัท|คอนโด|หอพัก)")
# Kinds of place whose name follows even without a relation word ("น้ำท่วมโรงเรียนวัดบางพูด").
# วัด, ร้าน, แยก and ป้าย need a relation word: "วัดไข้" or "แยกกัน" are not places.
PLACE_NOUN_ALONE = (r"(?:โรงเรียน|ตลาด|เซเว่น|7-?11|ปั๊ม|สะพาน|คลอง|ห้าง|โรงพยาบาล|รพ\.?|อบต\.?|เทศบาล"
                    r"|หมู่บ้าน|ชุมชน|มัสยิด|โบสถ์|สถานี|ศาลา|โรงงาน|บริษัท|คอนโด|หอพัก"
                    r"|ตำบล|อำเภอ|จังหวัด|แขวง|เขต)")
_PLACE_NAME_RE = re.compile(rf"(?P<lead>(?:{PLACE_RELATION})+\s*(?:กับ\s*|ๆ\s*)?{PLACE_NOUN}|{PLACE_NOUN_ALONE})"
                            rf"(?P<sep> ?)(?P<name>[ก-๙A-Za-z0-9.\-]+)")
PLACE_NAME_STOP = re.compile(
    r"น้ำ|ท่วม|ปลอดภัย|อันตราย|แล้ว|ครับ|ค่ะ|คะ|ค่า|จ้า|นะ|ได้|ไม่|ยัง|มี|ตอนนี้|กับ|และ|หรือ|ติด|หนี|อพยพ"
    r"|ขอ|ช่วย|ต้องการ|คน|เด็ก|ผู้|ป่วย|เจ็บ|ด่วน|ไฟ|ฝน|ขึ้น|ลง|อยู่|เข้า|ออก|ถึง|เลย|แต่|เพราะ|จะ|กำลัง"
    r"|มาก|เร็ว|สูง|ลึก|ด้วย|หาย|ตาย|จม|พัง|ทรุด|หมด|ขาด|หิว|หนาว|ยา|อาหาร|เรือ|หลังคา|ชั้น|บ้าน|[0-9]|\["
    r"|ยาย|ตา(?!ล)|ปู่|ย่า|แม่|พ่อ|ลูก|พี่|น้อง|หลาน|สามี|ภรรยา|เพื่อน|ป้า|ลุง|แฟน|ครอบครัว"
    r"|ไข้|แผล|สบาย|หายใจ|สติ|ชัก|ปวด|ท้อง|รถ|ทาง|ลิฟต์|สัญญาณ|โทร|ทำ|เป็น|ก็|ให้|ว่า|ไป|มา"
    r"|ล้น|ไหล|แรง|เชี่ยว|แตก|ทะลัก|เอ่อ|ซึม|ปิด|เปิด|ล้อม|ตัด|เต็ม|ขาด|ลอย|จมน้ำ|พัด")
# The model may write a token a little differently ("[PLACE 1]", "[place1]", "[ PLACE1 ]").
_PLACE_TOKEN = re.compile(r"\[\s*PLACE\s*_?\s*(\d+)\s*\]", re.IGNORECASE)
log = logging.getLogger("agent1")


class PlaceMasker:
    """Masks landmark names for one model call and restores them in what the model returns."""

    def __init__(self) -> None:
        self.names: list[str] = []

    def place_names(self, text: str):
        """(landmark start, name start, name end, name) of each maskable landmark in text."""
        for m in _PLACE_NAME_RE.finditer(text):
            name = m["name"]
            cut = PLACE_NAME_STOP.search(name)
            if cut and m["sep"]:
                continue  # a separate word that may carry the situation ("ใกล้วัด ยายติดอยู่")
            name = name[:cut.start()] if cut else name
            if len(name) >= 2:
                yield m.start(), m.start("name"), m.start("name") + len(name), name

    def mask(self, text: str | None) -> str | None:
        if not text:
            return text
        out, last = [], 0
        for _, start, end, name in self.place_names(text):
            if name not in self.names:
                self.names.append(name)
            out += [text[last:start], f"[PLACE{self.names.index(name) + 1}]"]
            last = end
        return "".join(out) + text[last:]

    def restore(self, text):
        """The real names back in place of the tokens. A token for no masked name (one the
        model made up) is removed, never shown to the user; a warning names only the token."""
        if type(text) is not str:
            return text

        def name(m: re.Match) -> str:
            index = int(m[1])
            if 0 < index <= len(self.names):
                return self.names[index - 1]
            log.warning("model output had an unknown place token: %s", m[0])
            return ""
        return _PLACE_TOKEN.sub(name, text)

    def landmarks(self, text: str | None) -> list[str]:
        """Each maskable landmark as typed, with its kind ("ใกล้วัดสุทธิ")."""
        return [text[lead:end] for lead, _, end, _ in self.place_names(text)] if text else []

    def restore_model(self, model):
        """A copy of a pydantic model with every string, list and dict value restored."""
        def value(v):
            if type(v) is str:  # not an enum member such as MessageIntent
                return self.restore(v)
            if isinstance(v, list):
                return [value(x) for x in v]
            if isinstance(v, dict):
                return {k: value(x) for k, x in v.items()}
            return v
        return model.model_copy(update={k: value(getattr(model, k)) for k in type(model).model_fields
                                        if isinstance(getattr(model, k), (str, list, dict))})
