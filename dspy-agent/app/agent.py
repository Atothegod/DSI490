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

from .case import (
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
from .extraction import (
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
from .knowledge import KBDoc, KnowledgeBase
from .priority import (RULESET_VERSION, active_seizure, danger_clause, danger_signal, evaluate_priority, mentions_risk,
                       merge_facts_with_holds, rule_for)
from .privacy import FilterResult, contains_personal_phone, filter_text, normalize_text
from .response import Composed, ResponseGenerator, FORBIDDEN, ADVICE_WORDS
from .schemas import (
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
from .store import Store, parse_time

log = logging.getLogger("agent1")

APP_DIR = Path(__file__).resolve().parent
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
_NAME_PREFIX = re.compile(r"^(?:ผม|ดิฉัน|ฉัน|หนู|เรา)?\s*(?:ชื่อ(?:จริง|เล่น)?|นามสกุล)?\s*(?:ว่า)?\s*(?:นาย|นางสาว|นาง|น\.ส\.)?\s*")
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
_FILLER = re.compile(r"^(?:(?:โอเค|โอเช|ตกลง|ได้เลย|ได้|รอ|เดี๋ยว|แป๊บ|แปป|นึง|สักครู่|ขอเวลา|ขอบคุณ|ขอบใจ|สวัสดี|อืม|เออ"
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
_OTHERS_PHONE = re.compile(r"(?:เบอร์(?:นี้)?|โทร)\s*(?:(?:เป็น\s*)?ของ\s*)?(?:คุณ)?(?:ญาติ|ลูก|พ่อ|แม่|พี่|น้อง|เพื่อน|สามี|ภรรยา|แฟน|ป้า|ลุง|น้า|อา(?!จ)"
                           r"|ปู่|ย่า|ตา(?!ม)|ยาย|หลาน|เจ้าของบ้าน|ผู้ใหญ่บ้าน|คนอื่น)")
# A landmark or typed address. Kept in the problem text (owner 2026-12-05: "เก็บใน problem");
# house number, หมู่, ซอย and ถนน are already [ADDRESS] from the privacy filter.
_PLACE = re.compile(r"\[ADDRESS\]|(?:ใกล้|ตรงข้าม|ข้าง|หน้า|หลัง|แถว|เยื้อง|ติด|ปาก|ฝั่ง|ถัดจาก|อยู่)\s*(?:กับ\s*|ๆ\s*)?"
                    r"(?:วัด|โรงเรียน|ร้าน|ตลาด|เซเว่น|7-?11|ปั๊ม|สะพาน|คลอง|ห้าง|โรงพยาบาล|รพ\.?|อบต|เทศบาล"
                    r"|หมู่บ้าน|ชุมชน|มัสยิด|โบสถ์|สถานี|แยก|ป้าย|ศาลา|โรงงาน|บริษัท|คอนโด|หอพัก)")
_UNABLE_SLOTS = (SlotName.LOCATION, SlotName.FIRST_NAME, SlotName.LAST_NAME, SlotName.PHONE_NUMBER)
_PHONE_ONLY = re.compile(r"(?:เบอร์(?:โทรศัพท์|โทร)?|โทรศัพท์|โทร)?\s*\[PHONE\]\s*(?:ครับ|ค่ะ|คะ)?")
_CONTEXT_ADMIN = re.compile(r"ผู้ประสบภัย|นามสกุล|ชื่อจริง|เบอร์โทร|หมุด|พิกัด|ทั้งหมดกี่คน|แบ่ง.*กลุ่ม|ระดับน้ำ|น้ำ.{0,30}(?:สูง|ลึก|ท่วมถึง|ถึงระดับ|แค่ไหน|เท่าไร|เท่าไหร่|กี่เมตร|กี่เซน|ถึงไหน)")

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


def _mask_personal(case: Case, text: str) -> str:
    """Hide the contact details already held for this case, which the text filter may not know."""
    for value in (case.personal.first_name, case.personal.last_name, case.personal.phone_number):
        if value:
            text = text.replace(value, "[PERSONAL]")
    return text


def _question_key(question: str) -> str:
    return re.sub(r"ไม่ทราบว่า|ช่วยบอก|ช่วยเล่า|ตอนนี้|คุณพ่อ|คุณแม่|เพิ่มเติม|หน่อย|ได้ไหม|ครับ|ค่ะ|คะ|นะ|[\s?？]", "", question)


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


class Agent1:
    def __init__(self, store: Store, knowledge: KnowledgeBase, *, extractor: ExtractFn | None = None,
                 generator: ResponseGenerator | None = None, templates_path: Path = APP_DIR / "templates_th.json"):
        self.store = store
        self.kb = knowledge
        self.extract = extractor or Extractor()
        self.generate = generator or ResponseGenerator()
        self.t = json.loads(Path(templates_path).read_text(encoding="utf-8"))
        self.labels = self.t["labels"]

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------

    def handle(self, user_ref: str, *, text: str | None = None, location: tuple[float, float] | None = None,
               postback: str | None = None) -> TurnOutput:
        user = self.store.user(user_ref)
        if user["consent"] != "granted":
            return self._consent(user, postback)
        if text is not None and text.strip() in {self.labels["new_case"], "เหตุใหม่", "แจ้งใหม่", "ขอแจ้งเหตุใหม่"}:
            postback = "new_case"
        if postback is not None:
            return self._postback(user, postback)
        if location is not None:
            return self._location(user, Location(latitude=location[0], longitude=location[1]))
        if self.store.pending_queued(user_ref):
            return self._text_behind_held(user, text or "")
        return self._text(user, text or "")

    # ------------------------------------------------------------------
    # Consent (หัวข้อ 7)
    # ------------------------------------------------------------------

    def _consent(self, user, postback) -> TurnOutput:
        reply = Reply()
        if postback == "consent=yes":
            user["consent"], user["consent_at"] = "granted", now_bkk().isoformat()
            self.store.save_user(user)
            reply.add(self.t["consent_granted"])
        elif postback == "consent=no":
            user["consent"], user["consent_at"] = "declined", now_bkk().isoformat()
            self.store.save_user(user)
            channels = self._hotlines()
            reply.add(self.t["consent_declined"] if channels else self.t["consent_declined_no_kb"])
            self._add_channels(reply, channels)
        else:
            reply.add(self.t["privacy_greeting"])
            # A first message may already be an emergency. Approved numbers need no consent:
            # the message itself is not read here.
            if self._emergency_lines(reply, "privacy_notice_emergency"):
                user["hotlines_shown_at"] = now_bkk().isoformat()
                self.store.save_user(user)
            reply.add(self.t["privacy_notice"])
            reply.quick_replies = [QuickReply(label=self.labels["consent_yes"], data="consent=yes"),
                                   QuickReply(label=self.labels["consent_no"], data="consent=no")]
        return self._output(reply)

    # ------------------------------------------------------------------
    # Free text
    # ------------------------------------------------------------------

    def _text(self, user, text: str, *, message_id: str | None = None, reply: Reply | None = None,
              selected: bool = False, replay: bool = False, numbers_shown: bool = False,
              source_message_id: str | None = None) -> TurnOutput:
        reply = reply or Reply()
        case = self._current_case(user)
        f = filter_text(text)
        if not selected and not replay:
            safety_answer = self._answer_risk_text(user, case, text, reply)
            if safety_answer is not None:
                return safety_answer
        if message_id is None:
            message_id = self.store.add_raw(user["user_ref"], case.case_id if case else None, "in", "text", text)
        if case and case.pending_question == "contact_name_confirmation":
            choice = "yes" if _says(f.text, "ใช่|ใช่แล้ว|ถูกต้อง") else "no" if _says(f.text, "ไม่ใช่|ไม่") else None
            if choice:
                return self._postback(user, f"contact_name={choice}:{case.case_id}:{case.draft_rev}")
            if not is_filler(text) and case.pending_contact_name:
                case.pending_question = "first_name" if case.pending_contact_name[0] else "last_name"
                case.pending_contact_name = None
        if user.get("pending_question") == "case_intent_confirmation":
            choice = "yes" if _says(f.text, "ใช่|เหตุใหม่") else "no" if _says(f.text, "ไม่ใช่|เคสเดิม") else None
            if choice and case:
                return self._postback(user, f"case_intent={choice}:{case.case_id}:{case.draft_rev}:{user['held_message_id']}")
        user["pending_question"] = None
        clauses = incident_clauses(f.text)
        if clauses:
            user["pending_question"] = "multiple_incidents"
            user["held_message_id"] = message_id
            self._warn_before_choice(user, f.text, reply)
            lead = _incident_lead(f.text, clauses)
            reply.add("มีเหตุอยู่มากกว่าหนึ่งบ้านค่ะ ขอแยกเป็นคนละเคสเพื่อไม่ให้จำนวนคนและพิกัดปนกัน "
                      + (f"“{lead[:60]}” เป็นเหตุของบ้านไหนคะ? เลือกบ้านนั้นก่อน แล้วค่อยแจ้งอีกบ้านต่อได้ค่ะ" if lead
                         else "ต้องการเริ่มเปิดเคสบ้านไหนก่อนคะ?"))
            reply.quick_replies = [QuickReply(label=clause.split('ที่')[0][:16], data=f"incident_focus={i}:{message_id}")
                                   for i, clause in enumerate(clauses[:4])]
            return self._finish(user, None, reply)

        if case and case.pending_question == "downgrade_confirm" and case.pending_downgrade:
            choice = ("yes" if _says(f.text, "ใช่|ใช่แล้ว|ถูกต้อง|ยืนยัน")
                      else "no" if _says(f.text, "ไม่ใช่|ไม่|ยังไม่|ยัง") else None)
            if choice:
                self._resolve_downgrade(case, choice == "yes", reply)
                return self._finish(user, case, reply)
            # Any other message: keep the current level and continue normally.
            self._clear_downgrade(case, confirmed=False)

        if case and case.pending_question == "reuse_contact":
            reuse = next((value for value, words in [(True, "ใช่|ใช้เดิม|เหมือนเดิม|ข้อมูลเดิม"),
                                                     (False, "ไม่ใช่|ไม่ใช้|ไม่|ข้อมูลใหม่")]
                          if _says(f.text, words)), None)
            if reuse is not None:
                self._reuse_contact(case, reuse, reply)
                return self._finish(user, case, reply)

        if case and f.phones and _OTHERS_PHONE.search(f.text):
            f.phones.clear()  # not the reporter's number; it stays in the raw message only
            reply.add(self.t["phone_not_reporter"])

        unable_slot = next((s for s in _UNABLE_SLOTS if case and case.pending_question == s.value), None)
        inability = _UNABLE_TARGET[unable_slot] if unable_slot is not None else ""
        if inability and _says(f.text, f"{_UNABLE_ALONE}|{inability}"):
            self._mark_unable(case, unable_slot, reply)
            if not case.hotlines_given:
                self._brief_channels(case, reply, "emergency_after")
            self._continue(case, reply)
            return self._finish(user, case, reply)

        if case and case.pending_question == "people_group":
            group = re.fullmatch(r"(ผู้ใหญ่|เด็ก|ผู้สูงอายุ|คนแก่|ผู้พิการ|หญิงตั้งครรภ์|คนท้อง)(?:ครับ|ค่ะ|คะ|จ้า)?", f.text.strip())
            if group and (case.pending_people_label or "").isdigit():
                return self._text(user, f"มี{group[1]}เพิ่มอีก {case.pending_people_label} คน",
                                  message_id=message_id, reply=reply, selected=True)
        confirming = case is not None and case.pending_question == "affected_people_confirmation"
        added = (added_people_unknown(f.text) if case and case.incident.problem
                 and not (confirming and (case.people_repeat or case.pending_people_confirmation is None))
                 else None)
        if added and not self._can_pause_intake(case):
            # "มีคนอีกหนึ่งคน" (owner, HTML chat 2026-12-06): ask the group, then add and resume.
            if confirming:
                # "มีอีกคนนึงด้วย" answers "มีผู้สูงอายุ 1 คน ใช่ไหม มีใครเพิ่มเติมไหม" (02:11): the
                # proposal stands, and one more person is added once the group is known.
                case.incident.affected_people = case.pending_people_confirmation
                case.slots[SlotName.AFFECTED_PEOPLE].evidence = "user_confirmed"
                case.pending_people_confirmation = None
                case.pending_people_label = None
            case.last_user_at = now_bkk()
            self._ask_people_group(case, reply, added)
            return self._finish(user, case, reply)

        # "มีคนอยู่ด้วย 3 คน" may or may not count the reporter, so the total is asked. A risk
        # report in the same message is read first ("มีคนอยู่ด้วย 3 คน พ่อหมดสติ"), see below.
        with_reporter = companion_count(f.text)
        needs_total = with_reporter is not None and reported_total(f.text) is None
        if (case and needs_total and with_reporter.start() == 0
                and re.fullmatch(r"\s*(?:ครับ|ค่ะ|คะ)?\s*", f.text[with_reporter.end():])
                and not self._can_pause_intake(case)):
            case.pending_question = SlotName.AFFECTED_PEOPLE.value
            reply.add(TOTAL_Q)
            return self._finish(user, case, reply)

        if case and case.pending_question == SlotName.PHONE_NUMBER.value:
            attempt = normalize_text(text).strip()
            if not f.phones and re.fullmatch(r"(?:เบอร์(?:โทรศัพท์|โทร)?|โทรศัพท์|โทร)?\s*[\d +().-]+\s*(?:ครับ|ค่ะ|คะ)?", attempt):
                case.last_user_at = now_bkk()
                reply.add(self.t["invalid_phone"])
                return self._finish(user, case, reply)

        # "โอเค" "เดี๋ยวนะ" ระหว่างถามข้อมูลติดต่อ: ไม่ใช่คำตอบ ไม่ส่ง LLM ไม่นับเป็นการถามซ้ำ และไม่เก็บเป็นชื่อ
        pending_slot = next((s for s in CONTACT_SLOTS if case and case.pending_question == s.value), None)
        if (pending_slot is not None and is_filler(text) and not f.phones
                and case.slots[pending_slot].filler_acks < FILLER_ACK_LIMIT):
            case.last_user_at = now_bkk()
            case.slots[pending_slot].filler_acks += 1
            reply.add(self.t["filler_ack"].format(label=SLOT_LABELS_TH[pending_slot]))
            if pending_slot == SlotName.LOCATION:
                reply.quick_replies = [QuickReply(type="location", label=self.labels["share_location"])]
            return self._finish(user, case, reply)

        subject_reply = re.fullmatch(r"(?:คุณ)?(พ่อ|แม่|ตา|ยาย|ปู่|ย่า|ลูก)(?:ครับ|ค่ะ|คะ)?", f.text.strip())
        if (case and case.context_subject and subject_reply
                and case.pending_question not in {"affected_people", "affected_people_confirmation"}):
            old, new = case.context_subject, subject_reply[1]
            case.context_subject = new
            if case.problem_display:
                case.problem_display = case.problem_display.replace(old, new)
            if case.context_question:
                case.context_question = re.sub(r"(?:คุณ)?(?:พ่อ|แม่|ตา|ยาย|ปู่|ย่า|ลูก)(?=มีอาการ|ได้รับ|เจ็บ|ล้ม|ปวด|เป็น)",
                                               "คุณ" + new, case.context_question)
            case.last_user_at = now_bkk()
            if old != new:
                case.incident.problem = append_raw(case.incident.problem, f.text)
                self._data_changed(case)
            reply.add(self.t["subject_received"].format(person=new))
            self._continue(case, reply)
            return self._finish(user, case, reply)

        if case and case.pending_people_confirmation and case.pending_question == "affected_people_confirmation":
            # Checked in this order: a repeated addition first asks "another person or the same one?".
            answers = [(True, "ใช่|ถูกต้อง|ถูก|ยืนยัน|ไม่มีเพิ่มเติม"), (False, "ไม่ใช่|ไม่ถูก|ไม่")]
            if case.people_repeat:
                answers = [(True, "อีก(?:หนึ่ง|1)?คน|คนใหม่|คนละคน"), (False, "คนเดิม|คนเดียวกัน|ซ้ำ|แจ้งซ้ำ"), *answers]
            accepted = next((value for value, words in answers if _says(f.text, words)), None)
            if accepted is not None:
                self._resolve_people(case, accepted, reply)
                return self._finish(user, case, reply)

        # A risk report goes to extraction even while a contact item is asked ("0812345678 ยายติดเตียง").
        if (case is not None and not _SITUATION_UPDATE.search(f.text)
                and not is_medical_or_distress(f.text) and not mentions_risk(f.text)
                and self._direct_answer(case, f, text, reply)):
            return self._finish(user, case, reply)

        # A volunteered name outside the name question must not become incident
        # text or be sent to the LLM. Confirm ambiguous two-word names locally.
        parts = self._name_parts(text)
        if (case and parts and len(parts) == 2 and case.incident.problem and not case.consultation_active
                and not (f.first_names or f.last_names) and not case.personal.first_name
                and case.pending_question not in {"requested_help", "reuse_contact"}):
            self._offer_contact_name(case, reply, *parts)
            return self._finish(user, case, reply)

        help_choice = (case is not None and case.pending_question == "requested_help" and selected
                       and case.pending_people_confirmation is not None
                       and f.text in {"ต้องการอาหารและน้ำดื่ม", "ต้องการเรือช่วยอพยพ", "ยังไม่แน่ใจว่าต้องการอะไร"})
        if explicit_count_list(f.text) is not None or proposed_people(f.text) is not None or help_choice:
            ex = ground(Extraction(intents=[MessageIntent.INCIDENT]), f.text)
        else:
            try:
                proposal = self.extract(f.text, case.display_incident() if case else IncidentData(),
                                        case.pending_question if case else None,
                                        self._conversation_context(case) if case else "")
            except Exception as exc:  # Gemini down, timeout or API error
                if active_seizure(f.text) and not incident_clauses(f.text):
                    log.warning("extractor unavailable during seizure report: %s", type(exc).__name__)
                    proposal = Extraction()
                elif replay:
                    raise _ReplayFailed(type(exc).__name__) from exc
                else:
                    return self._extractor_unavailable(user, case, exc, message_id)
            ex = ground(proposal, f.text, risk_question=self._risk_question(case) if case else None)
        if with_reporter:
            # Not a total: drop the count read from "มีคนอยู่ด้วย N" and ask the total after the risk.
            for group, quote in list(ex.affected_people_evidence.items()):
                at = f.text.find(quote)
                if at < 0 or (at < with_reporter.end() and at + len(quote) > with_reporter.start()):
                    setattr(ex.affected_people, group, None)
                    del ex.affected_people_evidence[group]
            if needs_total:
                # Keep the reporter's exact wording until they clarify whom the count includes.
                # A paraphrase can turn "มีคนอยู่ด้วย 3 คน" into an unsupported total.
                ex.problem = ex.problem_evidence = f.text

        if re.fullmatch(r"\s*(?:ขอแก้(?:ไข)?\s*)?(?:รวม(?:ทั้งหมด)?|ทั้งหมด|มี|เหลือ)?\s*\d+\s*คน\s*(?:ครับ|ค่ะ|คะ)?", f.text):
            ex.case_intent = CaseIntent.SAME_CASE
        mixed_addition = leading_people_addition(f.text) if reported_total(f.text) is None else None
        if mixed_addition:
            _, end = mixed_addition
            for group, quote in list(ex.affected_people_evidence.items()):
                if f.text.find(quote) < end:
                    setattr(ex.affected_people, group, None)
                    del ex.affected_people_evidence[group]
        # Multi-Case: เจตนาและการยืนยันเป็นตัวแยกเคส ไม่ใช้ระยะทาง
        actives = self.store.active_cases(user["user_ref"])
        has_incident = bool(ex.intents or ex.problem or ex.affected_people.has_anyone())
        if (ex.intents and set(ex.intents) <= {MessageIntent.QUESTION, MessageIntent.EMOTIONAL}
                and not ex.affected_people.has_anyone() and ex.help_status != "known"
                and not any(v is True for v in ex.risk_facts.model_dump().values())):
            has_incident = False  # "ควรเตรียมอะไรใส่กระเป๋าฉุกเฉิน น้ำยังไม่เข้าบ้าน": answer, no case
        if ((ex.case_intent == CaseIntent.UNCLEAR and len(actives) > 1 and not selected)
                or (case is None and len(actives) > 1 and has_incident and not selected)):
            self._warn_before_choice(user, f.text, reply, ex)
            return self._ask_case_selection(user, actives, message_id, reply)
        if case is None and len(actives) == 1:
            case = actives[0]
        if ex.case_intent == CaseIntent.NEW_CASE and ex.problem and case is not None and not selected and (case.incident.problem or case.current_version):
            user["pending_question"] = "case_intent_confirmation"
            user["held_message_id"] = message_id
            self._warn_before_choice(user, f.text, reply, ex)
            ref = f"{case.case_id}:{case.draft_rev}:{message_id}"
            reply.add("ข้อความนี้เป็นเรื่องใหม่ หรืออยากเพิ่มข้อมูลในเรื่องเดิมคะ?")
            reply.quick_replies = [QuickReply(label="เหตุใหม่", data=f"case_intent=yes:{ref}"),
                                   QuickReply(label="เพิ่มในเรื่องเดิม", data=f"case_intent=no:{ref}")]
            return self._finish(user, None, reply)
        if case is None and has_incident:
            case = self._open_case(user)
        if case is None:
            # ถามหรือระบายความรู้สึกโดยยังไม่แจ้งเหตุ: ตอบได้โดยไม่สร้างเคส
            self._support(reply, None, ex, f)
            reply.add(self.t["greeting"] if not reply.parts else None)
            return self._finish(user, None, reply)

        self.store.attach_raw(message_id, case.case_id)
        unbound_safety_question = (case.context_question if self._safety_question_pending(case)
                                   and self._pending_risk(case) is None else None)
        if numbers_shown:  # with the question the user just answered by picking a house or case
            case.hotlines_given = True
        if ex.case_intent == CaseIntent.RELOCATE:
            case.expect_relocation = True
        previous_people = case.incident.affected_people.model_copy() if is_people_addition(f.text) else None
        self._merge(case, ex, f)
        if mixed_addition and case.pending_people_confirmation is None:
            case.pending_people_label = str(mixed_addition[0])
        if (unable_slot is not None and case.pending_question == unable_slot.value
                and re.match(inability, f.text.strip()) and not case.slots[unable_slot].satisfied):
            self._mark_unable(case, unable_slot, reply)
        if previous_people is not None and case.pending_people_confirmation is None:
            people = case.incident.affected_people
            added = [(group, (getattr(people, group) or 0) - (getattr(previous_people, group) or 0))
                     for group in AFFECTED_GROUPS]
            groups = [f"{AFFECTED_LABELS_TH[group]} {count} คน" for group, count in added if count > 0]
            if groups:
                total = sum(getattr(people, group) or 0 for group in AFFECTED_GROUPS)
                reply.add(self.t["people_added"].format(groups=", ".join(groups), total=total))
        if case.pending_downgrade and case.pending_question != "downgrade_confirm":
            self._ask_downgrade(case, reply)
            return self._finish(user, case, reply)
        if re.search(r"(?:อยาก|ขอ|แค่).*ปรึกษา|ปรึกษาก่อน", f.text):
            case.consultation_active = True
        if MessageIntent.QUESTION in ex.intents and re.search(r"แผล|ไข้|ป่วย|เจ็บ|ปวด|บวม|ยา", f.text):
            case.consultation_active = True
        if re.search(r"ขอแจ้งเหตุ|ต้องการแจ้งเหตุ|กรอกข้อมูลส่งต่อ|บันทึกเคส|ขอเรือ|ต้องการเรือ", f.text):
            case.consultation_active = False
        acknowledgement = ex.correction_acknowledgement if re.search(r"แก้|เปลี่ยนจาก|ไม่ใช่", f.text) else None
        if (acknowledgement and filter_text(acknowledgement).text == acknowledgement
                and not FORBIDDEN.search(acknowledgement) and not ADVICE_WORDS.search(acknowledgement)):
            reply.add(acknowledgement)
        first_critical_reply = self._is_critical(case) and not case.emergency_notified
        if first_critical_reply:
            # Owner 2026-12-05 18:10: Critical gets 1669/1784 at once, briefly, once.
            case.emergency_notified = True
            if not numbers_shown:
                self._brief_channels(case, reply, "emergency_now")
        fallback_only = self._support(reply, case, ex, f, first_critical_reply=first_critical_reply)
        if not self._is_critical(case) and case.help_status != "missing" and ((fallback_only and case.consultation_active)
                or (not case.context_complete and not case.context_question)):
            self._clarify_context(case, f.text)
        danger = None if self._is_critical(case) else danger_clause(f.text)
        if danger and getattr(case.priority_facts, danger[0]) is not True:
            clause = _mask_personal(case, danger[1])
            question = SAFETY_Q[danger[0]].format(clause=clause[:60])
            if question == unbound_safety_question or question not in case.conversation_context.asked_questions:
                # Safety first: the numbers and a question, without setting the fact.
                if not numbers_shown:
                    self._brief_channels(case, reply, "privacy_notice_emergency")
                case.risk_confirmation = RiskConfirmation(
                    question_id=uuid4().hex, draft_rev=case.draft_rev, fact=danger[0],
                    source_message_id=source_message_id or message_id, clause=clause, question=question,
                )
                self._ask_risk_question(case, reply, danger[0], question)
                reply.parts[-1] = f"เคส {case.case_id} — {question}"
                reply.quick_replies = self._risk_buttons(case, case.risk_confirmation)
                return self._finish(user, case, reply)
        if self._can_pause_intake(case):
            self._pause_intake(case, reply)
            return self._finish(user, case, reply)
        if ex.case_intent == CaseIntent.RELOCATE and not ex.problem:
            reply.add(self.t["relocation_ask_pin"])
            reply.quick_replies = [QuickReply(type="location", label=self.labels["share_location"])]
            return self._finish(user, case, reply)
        interjected = bool({MessageIntent.QUESTION, MessageIntent.EMOTIONAL} & set(ex.intents)) and bool(reply.parts)
        if MessageIntent.QUESTION in ex.intents and case.context_complete and reply.parts and not self._is_critical(case):
            # Answer the consultation first; a question is not a request to
            # interrupt with contact intake or consume another slot attempt.
            if case.consultation_active:
                self._continue(case, reply)
            else:
                case.pending_question = "consultation"
        elif needs_total and not (self._is_critical(case) and case.personal.location is None):
            case.pending_question = SlotName.AFFECTED_PEOPLE.value  # the same question, after the risk
            if not case.hotlines_given:
                self._brief_channels(case, reply, "emergency_after")
            reply.add(TOTAL_Q)
        else:
            self._continue(case, reply, resumed=interjected, count_unclear=ex.count_unclear)
            if needs_total:  # after the pin request; a total is read whatever is pending
                reply.add(TOTAL_Q)
        return self._finish(user, case, reply)

    def _mark_unable(self, case: Case, slot: SlotName, reply: Reply) -> None:
        case.last_user_at = now_bkk()
        case.pending_question = None
        case.touch(changed=True)
        case.slots[slot].unable = True
        case.slots[slot].paused_rev = case.draft_rev
        if slot == SlotName.FIRST_NAME and not case.personal.last_name:
            case.slots[SlotName.LAST_NAME].unable = True
            case.slots[SlotName.LAST_NAME].paused_rev = case.draft_rev
        reply.add(self.t["slot_unable"].format(label=SLOT_LABELS_TH[slot]))

    def _ask_people_group(self, case: Case, reply: Reply, added: int) -> None:
        case.pending_question = "people_group"
        case.pending_people_label = str(added)
        case.touch(changed=True)
        ref = f"{added}:{case.case_id}:{case.draft_rev}"
        reply.add(self.t["people_group"].format(n=added))
        reply.quick_replies = [QuickReply(label=AFFECTED_LABELS_TH[g],
                                          data=f"people_group={g}:{ref}") for g in AFFECTED_GROUPS]

    @staticmethod
    def _keep_place(case: Case, filtered: str) -> None:
        """Keep a landmark or typed address in the problem text. It never fills the pin."""
        if not _PLACE.search(filtered):
            return
        display = case.problem_display or case.incident.problem
        case.incident.problem = append_raw(case.incident.problem, filtered)
        case.problem_display = append_raw(display, "จุดสังเกตที่ผู้แจ้งพิมพ์: " + filtered)

    @staticmethod
    def _detail_paused(case: Case) -> bool:
        paused = case.slots[SlotName.PROBLEM].paused_rev
        return paused is not None and case.draft_rev <= paused

    def _direct_answer(self, case: Case, f: FilterResult, text: str, reply: Reply) -> bool:
        """คำตอบของคำถาม PII บันทึกตรงลง Personal Data โดยไม่ผ่าน LLM"""
        pending = case.pending_question
        if (case.intake_status == IntakeStatus.AWAITING_USER_INPUT and pending is None
                and not self._can_pause_intake(case)):
            missing = [s for s in missing_slots(case) if s in NAME_SLOTS]
            if not re.match(r"\s*(?:ผม|ดิฉัน|ฉัน|หนู|เรา)?\s*ชื่อ", normalize_text(text)):
                # The user said they cannot give this name: free text such as "ฝนตกต่อ" is
                # not taken as the name unless it is introduced as one (owner bug, 2026-12-05).
                missing = [s for s in missing if not case.slots[s].unable]
            # The user may supply a full name after several fields exhausted
            # their ask budget. Other missing fields must not block this answer.
            parts = self._name_parts(text)
            if missing and parts and (len(parts) == 2 or len(missing) == 1):
                pending = missing[0].value
        phone_only = len(f.phones) == 1 and _PHONE_ONLY.fullmatch(f.text.strip())
        if phone_only and (pending == SlotName.PHONE_NUMBER.value or not case.personal.phone_number):
            case.personal.phone_number = f.phones[0]
        elif pending in (SlotName.FIRST_NAME.value, SlotName.LAST_NAME.value) and (parts := self._name_parts(text)):
            declaration = _NAME_DECLARATION.match(normalize_text(text).strip())
            if declaration and declaration["field"] and len(parts) == 2 and f.first_names and not f.last_names:
                return False  # An unlabelled second token is not necessarily a surname.
            if not declaration:
                first = parts[0] if pending == SlotName.FIRST_NAME.value or len(parts) == 2 else None
                last = parts[-1] if pending == SlotName.LAST_NAME.value or len(parts) == 2 else None
                self._offer_contact_name(case, reply, first, last)
                return True
            if pending == SlotName.FIRST_NAME.value:
                case.personal.first_name = parts[0]
                if len(parts) == 2:
                    case.personal.last_name = parts[1]
            else:
                if len(parts) == 2:
                    case.personal.first_name = parts[0]
                case.personal.last_name = parts[-1]
        else:
            return False
        self._data_changed(case)
        case.last_user_at = now_bkk()
        reply.add(self.t["contact_received"])
        self._continue(case, reply)
        return True

    def _offer_contact_name(self, case: Case, reply: Reply, first: str | None, last: str | None) -> None:
        case.pending_contact_name = [first, last]
        case.pending_question = "contact_name_confirmation"
        case.touch(changed=True)
        field = "ชื่อและนามสกุล" if first and last else "ชื่อ" if first else "นามสกุล"
        reply.add(f"ข้อความเมื่อกี้เป็น{field}ของคนที่ให้ติดต่อกลับใช่ไหมคะ?")
        reply.quick_replies = self._yes_no("contact_name", f"{case.case_id}:{case.draft_rev}")

    @staticmethod
    def _name_parts(text: str) -> list[str] | None:
        if is_filler(text) or proposed_people(normalize_text(text)) is not None:
            return None
        t = _POLITE.sub("", _NAME_PREFIX.sub("", normalize_text(text).strip()))
        parts = t.split()
        if _SITUATION_UPDATE.search(t) or is_medical_or_distress(t) or is_filler(t) or mentions_risk(t):
            return None
        if not 1 <= len(parts) <= 2 or "?" in t or any(w in t for w in _NOT_A_NAME):
            return None
        if not all(re.fullmatch(r"[ก-๙A-Za-z.\-]{2,30}", p) for p in parts):
            return None
        return parts

    # ------------------------------------------------------------------
    # Merge Draft
    # ------------------------------------------------------------------

    def _merge(self, case: Case, ex: Extraction, f: FilterResult) -> None:
        risk_turn = (case.pending_question or "").startswith("assessment:")
        risk_question = self._risk_question(case)
        previous_complete = case.context_complete
        prior_problem = case.problem_text
        mentioned = re.search(r"(?:คุณ)?(พ่อ|แม่|ตา|ยาย|ปู่|ย่า|ลูก)(?=ล้ม|มีแผล|มีไข้|เจ็บ|ป่วย|ไม่สบาย|บวม)", f.text)
        count_only = proposed_people(f.text) is not None or explicit_count_list(f.text) is not None
        if (case.pending_question == "problem" and case.context_question and not count_only
                and not replaced_person(f.text) and MessageIntent.QUESTION not in ex.intents
                and f.text.strip() not in {"ต่อ", "แล้วไง", "แล้ว"}):
            case.conversation_context.answers.append(ContextAnswer(question=case.context_question[:240], answer=f.text[:600],
                subject=mentioned[1] if mentioned else case.context_subject))
            case.conversation_context.answers = case.conversation_context.answers[-12:]
        def snapshot():  # what makes this turn a change to the draft
            return (case.incident.model_dump(), case.personal.model_dump(), case.context_complete,
                    case.pending_people_confirmation, case.context_subject, case.help_status,
                    case.priority_facts.model_dump(), dict(case.risk_fact_evidence))
        before = snapshot()
        p = case.personal
        if f.phones and (not p.phone_number or case.pending_question == SlotName.PHONE_NUMBER.value):
            p.phone_number = f.phones[0]
        if f.first_names and not p.first_name:
            p.first_name = f.first_names[0]
        if f.last_names and not p.last_name:
            p.last_name = f.last_names[0]
        case.address_masked = case.address_masked or f.address_masked
        if case.pending_question == SlotName.LOCATION.value:
            self._keep_place(case, f.text)

        # DB เก็บข้อความต้นฉบับ (evidence) ส่วนฉบับเรียบเรียงจาก LLM ใช้แสดงผล
        if ex.problem:
            case.incident.problem = append_raw(case.incident.problem, ex.problem_evidence)
            case.problem_display = ex.problem
        answering_help = case.pending_question == "requested_help"
        help_status = requested_help_from_text(f.text, answering=answering_help)
        help_evidence = f.text
        if ex.help_evidence:
            evidenced_status = requested_help_from_text(ex.help_evidence, answering=answering_help)
            if evidenced_status != "missing" and evidenced_status == ex.help_status:
                help_status, help_evidence = evidenced_status, ex.help_evidence
        if help_status != "missing":
            case.help_status = help_status
            case.help_evidence = requested_help_phrase(help_evidence) if help_status == "known" else help_evidence
            case.incident.problem = append_raw(case.incident.problem, f.text)
            if not ex.problem:
                case.problem_display = append_raw(prior_problem, "ความช่วยเหลือที่ต้องการ: " + f.text)
        if ex.problem or ex.context_question or ex.context_missing:
            case.context_complete = bool(ex.context_complete and case.incident.problem
                                         and not ex.context_question and not ex.context_missing
                                         and case.help_status != "missing")
            case.context_question = _safe_question(ex.context_question)
            if case.context_complete:
                case.context_question = None
        if self._asks_known_help(case, case.context_question):
            case.context_question = None
        if mentioned:
            case.context_subject = mentioned[1]
        replacement = replaced_person(f.text)
        if replacement:
            old, new = replacement
            case.context_subject = new
            for answer in case.conversation_context.answers:
                if answer.subject == old:
                    answer.subject = new
                    answer.question = answer.question.replace(old, new)
            # Correct the current rendering, while raw messages/evidence retain
            # the user's original words and explicit correction for audit.
            # The prior account with the person swapped: a model rendering of the
            # correction alone drops details that are still correct (owner bug 17:57).
            if prior_problem:
                case.problem_display = swap_person(prior_problem, old, new)
            # The level reason must name the same person as the summary. The quote
            # keeps the user's words with the swap and the correction itself.
            for name, quote in list(case.risk_fact_evidence.items()):
                swapped = swap_person(quote, old, new)
                if swapped != quote:
                    case.risk_fact_evidence[name] = f"{swapped} (แก้ไข: {f.text})"
            case.context_complete = False
            if not ex.context_question:
                case.context_question = None
            case.pending_people_confirmation = None
            case.pending_people_label = None
        total = reported_total(f.text)
        proposal = proposed_people(f.text)
        adding = is_people_addition(f.text)
        added = (proposal if proposal and adding else
                 {g: v for g in AFFECTED_GROUPS if (v := getattr(ex.affected_people, g)) is not None} if adding else None)
        if added and added == case.last_people_added and total is None:
            # The same "เพิ่มอีก N คน" again: ask whether it is the same person (owner bug 2026-12-05).
            current = case.incident.affected_people
            case.pending_people_confirmation = AffectedPeople(**{
                g: (getattr(current, g) or 0) + added.get(g, 0) for g in AFFECTED_GROUPS
                if getattr(current, g) is not None or g in added})
            case.pending_people_label = f.text[:80]
            case.people_repeat = True
            proposal, ex.affected_people = None, AffectedPeople()
        elif added:
            case.last_people_added = added
        if (not case.people_repeat and proposal is None and not case.incident.affected_people.has_anyone()
                and not ex.affected_people.has_anyone() and case.pending_people_confirmation is None):
            proposal = elderly_in_incident(f.text)
        if proposal:
            if adding:
                proposal = {group: (getattr(case.incident.affected_people, group) or 0) + proposal.get(group, 0)
                            for group in AFFECTED_GROUPS
                            if getattr(case.incident.affected_people, group) is not None or group in proposal}
            case.pending_people_confirmation = AffectedPeople(**proposal)
            case.pending_people_label = f.text[:80]
        elif ex.affected_people.has_anyone():
            case.pending_people_confirmation = None
            case.pending_people_label = None
        if total is not None and sum(getattr(ex.affected_people, group) or 0 for group in AFFECTED_GROUPS) == total:
            case.incident.affected_people = AffectedPeople()
            total = None  # Preserve an explicit breakdown that accounts for the whole total.
        if total is not None:
            proposed = case.pending_people_confirmation
            counted = sum(getattr(proposed, g) or 0 for g in AFFECTED_GROUPS) if proposed is not None else 0
            if proposed is not None and 0 < counted <= total:
                # "รวม 2 คน" while confirming "ผู้สูงอายุ 1 คน" (owner, HTML chat 2026-12-06):
                # keep the proposed people and count the rest as other people.
                people = proposed.model_copy()
                if total > counted:
                    people.other = (people.other or 0) + total - counted
                case.incident.affected_people = people
            else:
                case.incident.affected_people = AffectedPeople(other=total)
            case.pending_people_confirmation = None
            case.pending_people_label = None
        if total is None:
            for group in AFFECTED_GROUPS:
                if (value := getattr(ex.affected_people, group)) is not None:
                    previous = getattr(case.incident.affected_people, group) or 0
                    setattr(case.incident.affected_people, group, previous + value if adding else value)
        if case.context_question and self._question_answered(case, case.context_question):
            case.context_question = None
            case.context_complete = False
        case.last_user_at = now_bkk()
        case.last_intents = [i.value for i in ex.intents]
        recent = [*filter(None, case.conversation_summary.split("\n")), f.text[:200]]
        case.conversation_summary = "\n".join(recent[-SUMMARY_MESSAGES:])

        # Priority รายเคส (ข้อ 7.1): สะสมข้อเท็จจริงแล้วประเมินด้วยโค้ดทุกครั้งที่ข้อความเปลี่ยน draft
        case.priority_facts, case.risk_fact_evidence, held = merge_facts_with_holds(
            case.priority_facts, case.risk_fact_evidence, ex, f.text, risk_question)
        if held:
            case.pending_downgrade = {**case.pending_downgrade, **held}
        for name, quote in ex.rule_facts.items():
            if case.risk_fact_evidence.get(name) == quote:  # audit: the words that fired the rule
                self.store.add_event(case.case_id, "risk_fact_rule_fallback", {
                    "fact": name, "value": getattr(case.priority_facts, name), "evidence": quote,
                    "ruleset_version": RULESET_VERSION})
        self._refresh_priority(case)
        # Non-medical flood intake already has sufficient meaning when the
        # incident, current situation and requested help are evidenced. Counts,
        # coordinates and time-of-onset are not prerequisites for problem context.
        account = case.problem_text or ""
        if (ex.problem and case.help_status != "missing" and case.priority.rule_id != "P1"
                and re.search(r"น้ำท่วม|น้ำเข้า|ติดอยู่", account)
                and not re.search(r"ปรึกษา|ไข้|ป่วย|เจ็บ|แผล|ล้ม|บวม|เลือด|หมดสติ|หายใจ|งูกัด", account)):
            case.context_complete = True
            case.context_question = None
        if risk_turn:
            case.context_complete = previous_complete

        ctx = case.conversation_context
        ctx.turns.append(ConversationTurn(role="user", text=f.text[:600]))
        ctx.turns = ctx.turns[-8:]
        if snapshot() != before:
            self._data_changed(case)

    @staticmethod
    def _risk_question(case: Case) -> str | None:
        """The question this message answers, when a short reply can settle a priority fact."""
        pending = case.pending_question or ""
        if Agent1._safety_question_pending(case):
            return None  # Safety answers require a validated case and question.
        return case.context_question if pending == "problem" or pending.startswith("assessment:") else None

    @staticmethod
    def _safety_question_pending(case: Case) -> bool:
        return (case.pending_question in {"assessment:life_threat", "assessment:missing_in_danger"}
                and bool(case.context_question and case.context_question.startswith("ขอยืนยันเพื่อความปลอดภัย")))

    def _pending_risk(self, case: Case) -> RiskConfirmation | None:
        question = case.risk_confirmation
        if (question and self._safety_question_pending(case) and case.context_question == question.question
                and case.pending_question == f"assessment:{question.fact}" and case.draft_rev == question.draft_rev):
            return question
        return None

    def _risk_buttons(self, case: Case, question: RiskConfirmation) -> list[QuickReply]:
        return self._yes_no("risk_confirm", f"{case.case_id}:{question.draft_rev}:{question.question_id}")

    def _answer_risk_text(self, user, current: Case | None, text: str, reply: Reply) -> TurnOutput | None:
        match = re.fullmatch(r"\s*(?:(?:เคส\s*)?(INC-\d{6,})\s*)?(ใช่(?:แล้ว)?|ไม่(?:ใช่)?|ถูกต้อง|ยืนยัน)(?:\s*(?:ครับ|ค่ะ|คะ))?\s*"
                             r"(?:(?:เคส\s*)?(INC-\d{6,})\s*)?", normalize_text(text), re.IGNORECASE)
        if not match:
            return None
        before, answer, after = match.groups()
        case_id = (before or after or "").upper()
        candidates = [case for case in self.store.active_cases(user["user_ref"]) if self._safety_question_pending(case)]
        if not candidates and not case_id:
            return None
        competing = bool(user.get("pending_question") or (current and not self._safety_question_pending(current)
                         and ((current.pending_question or "").startswith("assessment:") or current.pending_question in {
                             "problem", "downgrade_confirm", "reuse_contact", "contact_name_confirmation",
                             "affected_people_confirmation", "location_choice"})))
        if case_id:
            targets = [case for case in candidates if case.case_id == case_id and not (before and after)]
        else:
            targets = candidates if len(candidates) == 1 and not competing else []
        if len(targets) == 1 and (question := self._pending_risk(targets[0])):
            target = targets[0]
            response_id = self.store.add_raw(user["user_ref"], target.case_id, "in", "text", text)
            return self._resolve_risk(user, target, question, not answer.startswith("ไม่"), reply, response_id, answer)
        self.store.add_raw(user["user_ref"], None, "in", "text", text)
        if targets or not candidates:
            reply.add("ยังยืนยันจากข้อความนี้ไม่ได้ค่ะ กรุณาระบุเลขเคสและแจ้งคนกับอาการอีกครั้ง")
        else:
            reply.add("หมายถึงเคสไหนคะ? เลือกจากปุ่ม หรือพิมพ์เลขเคสพร้อมคำว่า ‘ใช่’ หรือ ‘ไม่’ ได้เลยค่ะ")
            reply.quick_replies = [
                QuickReply(label=case.case_id,
                           data=f"risk_review={case.case_id}:{question.draft_rev}:{question.question_id}")
                for case in candidates if (question := self._pending_risk(case))
            ][:13]
        return self._finish(user, None, reply)

    def _resolve_risk(self, user, case: Case, question: RiskConfirmation, accepted: bool,
                      reply: Reply, response_id: str, answer: str) -> TurnOutput:
        case.risk_confirmation = None
        case.pending_question = case.context_question = None
        case.last_user_at = now_bkk()
        current_value = getattr(case.priority_facts, question.fact)
        # A denial of suspected danger cannot clear an established case-wide fact.
        if current_value is not True:
            case.priority_facts = case.priority_facts.model_copy(update={question.fact: accepted})
            case.risk_fact_evidence[question.fact] = f"{question.clause} — ตอบยืนยัน: {answer}"
            self._refresh_priority(case)
        self._data_changed(case)
        reply.add(f"จดคำตอบไว้ในเรื่องเลขที่ {case.case_id} แล้วค่ะ")
        if self._is_critical(case) and not case.emergency_notified:
            case.emergency_notified = True
            self._brief_channels(case, reply, "emergency_now")
        if user["current_case_id"] == case.case_id and not user.get("pending_question"):
            self._continue(case, reply)
        return self._finish(user, case, reply, risk_resolution={
            **question.model_dump(mode="json"), "response_message_id": response_id,
            "answer": answer, "accepted": accepted, "fact_updated": current_value is not True,
        })

    def _ask_downgrade(self, case: Case, reply: Reply) -> None:
        """Medical risk ended per the reporter: confirm before lowering priority."""
        case.pending_question = "downgrade_confirm"
        self.store.add_event(case.case_id, "priority_downgrade_requested", {
            "facts": sorted(case.pending_downgrade), "level": case.priority.level.value,
            "rule_id": case.priority.rule_id, "ruleset_version": case.priority.ruleset_version})
        reply.add(" ".join(DOWNGRADE_Q[n] for n in sorted(case.pending_downgrade) if n in DOWNGRADE_Q)
                  + " ระหว่างนี้ยังถือว่าเร่งด่วนเหมือนเดิมค่ะ")
        ref = f"{case.case_id}:{case.draft_rev}"
        reply.quick_replies = self._yes_no("downgrade", ref)

    def _clear_downgrade(self, case: Case, *, confirmed: bool) -> None:
        self.store.add_event(case.case_id, "priority_downgrade_resolved",
                             {"facts": sorted(case.pending_downgrade), "confirmed": confirmed})
        case.pending_downgrade = {}
        if case.pending_question == "downgrade_confirm":
            case.pending_question = None

    def _resolve_downgrade(self, case: Case, confirmed: bool, reply: Reply) -> None:
        if confirmed:
            facts = case.priority_facts.model_dump()
            for name, quote in case.pending_downgrade.items():
                facts[name] = False
                case.risk_fact_evidence[name] = quote
            case.priority_facts = type(case.priority_facts)(**facts)
            self._refresh_priority(case)
            reply.add("ปรับข้อมูลอาการตามที่ยืนยันแล้วค่ะ หากอาการแย่ลง พิมพ์บอกได้ทันทีค่ะ")
        else:
            reply.add("ขอบคุณที่บอกค่ะ เรื่องนี้ยังเร่งด่วนอยู่ค่ะ")
        self._clear_downgrade(case, confirmed=confirmed)
        if confirmed:
            self._data_changed(case)
        self._continue(case, reply)

    def _probe_risk(self, case: Case, reply: Reply) -> bool:
        """Ask once about escape, imminent danger or route hazards (never depth)."""
        f, asked = case.priority_facts, case.conversation_context.asked_questions
        candidates = []
        if case.priority.rule_id == "H8":
            candidates.append(("imminent_danger", IMMINENT_Q))
        if case.priority.rule_id == "M2":
            candidates.append(("unsafe_to_evacuate", ROUTE_Q))
            if f.trapped is True:
                candidates.append(("no_escape_route", NO_ESCAPE_Q))
        for name, question in candidates:
            if getattr(f, name) is not None or question in asked:
                continue
            self._ask_risk_question(case, reply, name, question)
            return True
        return False

    @staticmethod
    def _ask_risk_question(case: Case, reply: Reply, name: str, question: str) -> None:
        """Ask about one priority fact; the answer is read against this question."""
        case.pending_question = "assessment:" + name
        case.context_question = question
        case.conversation_context.asked_questions.append(question)
        case.intake_status = IntakeStatus.COLLECTING
        reply.add(question)

    def _is_critical(self, case: Case) -> bool:
        return case.priority.level == PriorityLevel.CRITICAL

    def _brief_channels(self, case: Case, reply: Reply, intro: str) -> None:
        if self._emergency_lines(reply, intro):
            case.hotlines_given = True

    def _emergency_lines(self, reply: Reply, intro: str) -> bool:
        """Short emergency lines, only for numbers that have an approved KB document."""
        channels = [(number, doc) for number in self.t["privacy_emergency_channels"]
                    if (doc := self.kb.hotline(number))]
        if not channels:
            return False
        lines = [self.t[intro], "\n".join(self.t["privacy_emergency_channels"][number] for number, _ in channels)]
        if intro in {"emergency_now", "privacy_notice_emergency"}:
            reply.parts[0:0] = lines
        else:
            reply.parts.extend(lines)
        reply.kb_doc_ids.extend(doc.kb_doc_id for _, doc in channels if doc.kb_doc_id not in reply.kb_doc_ids)
        return True

    def _warn_before_choice(self, user, text: str, reply: Reply, ex: Extraction | None = None) -> None:
        """A possible danger to life: the emergency numbers now, before waiting for a house or a case."""
        signal = danger_signal(text)
        if ex is not None and rule_for(ex.risk_facts.model_dump()).startswith("C"):
            signal = "reported"
        if signal and self._emergency_lines(reply, "emergency_now" if signal == "reported" else "privacy_notice_emergency"):
            user["hotlines_shown_at"] = now_bkk().isoformat()

    def _warned(self, held: str) -> bool:
        """The numbers were shown with the question this pick answers (see _warn_before_choice)."""
        return danger_signal(filter_text(held).text) is not None and bool(self._hotlines())

    def _hotlines(self) -> list[KBDoc]:
        """The 1669 and 1784 documents, each only if approved in the KB."""
        return [d for n in ("1669", "1784") if (d := self.kb.hotline(n))]

    def _refresh_priority(self, case: Case) -> None:
        previous = case.priority
        current = evaluate_priority(case.priority_facts, case.risk_fact_evidence)
        case.priority = current
        if current.level != PriorityLevel.CRITICAL:
            case.emergency_notified = False
        self.store.add_event(case.case_id, "priority_evaluated", {
            "previous_level": previous.level.value if previous.level else None,
            "level": current.level.value if current.level else None,
            "reason": current.reason, "rule_id": current.rule_id,
            "ruleset_version": current.ruleset_version,
            "evaluated_at": current.evaluated_at.isoformat()})

    def _data_changed(self, case: Case) -> None:
        """Draft เปลี่ยน: เปิดร่างการแก้ไขถ้าเคสยืนยันแล้ว"""
        if case.intake_status == IntakeStatus.CONFIRMED and not case.editing:
            case.editing = True
            case.draft_round += 1
            case.reminder_sent = False
            case.missing_notice_sent = False
            self.store.add_event(case.case_id, "revision_draft_opened", {"base_version": case.current_version,
                                                                         "draft_round": case.draft_round})
        if case.intake_status in (IntakeStatus.CONFIRMED, IntakeStatus.AWAITING_USER_INPUT,
                                  IntakeStatus.AWAITING_CONFIRMATION):
            case.intake_status = IntakeStatus.COLLECTING
        case.touch(changed=True)
        refresh_slots(case)
    # Knowledge-grounded support without severity classification.
    def _support(self, reply: Reply, case: Case | None, ex: Extraction, f: FilterResult, *,
                 first_critical_reply: bool = False) -> bool:
        if (active_seizure(f.text) and (seizure_doc := self.kb.by_id.get("medical_seizure_first_aid"))
                and not contains_personal_phone(seizure_doc.text)):
            if case is None or case.conversation_context.last_support != seizure_doc.text:
                reply.add(seizure_doc.text)
                reply.kb_doc_ids.append(seizure_doc.kb_doc_id)
            if case is not None:
                case.conversation_context.last_support = seizure_doc.text
            return False
        # A person correction supplies no new consultation question. Keep the
        # acknowledgement and context flow without regenerating medical advice.
        if replaced_person(f.text) and MessageIntent.QUESTION not in ex.intents and not (case and self._is_critical(case)):
            return False
        # Extractor resolves short questions using history. Do not prepend the
        # accumulated problem: it may contain unrelated previous topics.
        count_only = proposed_people(f.text) is not None or explicit_count_list(f.text) is not None
        consulting = case is not None and not self._is_critical(case) and case.consultation_active and not count_only
        referring_back = bool(re.fullmatch(r"(?:ทำไงดี|ทำยังไงดี|ต้องทำยังไง|ควรทำไง|แล้วต้องทำไง)(?:ครับ|ค่ะ|คะ)?[?？]?", f.text.strip()))
        query = (case.problem_text if consulting and referring_back else None) or ex.question or (case.problem_text if consulting or (case and self._is_critical(case)) else None) or f.text
        # Two candidates: the generator picks the one matching the latest question and the
        # validator drops any sentence whose content is not in the cited document.
        needs_advice = MessageIntent.QUESTION in ex.intents or consulting or first_critical_reply
        docs = [h.doc for h in self.kb.search(query, limit=2)
                if h.doc.kb_doc_id not in reply.kb_doc_ids] if needs_advice else []
        allowed = {str(getattr(case.incident.affected_people, g)) for g in AFFECTED_GROUPS} if case else set()
        composed = self.generate(f.text, need_empathy=MessageIntent.EMOTIONAL in ex.intents,
                                 docs=docs, allowed_numbers=allowed,
                                 empathy_template=self._empathy_template(f.text),
                                 conversation_context=self._conversation_context(case) if case else "")
        if consulting and referring_back and docs and not composed.kb_doc_ids:
            doc = docs[0]
            if not contains_personal_phone(doc.text):
                composed = Composed(doc.text, [doc.kb_doc_id], True)
        if not case or (consulting and referring_back) or composed.text != case.conversation_context.last_support:
            reply.add(composed.text)
        if case:
            case.conversation_context.last_support = composed.text
        reply.kb_doc_ids += composed.kb_doc_ids
        if (MessageIntent.QUESTION in ex.intents or consulting) and not docs:
            reply.add(self.t["no_kb_info"])
        return bool(composed.used_template and not composed.kb_doc_ids)

    def _empathy_template(self, text: str) -> str:
        for word, message in self.t["empathy_by_feeling"].items():
            if word in text:
                return message
        return self.t["empathy"]

    def _conversation_context(self, case: Case) -> str:
        # Re-filter on read as well, including names already held in the contact table.
        text = json.dumps({"current_subject": case.context_subject, "current_problem": case.problem_text,
                           "risk_facts": case.priority_facts.model_dump(),
                           "requested_help": {"status": case.help_status, "evidence": case.help_evidence},
                           "pending_question": case.pending_question,
                           "answers": [answer.model_dump() for answer in case.conversation_context.answers
                                       if answer.subject == case.context_subject],
                           "asked_questions": case.conversation_context.asked_questions,
                           "recent_turns": [turn.model_dump() for turn in case.conversation_context.turns],
                           "history_summary": case.conversation_summary}, ensure_ascii=False)
        return filter_text(_mask_personal(case, text)).text

    @staticmethod
    def _question_answered(case: Case, question: str) -> bool:
        def key(value):
            return re.sub(r"ไม่ทราบว่า|ตอนนี้|คุณพ่อ|คุณแม่|แผล|ครับ|ค่ะ|คะ|[\s?？]", "", value)
        current = key(question)
        if len(current) < 8:
            return False
        for item in case.conversation_context.answers:
            if item.subject != case.context_subject:
                continue
            previous = key(item.question)
            if len(previous) >= 8 and (current in previous or previous in current):
                return True
        return False

    def _asked_before(self, case: Case, question: str) -> bool:
        key = _question_key(question)
        for asked in case.conversation_context.asked_questions:
            asked_key = _question_key(asked)
            if key == asked_key or (len(key) >= 8 and len(asked_key) >= 8 and (key in asked_key or asked_key in key)):
                return True
        return False

    def _next_context_question(self, case: Case) -> str | None:
        """คำถามเติมบริบทที่ยังไม่เคยถาม: ของโมเดลก่อน แล้วค่อยใช้ template สำรองที่ต่างจากเดิม
        None = ครบเพดานหรือไม่มีคำถามใหม่แล้ว (พักเรื่องรายละเอียด ไม่ถือว่าครบ)"""
        state = case.slots[SlotName.PROBLEM]
        if self._detail_paused(case):
            return None  # paused: the user added nothing new after two asks
        stored = None if self._asks_known_help(case, case.context_question) else case.context_question
        pool = [self.t["ask"]["problem"], *self.t["ask"]["problem_alt"]]
        for question in (stored, *pool):
            if question and not self._asked_before(case, question) and not self._question_answered(case, question):
                return question
        if state.asked_rev is not None and case.draft_rev > state.asked_rev:
            # Every wording has been used, but the user added something: ask again in turn.
            return pool[state.ask_count % len(pool)]
        return None

    @staticmethod
    def _asks_known_help(case: Case, question: str | None) -> bool:
        """A model question about what help is wanted, once the help is known."""
        return bool(case.help_status != "missing" and question and (
            re.fullmatch(r"(?:ตอนนี้\s*)?(?:คุณ)?(?:อยาก|ต้องการ)ให้ช่วย(?:เหลือ)?(?:เรื่อง|ในด้าน)?"
                         r"ใดบ้าง(?:คะ|ครับ)?[?？]?", question.strip())
            # the same question in other words (owner, HTML chat 2026-12-06)
            or re.search(r"(?:อยาก|ต้องการ)ให้.{0,25}(?:ช่วย|ประสาน).{0,25}(?:อะไร|ใด|ไหน)", question)))

    def _clarify_context(self, case: Case, text: str) -> None:
        """One extra model attempt, using remembered answers; never retry forever."""
        case.context_complete = False
        if self._detail_paused(case):
            case.context_question = None
            return
        try:
            retry_context = json.loads(self._conversation_context(case))
            retry_context["clarification_task"] = ("คำตอบก่อนหน้ายังไม่พอ ให้ถามรายละเอียดที่ยังไม่รู้หนึ่งข้อ "
                                                   "ห้ามถามข้อที่มีใน answers หรือ asked_questions ซ้ำ ให้เปลี่ยนมุมคำถาม")
            followup = self.extract(text, case.display_incident(), "clarify_unanswered_detail",
                                    json.dumps(retry_context, ensure_ascii=False))
            question = _safe_question(followup.context_question)
            if (question and not self._question_answered(case, question) and not self._asked_before(case, question)
                    and not self._asks_known_help(case, question)):
                case.context_question = question
            else:
                case.context_question = None
        except Exception:
            case.context_question = None

    def unavailable_reply(self, *, held: bool = False) -> Reply:
        """Deterministic reply when the model cannot run. Numbers come only from
        approved emergency documents in the KB, never from the LLM. held=True says the
        message was kept and will be assessed automatically."""
        reply = Reply()
        channels = self._hotlines()
        key = "service_unavailable_queued" if held else "service_unavailable"
        self._add_channels(reply, channels)
        reply.add(self.t[key] if channels else self.t[key + "_no_kb"])
        return reply

    def fallback_output(self) -> TurnOutput:
        return self._output(self.unavailable_reply())

    def _extractor_unavailable(self, user, case: Case | None, exc: Exception, message_id: str) -> TurnOutput:
        # The case is left unchanged now; the message is held and assessed when the model is back.
        log.error("extractor unavailable: %s", type(exc).__name__)
        if case is not None:
            self.store.add_event(case.case_id, "extractor_unavailable", {"error": type(exc).__name__})
        self.store.pending_add(message_id, user["user_ref"], attempts=1, error=type(exc).__name__,
                               next_at=(now_bkk() + REPLAY_BACKOFF[0]).isoformat())
        return self._finish(user, case, self.unavailable_reply(held=True))

    # ------------------------------------------------------------------
    # Messages held during a model outage
    # ------------------------------------------------------------------

    def _text_behind_held(self, user, text: str) -> TurnOutput:
        """A new message while older ones are held: assess the held ones first, in order.
        If the model is still down, hold this one too so the order is kept."""
        user_ref = user["user_ref"]
        ok, outputs, notes, notified = self._drain(user_ref, scheduled=False)
        user = self.store.user(user_ref)
        if not ok:
            case = self._current_case(user)
            message_id = self.store.add_raw(user_ref, case.case_id if case else None, "in", "text", text)
            self.store.pending_add(message_id, user_ref, attempts=0, error=None, next_at=now_bkk().isoformat())
            reply = self.unavailable_reply(held=True)
            for note in notes:
                reply.parts.insert(0, note)
            return self._finish(user, case, reply)
        reply = Reply()
        reply.add(self.t["replayed_prefix"] if outputs else None)
        for note in notes:
            reply.add(note)
        if notified:
            self._renotify(user)
        return self._text(user, text, reply=reply)

    def _renotify(self, user) -> None:
        """Allow critical advice on the visible turn if the replay reply was discarded."""
        case = self._current_case(user)
        if case is not None and case.emergency_notified:
            case.emergency_notified = False
            self.store.save_case(case)

    def _drain(self, user_ref: str, *, scheduled: bool, now=None) -> tuple[bool, list[TurnOutput], list[str], bool]:
        """Assess held messages in order. Returns (all done, outputs, failure notes, emergency shown).
        Only scheduled runs count attempts; a try triggered by a new message does not."""
        now = now or now_bkk()
        outputs, notes, notified = [], [], False
        for message_id, attempts in self.store.pending_queued(user_ref):
            if not self.store.pending_claim(message_id):
                return False, outputs, notes, notified  # in flight elsewhere
            user = self.store.user(user_ref)
            before = self._current_case(user)
            was_notified = bool(before and before.emergency_notified)
            try:
                output = self._text(user, self.store.raw(message_id) or "", message_id=message_id, replay=True)
            except Exception as exc:
                error = exc.args[0] if isinstance(exc, _ReplayFailed) else type(exc).__name__
                if not scheduled:
                    self.store.pending_set(message_id, "queued")
                    return False, outputs, notes, notified
                tried = attempts + 1
                if tried < MAX_REPLAY_ATTEMPTS:
                    self.store.pending_set(message_id, "queued", attempts=tried, error=error,
                                           next_at=(now + REPLAY_BACKOFF[min(tried, len(REPLAY_BACKOFF)) - 1]).isoformat())
                    return False, outputs, notes, notified
                self.store.pending_set(message_id, "failed", attempts=tried, error=error)
                log.error("held message failed after %d attempts: %s", tried, error)
                notes.append(self.t["pending_failed"])
                continue
            self.store.pending_set(message_id, "done")
            outputs.append(output)
            after = self.store.load_case(output.case_id) if output.case_id else None
            notified = notified or bool(after and after.emergency_notified and not was_notified)
        return True, outputs, notes, notified

    def drain_due(self, now=None, hold=None) -> list[tuple[str, TurnOutput]]:
        """Background job: assess held messages whose retry time has come, one user at a
        time under the caller's per-user lock. Returns what to push to each user."""
        now = now or now_bkk()
        pushes = []
        for user_ref in self.store.pending_due_users(now.isoformat(), (now - STALE_REPLAY).isoformat()):
            with hold(user_ref) if hold else nullcontext():
                _, outputs, notes, _ = self._drain(user_ref, scheduled=True, now=now)
            if not outputs and not notes:
                continue
            reply = Reply()
            reply.add(self.t["replayed_prefix"] if outputs else None)
            for note in notes:
                reply.add(note)
            last = outputs[-1] if outputs else None
            channels = self._hotlines()
            if notes and not (last and set(last.kb_doc_ids) & {d.kb_doc_id for d in channels}):
                self._add_channels(reply, channels)
            if last:
                reply.add(last.output_text)
                reply.quick_replies = last.quick_replies
                reply.kb_doc_ids += last.kb_doc_ids
            output = self._output(reply)
            if last:
                output = output.model_copy(update={k: getattr(last, k) for k in (
                    "case_id", "case_status", "intake_status", "pending_question", "missing_slots")})
            pushes.append((user_ref, output))
        return pushes

    def _add_channels(self, reply: Reply, docs: list[KBDoc]) -> None:
        for d in docs:
            text = d.text
            if contains_personal_phone(text):
                text = self.t["privacy_emergency_channels"].get(d.hotline)
                if not text:
                    continue
            reply.add(self.t["channel_line"].format(text=text))
            reply.kb_doc_ids.append(d.kb_doc_id)

    # ------------------------------------------------------------------
    # Slot Filling / Confirmation
    # ------------------------------------------------------------------

    def _ask_people_confirmation(self, case: Case, reply: Reply) -> None:
        people = case.pending_people_confirmation
        groups = [f"{AFFECTED_LABELS_TH[group]} {getattr(people, group)} คน"
                  for group in AFFECTED_GROUPS if getattr(people, group) is not None]
        repeat = case.people_repeat
        reply.add(self.t["people_repeat" if repeat else "confirm_people"].format(
            label=case.pending_people_label, groups=", ".join(groups)))
        case.pending_question = "affected_people_confirmation"
        case.intake_status = IntakeStatus.COLLECTING
        labels = ("people_another", "people_same") if repeat else ("yes", "no")
        reply.quick_replies = self._yes_no("people_confirm", f"{case.case_id}:{case.draft_rev}", *labels)

    def _yes_no(self, key: str, ref: str, yes: str = "yes", no: str = "no") -> list[QuickReply]:
        """A yes/no button pair; ref ties the answer to the case and draft it was asked for."""
        return [QuickReply(label=self.labels[yes], data=f"{key}=yes:{ref}"),
                QuickReply(label=self.labels[no], data=f"{key}=no:{ref}")]

    def _resolve_people(self, case: Case, accepted: bool, reply: Reply) -> None:
        if accepted:
            case.incident.affected_people = case.pending_people_confirmation
            case.slots[SlotName.AFFECTED_PEOPLE].evidence = "user_confirmed"
        repeat, case.people_repeat = case.people_repeat, False
        case.pending_people_confirmation = None
        case.pending_people_label = None
        case.pending_question = None
        self._data_changed(case)
        if not accepted and not repeat:
            reply.add(self.t["ask"]["affected_people_unclear"])
            mark_asked(case, SlotName.AFFECTED_PEOPLE)
            return
        if not accepted:  # "the same person" to a repeated addition: nothing to add
            case.last_people_added = None
        reply.add(self.t["people_confirmed"])
        self._continue(case, reply)

    def _continue(self, case: Case, reply: Reply, *, resumed: bool = False, count_unclear: bool = False) -> None:
        if case.case_status == CaseStatus.INACTIVE:
            reply.add(self.t["case_closed"])
            return
        if case.intake_status == IntakeStatus.CONFIRMED:
            reply.quick_replies = [QuickReply(label=self.labels["new_case"], data="new_case")]
            return
        if self._can_pause_intake(case):
            self._pause_intake(case, reply)
            return
        note_unanswered(case)
        help_askable = self._note_help_unanswered(case)
        if self._is_critical(case) and not case.emergency_notified:
            case.emergency_notified = True  # became Critical outside a text turn, e.g. a button
            self._brief_channels(case, reply, "emergency_now")
        if self._is_critical(case):
            # Same process as every level; only the pin is asked first (owner decision 2026-12-05).
            case.consultation_active = False
            if case.personal.location is None and askable(case, SlotName.LOCATION):
                self._ask_slot(case, reply, SlotName.LOCATION)
                return
        if case.incident.problem and case.help_status == "missing" and help_askable:
            case.pending_question = "requested_help"
            case.intake_status = IntakeStatus.COLLECTING
            case.help_ask_count += 1
            case.help_asked_rev = case.draft_rev
            reply.add(self.t["ask_requested_help"] if case.help_ask_count < 2 else "เมื่อพร้อม เลือกสิ่งที่ต้องการจากปุ่มหรือพิมพ์บอกได้เลยค่ะ")
            ref = f"{case.case_id}:{case.draft_rev}"
            reply.quick_replies = [QuickReply(label=label, data=f"request_help={key}:{ref}") for key,label in (
                ("food", "อาหารและน้ำดื่ม"), ("boat", "เรือช่วยอพยพ"), ("consult", "ปรึกษาเบื้องต้น"), ("unsure", "ยังไม่แน่ใจ"))]
            return
        if self._probe_risk(case, reply):
            return
        if self._is_critical(case) and case.pending_people_confirmation is not None:
            self._ask_people_confirmation(case, reply)
            return
        # Complete the meaning of problem before asking contact/location slots,
        # with a cap and never the same question twice. When out of questions,
        # pause the detail (not marked complete) and collect the other slots.
        if not case.context_complete:
            question = self._next_context_question(case)
            if question is not None:
                case.pending_question = SlotName.PROBLEM.value
                case.intake_status = IntakeStatus.COLLECTING
                reply.add(question)
                case.slots[SlotName.PROBLEM].ask_count += 1
                case.slots[SlotName.PROBLEM].asked_at = now_bkk()
                case.slots[SlotName.PROBLEM].asked_rev = case.draft_rev
                asked = case.conversation_context.asked_questions
                asked.append(question[:240])
                case.conversation_context.asked_questions = asked[-8:]
                return
            case.context_question = None
            if not case.context_paused:
                case.context_paused = True
                reply.add(self.t["context_paused"])
        if not self._is_critical(case) and not case.hotlines_given:
            # Owner 2026-12-05 18:10: other levels get the numbers once, after the symptom questions.
            self._brief_channels(case, reply, "emergency_after")
        if case.pending_people_confirmation is not None:
            self._ask_people_confirmation(case, reply)
            return
        if case.pending_people_label and case.pending_people_label.isdecimal():
            self._ask_people_group(case, reply, int(case.pending_people_label))
            return
        if case.consultation_active:
            case.pending_question = "consultation"
            if not reply.parts:
                reply.add(self.t["support_ack"])
            reply.quick_replies = [QuickReply(label="เตรียมข้อมูลส่งต่อ", data=f"intake={case.case_id}")]
            return
        if all_slots_satisfied(case):
            if case.priority.rule_id == "P1":
                self._ask_assessment(case, reply)
                return
            if case.intake_status == IntakeStatus.AWAITING_CONFIRMATION:
                reply.add(self.t["awaiting_confirmation_reminder"])
            else:
                case.intake_status = IntakeStatus.AWAITING_CONFIRMATION
                reply.add(summary_text(case))
            case.pending_question = None
            reply.quick_replies = self._confirm_buttons(case)
            return
        if self._offer_reuse_contact(case, reply):
            return
        slot = (SlotName.AFFECTED_PEOPLE if count_unclear and askable(case, SlotName.AFFECTED_PEOPLE)
                else next_slot(case))
        if slot == SlotName.PROBLEM:
            # Detail questions are handled above; a paused problem is reported in the missing notice instead.
            slot = next((s for s in missing_slots(case) if s != SlotName.PROBLEM and askable(case, s)), None)
        if slot is not None:
            self._ask_slot(case, reply, slot, resumed=resumed, count_unclear=count_unclear)
            return
        # Nothing to ask now: every missing item was declined by the user or is paused
        # until new information arrives. Say what is missing once; never re-ask on its own.
        case.pending_question = None
        case.intake_status = IntakeStatus.AWAITING_USER_INPUT
        if not case.missing_notice_sent:
            case.missing_notice_sent = True
            missing = missing_slots(case)
            reply.add(missing_notice(missing))
            if SlotName.LOCATION in missing:
                reply.quick_replies = [QuickReply(type="location", label=self.labels["share_location"])]
        elif not reply.parts:
            reply.add(self.t["missing_idle"])  # ไม่ถามซ้ำ ตอบรับสั้น ๆ เพื่อให้ LINE มีข้อความตอบกลับเสมอ

    @staticmethod
    def _can_pause_intake(case: Case) -> bool:
        # L1 alone does not rule out every positive risk fact (e.g. rising water).
        return (case.case_status == CaseStatus.ACTIVE and case.priority.rule_id == "L1"
                and case.help_status == "none" and bool(case.help_evidence)
                and not case.pending_downgrade
                and not (case.risk_confirmation and case.pending_question == f"assessment:{case.risk_confirmation.fact}")
                and not any(value is True for fact, value in case.priority_facts.model_dump().items()
                            if fact != "in_safe_place"))

    def _pause_intake(self, case: Case, reply: Reply) -> None:
        if case.intake_status != IntakeStatus.CONFIRMED:
            case.intake_status = IntakeStatus.AWAITING_USER_INPUT
        case.pending_question = None
        reply.add(self.t["no_help_pause"])

    def _ask_slot(self, case: Case, reply: Reply, slot: SlotName, *, resumed: bool = False,
                  count_unclear: bool = False) -> None:
        """First ask uses the usual wording; later asks are worded differently and offer
        another way to answer, or to say it cannot be given."""
        state = case.slots[slot]
        if count_unclear and slot == SlotName.AFFECTED_PEOPLE:
            question = self.t["ask"]["affected_people_unclear"]
        elif state.unable:
            question = self.t["ask_required"].format(label=SLOT_LABELS_TH[slot]) + self.t["ask"][slot.value]
        elif state.ask_count and (alts := self.t["ask_alt"].get(slot.value)):
            question = alts[(state.ask_count - 1) % len(alts)]
        else:
            question = self.t["ask"][slot.value]
        if slot == SlotName.AFFECTED_PEOPLE and not state.ask_count:
            reply.add(self.t["people_context"].get(case.priority.rule_id))
        if resumed and case.pending_question == slot.value:
            question = self.t["resume_prefix"].format(label=SLOT_LABELS_TH[slot]) + question
        mark_asked(case, slot)
        case.intake_status = IntakeStatus.COLLECTING
        reply.add(question)
        if slot == SlotName.LOCATION:
            reply.quick_replies = [QuickReply(type="location", label=self.labels["share_location"])]

    @staticmethod
    def _note_help_unanswered(case: Case) -> bool:
        """The help question follows the same no-endless-repeat rule as the other items."""
        if case.pending_question == "requested_help" and case.help_asked_rev is not None:
            if case.draft_rev == case.help_asked_rev:
                case.help_ignored += 1
                if case.help_ignored >= IGNORED_ASKS_BEFORE_PAUSE:
                    case.help_paused_rev, case.help_ignored = case.draft_rev, 0
            else:
                case.help_ignored = 0
        return case.help_paused_rev is None or case.draft_rev > case.help_paused_rev

    def _ask_assessment(self, case: Case, reply: Reply) -> None:
        """P1 is pending, never a final medium assessment or an exportable case."""
        questions = [
            ("in_safe_place", "ตอนนี้ทุกคนอยู่ในจุดที่น้ำไม่ถึงและปลอดภัยไหมคะ?"),
            ("needs_answer", "ตอนนี้ต้องการความช่วยเหลือเพิ่มเติมอะไรบ้างคะ? ถ้าไม่ต้องการ บอกได้เลยค่ะ"),
            ("trapped", "ตอนนี้มีคนติดอยู่ในที่พักหรือออกจากที่พักไม่ได้ไหมคะ?"),
            ("basic_needs_unmet", "ตอนนี้ขาดอาหาร น้ำดื่ม ยาประจำตัว หรือสิ่งจำเป็นอะไรบ้างคะ?"),
            ("cannot_self_evacuate", "มีใครเดินไม่ได้หรือต้องให้คนช่วยพาอพยพไหมคะ?"),
            ("life_threat", "ตอนนี้มีใครมีอาการฉุกเฉิน เช่น หมดสติ หายใจไม่ออก หรือบาดเจ็บสาหัสไหมคะ?"),
        ]
        if case.priority_facts.in_safe_place is False:
            questions.append(("water_rising", "ตอนนี้น้ำกำลังเพิ่มสูงขึ้นไหมคะ?"))
        if re.search(r"ยา|อุปกรณ์การแพทย์|ออกซิเจน", case.problem_text or ""):
            questions.append(("essential_medication_risk", "ยาหรืออุปกรณ์ที่ขาดนั้นขาดไม่ได้หรือทำให้เกิดอันตรายร้ายแรงไหมคะ?"))
        for name, question in questions:
            known = name in case.risk_fact_evidence if name == "needs_answer" else getattr(case.priority_facts, name) is not None
            if known or question in case.conversation_context.asked_questions:
                continue
            self._ask_risk_question(case, reply, name, question)
            return
        case.pending_question = None
        case.intake_status = IntakeStatus.AWAITING_USER_INPUT
        reply.add("ยังต้องรู้สถานการณ์อีกเล็กน้อยก่อนประเมินความเร่งด่วนค่ะ เรื่องนี้ยังไม่ได้ส่งต่อ หากมีรายละเอียดเพิ่ม พิมพ์บอกได้เลยค่ะ")

    def _confirm_buttons(self, case: Case) -> list[QuickReply]:
        ref = f"{case.case_id}:{case.draft_rev}"
        return [QuickReply(label=self.labels["confirm"], data=f"confirm={ref}"),
                QuickReply(label=self.labels["edit"], data=f"edit={ref}")]

    def _confirm(self, case: Case, reply: Reply) -> None:
        self._refresh_priority(case)
        if case.priority.rule_id == "P1":
            self._ask_assessment(case, reply)
            return
        previous = self.store.latest_version(case.case_id)
        case.current_version += 1
        case.confirmed_at = now_bkk()
        case.intake_status = IntakeStatus.CONFIRMED
        case.editing = False
        case.pending_question = None
        snapshot = version_snapshot(case)
        self.store.add_version(case, snapshot)
        if previous is None:
            self.store.add_event(case.case_id, "incident_submitted", {"current_version": case.current_version})
        else:
            self.store.add_event(case.case_id, "case_updated", {
                "previous_version": previous["version"], "current_version": case.current_version,
                "changes": diff_snapshots(previous, snapshot), "confirmed_by": "reporter"})
        reply.add(self.t["confirmed"].format(case_id=case.case_id))
        reply.quick_replies = [QuickReply(label=self.labels["new_case"], data="new_case")]

    # ------------------------------------------------------------------
    # Location (LINE Location Message)
    # ------------------------------------------------------------------

    def _location(self, user, loc: Location) -> TurnOutput:
        reply = Reply()
        case = self._current_case(user) or self._open_case(user)
        pin_id = self.store.add_raw(user["user_ref"], case.case_id, "in", "location", f"{loc.latitude},{loc.longitude}")
        case.last_user_at = now_bkk()
        if case.personal.location is None:
            case.personal.location = loc
            self._data_changed(case)
            reply.add(self.t["location_received"])
        elif case.expect_relocation:
            self._relocate(case, loc, reply)
        else:
            # หมุดใหม่โดยไม่มีบริบท: ถามก่อน ไม่เขียนทับพิกัดเดิม
            case.pending_location = loc
            case.pending_question = "location_choice"
            reply.add(self.t["location_choice"])
            # Each button names its own pin, so a button under an older pin uses that pin.
            reply.quick_replies = [QuickReply(label=self.labels["relocate"], data=f"location_choice=relocate:{pin_id}"),
                                   QuickReply(label=self.labels["new_case"], data=f"location_choice=new:{pin_id}")]
            return self._finish(user, case, reply)
        self._continue(case, reply)
        return self._finish(user, case, reply)

    def _relocate(self, case: Case, loc: Location, reply: Reply) -> None:
        case.personal.location = loc
        case.pending_location = None
        case.expect_relocation = False
        self._data_changed(case)
        reply.add(self.t["relocated"].format(case_id=case.case_id))

    # ------------------------------------------------------------------
    # Postback (Quick Reply)
    # ------------------------------------------------------------------

    def _postback(self, user, data: str) -> TurnOutput:
        reply = Reply()
        key, _, value = data.partition("=")
        case = self._current_case(user)
        if key in {"risk_confirm", "risk_review"}:
            choice, _, ref = value.partition(":") if key == "risk_confirm" else ("", "", value)
            target_id, _, rest = ref.partition(":")
            rev, _, question_id = rest.partition(":")
            target = self.store.load_case(target_id)
            if (target is None or target.user_ref != user["user_ref"] or target.case_status != CaseStatus.ACTIVE
                    or not self._is_current(target, target_id, rev)
                    or not (question := self._pending_risk(target)) or question.question_id != question_id
                    or (key == "risk_confirm" and choice not in {"yes", "no"})):
                return self._stale(user, case, reply)
            if key == "risk_review":
                reply.add(f"เคส {target.case_id} — {question.question}")
                reply.quick_replies = self._risk_buttons(target, question)
                return self._finish(user, target, reply)
            response_id = self.store.add_raw(user["user_ref"], target.case_id, "in", "postback", data)
            return self._resolve_risk(user, target, question, choice == "yes", reply, response_id,
                                      "ใช่" if choice == "yes" else "ไม่")
        if key == "contact_name":
            parts = value.split(":")
            if (len(parts) != 3 or parts[0] not in {"yes", "no"} or not self._is_current(case, parts[1], parts[2])
                    or case.pending_question != "contact_name_confirmation" or case.pending_contact_name is None):
                return self._stale(user, case, reply)
            if parts[0] == "yes":
                first, last = case.pending_contact_name
                if first is not None:
                    case.personal.first_name = first
                if last is not None:
                    case.personal.last_name = last
            case.pending_contact_name = None
            case.pending_question = None
            self._data_changed(case)
            self._continue(case, reply)
            return self._finish(user, case, reply)
        if key == "people_group":
            parts = value.split(":")
            if (len(parts) != 4 or parts[0] not in AFFECTED_GROUPS or not parts[1].isdigit()
                    or not self._is_current(case, parts[2], parts[3])):
                return self._stale(user, case, reply)
            label = AFFECTED_LABELS_TH[parts[0]]
            return self._text(user, f"มี{label}เพิ่มอีก {parts[1]} คน", selected=True)
        if key == "request_help":
            parts = value.split(":")
            texts = {"food": "ต้องการอาหารและน้ำดื่ม", "boat": "ต้องการเรือช่วยอพยพ", "consult": "อยากปรึกษา",
                     "unsure": "ยังไม่แน่ใจว่าต้องการอะไร"}
            if len(parts) != 3 or parts[0] not in texts or not self._is_current(case, parts[1], parts[2]):
                return self._stale(user, case, reply)
            return self._text(user, texts[parts[0]], selected=True)
        if key == "case_intent":
            parts = value.split(":")
            if (len(parts) != 4 or parts[0] not in {"yes", "no"} or not self._is_current(case, parts[1], parts[2])
                    or user.get("pending_question") != "case_intent_confirmation"
                    or user.get("held_message_id") != parts[3]):
                return self._stale(user, case, reply)
            held = self.store.raw(parts[3]) or ""
            user["pending_question"] = user["held_message_id"] = None
            if parts[0] == "yes":
                self._open_case(user)
            return self._text(user, held, message_id=parts[3], selected=True, numbers_shown=self._warned(held))
        if key == "incident_focus":
            parts = value.split(":")
            if (len(parts) != 2 or user.get("pending_question") != "multiple_incidents"
                    or user.get("held_message_id") != parts[1] or not parts[0].isdigit()):
                return self._stale(user, case, reply)
            held = self.store.raw(parts[1]) or ""
            clauses = incident_clauses(held)
            if int(parts[0]) >= len(clauses):
                return self._stale(user, case, reply)
            user["pending_question"] = user["held_message_id"] = None
            self._open_case(user)
            # The words before the first house go with the house the user picked for them.
            lead = _incident_lead(held, clauses)
            return self._text(user, f"{lead} {clauses[int(parts[0])]}" if lead else clauses[int(parts[0])],
                              source_message_id=parts[1], selected=True, numbers_shown=self._warned(held))
        if key == "intake":
            if case is None or case.case_id != value:
                return self._stale(user, case, reply)
            case.consultation_active = False
            self._continue(case, reply)
            return self._finish(user, case, reply)
        if key == "people_confirm":
            parts = value.split(":")
            if (len(parts) != 3 or parts[0] not in {"yes", "no"} or not self._is_current(case, parts[1], parts[2])
                    or case.pending_question != "affected_people_confirmation"
                    or case.pending_people_confirmation is None):
                return self._stale(user, case, reply)
            self._resolve_people(case, parts[0] == "yes", reply)
            return self._finish(user, case, reply)
        if key == "new_case":
            case = self._open_case(user)
            if self._offer_reuse_contact(case, reply):
                reply.parts.insert(0, self.t["new_case_created"].format(case_id=case.case_id))
            else:
                reply.add(self.t["new_case_started"].format(case_id=case.case_id))
            return self._finish(user, case, reply)
        if key == "case_select":
            selected = self.store.load_case(value)
            if selected is None or selected.user_ref != user["user_ref"] or selected.case_status != CaseStatus.ACTIVE:
                return self._stale(user, case, reply)
            user["current_case_id"] = selected.case_id
            held, user["held_message_id"] = user["held_message_id"], None
            reply.add(self.t["case_selected"].format(case_id=selected.case_id))
            text = self.store.raw(held) if held else None
            if text:
                return self._text(user, text, message_id=held, reply=reply, selected=True,
                                  numbers_shown=self._warned(text))
            if question := self._pending_risk(selected):
                reply.add(f"เคส {selected.case_id} — {question.question}")
                reply.quick_replies = self._risk_buttons(selected, question)
            else:
                self._continue(selected, reply)
            return self._finish(user, selected, reply)
        if key in ("confirm", "edit"):
            case_id, _, rev = value.partition(":")
            target = self.store.load_case(case_id)
            if (target is None or target.user_ref != user["user_ref"] or target.intake_status != IntakeStatus.AWAITING_CONFIRMATION
                    or str(target.draft_rev) != rev or not all_slots_satisfied(target)):
                return self._stale(user, case, reply)
            user["current_case_id"] = target.case_id
            if key == "confirm":
                self._confirm(target, reply)
            else:
                target.intake_status = IntakeStatus.COLLECTING
                reply.add(self.t["edit_prompt"])
            return self._finish(user, target, reply)
        if key == "downgrade":
            choice, _, ref = value.partition(":")
            target_id, _, rev = ref.partition(":")
            if (not self._is_current(case, target_id, rev)
                    or case.pending_question != "downgrade_confirm" or not case.pending_downgrade
                    or choice not in {"yes", "no"}):
                return self._stale(user, case, reply)
            self._resolve_downgrade(case, choice == "yes", reply)
            return self._finish(user, case, reply)
        if key == "location_choice" and case is not None and case.pending_location is not None:
            value, _, pin_id = value.partition(":")
            loc = self.store.raw_location(pin_id, user["user_ref"], case.case_id) if pin_id else case.pending_location
            if loc is None:
                return self._stale(user, case, reply)
            case.pending_location = None
            case.pending_question = None
            if value == "relocate":
                self._relocate(case, loc, reply)
                self._continue(case, reply)
                self.store.save_case(case)
                return self._finish(user, case, reply)
            self.store.save_case(case)
            new = self._open_case(user)
            new.personal.location = loc
            self._data_changed(new)
            reply.add(self.t["new_case_started"].format(case_id=new.case_id))
            self._continue(new, reply)
            return self._finish(user, new, reply)
        if key == "reuse_contact":
            parts = value.split(":")
            # reuse_contact=<yes|no>:<case_id>:<source case>:<draft_rev>
            if (len(parts) != 4 or parts[0] not in {"yes", "no"} or not self._is_current(case, parts[1], parts[3])
                    or case.reuse_contact_source != parts[2] or case.pending_question != "reuse_contact"):
                return self._stale(user, case, reply)
            self._reuse_contact(case, parts[0] == "yes", reply)
            return self._finish(user, case, reply)
        return self._stale(user, case, reply)

    @staticmethod
    def _is_current(case: Case | None, case_id: str, rev: str) -> bool:
        """A button made for this case at its current draft revision (an older button is stale)."""
        return case is not None and case.case_id == case_id and str(case.draft_rev) == rev

    def _stale(self, user, case: Case | None, reply: Reply) -> TurnOutput:
        """A button from an older message or for another case: say so and change nothing."""
        reply.add(self.t["stale_button"])
        return self._finish(user, case, reply)

    def _reuse_contact(self, case: Case, reuse: bool, reply: Reply) -> None:
        """คัดลอกชื่อ นามสกุล เบอร์ จาก Personal DB ของเคสก่อนหน้าโดยตรง ไม่ผ่าน LLM"""
        case.pending_question = None
        case.reuse_contact_asked = True
        previous = self.store.load_case(case.reuse_contact_source) if reuse and case.reuse_contact_source else None
        if reuse and (previous is None or previous.user_ref != case.user_ref
                      or previous.draft_rev != case.reuse_contact_source_rev
                      or not all((previous.personal.first_name, previous.personal.last_name, previous.personal.phone_number))):
            case.reuse_contact_asked = False
            case.reuse_contact_source = None
            case.reuse_contact_source_rev = None
            reply.add(self.t["stale_button"])
            if not self._offer_reuse_contact(case, reply):
                self._continue(case, reply)
            return
        if previous:
            case.personal.first_name = previous.personal.first_name
            case.personal.last_name = previous.personal.last_name
            case.personal.phone_number = previous.personal.phone_number
            self._data_changed(case)
            reply.add(self.t["contact_received"])
        self._continue(case, reply)

    def _offer_reuse_contact(self, case: Case, reply: Reply) -> bool:
        if case.reuse_contact_asked or any((case.personal.first_name, case.personal.last_name, case.personal.phone_number)):
            return False
        previous = self.store.previous_contact_case(case.user_ref, case.case_id)
        if previous is None:
            return False
        case.reuse_contact_asked = True
        case.reuse_contact_source = previous.case_id
        case.reuse_contact_source_rev = previous.draft_rev
        case.pending_question = "reuse_contact"
        person = previous.personal
        masked_name = f"{person.first_name[:1]}*** {person.last_name[:1]}***"
        reply.add(self.t["reuse_contact"].format(name=masked_name, phone=mask_phone(person.phone_number)))
        reply.quick_replies = self._yes_no("reuse_contact", f"{case.case_id}:{previous.case_id}:{case.draft_rev}")
        return True

    # ------------------------------------------------------------------
    # Multi-Case
    # ------------------------------------------------------------------

    def _current_case(self, user) -> Case | None:
        if not user["current_case_id"]:
            return None
        case = self.store.load_case(user["current_case_id"])
        return case if case and case.case_status == CaseStatus.ACTIVE else None

    def _open_case(self, user) -> Case:
        case = self.store.new_case(user["user_ref"])
        user["current_case_id"] = case.case_id
        try:
            shown = datetime.fromisoformat(user["hotlines_shown_at"]) if user.get("hotlines_shown_at") else None
        except ValueError:
            shown = None
        if shown and now_bkk() - shown <= HOTLINES_SHOWN_RECENTLY:
            # The greeting just showed 🚑 1669 / 🆘 1784 (owner, HTML chat 2026-12-06 02:19
            # "ไม่ต้องแสดงซ้ำๆ"). Critical still gets them at once (emergency_notified).
            case.hotlines_given = True
        self.store.add_event(case.case_id, "case_created", {})
        self._refresh_priority(case)
        return case

    def _ask_case_selection(self, user, actives: list[Case], message_id: str, reply: Reply) -> TurnOutput:
        user["pending_question"] = "case_selection"
        user["held_message_id"] = message_id
        reply.add(self.t["case_selection"])
        reply.quick_replies = [QuickReply(label=f"{c.case_id[-6:]} {(c.problem_text or 'ยังไม่ระบุ')}"[:20],
                                          data=f"case_select={c.case_id}") for c in actives[-13:]]
        return self._finish(user, None, reply)

    # ------------------------------------------------------------------
    # Draft reminder (หัวข้อ 8) — เรียกจาก background job
    # ------------------------------------------------------------------

    def due_reminders(self, now=None, hold=None) -> list[tuple[str, str, str]]:
        """hold(user_ref) is the caller's per-user lock, so a reminder never
        interleaves with a turn of the same user; the case is reloaded under it."""
        now = now or now_bkk()

        def due_now(case) -> bool:
            return (case is not None and case.is_draft_open and not case.reminder_sent
                    and case.intake_status != IntakeStatus.CONFIRMED
                    and not self._can_pause_intake(case)
                    and now - parse_time(case.last_user_at) >= DRAFT_REMINDER_AFTER)
        due = []
        for candidate in self.store.all_active_cases():
            if not due_now(candidate):
                continue
            with hold(candidate.user_ref) if hold else nullcontext():
                case = self.store.load_case(candidate.case_id)
                if not due_now(case):
                    continue
                due.append(self._send_reminder(case))
        return due

    def _send_reminder(self, case: Case) -> tuple[str, str, str]:
        case.reminder_sent = True
        self.store.save_case(case)
        self.store.add_event(case.case_id, "draft_reminder_sent", {"draft_round": case.draft_round})
        return case.user_ref, case.case_id, self.t["draft_reminder"]

    def close_case(self, case_id: str, *, actor: str, reason: str) -> bool:
        """เรียกโดยเจ้าหน้าที่หลังบ้านเท่านั้น Agent 1 ไม่ปิดเคสเอง"""
        case = self.store.load_case(case_id)
        if case is None or case.case_status == CaseStatus.INACTIVE:
            return False
        case.case_status = CaseStatus.INACTIVE
        case.touch()
        self.store.save_case(case)
        self.store.add_event(case_id, "case_closed", {"closed_by": actor, "reason": reason})
        user = self.store.user(case.user_ref)
        if user["current_case_id"] == case_id:
            user["current_case_id"] = None
            self.store.save_user(user)
        return True

    # ------------------------------------------------------------------

    def _finish(self, user, case: Case | None, reply: Reply, *, risk_resolution: dict | None = None) -> TurnOutput:
        if case is not None:
            refresh_slots(case)
            if case.pending_question == SlotName.PROBLEM.value and reply.parts:
                case.conversation_context.turns.append(ConversationTurn(role="assistant", text=reply.parts[-1][:600]))
                case.conversation_context.turns = case.conversation_context.turns[-8:]
            for turn in case.conversation_context.turns:
                turn.text = filter_text(_mask_personal(case, turn.text)).text[:600]
            for answer in case.conversation_context.answers:
                answer.question = filter_text(_mask_personal(case, answer.question)).text[:240]
                answer.answer = filter_text(_mask_personal(case, answer.answer)).text[:600]
            case.conversation_context.last_support = filter_text(case.conversation_context.last_support).text[:600]
            if risk_resolution is None:
                self.store.save_case(case)
            else:
                self.store.save_risk_confirmation(case, risk_resolution)
        self.store.save_user(user)
        out = self._output(reply, case, user)
        self.store.add_raw(user["user_ref"], case.case_id if case else None, "out", "text", out.output_text)
        return out

    def _output(self, reply: Reply, case: Case | None = None, user=None) -> TurnOutput:
        return TurnOutput(
            output_text="\n\n".join(reply.parts), quick_replies=reply.quick_replies,
            case_id=case.case_id if case else None, case_status=case.case_status if case else None,
            intake_status=case.intake_status if case else None,
            pending_question=(user or {}).get("pending_question") or (case.pending_question if case else None),
            missing_slots=missing_slots(case) if case else [], kb_doc_ids=list(dict.fromkeys(reply.kb_doc_ids)),
        )
