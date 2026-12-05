# Highs #13 and #14: proposals that need the owner's decision (2026-12-05)

No code was changed for these two. Each changes a policy, so it waits for the owner.

## #13 PDPA: retention, anonymisation and the privacy notice

**Problem.** Nothing is ever deleted or anonymised (audit #13):

- `case_raw_messages` keeps the full text people sent, which can include names, phone numbers and addresses.
- `case_personal_data` and `case_version_contacts` keep names and phone numbers.
- `webhook_receipts` grows without limit. `webhook_inbox` already clears the message text once an event is done.
- The privacy notice does not say how long data is kept, who the data controller is, or how to exercise data-subject rights.

**Proposal (no Contract v4 change, no cost):**

1. Add a retention job that is off by default: `RETENTION_DAYS` unset means nothing is deleted. Once set, it runs in the existing background loop for cases closed more than N days ago:
   - It deletes `case_raw_messages` rows and the `content` of `case_drafts`.
   - It replaces names and phones in `case_personal_data` and `case_version_contacts` with a fixed marker.
   - It keeps `case_versions` and `case_events`, which the Pipeline contract uses and which hold no names or phones.
   - It records a `retention_applied` event per case.
2. Delete `webhook_receipts` and `webhook_inbox` rows older than 7 days. This needs no decision, because they only guard against duplicate deliveries.
3. Add to the privacy notice the retention period, the data controller, and a contact for access or deletion requests.

**Needs from the owner or legal:**

- the value of N
- the data controller's name and contact
- whether the anonymised versions may stay with the Pipeline

## #14 Critical cases the back office cannot see

**Problem.** A case reaches the Pipeline only after name, phone, pin and confirmation (`agent.py`, the confirm flow). Someone fleeing water may never finish that, so a C1/C2/C3 case can stay invisible as a draft.

**Proposal: add a v5 view and leave v4 unchanged.** The view is `pipeline_unconfirmed_critical_v5`. It holds one row per open case whose current priority is critical and which has no confirmed version. Columns:

- `case_id`
- `rule_id`
- `incident_priority_reason`
- `evaluated_at`
- `latitude` and `longitude`, only if the person sent a pin
- `last_user_at`

It has no names, phone numbers or message text. It would be granted to `pipeline_reader` by a new migration (0003).

**Trade-offs for the owner:**

- The back office would see a location the person has not confirmed. Today's rule is "Draft ไม่ถูกส่งเข้า Pipeline".
- The privacy notice would have to say this before consent.
- Without a pin the row has no location, so it can only tell staff that a critical case exists.

**Options:**

- **A. (recommended)** Add v5 with the location, and update the notice.
- **B.** Add v5 without the location: an alert count and reason only.
- **C.** Keep today's behaviour.

**Decision (owner, 2026-12-06 02:40): C.** "หลังบ้านสำหรับเคส Critical ก็เก็บเหมือนเคสอื่นๆ": a Critical case reaches the back office the same way as every other case, after it is complete and confirmed. No v5 view and no migration. Critical still gets 1669/1784 at once and asks the pin first.
