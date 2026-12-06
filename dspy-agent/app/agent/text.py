from __future__ import annotations

from ._common import (
    ADVICE_WORDS,
    AFFECTED_GROUPS,
    AFFECTED_LABELS_TH,
    AffectedPeople,
    CONTACT_SLOTS,
    Case,
    CaseIntent,
    ContextAnswer,
    ConversationTurn,
    Extraction,
    FILLER_ACK_LIMIT,
    FORBIDDEN,
    FilterResult,
    IncidentData,
    IntakeStatus,
    MessageIntent,
    NAME_SLOTS,
    PlaceMasker,
    QuickReply,
    RULESET_VERSION,
    Reply,
    RiskConfirmation,
    SAFETY_Q,
    SLOT_LABELS_TH,
    SUMMARY_MESSAGES,
    SlotName,
    TOTAL_Q,
    TurnOutput,
    _NAME_DECLARATION,
    _NAME_PREFIX,
    _NOT_A_NAME,
    _OTHERS_PHONE,
    _PHONE_ONLY,
    _PLACE,
    _POLITE,
    _ReplayFailed,
    _SITUATION_UPDATE,
    _UNABLE_ALONE,
    _UNABLE_SLOTS,
    _UNABLE_TARGET,
    _incident_lead,
    _mask_personal,
    _model_draft,
    _only_cannot_pin,
    _safe_question,
    _says,
    _with_landmarks,
    active_seizure,
    added_people_unknown,
    append_raw,
    companion_count,
    danger_clause,
    elderly_in_incident,
    explicit_count_list,
    filter_text,
    ground,
    incident_clauses,
    is_filler,
    is_medical_or_distress,
    is_people_addition,
    leading_people_addition,
    log,
    mentions_risk,
    merge_facts_with_holds,
    missing_slots,
    normalize_text,
    now_bkk,
    proposed_people,
    re,
    replaced_person,
    reported_total,
    requested_help_from_text,
    requested_help_phrase,
    swap_person,
    uuid4,
)


class _TextMixin:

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
        if (out := self._answer_pending_confirmation(user, case, f, text)) is not None:
            return out
        if (out := self._hold_for_house_choice(user, f, message_id, reply)) is not None:
            return out
        if (out := self._answer_pending_choice(user, case, f, reply)) is not None:
            return out

        if case and f.phones and _OTHERS_PHONE.search(f.text):
            f.phones.clear()  # not the reporter's number; it stays in the raw message only
            reply.add(self.t["phone_not_reporter"])

        unable_slot = next((s for s in _UNABLE_SLOTS if case and case.pending_question == s.value), None)
        inability = self._unable_target(unable_slot)
        if (out := self._answer_unable(user, case, f, reply, unable_slot)) is not None:
            return out
        if (out := self._answer_people_shortcuts(user, case, f, message_id, reply)) is not None:
            return out

        # "มีคนอยู่ด้วย 3 คน" may or may not count the reporter, so the total is asked. A risk
        # report in the same message is read first ("มีคนอยู่ด้วย 3 คน พ่อหมดสติ"), see below.
        with_reporter = companion_count(f.text)
        needs_total = with_reporter is not None and reported_total(f.text) is None
        if (out := self._ask_total_first(user, case, f, reply, with_reporter, needs_total)) is not None:
            return out
        if (out := self._answer_contact_item(user, case, text, f, reply)) is not None:
            return out
        if (out := self._answer_subject_reply(user, case, f, reply)) is not None:
            return out
        if (out := self._answer_people_confirmation(user, case, f, reply)) is not None:
            return out
        if (out := self._answer_locally(user, case, text, f, reply)) is not None:
            return out

        help_choice = (case is not None and case.pending_question == "requested_help" and selected
                       and case.pending_people_confirmation is not None
                       and f.text in {"ต้องการอาหารและน้ำดื่ม", "ต้องการเรือช่วยอพยพ", "ยังไม่แน่ใจว่าต้องการอะไร"})
        ex, outage = self._extract_turn(user, case, f, message_id, replay, help_choice)
        if outage is not None:
            return outage
        mixed_addition = self._trim_people_evidence(ex, f, with_reporter, needs_total)
        case, output = self._pick_case(user, case, ex, f, message_id, reply, selected)
        if output is not None:
            return output

        self.store.attach_raw(message_id, case.case_id)
        unbound_safety_question = (case.context_question if self._safety_question_pending(case)
                                   and self._pending_risk(case) is None else None)
        previous_people = self._merge_turn(case, ex, f, numbers_shown, mixed_addition)
        if (unable_slot is not None and case.pending_question == unable_slot.value
                and re.match(inability, f.text.strip()) and not case.slots[unable_slot].satisfied):
            self._mark_unable(case, unable_slot, reply)
        self._announce_added_people(case, previous_people, reply)
        if case.pending_downgrade and case.pending_question != "downgrade_confirm":
            self._ask_downgrade(case, reply)
            return self._finish(user, case, reply)
        self._compose_reply(case, ex, f, numbers_shown, reply)
        if (out := self._ask_safety_confirmation(user, case, f, source_message_id or message_id,
                                                 unbound_safety_question, numbers_shown, reply)) is not None:
            return out
        return self._continue_after_reply(user, case, ex, reply, needs_total)

    def _answer_pending_confirmation(self, user, case, f, text) -> TurnOutput | None:
        """A yes/no that answers a name or new-case confirmation; the answer is the whole turn."""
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
                return self._postback(
                    user, f"case_intent={choice}:{case.case_id}:{case.draft_rev}:{user['held_message_id']}")
        return None

    def _hold_for_house_choice(self, user, f, message_id, reply) -> TurnOutput | None:
        """Several houses in one message: hold it and ask which house comes first."""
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
            reply.quick_replies = [
                QuickReply(label=clause.split('ที่')[0][:16], data=f"incident_focus={i}:{message_id}")
                for i, clause in enumerate(clauses[:4])]
            return self._finish(user, None, reply)
        return None

    def _answer_pending_choice(self, user, case, f, reply) -> TurnOutput | None:
        """A yes/no that answers a level-downgrade confirmation or the reuse-contact question."""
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
        return None

    @staticmethod
    def _unable_target(slot: SlotName | None) -> str:
        """The pattern for "cannot give this" of the contact item being asked; empty when none is."""
        return _UNABLE_TARGET[slot] if slot is not None else ""

    def _answer_unable(self, user, case, f, reply, unable_slot) -> TurnOutput | None:
        """Answer “I cannot give this” for the contact item being asked: mark it unable and go on."""
        inability = self._unable_target(unable_slot)
        if inability and (_says(f.text, f"{_UNABLE_ALONE}|{inability}")
                          or (unable_slot == SlotName.LOCATION and not f.phones and not mentions_risk(f.text)
                              and not is_medical_or_distress(f.text) and _only_cannot_pin(f.text, inability))):
            if unable_slot == SlotName.LOCATION:
                self._keep_place(case, f.text)  # a typed landmark stays in the problem text
            self._mark_unable(case, unable_slot, reply)
            if not case.hotlines_given:
                self._brief_channels(case, reply, "emergency_after")
            self._continue(case, reply)
            return self._finish(user, case, reply)
        return None

    def _answer_people_shortcuts(self, user, case, f, message_id, reply) -> TurnOutput | None:
        """A group picked for a pending count, or "มีคนอีกคน" with no group: ask the group, then add and resume."""
        if case and case.pending_question == "people_group":
            group = re.fullmatch(
                r"(ผู้ใหญ่|เด็ก|ผู้สูงอายุ|คนแก่|ผู้พิการ|หญิงตั้งครรภ์|คนท้อง)(?:ครับ|ค่ะ|คะ|จ้า)?", f.text.strip())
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
                self._clear_people_confirmation(case)
            case.last_user_at = now_bkk()
            self._ask_people_group(case, reply, added)
            return self._finish(user, case, reply)
        return None

    def _ask_total_first(self, user, case, f, reply, with_reporter, needs_total) -> TurnOutput | None:
        """“มีคนอยู่ด้วย N คน” alone: ask whether the count includes the reporter."""
        if (case and needs_total and with_reporter.start() == 0
                and re.fullmatch(r"\s*(?:ครับ|ค่ะ|คะ)?\s*", f.text[with_reporter.end():])
                and not self._can_pause_intake(case)):
            case.pending_question = SlotName.AFFECTED_PEOPLE.value
            reply.add(TOTAL_Q)
            return self._finish(user, case, reply)
        return None

    def _answer_contact_item(self, user, case, text, f, reply) -> TurnOutput | None:
        """A mistyped phone number, or a filler ("โอเค") while a contact item is asked."""
        if case and case.pending_question == SlotName.PHONE_NUMBER.value:
            attempt = normalize_text(text).strip()
            if not f.phones and re.fullmatch(
                    r"(?:เบอร์(?:โทรศัพท์|โทร)?|โทรศัพท์|โทร)?\s*[\d +().-]+\s*(?:ครับ|ค่ะ|คะ)?", attempt):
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
        return None

    def _answer_subject_reply(self, user, case, f, reply) -> TurnOutput | None:
        """A bare "แม่"/"ยาย" that names who the case is about."""
        subject_reply = re.fullmatch(r"(?:คุณ)?(พ่อ|แม่|ตา|ยาย|ปู่|ย่า|ลูก)(?:ครับ|ค่ะ|คะ)?", f.text.strip())
        if (case and case.context_subject and subject_reply
                and case.pending_question not in {"affected_people", "affected_people_confirmation"}):
            old, new = case.context_subject, subject_reply[1]
            case.context_subject = new
            if case.problem_display:
                case.problem_display = case.problem_display.replace(old, new)
            if case.context_question:
                case.context_question = re.sub(
                    r"(?:คุณ)?(?:พ่อ|แม่|ตา|ยาย|ปู่|ย่า|ลูก)(?=มีอาการ|ได้รับ|เจ็บ|ล้ม|ปวด|เป็น)",
                    "คุณ" + new, case.context_question)
            case.last_user_at = now_bkk()
            if old != new:
                case.incident.problem = append_raw(case.incident.problem, f.text)
                self._data_changed(case)
            reply.add(self.t["subject_received"].format(person=new))
            self._continue(case, reply)
            return self._finish(user, case, reply)
        return None

    def _answer_people_confirmation(self, user, case, f, reply) -> TurnOutput | None:
        """A yes/no that answers the proposed people count."""
        if case and case.pending_people_confirmation and case.pending_question == "affected_people_confirmation":
            # Checked in this order: a repeated addition first asks "another person or the same one?".
            answers = [(True, "ใช่|ถูกต้อง|ถูก|ยืนยัน|ไม่มีเพิ่มเติม"), (False, "ไม่ใช่|ไม่ถูก|ไม่")]
            if case.people_repeat:
                answers = [(True, "อีก(?:หนึ่ง|1)?คน|คนใหม่|คนละคน"),
                           (False, "คนเดิม|คนเดียวกัน|ซ้ำ|แจ้งซ้ำ"),
                           *answers]
            accepted = next((value for value, words in answers if _says(f.text, words)), None)
            if accepted is not None:
                self._resolve_people(case, accepted, reply)
                return self._finish(user, case, reply)
        return None

    def _answer_locally(self, user, case, text, f, reply) -> TurnOutput | None:
        """Answers that never reach the model: a contact item given directly, or a bare name to confirm."""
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
        return None

    def _extract_turn(self, user, case, f, message_id, replay,
                      help_choice) -> tuple[Extraction | None, TurnOutput | None]:
        """Extraction for the turn, with landmark names masked before the model.

        Returns (ex, None), or (None, output) when the model is down.
        """
        if explicit_count_list(f.text) is not None or proposed_people(f.text) is not None or help_choice:
            ex = ground(Extraction(intents=[MessageIntent.INCIDENT]), f.text)
        else:
            try:
                places = PlaceMasker()  # landmark names never reach the model
                proposal = self.extract(places.mask(f.text), _model_draft(case, places) if case else IncidentData(),
                                        case.pending_question if case else None,
                                        places.mask(self._conversation_context(case)) if case else "")
                proposal = places.restore_model(proposal)  # quotes are grounded on the user's own words
            except Exception as exc:  # Gemini down, timeout or API error
                if active_seizure(f.text) and not incident_clauses(f.text):
                    log.warning("extractor unavailable during seizure report: %s", type(exc).__name__)
                    proposal = Extraction()
                elif replay:
                    raise _ReplayFailed(type(exc).__name__) from exc
                else:
                    return None, self._extractor_unavailable(user, case, exc, message_id)
            ex = ground(proposal, f.text, risk_question=self._risk_question(case) if case else None)
        return ex, None

    def _trim_people_evidence(self, ex, f, with_reporter, needs_total):
        """Drop counts read from "มีคนอยู่ด้วย N" or a leading addition; returns the leading addition, if any."""
        if with_reporter:
            # Not a total: drop the count read from "มีคนอยู่ด้วย N" and ask the total after the risk.
            for group, quote in list(ex.affected_people_evidence.items()):
                at = f.text.find(quote)
                if at < 0 or (at < with_reporter.end() and at + len(quote) > with_reporter.start()):
                    self._drop_people_count(ex, group)
            if needs_total:
                # Keep the reporter's exact wording until they clarify whom the count includes.
                # A paraphrase can turn "มีคนอยู่ด้วย 3 คน" into an unsupported total.
                ex.problem = ex.problem_evidence = f.text

        if re.fullmatch(
                r"\s*(?:ขอแก้(?:ไข)?\s*)?(?:รวม(?:ทั้งหมด)?|ทั้งหมด|มี|เหลือ)?\s*\d+\s*คน\s*(?:ครับ|ค่ะ|คะ)?",
                f.text):
            ex.case_intent = CaseIntent.SAME_CASE
        mixed_addition = leading_people_addition(f.text) if reported_total(f.text) is None else None
        if mixed_addition:
            _, end = mixed_addition
            for group, quote in list(ex.affected_people_evidence.items()):
                if f.text.find(quote) < end:
                    self._drop_people_count(ex, group)
        return mixed_addition

    @staticmethod
    def _drop_people_count(ex: Extraction, group: str) -> None:
        setattr(ex.affected_people, group, None)
        del ex.affected_people_evidence[group]

    def _pick_case(self, user, case, ex, f, message_id, reply, selected) -> tuple[Case | None, TurnOutput | None]:
        """Which case this message belongs to: ask, confirm a new one, open one, or answer with no case.

        Returns (case, output).
        """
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
            return case, self._ask_case_selection(user, actives, message_id, reply)
        if case is None and len(actives) == 1:
            case = actives[0]
        if (ex.case_intent == CaseIntent.NEW_CASE and ex.problem and case is not None and not selected
                and (case.incident.problem or case.current_version)):
            user["pending_question"] = "case_intent_confirmation"
            user["held_message_id"] = message_id
            self._warn_before_choice(user, f.text, reply, ex)
            ref = f"{case.case_id}:{case.draft_rev}:{message_id}"
            reply.add("ข้อความนี้เป็นเรื่องใหม่ หรืออยากเพิ่มข้อมูลในเรื่องเดิมคะ?")
            reply.quick_replies = [QuickReply(label="เหตุใหม่", data=f"case_intent=yes:{ref}"),
                                   QuickReply(label="เพิ่มในเรื่องเดิม", data=f"case_intent=no:{ref}")]
            return case, self._finish(user, None, reply)
        if case is None and has_incident:
            case = self._open_case(user)
        if case is None:
            # ถามหรือระบายความรู้สึกโดยยังไม่แจ้งเหตุ: ตอบได้โดยไม่สร้างเคส
            self._support(reply, None, ex, f)
            reply.add(self.t["greeting"] if not reply.parts else None)
            return case, self._finish(user, None, reply)

        return case, None

    def _merge_turn(self, case, ex, f, numbers_shown, mixed_addition):
        """Merge the extraction into the case; returns the people counts from before, for an addition."""
        if numbers_shown:  # with the question the user just answered by picking a house or case
            case.hotlines_given = True
        if ex.case_intent == CaseIntent.RELOCATE:
            case.expect_relocation = True
        adding = is_people_addition(f.text)
        previous_people = case.incident.affected_people.model_copy() if adding else None
        self._merge(case, ex, f, adding)
        if mixed_addition and case.pending_people_confirmation is None:
            case.pending_people_label = str(mixed_addition[0])
        return previous_people

    def _announce_added_people(self, case, previous_people, reply) -> None:
        """Tell the user which people were added and the new total."""
        if previous_people is not None and case.pending_people_confirmation is None:
            people = case.incident.affected_people
            added = [(group, (getattr(people, group) or 0) - (getattr(previous_people, group) or 0))
                     for group in AFFECTED_GROUPS]
            groups = [f"{AFFECTED_LABELS_TH[group]} {count} คน" for group, count in added if count > 0]
            if groups:
                total = sum(getattr(people, group) or 0 for group in AFFECTED_GROUPS)
                reply.add(self.t["people_added"].format(groups=", ".join(groups), total=total))

    def _compose_reply(self, case, ex, f, numbers_shown, reply) -> None:
        """Consultation flags, correction acknowledgement, emergency numbers, advice and the context question."""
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
        if (not self._is_critical(case) and case.help_status != "missing"
                and ((fallback_only and case.consultation_active)
                     or (not case.context_complete and not case.context_question))):
            self._clarify_context(case, f.text)

    def _ask_safety_confirmation(self, user, case, f, source_id, unbound_safety_question, numbers_shown,
                                 reply) -> TurnOutput | None:
        """A suspected danger: show the numbers and ask to confirm it, without setting the fact."""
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
                    source_message_id=source_id, clause=clause, question=question,
                )
                self._ask_risk_question(case, reply, danger[0], question)
                reply.parts[-1] = f"เคส {case.case_id} — {question}"
                reply.quick_replies = self._risk_buttons(case, case.risk_confirmation)
                return self._finish(user, case, reply)
        return None

    def _continue_after_reply(self, user, case, ex, reply, needs_total) -> TurnOutput:
        """After the reply: pause intake, ask for a pin to relocate, or ask the next question."""
        if self._can_pause_intake(case):
            self._pause_intake(case, reply)
            return self._finish(user, case, reply)
        if ex.case_intent == CaseIntent.RELOCATE and not ex.problem:
            reply.add(self.t["relocation_ask_pin"])
            reply.quick_replies = [QuickReply(type="location", label=self.labels["share_location"])]
            return self._finish(user, case, reply)
        interjected = bool({MessageIntent.QUESTION, MessageIntent.EMOTIONAL} & set(ex.intents)) and bool(reply.parts)
        if (MessageIntent.QUESTION in ex.intents and case.context_complete and reply.parts
                and not self._is_critical(case)):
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
    def _clear_people_confirmation(case: Case) -> None:
        case.pending_people_confirmation = None
        case.pending_people_label = None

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

    def _merge(self, case: Case, ex: Extraction, f: FilterResult, adding: bool) -> None:
        risk_turn = (case.pending_question or "").startswith("assessment:")
        risk_question = self._risk_question(case)
        previous_complete = case.context_complete
        prior_problem = case.problem_text
        mentioned = re.search(r"(?:คุณ)?(พ่อ|แม่|ตา|ยาย|ปู่|ย่า|ลูก)(?=ล้ม|มีแผล|มีไข้|เจ็บ|ป่วย|ไม่สบาย|บวม)", f.text)
        self._record_context_answer(case, ex, f, mentioned)
        def snapshot():  # what makes this turn a change to the draft
            return (case.incident.model_dump(), case.personal.model_dump(), case.context_complete,
                    case.pending_people_confirmation, case.context_subject, case.help_status,
                    case.priority_facts.model_dump(), dict(case.risk_fact_evidence))
        before = snapshot()
        self._merge_contact(case, f)
        self._merge_problem_and_help(case, ex, f, prior_problem)
        self._merge_context_state(case, ex, mentioned)
        self._apply_person_replacement(case, ex, f, prior_problem)
        total = self._read_people_turn(case, ex, f, adding)
        self._apply_people(case, ex, total, adding)
        self._record_turn(case, ex, f)
        self._merge_risk(case, ex, f, risk_question)
        self._complete_flood_context(case, ex, risk_turn, previous_complete)

        ctx = case.conversation_context
        ctx.turns.append(ConversationTurn(role="user", text=f.text[:600]))
        ctx.turns = ctx.turns[-8:]
        if snapshot() != before:
            self._data_changed(case)

    def _record_context_answer(self, case, ex, f, mentioned) -> None:
        """Keep the user's answer to the context question, with who it was about."""
        count_only = proposed_people(f.text) is not None or explicit_count_list(f.text) is not None
        if (case.pending_question == "problem" and case.context_question and not count_only
                and not replaced_person(f.text) and MessageIntent.QUESTION not in ex.intents
                and f.text.strip() not in {"ต่อ", "แล้วไง", "แล้ว"}):
            case.conversation_context.answers.append(ContextAnswer(
                question=case.context_question[:240], answer=f.text[:600],
                subject=mentioned[1] if mentioned else case.context_subject))
            case.conversation_context.answers = case.conversation_context.answers[-12:]

    def _merge_contact(self, case, f) -> None:
        """Phone, names, masked address and the place kept for a location answer."""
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

    def _merge_problem_and_help(self, case, ex, f, prior_problem) -> None:
        """Record the incident text and the help asked for."""
        # DB เก็บข้อความต้นฉบับ (evidence) ส่วนฉบับเรียบเรียงจาก LLM ใช้แสดงผล
        if ex.problem:
            case.incident.problem = append_raw(case.incident.problem, ex.problem_evidence)
            case.problem_display = _with_landmarks(ex.problem, case.incident.problem)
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

    def _merge_context_state(self, case, ex, mentioned) -> None:
        """Whether the context is complete, the next context question, and who it is about."""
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

    def _apply_person_replacement(self, case, ex, f, prior_problem) -> None:
        """“ไม่ใช่แม่ แต่เป็นยาย”: swap the person in the draft, answers and quotes."""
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
            self._clear_people_confirmation(case)

    def _read_people_turn(self, case, ex, f, adding) -> int | None:
        """Read people counts from the message: a repeat or proposal waits for confirmation.

        Returns the stated total, if any.
        """
        total = reported_total(f.text)
        proposal = proposed_people(f.text)
        added = (proposal if proposal and adding else
                 {g: v for g in AFFECTED_GROUPS
                  if (v := getattr(ex.affected_people, g)) is not None} if adding else None)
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
            self._clear_people_confirmation(case)
        return total

    def _apply_people(self, case, ex, total, adding) -> None:
        """Write the stated total, or the model's counts, into the case."""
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
            self._clear_people_confirmation(case)
        if total is None:
            for group in AFFECTED_GROUPS:
                if (value := getattr(ex.affected_people, group)) is not None:
                    previous = getattr(case.incident.affected_people, group) or 0
                    setattr(case.incident.affected_people, group, previous + value if adding else value)

    def _record_turn(self, case, ex, f) -> None:
        """Drop a context question the user has answered, and keep the turn in the running summary."""
        if case.context_question and self._question_answered(case, case.context_question):
            case.context_question = None
            case.context_complete = False
        case.last_user_at = now_bkk()
        case.last_intents = [i.value for i in ex.intents]
        recent = [*filter(None, case.conversation_summary.split("\n")), f.text[:200]]
        case.conversation_summary = "\n".join(recent[-SUMMARY_MESSAGES:])

    def _merge_risk(self, case, ex, f, risk_question) -> None:
        """Accumulate risk facts, audit rule-fired ones, and re-evaluate the level."""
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

    def _complete_flood_context(self, case, ex, risk_turn, previous_complete) -> None:
        """A plain flood report with the help asked for already has enough context."""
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
