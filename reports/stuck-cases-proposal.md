# Proposal: a reporter who does not know their name or phone, or cannot send a pin (2026-12-05)

Status: **proposal only.** It changes the completeness condition, and possibly what the Pipeline receives, so it waits for the owner. No code was changed for it.

## Will the case get stuck today? Yes.

This is the behaviour after commit 78c4b23 (one process, no fixed ask limit).

| Situation | What the bot does now | Result |
|---|---|---|
| "ไม่มีเบอร์", "จำไม่ได้", "ไม่สะดวกบอก" (name), "ส่งหมุดไม่ได้" | Stops asking that item, says it can be sent later, and asks the next missing item. It never asks that item again; `_UNABLE` and `askable` are in `agent.py` and `case.py`. | The item stays missing. |
| Every remaining missing item is declined or paused | Sends one notice listing what is missing (`missing_notice`). After that it gives a short acknowledgement each turn. | `AWAITING_USER_INPUT` |
| Any slot still missing | `all_slots_satisfied` is false (`case.py`, `refresh_slots`). | **No summary and no confirm, so the Pipeline never sees the case.** |

The case is never lost: it is a saved draft and the user can add the item later. But if the reporter really has no phone or cannot send a pin, the back office never learns about the incident. That includes Critical incidents.

Two more paths end the same way:

1. **The problem detail stays incomplete.** After 3 detail questions (`MAX_CONTEXT_ASKS`, `agent.py`), the problem slot stays missing.
2. **P1 with every assessment answer "ไม่ทราบ".** The case stays pending by design (`_ask_assessment`).

A typed address cannot stand in for the pin today. The privacy filter removes it, and the summary says "ระบบใช้หมุดจุดเกิดเหตุแทน" (`case.py`, `summary_text`).

## Options (Contract v4 and the 4 levels stay the same in all of them)

### A (recommended): accept another way for each item

| Item | What would also count |
|---|---|
| Pin | A typed address or landmark (`location_text`). It is stored as personal data, like the phone number, and is not sent to Gemini. |
| Phone | A relative's phone (already accepted). Or "ติดต่อกลับทาง LINE นี้": staff reply through the bot, and the LINE ID is not shared. |
| Name | "ไม่ประสงค์ระบุชื่อ" or a nickname |

Still required: the problem and the help wanted, the people count, at least one location (pin or text), and at least one contact route.

- **Pipeline impact:** v4 needs latitude and longitude (NOT NULL), so a case with only text location cannot go into v4. Add a v5 view that adds `location_text` and `contact_via_line`. Leave v4 as it is.
- **Needs from you:**
  - whether staff may see a typed address
  - whether the "contact through LINE" route is wanted (this needs a back-office reply feature)
  - the privacy notice wording

### B: confirm with gaps marked

After the user says they cannot give an item, the summary shows "ไม่มีข้อมูล" for it and the user may still confirm.

- **Pipeline impact:** the case goes to a v5 view with `missing_fields`.
- **Trade-off:** simpler than A, but staff may receive a case they cannot locate or call.

### C: keep today's behaviour

The bot keeps the draft and tells the user to call 1784/1669 directly. Nothing reaches the back office until the items arrive.

## Related decisions on hold

- #14 A/B: show unconfirmed Critical cases to the back office.
- Whether the 3-question cap on problem detail should follow the same "no fixed limit, pause when nothing new" rule as the other items.
