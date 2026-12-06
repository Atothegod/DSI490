from __future__ import annotations

from ._common import (  # noqa: F401
    AFFECTED_GROUPS,
    AFFECTED_LABELS_TH,
    Case,
    CaseStatus,
    IntakeStatus,
    Reply,
    TurnOutput,
    _incident_lead,
    all_slots_satisfied,
    incident_clauses,
    mask_phone,
)


class _PostbackMixin:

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
