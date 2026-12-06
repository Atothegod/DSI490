from __future__ import annotations

from ._common import (
    Case,
    DOWNGRADE_Q,
    Extraction,
    IMMINENT_Q,
    IntakeStatus,
    KBDoc,
    NO_ESCAPE_Q,
    PriorityLevel,
    QuickReply,
    ROUTE_Q,
    Reply,
    RiskConfirmation,
    TurnOutput,
    danger_signal,
    evaluate_priority,
    filter_text,
    normalize_text,
    now_bkk,
    re,
    refresh_slots,
    rule_for,
)


class _RiskMixin:

    def _pending_risk(self, case: Case) -> RiskConfirmation | None:
        question = case.risk_confirmation
        if (question and self._safety_question_pending(case) and case.context_question == question.question
                and case.pending_question == f"assessment:{question.fact}" and case.draft_rev == question.draft_rev):
            return question
        return None

    def _risk_buttons(self, case: Case, question: RiskConfirmation) -> list[QuickReply]:
        return self._yes_no("risk_confirm", f"{case.case_id}:{question.draft_rev}:{question.question_id}")

    def _answer_risk_text(self, user, current: Case | None, text: str, reply: Reply) -> TurnOutput | None:
        match = re.fullmatch(
            r"\s*(?:(?:เคส\s*)?(INC-\d{6,})\s*)?(ใช่(?:แล้ว)?|ไม่(?:ใช่)?|ถูกต้อง|ยืนยัน)(?:\s*(?:ครับ|ค่ะ|คะ))?\s*"
            r"(?:(?:เคส\s*)?(INC-\d{6,})\s*)?", normalize_text(text), re.IGNORECASE)
        if not match:
            return None
        before, answer, after = match.groups()
        case_id = (before or after or "").upper()
        candidates = [case for case in self.store.active_cases(user["user_ref"]) if self._safety_question_pending(case)]
        if not candidates and not case_id:
            return None
        competing = bool(user.get("pending_question") or (current and not self._safety_question_pending(current)
                         and ((current.pending_question or "").startswith("assessment:")
                              or current.pending_question in {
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
        if signal and self._emergency_lines(
                reply, "emergency_now" if signal == "reported" else "privacy_notice_emergency"):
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
