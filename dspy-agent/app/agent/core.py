from __future__ import annotations

from ._common import (  # noqa: F401
    APP_DIR,
    Case,
    CaseStatus,
    ConversationTurn,
    ExtractFn,
    Extractor,
    HOTLINES_SHOWN_RECENTLY,
    KnowledgeBase,
    Location,
    Path,
    QuickReply,
    Reply,
    ResponseGenerator,
    SlotName,
    Store,
    TurnOutput,
    _mask_personal,
    datetime,
    filter_text,
    json,
    missing_slots,
    now_bkk,
    refresh_slots,
)
from .text import _TextMixin
from .risk import _RiskMixin
from .support import _SupportMixin
from .replay import _ReplayMixin
from .intake import _IntakeMixin
from .postback import _PostbackMixin
from .reminders import _RemindersMixin


class Agent1(_TextMixin, _RiskMixin, _SupportMixin, _ReplayMixin, _IntakeMixin, _PostbackMixin, _RemindersMixin):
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

    @staticmethod
    def _clear_people_confirmation(case: Case) -> None:
        case.pending_people_confirmation = None
        case.pending_people_label = None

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
