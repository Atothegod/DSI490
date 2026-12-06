# Real-Gemini end-to-end run through POST /line/webhook (6 ธ.ค. 2569)

Approved by the owner on 2026-12-05 18:17 ("ใช้ Gemini จริง"): about 15 synthetic conversations, at most 60 model calls, about 0.10 USD, LINE mocked, synthetic data only.

How: `python dspy-agent/tests/live_webhook_e2e.py <out.json> [numbers]`. FastAPI app in process, signed webhook events, a local LINE mock on 127.0.0.1 (`LINE_API_BASE`), random LINE test secrets, a throwaway SQLite file, `APP_ENV=development`, `KB_ALLOW_UNREVIEWED=1` (the KB rows are all `mock_unreviewed`). Only the Gemini key and model name come from `lab/1/.env`; neither is printed. A guard stops before 60 calls or 0.10 USD.

## Result

- Full run: **12/15 passed**, 29 model calls, 0.0292 USD (cost reported by DSPy for all 29 calls), 101524 prompt and 9366 completion tokens.
- Webhook time per message (includes the reply to the LINE mock): median 1.98 s, max 20.03 s (one real Gemini timeout at 20 s). Messages that need no model (pins, buttons, counts) take about 0.01 s.
- Conversation 15 re-run alone: 1/1 passed, 2 calls, 0.00165 USD.
- Two direct extractor calls to see what Gemini returned for 06 and 09 (one timed out once): about 3 more calls, about 0.003 USD.
- **Total spent: about 35 calls and about 0.034 USD**, inside the approved 60 calls and 0.10 USD.

| # | Conversation | Result | Checks |
|---|---|---|---|
| 01 | critical first report | PASS | ✓ C1; ✓ 1669 and 1784 given at once; ✓ asks for the pin; ✓ numbers not repeated; ✓ still C1 |
| 02 | wrong-person downgrade | PASS | ✓ C1 at start; ✓ still C1 while father is unconscious |
| 03 | person correction | PASS | ✓ reason names father; ✓ summary names father and keeps the flood; ✓ still C1 |
| 04 | grandma cannot walk + boat | PASS | ✓ H2 |
| 05 | food received | PASS | ✓ M1 first; ✓ not M1 citing food |
| 06 | food to boat | FAIL | ✗ M2 for the boat, not M1 for food |
| 07 | emergency-bag question | PASS | ✓ no case opened; ✓ answer about the emergency bag |
| 08 | repeated +1 elderly | PASS | ✓ the repeat asks same person or another; ✓ the repeat is not added silently |
| 09 | multi-person | FAIL | ✗ H2 (bedridden grandfather); ✗ 4 people in total |
| 10 | seizure | PASS | ✓ C1; ✓ 1669 given |
| 11 | 'ชักจะ' false alarm | PASS | ✓ not C1 |
| 12 | old pin button | PASS | ✓ a choice button under the second pin; ✓ the second pin is stored, not the latest |
| 13 | 'ฝนตกต่อ' as name | PASS | ✓ reached the name question; ✓ 'ฝนตกต่อ' not saved as a name |
| 14 | relative's phone | PASS | ✓ a relative's number is not the reporter's |
| 15 | Gemini outage + push retry | FAIL in full run, PASS alone | ✓ outage reply gives 1669/1784 from the KB; ✗ failed push kept for retry; ✓ retry delivered the held answer; ✓ held message assessed as C1 after recovery |

## What failed and why

- **06 food to boat**: Gemini proposed only `needs_evacuation: true` and no `basic_needs_unmet: false` (direct extractor call, same text). The code keeps a fact until the model or the user's answer ends it, so M1 stayed. Needs a decision (below).
- **09 multi-person**: Gemini proposed only `needs_evacuation: true`, no `cannot_self_evacuate`, although "ติดเตียง" is in the message. It also proposed elderly 1 and disabled 1 for the same grandfather with no quotes; grounding dropped those. The grandfather was left out of the count (3 instead of 4): fixed in 4192c5f, the bot now asks for the counts. H2 needs a decision (below).
- **13 'ฝนตกต่อ' as name**: Passed, but "ฝนตกต่อ" hit a real 20-second Gemini timeout and was held, so the name check did not really exercise the model path. Before this run, the same check without Gemini found that the surname was asked next and "ฝนตกต่อ" became the surname: fixed in 534f7ed (this run already has the fix).
- **15 Gemini outage + push retry**: Failed only in the full run: the drain also released conversation 13's held message, and that user's push took the single planned LINE failure. Re-run alone with the failure aimed at this user: all 4 checks pass (separate result below).

## Decision needed: when Gemini leaves out a fact the message states plainly

In 06 and 09 the user's own words state the fact, the anchor list already accepts those words, but Gemini did not propose the fact, and the code never adds a fact on its own (except a current seizure, Ruleset 1.2.3).

Proposal (Ruleset 1.2.7): the code also sets these two facts from the user's exact words when Gemini leaves them out, with the same negation, question and "ถ้า/หาก" checks:

- `cannot_self_evacuate = true` for "ติดเตียง", "เดิน(เอง)ไม่ได้/ไม่ไหว", "อพยพเองไม่ได้". Example 09 goes from M2 to **H2**.
- `basic_needs_unmet = false` for "ได้รับอาหารแล้ว", "ไม่เอาอาหารแล้ว", "เปลี่ยนจากขออาหารเป็น...". Example 06 goes from M1 to **M2**.

Why: both are under- or mis-triage the owner already reported as bugs, and Gemini omitting a fact is not something a prompt alone can guarantee. Risk: a code rule can misread an unusual sentence; the existing negation, question and condition checks apply.

## Transcripts (synthetic data)

### 01 critical first report
- **user:** [button] ยินยอม · 0.04 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** แม่หมดสติ น้ำท่วมบ้าน ช่วยด้วย · level C1/critical · 3.28 s · 2 calls
  - **bot:** FLOOD CARE / แชร์จุดที่ต้องการความช่วยเหลือ / กดปุ่มแชร์ตำแหน่งใต้ข้อความนี้ / เป็นเหตุฉุกเฉิน โทรขอความช่วยเหลือได้ทันทีค่ะ /  / 🚑 1669 — เจ็บป่วยหรือบาดเจ็บฉุกเฉิน / 🆘 1784 — แจ้งเหตุภัยพิบัติและขอความช่วยเหลือ /  / โปรดตรวจสอบก่อนว่าบริเวณนั้นปลอดภัยจากไฟรั่วและน้ำไหลแรง หากปลอดภัยให้โทร 1669 เพื่อขอความช่วยเหลือทางการแพทย์ทันทีค่ะ กรณีหมดสติและไม่รู้สึกตัวถือเป็นสัญญาณอันตรายที่ต้องขอความช่วยเหลือฉุกเฉินทันทีค่ะ /  / ช่วยแชร์หมุดจุดเกิดเหตุผ่านปุ่มด้านล่างได้ไหมคะ? หากแจ้งแทนคนอื่น ให้ส่งหมุดที่เขาอยู่ตอนนี้นะคะ
- **user:** แม่ยังไม่ฟื้นเลย · level C1/critical · 2.03 s · 1 calls
  - **bot:** FLOOD CARE / แชร์จุดที่ต้องการความช่วยเหลือ / กดปุ่มแชร์ตำแหน่งใต้ข้อความนี้ / ถ้ากดปุ่มส่งตำแหน่งไม่ได้ ลองเปิด GPS แล้วกดใหม่ หรือให้คนที่อยู่ด้วยช่วยส่งหมุดแทนก็ได้ค่ะ ถ้าส่งไม่ได้จริง ๆ พิมพ์บอกได้เลยนะคะ

### 02 wrong-person downgrade
- **user:** [button] ยินยอม · 0.02 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** น้ำท่วมบ้าน พ่อหมดสติ แม่ก็หมดสติ · level C1/critical · 3.39 s · 3 calls
  - **bot:** FLOOD CARE / แชร์จุดที่ต้องการความช่วยเหลือ / กดปุ่มแชร์ตำแหน่งใต้ข้อความนี้ / เป็นเหตุฉุกเฉิน โทรขอความช่วยเหลือได้ทันทีค่ะ /  / 🚑 1669 — เจ็บป่วยหรือบาดเจ็บฉุกเฉิน / 🆘 1784 — แจ้งเหตุภัยพิบัติและขอความช่วยเหลือ /  / เรื่องนี้ยังให้คำแนะนำอย่างมั่นใจไม่ได้ค่ะ /  / ช่วยแชร์หมุดจุดเกิดเหตุผ่านปุ่มด้านล่างได้ไหมคะ? หากแจ้งแทนคนอื่น ให้ส่งหมุดที่เขาอยู่ตอนนี้นะคะ
- **user:** แม่ฟื้นแล้ว · level C1/critical · 2.03 s · 1 calls
  - **bot:** FLOOD CARE / แชร์จุดที่ต้องการความช่วยเหลือ / กดปุ่มแชร์ตำแหน่งใต้ข้อความนี้ / ถ้ากดปุ่มส่งตำแหน่งไม่ได้ ลองเปิด GPS แล้วกดใหม่ หรือให้คนที่อยู่ด้วยช่วยส่งหมุดแทนก็ได้ค่ะ ถ้าส่งไม่ได้จริง ๆ พิมพ์บอกได้เลยนะคะ

### 03 person correction
- **user:** [button] ยินยอม · 0.01 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** แม่หมดสติ น้ำท่วมบ้าน ขอเรือ · level C1/critical · 2.6 s · 2 calls
  - **bot:** FLOOD CARE / แชร์จุดที่ต้องการความช่วยเหลือ / กดปุ่มแชร์ตำแหน่งใต้ข้อความนี้ / เป็นเหตุฉุกเฉิน โทรขอความช่วยเหลือได้ทันทีค่ะ /  / 🚑 1669 — เจ็บป่วยหรือบาดเจ็บฉุกเฉิน / 🆘 1784 — แจ้งเหตุภัยพิบัติและขอความช่วยเหลือ /  / โปรดตรวจสอบว่าบริเวณนั้นปลอดภัยจากไฟรั่วและน้ำไหลแรงก่อนเข้าช่วย หากหมดสติและไม่หายใจให้โทร 1669 ทันทีเพื่อขอความช่วยเหลือและรับคำแนะนำจากเจ้าหน้าที่ค่ะ /  / ช่วยแชร์หมุดจุดเกิดเหตุผ่านปุ่มด้านล่างได้ไหมคะ? หากแจ้งแทนคนอื่น ให้ส่งหมุดที่เขาอยู่ตอนนี้นะคะ
- **user:** ขอแก้เป็นพ่อ ไม่ใช่แม่ · level C1/critical · 1.99 s · 1 calls
  - **bot:** FLOOD CARE / แชร์จุดที่ต้องการความช่วยเหลือ / กดปุ่มแชร์ตำแหน่งใต้ข้อความนี้ / รับทราบค่ะ ผู้ที่หมดสติคือคุณพ่อนะคะ /  / ถ้ากดปุ่มส่งตำแหน่งไม่ได้ ลองเปิด GPS แล้วกดใหม่ หรือให้คนที่อยู่ด้วยช่วยส่งหมุดแทนก็ได้ค่ะ ถ้าส่งไม่ได้จริง ๆ พิมพ์บอกได้เลยนะคะ

### 04 grandma cannot walk + boat
- **user:** [button] ยินยอม · 0.01 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** น้ำท่วมบ้าน ยายเดินเองไม่ได้ ขอเรืออพยพ · level H2/high · 1.95 s · 1 calls
  - **bot:** หากอาการแย่ลงหรือมีอันตรายต่อชีวิต โทรขอความช่วยเหลือได้ทันทีค่ะ /  / 🚑 1669 — เจ็บป่วยหรือบาดเจ็บฉุกเฉิน / 🆘 1784 — แจ้งเหตุภัยพิบัติและขอความช่วยเหลือ /  / ตอนนี้มีคนต้องการความช่วยเหลือทั้งหมดกี่คนคะ? ถ้ามีเด็ก ผู้สูงอายุ ผู้พิการ หรือหญิงตั้งครรภ์ ช่วยบอกจำนวนแต่ละกลุ่มด้วยนะคะ

### 05 food received
- **user:** [button] ยินยอม · 0.01 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** น้ำท่วมบ้าน ขาดอาหาร ขออาหารกับน้ำดื่มค่ะ · level M1/medium · 2.12 s · 1 calls
  - **bot:** หากอาการแย่ลงหรือมีอันตรายต่อชีวิต โทรขอความช่วยเหลือได้ทันทีค่ะ /  / 🚑 1669 — เจ็บป่วยหรือบาดเจ็บฉุกเฉิน / 🆘 1784 — แจ้งเหตุภัยพิบัติและขอความช่วยเหลือ /  / ตอนนี้มีคนต้องการความช่วยเหลือทั้งหมดกี่คนคะ? ถ้ามีเด็ก ผู้สูงอายุ ผู้พิการ หรือหญิงตั้งครรภ์ ช่วยบอกจำนวนแต่ละกลุ่มด้วยนะคะ
- **user:** ได้รับอาหารแล้วค่ะ · level P1/medium · 1.9 s · 1 calls
  - **bot:** ถ้าไม่แน่ใจจำนวนที่แน่นอน บอกเท่าที่ทราบได้เลยค่ะ ตอนนี้มีกี่คน และมีเด็ก ผู้สูงอายุ ผู้พิการ หรือหญิงตั้งครรภ์ไหมคะ?

### 06 food to boat
- **user:** [button] ยินยอม · 0.01 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** น้ำท่วมบ้าน ขาดอาหาร ขออาหารค่ะ · level M1/medium · 2.02 s · 1 calls
  - **bot:** หากอาการแย่ลงหรือมีอันตรายต่อชีวิต โทรขอความช่วยเหลือได้ทันทีค่ะ /  / 🚑 1669 — เจ็บป่วยหรือบาดเจ็บฉุกเฉิน / 🆘 1784 — แจ้งเหตุภัยพิบัติและขอความช่วยเหลือ /  / ตอนนี้มีคนต้องการความช่วยเหลือทั้งหมดกี่คนคะ? ถ้ามีเด็ก ผู้สูงอายุ ผู้พิการ หรือหญิงตั้งครรภ์ ช่วยบอกจำนวนแต่ละกลุ่มด้วยนะคะ
- **user:** เปลี่ยนจากขออาหารเป็นขอเรือค่ะ · level M1/medium · 2.07 s · 1 calls
  - **bot:** รับทราบค่ะ เปลี่ยนจากขออาหารเป็นขอเรือนะคะ /  / ถ้าไม่แน่ใจจำนวนที่แน่นอน บอกเท่าที่ทราบได้เลยค่ะ ตอนนี้มีกี่คน และมีเด็ก ผู้สูงอายุ ผู้พิการ หรือหญิงตั้งครรภ์ไหมคะ?

### 07 emergency-bag question
- **user:** [button] ยินยอม · 0.01 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** ควรเตรียมอะไรใส่กระเป๋าฉุกเฉินบ้างคะ น้ำยังไม่เข้าบ้าน · 3.11 s · 2 calls
  - **bot:** ควรเตรียมของใช้จำเป็นสำหรับ 72 ชั่วโมง เช่น ยาประจำตัว ชุดปฐมพยาบาล อาหารพร้อมกินและน้ำสะอาด 3 ลิตรต่อคนต่อวัน พร้อมโทรศัพท์ พาวเวอร์แบงก์ ไฟฉาย เอกสารสำคัญในซองกันน้ำ เงินสด และเสื้อผ้าชุดกันฝนไว้ในจุดที่หยิบสะดวกค่ะ

### 08 repeated +1 elderly
- **user:** [button] ยินยอม · 0.01 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** น้ำท่วมบ้าน มีผู้ใหญ่ 2 คน ต้องการอาหาร · level M1/medium · 2.13 s · 1 calls
  - **bot:** FLOOD CARE / แชร์จุดที่ต้องการความช่วยเหลือ / กดปุ่มแชร์ตำแหน่งใต้ข้อความนี้ / หากอาการแย่ลงหรือมีอันตรายต่อชีวิต โทรขอความช่วยเหลือได้ทันทีค่ะ /  / 🚑 1669 — เจ็บป่วยหรือบาดเจ็บฉุกเฉิน / 🆘 1784 — แจ้งเหตุภัยพิบัติและขอความช่วยเหลือ /  / ช่วยแชร์หมุดจุดเกิดเหตุผ่านปุ่มด้านล่างได้ไหมคะ? หากแจ้งแทนคนอื่น ให้ส่งหมุดที่เขาอยู่ตอนนี้นะคะ
- **user:** มีผู้สูงอายุเพิ่มอีก 1 คน · level M1/medium · 0.01 s · 0 calls
  - **bot:** FLOOD CARE / แชร์จุดที่ต้องการความช่วยเหลือ / กดปุ่มแชร์ตำแหน่งใต้ข้อความนี้ / เพิ่มผู้สูงอายุ 1 คนแล้วค่ะ ตอนนี้บันทึกผู้ประสบภัยรวม 3 คน /  / ถ้ากดปุ่มส่งตำแหน่งไม่ได้ ลองเปิด GPS แล้วกดใหม่ หรือให้คนที่อยู่ด้วยช่วยส่งหมุดแทนก็ได้ค่ะ ถ้าส่งไม่ได้จริง ๆ พิมพ์บอกได้เลยนะคะ
- **user:** มีผู้สูงอายุเพิ่มอีก 1 คน · level M1/medium · 0.01 s · 0 calls
  - **bot:** FLOOD CARE / ยืนยันจำนวนคน / ช่วยตรวจจำนวนและกลุ่มผู้ประสบภัย / ข้อความ “มีผู้สูงอายุเพิ่มอีก 1 คน” เหมือนที่แจ้งไว้ก่อนหน้าค่ะ เป็นคนเดิมที่แจ้งไปแล้ว หรือมีเพิ่มอีกคนคะ? ถ้ามีเพิ่ม จะบันทึกเป็นผู้สูงอายุ 2 คน, ผู้ใหญ่ 2 คน [buttons: ✓ อีกคน, คนเดิม, ✓ อีกคน, คนเดิม]
  - totals: [3, 3]

### 09 multi-person
- **user:** [button] ยินยอม · 0.01 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** น้ำท่วมบ้าน มีผู้ใหญ่ 2 คน เด็ก 1 คน ตาติดเตียง 1 คน ขอเรืออพยพ · level M2/medium · 2.09 s · 1 calls
  - **bot:** ทางออกไปจุดปลอดภัยมีอันตรายไหมคะ เช่น กระแสน้ำแรง หรือไฟฟ้ารั่ว?
  - people: {'children': 1, 'elderly': None, 'disabled': None, 'pregnant_women': None, 'other': 2}

### 10 seizure
- **user:** [button] ยินยอม · 0.03 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** ลูกกำลังชัก น้ำท่วมบ้าน · level C1/critical · 2.13 s · 1 calls
  - **bot:** FLOOD CARE / แชร์จุดที่ต้องการความช่วยเหลือ / กดปุ่มแชร์ตำแหน่งใต้ข้อความนี้ / เป็นเหตุฉุกเฉิน โทรขอความช่วยเหลือได้ทันทีค่ะ /  / 🚑 1669 — เจ็บป่วยหรือบาดเจ็บฉุกเฉิน / 🆘 1784 — แจ้งเหตุภัยพิบัติและขอความช่วยเหลือ /  / เมื่อเห็นคนชักเกร็งกระตุก ให้ขอคนช่วยและโทร 1669 โดยเฉพาะหากไม่ทราบประวัติการชัก ประคองให้นอนในที่ปลอดภัย ตะแคงเมื่อทำได้อย่างปลอดภัย เพื่อช่วยลดการสำลัก จับเวลาการชัก ห้ามยัดช้อน นิ้ว หรือสิ่งของเข้าปาก หากชักต่อเนื่องถึง 5 นาที ชักซ้ำโดยยังไม่ฟื้น หรือหายใจผิดปกติ เป็นเหตุฉุกเฉิน อย่ารอให้หยุดชักก่อนขอความช่วยเหลือ /  / ช่วยแชร์หมุดจุดเกิดเหตุผ่านปุ่มด้านล่างได้ไหมคะ? หากแจ้งแทนคนอื่น ให้ส่งหมุดที่เขาอยู่ตอนนี้นะคะ

### 11 'ชักจะ' false alarm
- **user:** [button] ยินยอม · 0.01 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** น้ำเริ่มชักจะขึ้นเร็ว อยู่บ้านกัน 3 คน ขอถุงยังชีพ · level P1/medium · 2.04 s · 1 calls
  - **bot:** FLOOD CARE / ค่อย ๆ ไปทีละขั้น / เลือกตัวเลือกด้านล่าง หรือพิมพ์ตอบได้เลย / ตอนนี้อยากให้ช่วยเรื่องอะไรมากที่สุดคะ? ถ้ายังไม่แน่ใจ บอกได้เลยนะคะ [buttons: อาหารและน้ำดื่ม, เรือช่วยอพยพ, ปรึกษาเบื้องต้น, ยังไม่แน่ใจ, อาหารและน้ำดื่ม, เรือช่วยอพยพ, ปรึกษาเบื้องต้น, ยังไม่แน่ใจ]

### 12 old pin button
- **user:** [button] ยินยอม · 0.01 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** น้ำท่วมบ้าน ติดอยู่ในบ้าน ขอเรือ · level M2/medium · 1.98 s · 1 calls
  - **bot:** ทางออกไปจุดปลอดภัยมีอันตรายไหมคะ เช่น กระแสน้ำแรง หรือไฟฟ้ารั่ว?
- **user:** [pin] (14.1001, 100.6001) · level M2/medium · 0.01 s · 0 calls
  - **bot:** ขอบคุณค่ะ ได้รับหมุดจุดเกิดเหตุแล้วค่ะ /  / ตอนนี้ยังหนีไปที่สูงหรือจุดปลอดภัยได้ไหมคะ?
- **user:** [pin] (14.2002, 100.7002) · level M2/medium · 0.01 s · 0 calls
  - **bot:** FLOOD CARE / ค่อย ๆ ไปทีละขั้น / เลือกตัวเลือกด้านล่าง หรือพิมพ์ตอบได้เลย / ได้รับหมุดใหม่แล้วค่ะ เป็นการเปลี่ยนจุดของเคสเดิม หรือแจ้งเหตุใหม่คะ? [buttons: เปลี่ยนจุดเคสเดิม, แจ้งเหตุใหม่, เปลี่ยนจุดเคสเดิม, แจ้งเหตุใหม่]
- **user:** [pin] (14.3003, 100.8003) · level M2/medium · 0.01 s · 0 calls
  - **bot:** FLOOD CARE / ค่อย ๆ ไปทีละขั้น / เลือกตัวเลือกด้านล่าง หรือพิมพ์ตอบได้เลย / ได้รับหมุดใหม่แล้วค่ะ เป็นการเปลี่ยนจุดของเคสเดิม หรือแจ้งเหตุใหม่คะ? [buttons: เปลี่ยนจุดเคสเดิม, แจ้งเหตุใหม่, เปลี่ยนจุดเคสเดิม, แจ้งเหตุใหม่]
- **user:** [button] เปลี่ยนจุดเคสเดิม (under the second pin) · level M2/medium · 0.01 s · 0 calls
  - **bot:** อัปเดตหมุดจุดเกิดเหตุของ INC-000011 แล้วค่ะ /  / หากอาการแย่ลงหรือมีอันตรายต่อชีวิต โทรขอความช่วยเหลือได้ทันทีค่ะ /  / 🚑 1669 — เจ็บป่วยหรือบาดเจ็บฉุกเฉิน / 🆘 1784 — แจ้งเหตุภัยพิบัติและขอความช่วยเหลือ /  / ตอนนี้มีคนต้องการความช่วยเหลือทั้งหมดกี่คนคะ? ถ้ามีเด็ก ผู้สูงอายุ ผู้พิการ หรือหญิงตั้งครรภ์ ช่วยบอกจำนวนแต่ละกลุ่มด้วยนะคะ
  - stored_pin: [14.2002, 100.7002]

### 13 'ฝนตกต่อ' as name
- **user:** [button] ยินยอม · 0.01 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** น้ำท่วมบ้าน ทุกคนอยู่ชั้นสอง ต้องการอาหาร · level M1/medium · 1.94 s · 1 calls
  - **bot:** หากอาการแย่ลงหรือมีอันตรายต่อชีวิต โทรขอความช่วยเหลือได้ทันทีค่ะ /  / 🚑 1669 — เจ็บป่วยหรือบาดเจ็บฉุกเฉิน / 🆘 1784 — แจ้งเหตุภัยพิบัติและขอความช่วยเหลือ /  / ตอนนี้มีคนต้องการความช่วยเหลือทั้งหมดกี่คนคะ? ถ้ามีเด็ก ผู้สูงอายุ ผู้พิการ หรือหญิงตั้งครรภ์ ช่วยบอกจำนวนแต่ละกลุ่มด้วยนะคะ
- **user:** ผู้ใหญ่ 2 คน · level M1/medium · 0.01 s · 0 calls
  - **bot:** FLOOD CARE / แชร์จุดที่ต้องการความช่วยเหลือ / กดปุ่มแชร์ตำแหน่งใต้ข้อความนี้ / ช่วยแชร์หมุดจุดเกิดเหตุผ่านปุ่มด้านล่างได้ไหมคะ? หากแจ้งแทนคนอื่น ให้ส่งหมุดที่เขาอยู่ตอนนี้นะคะ
- **user:** [pin] (14.3, 100.5) · level M1/medium · 0.01 s · 0 calls
  - **bot:** ขอบคุณค่ะ ได้รับหมุดจุดเกิดเหตุแล้วค่ะ /  / ขอชื่อจริงของผู้แจ้งไว้สำหรับติดต่อกลับหน่อยนะคะ
- **user:** ไม่สะดวกบอกชื่อ · level M1/medium · 0.01 s · 0 calls
  - **bot:** รับทราบค่ะ ไม่เป็นไรนะคะ แต่เจ้าหน้าที่ยังต้องใช้ชื่อเพื่อส่งต่อเคสค่ะ ถ้าสะดวก ลองถามคนใกล้ตัวหรือญาติช่วยดูได้ แล้วส่งมาได้ตลอดค่ะ /  / ขอเบอร์โทรที่สะดวกให้ติดต่อกลับหน่อยนะคะ
- **user:** ฝนตกต่อ · level M1/medium · 20.03 s · 0 calls
  - **bot:** ขออภัยค่ะ ตอนนี้ระบบอ่านข้อความไม่ได้ชั่วคราว ระบบเก็บข้อความนี้ไว้แล้ว และจะประมวลผลให้อัตโนมัติเมื่อกลับมาใช้งานได้ ไม่ต้องส่งซ้ำนะคะ หากมีคนหมดสติ บาดเจ็บรุนแรง ติดอยู่ หรือมีอันตรายต่อชีวิต โปรดติดต่อช่องทางฉุกเฉินด้านล่างทันทีค่ะ /  / • สายด่วน 1669 แจ้งเหตุเจ็บป่วยฉุกเฉิน (สพฉ.) — 1669 /  / • สายด่วน 1784 กรมป้องกันและบรรเทาสาธารณภัย (ปภ.) — 1784

### 14 relative's phone
- **user:** [button] ยินยอม · 0.01 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** น้ำท่วมบ้าน ติดอยู่ในบ้าน ขอเรือ · level M2/medium · 0.02 s · 1 calls
  - **bot:** ทางออกไปจุดปลอดภัยมีอันตรายไหมคะ เช่น กระแสน้ำแรง หรือไฟฟ้ารั่ว?
- **user:** เบอร์ลูก 0812345678 · level M2/medium · 1.94 s · 1 calls
  - **bot:** รับทราบค่ะ แต่เจ้าหน้าที่ต้องใช้เบอร์ที่ติดต่อผู้แจ้งได้โดยตรง เบอร์ของญาติหรือคนอื่นนับแทนไม่ได้นะคะ /  / ตอนนี้ยังหนีไปที่สูงหรือจุดปลอดภัยได้ไหมคะ?

### 15 Gemini outage + push retry
- **user:** [button] ยินยอม · 0.02 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** แม่หมดสติ น้ำท่วมบ้าน · 0.01 s · 0 calls
  - **bot:** ขออภัยค่ะ ตอนนี้ระบบอ่านข้อความไม่ได้ชั่วคราว ระบบเก็บข้อความนี้ไว้แล้ว และจะประมวลผลให้อัตโนมัติเมื่อกลับมาใช้งานได้ ไม่ต้องส่งซ้ำนะคะ หากมีคนหมดสติ บาดเจ็บรุนแรง ติดอยู่ หรือมีอันตรายต่อชีวิต โปรดติดต่อช่องทางฉุกเฉินด้านล่างทันทีค่ะ /  / • สายด่วน 1669 แจ้งเหตุเจ็บป่วยฉุกเฉิน (สพฉ.) — 1669 /  / • สายด่วน 1784 กรมป้องกันและบรรเทาสาธารณภัย (ปภ.) — 1784
- **user:** [background] drain + retry · level C1
  - **bot:** FLOOD CARE / แชร์จุดที่ต้องการความช่วยเหลือ / กดปุ่มแชร์ตำแหน่งใต้ข้อความนี้ / ระบบกลับมาใช้งานได้แล้ว และอ่านข้อความที่ส่งไว้ก่อนหน้าแล้วค่ะ /  / เป็นเหตุฉุกเฉิน โทรขอความช่วยเหลือได้ทันทีค่ะ /  / 🚑 1669 — เจ็บป่วยหรือบาดเจ็บฉุกเฉิน / 🆘 1784 — แจ้งเหตุภัยพิบัติและขอความช่วยเหลือ /  / เรื่องนี้ยังให้คำแนะนำอย่างมั่นใจไม่ได้ค่ะ /  / ช่วยแชร์หมุดจุดเกิดเหตุผ่านปุ่มด้านล่างได้ไหมคะ? หากแจ้งแทนคนอื่น ให้ส่งหมุดที่เขาอยู่ตอนนี้นะคะ / ระบบกลับมาใช้งานได้แล้ว และอ่านข้อความที่ส่งไว้ก่อนหน้าแล้วค่ะ /  / เจ้าหน้าที่ยังต้องใช้ชื่อเพื่อส่งต่อเคสค่ะ ขอชื่อจริงของผู้แจ้งไว้สำหรับติดต่อกลับหน่อยนะคะ

### 15 Gemini outage + push retry (re-run alone)
- **user:** [button] ยินยอม · 0.04 s · 0 calls
  - **bot:** ขอบคุณค่ะ พร้อมรับฟัง ตอนนี้เกิดอะไรขึ้นบ้าง เล่าได้ตามสะดวกเลยนะคะ
- **user:** แม่หมดสติ น้ำท่วมบ้าน · 0.01 s · 0 calls
  - **bot:** ขออภัยค่ะ ตอนนี้ระบบอ่านข้อความไม่ได้ชั่วคราว ระบบเก็บข้อความนี้ไว้แล้ว และจะประมวลผลให้อัตโนมัติเมื่อกลับมาใช้งานได้ ไม่ต้องส่งซ้ำนะคะ หากมีคนหมดสติ บาดเจ็บรุนแรง ติดอยู่ หรือมีอันตรายต่อชีวิต โปรดติดต่อช่องทางฉุกเฉินด้านล่างทันทีค่ะ /  / • สายด่วน 1669 แจ้งเหตุเจ็บป่วยฉุกเฉิน (สพฉ.) — 1669 /  / • สายด่วน 1784 กรมป้องกันและบรรเทาสาธารณภัย (ปภ.) — 1784
- **user:** [background] drain + retry · level C1
  - **bot:** FLOOD CARE / แชร์จุดที่ต้องการความช่วยเหลือ / กดปุ่มแชร์ตำแหน่งใต้ข้อความนี้ / ระบบกลับมาใช้งานได้แล้ว และอ่านข้อความที่ส่งไว้ก่อนหน้าแล้วค่ะ /  / เป็นเหตุฉุกเฉิน โทรขอความช่วยเหลือได้ทันทีค่ะ /  / 🚑 1669 — เจ็บป่วยหรือบาดเจ็บฉุกเฉิน / 🆘 1784 — แจ้งเหตุภัยพิบัติและขอความช่วยเหลือ /  / โปรดตรวจสอบว่าบริเวณนั้นปลอดภัยจากไฟรั่วและน้ำไหลแรงก่อนเข้าช่วยเหลือค่ะ หากคุณแม่หมดสติและไม่หายใจ ให้โทร 1669 ทันทีเพื่อขอความช่วยเหลือและประเมินอาการค่ะ /  / ช่วยแชร์หมุดจุดเกิดเหตุผ่านปุ่มด้านล่างได้ไหมคะ? หากแจ้งแทนคนอื่น ให้ส่งหมุดที่เขาอยู่ตอนนี้นะคะ

## Re-check after Ruleset 1.2.7 (a583725)

The owner approved 1.2.7 with conditions (fallback judged by context, problem separate from request, re-evaluation from all facts, audit evidence, regression tests, changelog). Conversations 06 and 09 were run again with real Gemini, with the checks changed to the owner's rules:

- **06 food to boat: PASS.** "เปลี่ยนจากขออาหารเป็นขอเรือค่ะ" keeps the food shortage (M1) and records the boat request. Gemini quoted the switch message itself as the food evidence, so the reason now reads "ขาดสิ่งจำเป็น: เปลี่ยนจากขออาหารเป็นขอเรือค่ะ".
- **09 multi-person: PASS on the second try.** H2 from the rule ("ตาติดเตียง 1 คน"), a `risk_fact_rule_fallback` event with the user's words, and the bot asks for the counts instead of recording 3. On the first try Gemini answered in 2 s but the answer could not be used; the bot treated it as an outage (held the message, gave 1669/1784), as designed.
- Cost of the re-check: 4 calls, about 0.005 USD. **Total for the whole run: about 39 calls and 0.039 USD** of the approved 60 calls and 0.10 USD.

## Full re-run after the 02:00-02:30 fixes (owner 02:36 "เอาเลย")

All 15 conversations were run again with real Gemini on commit 5d4cdac (after the zero-count parse fix, the HTML-chat fixes and migration 0005). Raw results: `reports/live-webhook-e2e-2026-12-06-full.json`.

- **15/15 pass**, including 09 multi-person (no parse failure; H2, counts confirmed) and 15 (outage held and replayed, push retried).
- 27 calls, about 0.028 USD; webhook median 1.76 s, max 3.64 s.
- Total real-Gemini use by this thread: about 67 calls and 0.07 USD (60 approved at 18:17, about 30 more at 02:36).
