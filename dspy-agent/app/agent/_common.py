from __future__ import annotations

import json
import logging
import re
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from collections.abc import Callable
from uuid import uuid4

from ..case import (
    Case,
    RiskConfirmation,
    all_slots_satisfied,
    append_raw,
    askable,
    diff_snapshots,
    mark_asked,
    mask_phone,
    missing_notice,
    missing_slots,
    next_slot,
    note_unanswered,
    refresh_slots,
    summary_text,
    version_snapshot,
)
from ..extraction import (
    Extractor,
    added_people_unknown,
    companion_count,
    elderly_in_incident,
    explicit_count_list,
    ground,
    incident_clauses,
    is_medical_or_distress,
    is_people_addition,
    leading_people_addition,
    proposed_people,
    replaced_person,
    reported_total,
)
from ..knowledge import KBDoc, KnowledgeBase
from ..priority import (RULESET_VERSION, active_seizure, danger_clause, danger_signal, evaluate_priority, mentions_risk,
                       merge_facts_with_holds, rule_for)
from ..privacy import (PLACE_NAME_STOP, PLACE_NOUN, PLACE_RELATION, FilterResult, PlaceMasker, contains_personal_phone,
                       filter_text, normalize_text)
from ..response import Composed, ResponseGenerator, FORBIDDEN, ADVICE_WORDS
from ..schemas import (
    AFFECTED_GROUPS,
    AFFECTED_LABELS_TH,
    AffectedPeople,
    IGNORED_ASKS_BEFORE_PAUSE,
    PriorityLevel,
    SLOT_LABELS_TH,
    CaseIntent,
    CaseStatus,
    ConversationTurn,
    ContextAnswer,
    Extraction,
    IncidentData,
    IntakeStatus,
    Location,
    MessageIntent,
    QuickReply,
    SlotName,
    TurnOutput,
    now_bkk,
    requested_help_from_text,
    requested_help_phrase,
)
from ..store import Store, parse_time

log = logging.getLogger("agent1")

APP_DIR = Path(__file__).resolve().parent.parent
DRAFT_REMINDER_AFTER = timedelta(minutes=30)
HOTLINES_SHOWN_RECENTLY = timedelta(hours=1)  # the greeting showed the numbers
SUMMARY_MESSAGES = 3
# Assessment follow-ups. Never ask water depth; only direction, escape and hazards.
NO_ESCAPE_Q = "ตอนนี้ยังหนีไปที่สูงหรือจุดปลอดภัยได้ไหมคะ?"
IMMINENT_Q = "ตอนนี้มีอันตรายที่อาจถึงชีวิตเร็ว ๆ นี้ไหมคะ เช่น บ้านกำลังพัง หรือกำลังจะถูกน้ำพัด?"
# Ruleset 1.2.8: a danger to life that is unsure, asked, or not taken by the model is confirmed, never
# assumed. The answer is read by priority._ASKED against these words.
SAFETY_Q = {"life_threat": "ขอยืนยันเพื่อความปลอดภัยค่ะ จากที่บอกว่า “{clause}” ตอนนี้มีอาการแบบนั้นอยู่จริงไหมคะ?",
            "missing_in_danger": "ขอยืนยันเพื่อความปลอดภัยค่ะ ที่บอกว่า “{clause}” ตอนนี้ยังหาตัวไม่เจอใช่ไหมคะ?"}
TOTAL_Q = "จำนวนคนที่บอกมารวมตัวคุณแล้วหรือยังคะ? ช่วยบอกจำนวนรวมทั้งหมดอีกครั้ง เช่น รวมทั้งหมด 5 คนค่ะ"
ROUTE_Q = "ทางออกไปจุดปลอดภัยมีอันตรายไหมคะ เช่น กระแสน้ำแรง หรือไฟฟ้ารั่ว?"
DOWNGRADE_Q = {
    "life_threat": "ขอยืนยันนะคะ ตอนนี้ผู้ที่มีอาการฉุกเฉินรู้สึกตัวดีและหายใจปกติแล้วใช่ไหมคะ?",
    "essential_medication_risk": "ขอยืนยันนะคะ ตอนนี้ไม่มีความเสี่ยงร้ายแรงจากการขาดยาหรืออุปกรณ์แล้วใช่ไหมคะ?",
}
# ตอบรับข้อความรอ ("โอเค" "เดี๋ยวนะ") ได้ไม่เกินนี้ต่อช่อง หลังจากนั้นถือว่าไม่ได้ตอบ จึงไม่วนตอบซ้ำ
FILLER_ACK_LIMIT = 3
NAME_SLOTS = (SlotName.FIRST_NAME, SlotName.LAST_NAME)
CONTACT_SLOTS = (*NAME_SLOTS, SlotName.PHONE_NUMBER, SlotName.LOCATION)
_NAME_PREFIX = re.compile(
    r"^(?:ผม|ดิฉัน|ฉัน|หนู|เรา)?\s*(?:ชื่อ(?:จริง|เล่น)?|นามสกุล)?\s*"
    r"(?:ว่า)?\s*(?:นาย|นางสาว|นาง|น\.ส\.)?\s*")
_NAME_DECLARATION = re.compile(
    r"^(?:(?:ผม|ดิฉัน|ฉัน|หนู|เรา)?\s*(?P<field>ชื่อ(?:จริง|เล่น)?|นามสกุล)|นาย|นางสาว|นาง|น\.ส\.)"
)
# Subject–predicate updates are incident text even if Thai has no spaces.
# A subject alone (e.g. ฝน) can still be a name and goes to confirmation.
_SITUATION_UPDATE = re.compile(
    r"(?:^|\s)(?:ตอนนี้|เมื่อกี้|เมื่อเช้า|เมื่อคืน"
    r"|ฝน(?:ตก|ซา|หยุด|ลง)"
    r"|น้ำ(?:กำลัง)?(?:ขึ้น|ลง|สูง|ลด|เพิ่ม|ไหล|ท่วม|เข้า|เอ่อ)"
    r"|ไฟ(?:ฟ้า)?(?:ดับ|ตัด|ไม่มา|รั่ว)"
    r"|(?:ข้าว|อาหาร|น้ำดื่ม|เสบียง|ยา)(?:หมด|เหลือ|ไม่พอ|ขาด)"
    r"|(?:หนาว|ร้อน|หิว|เหนื่อย)(?:มาก|ขึ้น|จน|แล้ว))"
)
_POLITE = re.compile(r"\s*(?:ครับ|ค่ะ|คะ|ค่า|จ้า|นะ)+\s*$")
_NOT_A_NAME = ("น้ำ", "ท่วม", "ช่วย", "ไม่", "ทำไม", "อะไร", "ยังไง", "ไหม", "ได้", "แล้ว",
               "โอเค", "ตกลง", "เดี๋ยว", "แป๊บ", "แปป", "สักครู่", "ขอบคุณ", "สวัสดี", "ขอโทษ", "สะดวก", "รับทราบ")
# ข้อความรับทราบ/ขอเวลา ที่ไม่ใช่คำตอบของ Slot เช่น "โอเค" "เดี๋ยวนะ" "รอแป๊บ" "ขอเวลาแป๊บนึง"
_FILLER = re.compile(
    r"^(?:(?:โอเค|โอเช|ตกลง|ได้เลย|ได้|รอ|เดี๋ยว|แป๊บ|แปป|นึง|สักครู่|ขอเวลา|ขอบคุณ|ขอบใจ|สวัสดี|อืม|เออ"
    r"|จ้า|จ๊ะ|ค่ะ|คะ|ครับ|คับ|ใช่|รับทราบ|เข้าใจ|ก่อน|นะ|น่า|แล้ว|เลย|ok|okay)\s*)+$", re.IGNORECASE)
# "I can't give this" answers to a contact or pin question (not to the people count,
# where "ไม่มีเด็ก" is an answer). The bot stops asking that item and moves on.
_UNABLE_ALONE = r"ไม่(?:มี|รู้|ทราบ|สะดวก|อยาก|ขอ|ได้|เป็น)|จำไม่ได้"
_UNABLE_TARGET = {
    "location": r"(?:ส่ง|กด|แชร์)(?:หมุด|พิกัด|ตำแหน่ง)?ไม่(?:ได้|เป็น)|ไม่มี(?:หมุด|พิกัด|ตำแหน่ง)",
    "first_name": r"(?:ไม่(?:สะดวก|อยาก|ขอ)(?:บอก|ให้)|ไม่(?:รู้|ทราบ|มี))ชื่อ(?:จริง)?",
    "last_name": r"(?:ไม่(?:สะดวก|อยาก|ขอ)(?:บอก|ให้)|ไม่(?:รู้|ทราบ|มี))นามสกุล",
    "phone_number": r"(?:ไม่(?:สะดวก|อยาก|ขอ)(?:บอก|ให้)|ไม่(?:รู้|ทราบ|มี))เบอร์(?:โทรศัพท์|โทร)?",
}
# A number the user says belongs to someone else (owner 2026-12-05: "ไม่นับ"; "ทุกคนต้อง ... ตอบครบ").
_OTHERS_PHONE = re.compile(
    r"(?:เบอร์(?:นี้)?|โทร)\s*(?:(?:เป็น\s*)?ของ\s*)?(?:คุณ)?"
    r"(?:ญาติ|ลูก|พ่อ|แม่|พี่|น้อง|เพื่อน|สามี|ภรรยา|แฟน|ป้า|ลุง|น้า|อา(?!จ)"
    r"|ปู่|ย่า|ตา(?!ม)|ยาย|หลาน|เจ้าของบ้าน|ผู้ใหญ่บ้าน|คนอื่น)")
# A landmark or typed address. Kept in the problem text (owner 2026-12-05: "เก็บใน problem");
# house number, หมู่, ซอย and ถนน are already [ADDRESS] from the privacy filter.
_PLACE = re.compile(
    r"\[ADDRESS\]|(?:ใกล้|ตรงข้าม|ข้าง|หน้า|หลัง|แถว|เยื้อง|ติด|ปาก|ฝั่ง|ถัดจาก|อยู่)\s*"
    r"(?:กับ\s*|ๆ\s*)?"
    r"(?:วัด|โรงเรียน|ร้าน|ตลาด|เซเว่น|7-?11|ปั๊ม|สะพาน|คลอง|ห้าง|โรงพยาบาล|รพ\.?|อบต|เทศบาล"
    r"|หมู่บ้าน|ชุมชน|มัสยิด|โบสถ์|สถานี|แยก|ป้าย|ศาลา|โรงงาน|บริษัท|คอนโด|หอพัก)")
_UNABLE_SLOTS = (SlotName.LOCATION, SlotName.FIRST_NAME, SlotName.LAST_NAME, SlotName.PHONE_NUMBER)
_PHONE_ONLY = re.compile(r"(?:เบอร์(?:โทรศัพท์|โทร)?|โทรศัพท์|โทร)?\s*\[PHONE\]\s*(?:ครับ|ค่ะ|คะ)?")
_CONTEXT_ADMIN = re.compile(
    r"ผู้ประสบภัย|นามสกุล|ชื่อจริง|เบอร์โทร|หมุด|พิกัด|ทั้งหมดกี่คน|แบ่ง.*กลุ่ม|ระดับน้ำ"
    r"|น้ำ.{0,30}(?:สูง|ลึก|ท่วมถึง|ถึงระดับ|แค่ไหน|เท่าไร|เท่าไหร่|กี่เมตร|กี่เซน|ถึงไหน)")

# Messages that arrive while Gemini is down are held and assessed later (owner decision
# 2026-12-05): the first failure is attempt 1, then retries after these delays.
MAX_REPLAY_ATTEMPTS = 5
REPLAY_BACKOFF = (timedelta(minutes=1), timedelta(minutes=2), timedelta(minutes=4), timedelta(minutes=8))
STALE_REPLAY = timedelta(minutes=2)


class _ReplayFailed(Exception):
    """The model is still unavailable while assessing a held message."""


ExtractFn = Callable[[str, IncidentData, "str | None", str], Extraction]


def is_filler(text: str) -> bool:
    """ข้อความรับทราบ/ขอเวลา ไม่มีสาระให้บันทึก"""
    return bool(_FILLER.fullmatch(normalize_text(text).strip()))


_LEAD_FILLER = re.compile(r"(?:สวัสดี|ขอแจ้งเหตุ|แจ้งเหตุ|ช่วยด้วย|ขอความช่วยเหลือ|ด่วน|ครับ|ค่ะ|คะ|นะ|[\s,.!])+")


def _incident_lead(text: str, clauses: list[str]) -> str | None:
    """Words before the first house ("ยายหมดสติ บ้านแม่… บ้านพ่อ…"): not known to belong to either."""
    lead = text[:text.find(clauses[0])].strip()
    return lead if lead and not _LEAD_FILLER.fullmatch(lead) else None


def _says(text: str, words: str) -> bool:
    """A short typed answer: one of words (a regex alternation), spaces ignored, polite ending allowed."""
    return bool(re.fullmatch(f"(?:{words})(?:ครับ|ค่ะ|คะ)?", re.sub(r"\s+", "", text)))


def _safe_question(question: str | None) -> str | None:
    """A model's follow-up question, or None if it must not be asked. Two questions are cut
    to the first. Clarification is a request for information: never one that carries
    personal data, uncited treatment advice, or admin items asked elsewhere (such as water depth)."""
    question = question or ""
    boundary = re.search(r"(คะ|ครับ|ค่ะ|[?？])\s*(?:และ|แล้ว|อีกทั้ง)", question)
    if boundary:
        question = question[:boundary.start() + len(boundary[1])]
    if (question and filter_text(question).text == question and not FORBIDDEN.search(question)
            and not ADVICE_WORDS.search(question) and not _CONTEXT_ADMIN.search(question)):
        return question
    return None


# "ส่งหมุดไม่ได้" with landmarks and nothing else (owner 2026-12-06): handled locally, no model.
_LANDMARK = re.compile(rf"\[ADDRESS\]|(?:{PLACE_RELATION})+(?:กับ|ๆ)?{PLACE_NOUN}(?P<name>[ก-๙A-Za-z0-9.\-]*)")


def _only_cannot_pin(text: str, inability: str) -> bool:
    """The pin cannot be sent and the rest is landmarks only: nothing left for the model to read.
    Any other word (situation, risk, people, help) sends the message to extraction."""
    s = "".join(_POLITE.sub("", token) for token in text.split())
    start = re.match(f"(?:{inability})", s)
    end = None if start else re.search(f"(?:{inability})$", s)
    if not (start or end):
        return False
    rest = s[start.end():] if start else s[:end.start()]
    if not rest or not re.fullmatch(f"(?:{_LANDMARK.pattern})+", rest):
        return False
    return all(not PLACE_NAME_STOP.search(m["name"] or "") for m in _LANDMARK.finditer(rest))


def _with_landmarks(display: str | None, raw: str | None) -> str | None:
    """The model's summary with every landmark the user typed: one it dropped (or lost with a
    garbled token) is added back, so the officer's copy never loses where the case is."""
    missing = [raw[lead:end] for lead, _, end, name in PlaceMasker().place_names(raw or "")
               if name not in (display or "")]
    if not missing:
        return display
    return append_raw(display, "จุดสังเกตที่ผู้แจ้งพิมพ์: " + " ".join(dict.fromkeys(missing)))


def _model_draft(case: Case, places: PlaceMasker) -> IncidentData:
    """The draft as the model sees it: landmark names masked. It reads problem_text, not
    display_incident(): the clauses added back for the officer (Case.officer_problem) must never
    reach the model, or it could write them into problem_display, where they would outlive a
    fact that was later corrected."""
    return case.incident.model_copy(update={"problem": places.mask(case.problem_text)})


def _mask_personal(case: Case, text: str) -> str:
    """Hide the contact details already held for this case, which the text filter may not know."""
    for value in (case.personal.first_name, case.personal.last_name, case.personal.phone_number):
        if value:
            text = text.replace(value, "[PERSONAL]")
    return text


def _question_key(question: str) -> str:
    return re.sub(
        r"ไม่ทราบว่า|ช่วยบอก|ช่วยเล่า|ตอนนี้|คุณพ่อ|คุณแม่|เพิ่มเติม|หน่อย|ได้ไหม|ครับ|ค่ะ|คะ|นะ|[\s?？]",
        "", question)


@dataclass
class Reply:
    parts: list[str] = field(default_factory=list)
    quick_replies: list[QuickReply] = field(default_factory=list)
    kb_doc_ids: list[str] = field(default_factory=list)

    def add(self, text: str | None):
        if text:
            self.parts.append(text)


_ROLE_COMPOUND = {"แม่": r"น้ำ|บ้าน|ค้า|ครัว|ทัพ|ข่าย|เหล็ก|กุญแจ|พิมพ์|แบบ|ไก่", "ตา": r"ย|ม|ก|ข่าย|ราง|ลาย|มัว",
                  "ลูก": r"ค้า|ความ|หนี้|บอล|เห็บ|น้ำ|ศิษย์|จ้าง|ชิ้น", "พ่อ": r"ค้า|ครัว|บ้าน", "ย่า": r"น",
                  "ปู่": r"ทวด"}
_ROLE_PREFIX = ("ส่วน", "และ", "กับ", "ว่า", "คือ", "คุณ", "ทั้ง", "ของ", "เป็น", "ให้")


def swap_person(text: str, old: str, new: str) -> str:
    """Replace a family role word, not the same letters inside "แม่น้ำ" or "ตาย"."""
    def one(m: re.Match) -> str:
        before, after = text[:m.start()], text[m.end():]
        starts = not before or not re.match(r"[\u0e00-\u0e7f]", before[-1]) or before.endswith(_ROLE_PREFIX)
        compound = _ROLE_COMPOUND.get(old)
        return new if starts and not (compound and re.match(compound, after)) else m[0]
    return re.sub(re.escape(old), one, text)
