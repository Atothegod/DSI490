from __future__ import annotations

from ._common import (  # noqa: F401
    Case,
    CaseStatus,
    DRAFT_REMINDER_AFTER,
    IntakeStatus,
    now_bkk,
    nullcontext,
    parse_time,
)


class _RemindersMixin:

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
