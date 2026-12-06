from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from .priority import RULESET_VERSION, evaluate_priority, initial_priority
from .schemas import (
    AFFECTED_GROUPS,
    AFFECTED_LABELS_TH,
    AffectedPeople,
    CasePriority,
    IGNORED_ASKS_BEFORE_PAUSE,
    RiskFacts,
    SLOT_LABELS_TH,
    CaseStatus,
    ConversationContext,
    IncidentData,
    IntakeStatus,
    Location,
    PersonalData,
    SlotName,
    SlotState,
    SlotStatus,
    StrictModel,
    now_bkk,
    requested_help_from_text,
    requested_help_phrase,
)

SLOT_ORDER = (SlotName.PROBLEM, SlotName.AFFECTED_PEOPLE, SlotName.LOCATION,
              SlotName.FIRST_NAME, SlotName.LAST_NAME, SlotName.PHONE_NUMBER)


class RiskConfirmation(StrictModel):
    question_id: str
    draft_rev: int
    fact: Literal["life_threat", "missing_in_danger"]
    source_message_id: str
    clause: str
    question: str


class Case(StrictModel):
    case_id: str
    user_ref: str
    case_status: CaseStatus = CaseStatus.ACTIVE
    intake_status: IntakeStatus = IntakeStatus.COLLECTING
    current_version: int = 0  # 0 = ยังไม่มี Confirmed Version
    draft_rev: int = 0  # เพิ่มทุกครั้งที่ Draft เปลี่ยน ใช้กันการกดปุ่มของสรุปเก่า
    created_at: datetime = Field(default_factory=now_bkk)
    updated_at: datetime = Field(default_factory=now_bkk)
    confirmed_at: datetime | None = None

    # Draft (case_drafts)
    incident: IncidentData = Field(default_factory=IncidentData)  # ร่างที่บันทึกใช้ฉบับล่าสุด ข้อความต้นฉบับอยู่ใน case_raw_messages
    problem_display: str | None = None  # ฉบับปัจจุบันจาก LLM ใช้แสดงสรุปและส่ง Pipeline หลังผู้ใช้ยืนยัน
    editing: bool = False  # มีร่างการแก้ไขของเคสที่ยืนยันแล้ว
    draft_round: int = 1  # ร่างแรก = 1, ร่างแก้ V1 = 2, ...
    reminder_sent: bool = False  # เตือนได้ 1 ครั้งต่อรอบ ไม่รีเซ็ตเมื่อผู้ใช้ตอบ
    last_user_at: datetime = Field(default_factory=now_bkk)
    address_masked: bool = False

    # Personal Data (case_personal_data) — ไม่ส่งเข้า LLM
    personal: PersonalData = Field(default_factory=PersonalData)
    pending_location: Location | None = None  # หมุดใหม่ที่รอถามว่าย้ายจุดหรือแจ้งเหตุใหม่

    # Conversation State (case_slots)
    slots: dict[SlotName, SlotState] = Field(default_factory=lambda: {s: SlotState() for s in SlotName})
    pending_question: str | None = None
    missing_notice_sent: bool = False
    expect_relocation: bool = False
    reuse_contact_asked: bool = False
    reuse_contact_source: str | None = None
    reuse_contact_source_rev: int | None = None
    last_intents: list[str] = Field(default_factory=list)
    context_complete: bool = False
    context_question: str | None = None
    risk_confirmation: RiskConfirmation | None = Field(default=None, exclude_if=lambda question: question is None)
    context_paused: bool = False  # ถามรายละเอียดครบเพดานแล้วยังไม่ครบ: หยุดถาม ไม่ถือว่าครบ แจ้งผู้ใช้ครั้งเดียว

    # Priority: tri-state facts และหลักฐานราย fact เก็บภายใน
    priority: CasePriority = Field(default_factory=initial_priority)
    priority_facts: RiskFacts = Field(default_factory=RiskFacts)
    risk_fact_evidence: dict[str, str] = Field(default_factory=dict)
    emergency_notified: bool = False
    hotlines_given: bool = False  # 1669/1784 lines already given in this case (any level)
    # Medical downgrades wait for the reporter's confirmation {fact: quote}
    pending_downgrade: dict[str, str] = Field(default_factory=dict)
    pending_contact_name: list[str | None] | None = None
    pending_people_confirmation: AffectedPeople | None = None
    pending_people_label: str | None = None
    people_repeat: bool = False  # pending_people_confirmation asks "same person or another?"
    last_people_added: dict[str, int] | None = None  # the last "เพิ่มอีก N คน" applied
    context_subject: str | None = None
    consultation_active: bool = False
    help_status: Literal["missing", "known", "unsure", "none"] = "missing"
    help_evidence: str | None = None
    help_ask_count: int = Field(default=0, ge=0)
    help_asked_rev: int | None = None
    help_ignored: int = Field(default=0, ge=0)
    help_paused_rev: int | None = None
    conversation_summary: str = ""
    conversation_context: ConversationContext = Field(default_factory=ConversationContext)

    @property
    def problem_text(self) -> str | None:
        text = self.problem_display or self.incident.problem
        if not text or not self.help_evidence:
            return text
        if self.help_status == "known":
            goal = requested_help_phrase(self.help_evidence)
            goal = re.sub(r"^(?:ขอ|อยาก)", "ต้องการ", goal)
            if re.match(r"(?:ต้องการ)?ปรึกษา", goal):
                # The medical/person context is already in the current account;
                # do not reappend an old patient name from a long request quote.
                goal = "ต้องการปรึกษา"
            if not re.match(r"ต้องการ|ช่วย|ปรึกษา", goal):
                goal = "ต้องการ" + goal
        elif self.help_status == "unsure":
            goal = "ยังไม่แน่ใจว่าต้องการความช่วยเหลือแบบใด"
        elif self.help_status == "none":
            goal = "ไม่ต้องการความช่วยเหลือเพิ่มเติม"
        else:
            return text
        def key(value):
            return re.sub(r"ต้องการ|อยาก|ขอ|ให้ช่วย|ก่อน|ครับ|ค่ะ|คะ|[\s,;]", "", value)
        return text if key(goal) in key(text) else text + " " + goal

    def display_incident(self) -> IncidentData:
        """Current corrected account for display, extraction and confirmed snapshots."""
        return self.incident.model_copy(update={"problem": self.problem_text})

    @property
    def is_draft_open(self) -> bool:
        return self.current_version == 0 or self.editing

    @model_validator(mode="before")
    @classmethod
    def _legacy_case(cls, value):
        if not isinstance(value, dict):
            return value
        value = dict(value)
        if value.get("help_status", "missing") == "missing":
            incident = value.get("incident") or {}
            raw_problem = incident.get("problem", "") if isinstance(incident, dict) else incident.problem
            source = raw_problem or value.get("problem_display") or ""
            status = requested_help_from_text(source)
            if status != "missing":
                value["help_status"], value["help_evidence"] = status, source
        old_display = value.pop("needs_display", None)
        if old_display:
            value["problem_display"] = " ".join(filter(None, (value.get("problem_display") or (value.get("incident") or {}).get("problem"), old_display)))
        for key in ("priority_rule_id", "risk_facts", "danger_signals", "channels_shown"):
            value.pop(key, None)
        facts = value.get("priority_facts")
        if isinstance(facts, dict):
            value["priority_facts"] = {k: v for k, v in facts.items() if k in RiskFacts.model_fields}
        priority = value.get("priority")
        if isinstance(priority, dict) and priority.get("ruleset_version") != RULESET_VERSION:
            # Do not reinterpret legacy draft flags as evidenced risk facts.
            # Historical confirmed rows remain unchanged in case_versions.
            value["priority"] = evaluate_priority(RiskFacts.model_validate(value.get("priority_facts", {})),
                                                  value.get("risk_fact_evidence", {}))
        slots = value.get("slots")
        if slots is not None:
            value["slots"] = {k: v for k, v in slots.items() if k != "needs"}
            for slot in SlotName:
                value["slots"].setdefault(slot, SlotState())
        if value.get("pending_question") == "needs" or str(value.get("pending_question", "")).startswith("safety_"):
            value["pending_question"] = "problem"
        return value

    def touch(self, *, changed: bool = False):
        self.updated_at = now_bkk()
        if changed:
            self.draft_rev += 1


# ---------------------------------------------------------------------------
# Slot Manager
# ---------------------------------------------------------------------------


def refresh_slots(case: Case) -> None:
    """ตรวจ Slot จาก Draft และ Personal Data ด้วยโค้ด ไม่ต้องใส่ค่าจริงใน LLM Context"""
    now = now_bkk()
    filled = {
        SlotName.PROBLEM: bool(case.incident.problem) and case.context_complete and case.help_status != "missing",
        SlotName.AFFECTED_PEOPLE: case.incident.affected_people.has_anyone(),
        SlotName.LOCATION: case.personal.location is not None,
        SlotName.FIRST_NAME: bool(case.personal.first_name),
        SlotName.LAST_NAME: bool(case.personal.last_name),
        SlotName.PHONE_NUMBER: bool(case.personal.phone_number),
    }
    for slot, is_filled in filled.items():
        state = case.slots[slot]
        new = SlotStatus.FILLED if is_filled else SlotStatus.MISSING
        if new != state.status:
            state.status = new
            state.answered_at = now if is_filled else None


def missing_slots(case: Case) -> list[SlotName]:
    return [s for s in SLOT_ORDER if not case.slots[s].satisfied]


def all_slots_satisfied(case: Case) -> bool:
    refresh_slots(case)
    return not missing_slots(case)


def askable(case: Case, slot: SlotName) -> bool:
    """A missing item may be asked unless the user said they cannot give it, or it is
    paused after being ignored and nothing new has arrived since. There is no fixed
    number of asks (owner decision 2026-12-05)."""
    state = case.slots[slot]
    return (not state.satisfied
            and (state.paused_rev is None or case.draft_rev > state.paused_rev))


def note_unanswered(case: Case) -> None:
    """Called once per turn before choosing the next question: if the item asked last
    turn is still missing and the turn added nothing new, count it as ignored."""
    try:
        slot = SlotName(case.pending_question)
    except ValueError:
        return
    state = case.slots[slot]
    if state.satisfied or state.asked_rev is None:
        return
    if case.draft_rev != state.asked_rev:
        state.ignored = 0  # the user is still engaged; ask again in other words
        return
    state.ignored += 1
    if state.ignored >= IGNORED_ASKS_BEFORE_PAUSE:
        state.paused_rev, state.ignored = case.draft_rev, 0


def next_slot(case: Case, prefer: SlotName | None = None) -> SlotName | None:
    """Slot บังคับที่ยังขาดและถามได้ตอนนี้ (ดู askable)
    prefer ใช้ถามยืนยันทันทีเมื่อข้อมูลกำกวม เช่น จำนวนผู้ประสบภัย"""
    candidates = [s for s in missing_slots(case) if askable(case, s)]
    if prefer in candidates:
        return prefer
    return candidates[0] if candidates else None


def mark_asked(case: Case, slot: SlotName) -> None:
    state = case.slots[slot]
    state.ask_count += 1
    state.asked_at = now_bkk()
    state.asked_rev = case.draft_rev
    case.pending_question = slot.value


# ---------------------------------------------------------------------------
# Summary Generator (Template) — หัวข้อ 10
# ---------------------------------------------------------------------------


def mask_phone(phone: str) -> str:
    return f"{phone[:2]}X-XXX-{phone[-4:]}" if len(phone) >= 9 else "XXX"


def people_text(case: Case) -> str:
    people = case.incident.affected_people.model_dump()
    return ", ".join(f"{AFFECTED_LABELS_TH[g]} {people[g]} คน" for g in AFFECTED_GROUPS if people[g] is not None)


def append_raw(old: str | None, new: str) -> str:
    """ต่อข้อความต้นฉบับจากหลายข้อความ ไม่ซ้ำส่วนที่มีอยู่แล้ว"""
    squash = lambda t: re.sub(r"\s+", "", t)  # noqa: E731
    if not old or squash(old) in squash(new):
        return new
    return old if squash(new) in squash(old) else f"{old} {new}"


def summary_text(case: Case) -> str:
    p = case.personal
    lines = [
        "สรุปเรื่องที่แจ้ง",
        f"เหตุการณ์: {case.problem_text}",
        f"คนที่ต้องการความช่วยเหลือ: {people_text(case)}",
        "จุดเกิดเหตุ: ได้รับหมุดแล้ว",
        f"ติดต่อกลับ: {p.first_name} {p.last_name} · {mask_phone(p.phone_number or '')}",
    ]
    if case.address_masked:
        lines.append("เราใช้หมุดเป็นตำแหน่งหลักค่ะ บ้านเลขที่ หมู่ ซอย และถนนที่พิมพ์มาจึงไม่แสดงในสรุปนี้")
    lines.append("ลองดูสรุปนี้นะคะ ถ้าตรงกับที่แจ้ง กด “ยืนยันข้อมูล” หากมีอะไรเปลี่ยน กด “แก้ไขข้อมูล” ค่ะ")
    return "\n".join(lines)


def missing_notice(slots: list[SlotName]) -> str:
    names = ", ".join(SLOT_LABELS_TH[s] for s in slots)
    return (f"ข้อมูลที่เล่าไว้ยังอยู่ค่ะ ก่อนยืนยันเรื่องนี้ยังต้องใช้ {names}\n\n"
            "เมื่อพร้อม ส่งเพิ่มได้เลยค่ะ ไม่ต้องเริ่มใหม่")


def version_snapshot(case: Case) -> dict:
    """Confirmed Snapshot v4 — incident_priority เฉพาะ level และ reason"""
    return {
        # Send the current corrected account: the model's paraphrase (problem_display via
        # display_incident). The saved draft holds this same paraphrase, not the user's words;
        # only per-fact quotes (risk_fact_evidence, help_evidence) stay in the draft, and the
        # original messages, before filtering, are only in case_raw_messages.
        "incident": case.display_incident().model_dump(mode="json"),
        "location": case.personal.location.model_dump() if case.personal.location else None,
        "incident_priority": case.priority.pipeline_payload(),
    }


def diff_snapshots(old: dict, new: dict) -> dict:
    """รายการเปลี่ยนแปลงสำหรับ Event case_updated เช่น {"affected_people.elderly": {"old": 3, "new": 4}}"""
    def flat(d, prefix=""):
        out = {}
        for k, v in (d or {}).items():
            key = f"{prefix}{k}"
            if isinstance(v, dict) and k != "location":
                out.update(flat(v, key + "."))
            else:
                out[key] = v
        return out

    def view(snapshot: dict) -> dict:
        priority = snapshot.get("incident_priority") or snapshot.get("priority") or {}
        return {**flat({**snapshot["incident"], "location": snapshot["location"]}),
                "incident_priority.level": priority.get("level"), "incident_priority.reason": priority.get("reason")}

    a, b = view(old), view(new)
    return {k: {"old": a.get(k), "new": b.get(k)} for k in sorted(set(a) | set(b)) if a.get(k) != b.get(k)}
