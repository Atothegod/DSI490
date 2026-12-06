from __future__ import annotations

from ._common import (  # noqa: F401
    Case,
    MAX_REPLAY_ATTEMPTS,
    REPLAY_BACKOFF,
    Reply,
    STALE_REPLAY,
    TurnOutput,
    _ReplayFailed,
    log,
    now_bkk,
    nullcontext,
)


class _ReplayMixin:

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
