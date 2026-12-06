from __future__ import annotations

from ._common import (
    AFFECTED_GROUPS,
    Case,
    Composed,
    Extraction,
    FilterResult,
    MessageIntent,
    PlaceMasker,
    Reply,
    SlotName,
    _mask_personal,
    _model_draft,
    _question_key,
    _safe_question,
    active_seizure,
    contains_personal_phone,
    explicit_count_list,
    filter_text,
    json,
    proposed_people,
    re,
    replaced_person,
)


class _SupportMixin:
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
        if (replaced_person(f.text) and MessageIntent.QUESTION not in ex.intents
                and not (case and self._is_critical(case))):
            return False
        # Extractor resolves short questions using history. Do not prepend the
        # accumulated problem: it may contain unrelated previous topics.
        count_only = proposed_people(f.text) is not None or explicit_count_list(f.text) is not None
        consulting = case is not None and not self._is_critical(case) and case.consultation_active and not count_only
        referring_back = bool(re.fullmatch(
            r"(?:ทำไงดี|ทำยังไงดี|ต้องทำยังไง|ควรทำไง|แล้วต้องทำไง)(?:ครับ|ค่ะ|คะ)?[?？]?", f.text.strip()))
        query = ((case.problem_text if consulting and referring_back else None) or ex.question
                 or (case.problem_text if consulting or (case and self._is_critical(case)) else None)
                 or f.text)
        # Two candidates: the generator picks the one matching the latest question and the
        # validator drops any sentence whose content is not in the cited document.
        needs_advice = MessageIntent.QUESTION in ex.intents or consulting or first_critical_reply
        docs = [h.doc for h in self.kb.search(query, limit=2)
                if h.doc.kb_doc_id not in reply.kb_doc_ids] if needs_advice else []
        allowed = {str(getattr(case.incident.affected_people, g)) for g in AFFECTED_GROUPS} if case else set()
        places = PlaceMasker()  # landmark names never reach the model
        composed = self.generate(places.mask(f.text), need_empathy=MessageIntent.EMOTIONAL in ex.intents,
                                 docs=docs, allowed_numbers=allowed,
                                 empathy_template=self._empathy_template(f.text),
                                 conversation_context=places.mask(self._conversation_context(case)) if case else "")
        composed = Composed(places.restore(composed.text), composed.kb_doc_ids, composed.used_template)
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
            places = PlaceMasker()  # landmark names never reach the model
            retry_context = json.loads(places.mask(self._conversation_context(case)))
            retry_context["clarification_task"] = ("คำตอบก่อนหน้ายังไม่พอ ให้ถามรายละเอียดที่ยังไม่รู้หนึ่งข้อ "
                                                   "ห้ามถามข้อที่มีใน answers หรือ asked_questions ซ้ำ "
                                                   "ให้เปลี่ยนมุมคำถาม")
            followup = places.restore_model(self.extract(places.mask(text), _model_draft(case, places),
                                                         "clarify_unanswered_detail",
                                                         json.dumps(retry_context, ensure_ascii=False)))
            question = _safe_question(followup.context_question)
            if (question and not self._question_answered(case, question) and not self._asked_before(case, question)
                    and not self._asks_known_help(case, question)):
                case.context_question = question
            else:
                case.context_question = None
        except Exception:
            case.context_question = None
