from __future__ import annotations

from ._common import (
    AFFECTED_GROUPS,
    AFFECTED_LABELS_TH,
    Case,
    CaseStatus,
    IGNORED_ASKS_BEFORE_PAUSE,
    IntakeStatus,
    KBDoc,
    Location,
    QuickReply,
    Reply,
    SLOT_LABELS_TH,
    SlotName,
    TurnOutput,
    all_slots_satisfied,
    askable,
    contains_personal_phone,
    diff_snapshots,
    mark_asked,
    missing_notice,
    missing_slots,
    next_slot,
    note_unanswered,
    now_bkk,
    re,
    summary_text,
    version_snapshot,
)


class _IntakeMixin:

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
        self._clear_people_confirmation(case)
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
        if self._ask_pin_if_critical(case, reply):
            return
        if self._ask_help_choice(case, reply, help_askable):
            return
        if self._probe_risk(case, reply):
            return
        if self._is_critical(case) and case.pending_people_confirmation is not None:
            self._ask_people_confirmation(case, reply)
            return
        if self._ask_context_question(case, reply):
            return
        if not self._is_critical(case) and not case.hotlines_given:
            # Owner 2026-12-05 18:10: other levels get the numbers once, after the symptom questions.
            self._brief_channels(case, reply, "emergency_after")
        if case.pending_people_confirmation is not None:
            self._ask_people_confirmation(case, reply)
            return
        if case.pending_people_label and case.pending_people_label.isdecimal():
            self._ask_people_group(case, reply, int(case.pending_people_label))
            return
        if self._hold_consultation(case, reply):
            return
        if all_slots_satisfied(case):
            self._ask_to_confirm(case, reply)
            return
        if self._offer_reuse_contact(case, reply):
            return
        if self._ask_next_slot(case, reply, resumed=resumed, count_unclear=count_unclear):
            return
        self._say_nothing_to_ask(case, reply)

    def _ask_pin_if_critical(self, case, reply) -> bool:
        """Critical: announce the emergency numbers once, and ask for the pin first."""
        if self._is_critical(case) and not case.emergency_notified:
            case.emergency_notified = True  # became Critical outside a text turn, e.g. a button
            self._brief_channels(case, reply, "emergency_now")
        if self._is_critical(case):
            # Same process as every level; only the pin is asked first (owner decision 2026-12-05).
            case.consultation_active = False
            if case.personal.location is None and askable(case, SlotName.LOCATION):
                self._ask_slot(case, reply, SlotName.LOCATION)
                return True
        return False

    def _ask_help_choice(self, case, reply, help_askable) -> bool:
        """Ask what help the user needs, with buttons, once the incident is known."""
        if case.incident.problem and case.help_status == "missing" and help_askable:
            case.pending_question = "requested_help"
            case.intake_status = IntakeStatus.COLLECTING
            case.help_ask_count += 1
            case.help_asked_rev = case.draft_rev
            reply.add(self.t["ask_requested_help"] if case.help_ask_count < 2
                      else "เมื่อพร้อม เลือกสิ่งที่ต้องการจากปุ่มหรือพิมพ์บอกได้เลยค่ะ")
            ref = f"{case.case_id}:{case.draft_rev}"
            reply.quick_replies = [QuickReply(label=label, data=f"request_help={key}:{ref}") for key,label in (
                ("food", "อาหารและน้ำดื่ม"), ("boat", "เรือช่วยอพยพ"),
                ("consult", "ปรึกษาเบื้องต้น"), ("unsure", "ยังไม่แน่ใจ"))]
            return True
        return False

    def _ask_context_question(self, case, reply) -> bool:
        """Complete the meaning of problem before asking contact/location slots,
        with a cap and never the same question twice. When out of questions,
        pause the detail (not marked complete) and collect the other slots.
        True when a question was asked.
        """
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
                return True
            case.context_question = None
            if not case.context_paused:
                case.context_paused = True
                reply.add(self.t["context_paused"])
        return False

    def _hold_consultation(self, case, reply) -> bool:
        """Consultation mode: answer first, and offer to prepare the hand-over."""
        if case.consultation_active:
            case.pending_question = "consultation"
            if not reply.parts:
                reply.add(self.t["support_ack"])
            reply.quick_replies = [QuickReply(label="เตรียมข้อมูลส่งต่อ", data=f"intake={case.case_id}")]
            return True
        return False

    def _ask_to_confirm(self, case, reply) -> None:
        """Every slot is satisfied: ask for the level assessment, or for confirmation of the summary."""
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

    def _ask_next_slot(self, case, reply, resumed, count_unclear) -> bool:
        """Ask the next missing slot; false when nothing can be asked."""
        slot = (SlotName.AFFECTED_PEOPLE if count_unclear and askable(case, SlotName.AFFECTED_PEOPLE)
                else next_slot(case))
        if slot == SlotName.PROBLEM:
            # Detail questions are handled above; a paused problem is reported in the missing notice instead.
            slot = next((s for s in missing_slots(case) if s != SlotName.PROBLEM and askable(case, s)), None)
        if slot is not None:
            self._ask_slot(case, reply, slot, resumed=resumed, count_unclear=count_unclear)
            return True
        return False

    def _say_nothing_to_ask(self, case, reply) -> None:
        """Nothing to ask now: every missing item was declined by the user or is paused
        until new information arrives. Say what is missing once; never re-ask on its own.
        """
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
                and not (case.risk_confirmation
                         and case.pending_question == f"assessment:{case.risk_confirmation.fact}")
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
        another way to answer, or to say it cannot be given.
        """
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
            questions.append(("essential_medication_risk",
                              "ยาหรืออุปกรณ์ที่ขาดนั้นขาดไม่ได้หรือทำให้เกิดอันตรายร้ายแรงไหมคะ?"))
        for name, question in questions:
            if name == "needs_answer":
                known = name in case.risk_fact_evidence
            else:
                known = getattr(case.priority_facts, name) is not None
            if known or question in case.conversation_context.asked_questions:
                continue
            self._ask_risk_question(case, reply, name, question)
            return
        case.pending_question = None
        case.intake_status = IntakeStatus.AWAITING_USER_INPUT
        reply.add("ยังต้องรู้สถานการณ์อีกเล็กน้อยก่อนประเมินความเร่งด่วนค่ะ เรื่องนี้ยังไม่ได้ส่งต่อ "
                  "หากมีรายละเอียดเพิ่ม พิมพ์บอกได้เลยค่ะ")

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
