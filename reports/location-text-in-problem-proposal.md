# Keeping a typed address or landmark in the problem text (proposal, 2026-12-05)

Owner, 14:42 (edited): "ไม่นับ เก็บเป็น problem". A typed address, a landmark or a relative's
number does not fill the pin or phone item. The item stays required and the case is not
confirmed without it (commit 13c5d5d). The text should still be kept, as part of the problem.

Nothing below has been changed. It waits for the owner's choice.

## What happens today

| Message (while the bot asks for the pin) | Privacy filter output | Goes into `incident.problem`? |
|---|---|---|
| `ส่งหมุดไม่ได้ ใกล้วัดบางพูด` (27 chars) | unchanged, a landmark is not an address pattern | **No.** The short "unable" branch (`app/agent.py:244`) marks the pin unable and keeps none of the text |
| `ส่งหมุดไม่ได้ บ้านเลขที่ 12 หมู่ 3` | `ส่งหมุดไม่ได้ [ADDRESS] [ADDRESS]` | Only if Gemini quotes it as `problem_evidence`; the value is already `[ADDRESS]` |
| `ส่งหมุดไม่ได้ค่ะ อยู่ซอยวัดบางพูด ถนนติวานนท์ ตรงข้ามเซเว่น` | `...อยู่[ADDRESS] [ADDRESS] ตรงข้ามเซเว่น` | Same: up to Gemini, house parts masked |

Output of a real run, from `privacy.filter_text` and `Agent1.handle` with a stub extractor:

```
27 ส่งหมุดไม่ได้ ใกล้วัดบางพูด
34 ส่งหมุดไม่ได้ [ADDRESS] [ADDRESS]
59 ส่งหมุดไม่ได้ค่ะ อยู่[ADDRESS] [ADDRESS] ตรงข้ามเซเว่น
True 'น้ำท่วมบ้าน ต้องการความช่วยเหลือ'   <- pin marked unable, landmark not kept
```

Why the filter masks it (`app/privacy.py:6`, `:40-44`, `:95`):
- Gemini must not see house number, หมู่, ซอย or ถนน.
- `incident` (with `problem`) is in views v2-v4. Those go to `pipeline_reader`. Names and phones go
  only to `pipeline_contacts_reader` (`app/store.py:88-91`). Writing a full address into
  `problem` gives the incident-side role an address.
- The real text is kept in the raw message only.

## Options

**A. Recommended. Keep what the filter already allows, and add it to `problem` in code.**
- When the pin or phone item is pending and the user says they cannot give it, the filtered
  message text is appended to `problem` as well, for example
  `ส่งหมุดไม่ได้ ใกล้วัดบางพูด` or `ส่งหมุดไม่ได้ [ADDRESS] [ADDRESS] ตรงข้ามเซเว่น`.
- Landmarks (วัด, เซเว่น, โรงเรียน) stay readable. House number, หมู่, ซอย and ถนน stay `[ADDRESS]`.
- The `[ADDRESS]` marker tells the back office an address was typed; the value stays in the raw message.
- Gemini sees nothing new, no view or role changes, no v5.
- Cost: the back office cannot read the house number from the view.

**B. Put the unmasked address into `problem`.**
- Gemini still gets the masked text, but `problem` stores the real address.
- The back office can read it from v2-v4.
- This gives `pipeline_reader` an address and weakens the incident/contacts split. PDPA (#13) is
  on hold, so I do not recommend this before a data owner is named.

**C. Keep today's behaviour.** Short "cannot" messages lose the landmark from the case.

## One more question: a relative's number

Today any phone number sent while the phone item is asked is taken as the reporter's number
(`app/agent.py:411-412`). The bot cannot tell a relative's number from the reporter's.
If it "does not count", options are:
1. Keep as today: a number sent is the contact number. Simplest, and it is how responders would call.
2. If the message says whose it is (ญาติ, ลูก, เพื่อนบ้าน), keep the phone item missing and write
   `เบอร์ญาติ [PHONE]` into `problem`. The number itself stays in the raw message only,
   because a number in `problem` would reach `pipeline_reader`.

Still open from before: should the 3-question cap on problem detail (`MAX_CONTEXT_ASKS`)
follow the same "no fixed limit, pause when ignored" rule?
