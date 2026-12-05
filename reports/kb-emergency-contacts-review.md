# KB 1669 / 1784 for approval (2026-12-05)

**Status: awaiting the owner's approval.** Both documents are `mock_unreviewed`, and Claude does not change that status.

Production refuses to start until both are approved: `status=approved`, plus `reviewed_by` and `reviewed_at` filled in.

## What the user sees

When a case is critical, at consent decline, or during a Gemini outage, the bot shows one line per number: `• {title} — {number}`. The full text below is used only as advice content (RAG).

| Number | Line shown to the user |
|---|---|
| 1669 | • การโทรแจ้งเหตุเจ็บป่วยฉุกเฉิน 1669 และข้อมูลที่ต้องเตรียม — 1669 |
| 1784 | • การแจ้งเหตุน้ำท่วมและขอความช่วยเหลือผ่านสายด่วนนิรภัย 1784 — 1784 |

## 1669: `emergency_1669_how_to_call`

| Field | Value |
|---|---|
| category | emergency |
| hotline | 1669 |
| status | mock_unreviewed |
| source_org | สถาบันการแพทย์ฉุกเฉินแห่งชาติ (สพฉ.) |
| url | https://www.niems.go.th/ (was a Bangkok Hospital Hua Hin page) |
| source checked | 2026-12-05 |

**title:** การโทรแจ้งเหตุเจ็บป่วยฉุกเฉิน 1669 และข้อมูลที่ต้องเตรียม

**text:**

สายด่วน 1669 ของสถาบันการแพทย์ฉุกเฉินแห่งชาติ (สพฉ.) รับแจ้งเหตุเจ็บป่วยฉุกเฉินตลอด 24 ชั่วโมง เมื่อโทร เจ้าหน้าที่จะซักถามอาการเพื่อประเมินระดับความเร่งด่วนก่อนส่งทีมกู้ชีพ ขั้นตอน 9 ข้อควรรู้ก่อนโทร 1669: 1) ตั้งสติ แล้วโทร 1669 2) บอกว่าเกิดเหตุอะไร มีผู้ป่วยหรือผู้บาดเจ็บลักษณะใด 3) บอกสถานที่เกิดเหตุ เส้นทาง และจุดสังเกตให้ชัดเจน (ช่วงน้ำท่วมให้บอกด้วยว่ารถเข้าถึงได้หรือไม่ ระดับน้ำประมาณเท่าใด) 4) บอกเพศ ช่วงอายุ อาการ และจำนวนผู้ป่วย 5) บอกระดับความรู้สึกตัว เช่น รู้ตัวดี ซึม หรือหมดสติ 6) บอกความเสี่ยงที่อาจเกิดซ้ำ เช่น ไฟฟ้ารั่ว น้ำเชี่ยว 7) บอกชื่อผู้แจ้งและเบอร์โทรที่ติดต่อกลับได้ 8) ช่วยเหลือเบื้องต้นตามคำแนะนำของเจ้าหน้าที่ 9) รอทีมกู้ชีพมารับเพื่อนำส่งโรงพยาบาล และเปิดโทรศัพท์รอการติดต่อกลับ บอทไม่สามารถโทรแจ้งแทนหรือรับรองเวลาที่ทีมกู้ชีพจะไปถึงได้

**review_notes (written when the content was researched):**

9 ข้ออ่านจากหน้าเว็บ รพ.กรุงเทพหัวหิน ซึ่งตรงกับข่าว สพฉ. บนเว็บกรมประชาสัมพันธ์ (https://www.prd.go.th/th/content/category/detail/id/35/iid/244285 เปิดไม่ได้ขณะค้นคว้า เห็นเฉพาะข้อความในผลค้นหา) ข้อความในวงเล็บข้อ 3 และตัวอย่างในข้อ 5-6 เป็นการเรียบเรียงเพิ่ม ต้องให้ สพฉ. ยืนยันและแทน URL ด้วยต้นฉบับ สพฉ. ตรวจซ้ำแล้ว: หน้าเว็บมี 9 ข้อครบ แต่ไม่ได้อ้าง สพฉ. และไม่ระบุว่าฟรีหรือ 24 ชั่วโมง จึงตัดคำว่าฟรีออก ส่วน 24 ชั่วโมงอ้างจากข่าว ปภ. ปี 2564 (https://www.bangkokbiznews.com/lifestyle/962382) ประโยคว่าเจ้าหน้าที่ซักถามอาการเพื่อประเมินความเร่งด่วนมาจากข่าว สพฉ. ในผลค้นหา

## 1784: `emergency_1784_flood_report`

| Field | Value |
|---|---|
| category | emergency |
| hotline | 1784;1669 |
| status | mock_unreviewed |
| source_org | กรมป้องกันและบรรเทาสาธารณภัย (ปภ.) |
| url | https://www.disaster.go.th/contact/central (was a Post Today article) |
| source checked | 2026-12-05 |

**title:** การแจ้งเหตุน้ำท่วมและขอความช่วยเหลือผ่านสายด่วนนิรภัย 1784

**text:**

สายด่วนนิรภัย 1784 ของกรมป้องกันและบรรเทาสาธารณภัย (ปภ.) รับแจ้งเหตุสาธารณภัยและคำขอความช่วยเหลือตลอด 24 ชั่วโมง ใช้เมื่อ: บ้านถูกน้ำท่วมและต้องการความช่วยเหลือ ต้องการอพยพแต่ออกเองไม่ได้ มีผู้ติดค้าง หรือพบเหตุอันตรายจากน้ำท่วม น้ำป่าไหลหลาก และดินถล่ม ข้อมูลที่ควรเตรียมก่อนโทร: 1) เกิดเหตุอะไร ระดับน้ำประมาณเท่าใด 2) ที่อยู่ให้ละเอียด: บ้านเลขที่ หมู่ ซอย ตำบล อำเภอ จังหวัด และจุดสังเกตใกล้เคียง หรือพิกัดจากแผนที่ในโทรศัพท์ 3) จำนวนคน และมีเด็ก ผู้สูงอายุ ผู้ป่วยติดเตียง ผู้พิการ หรือหญิงตั้งครรภ์กี่คน 4) ความช่วยเหลือที่ต้องการ เช่น เรือ อพยพ อาหาร น้ำดื่ม ยา 5) ชื่อผู้แจ้งและเบอร์โทรที่ติดต่อกลับได้ พูดให้สั้น ชัด และเปิดเสียงโทรศัพท์รอการติดต่อกลับ ถ้าสายไม่ว่าง ให้ลองโทรซ้ำ แจ้งผ่านไลน์ @1784DDPM หรือติดต่อ อบต./เทศบาล กำนัน ผู้ใหญ่บ้าน สำนักงาน ปภ. จังหวัด ควบคู่กัน หากมีผู้บาดเจ็บหรือป่วยฉุกเฉินให้โทร 1669

**review_notes (written when the content was researched):**

ปภ. ระบุช่องทาง 1784 ตลอด 24 ชั่วโมง แต่แหล่งที่อ่านไม่มีรายการข้อมูลที่ต้องแจ้งทางโทรศัพท์โดยละเอียด รายการ 1-5 เรียบเรียงจากขั้นตอนแจ้งผ่านไลน์ของ ปภ. (รายละเอียดเหตุ ภาพ ตำแหน่ง) และหลักการแจ้งเหตุของ สพฉ. ต้องให้ ปภ. ยืนยัน บอทต้องไม่รับรองว่าเจ้าหน้าที่จะไปถึงเมื่อใด URL เป็นสื่อที่รายงานคำแนะนำของหน่วยงาน (เปิดหน้าเว็บหน่วยงานโดยตรงไม่ได้ขณะค้นคว้า) ควรยืนยันกับต้นฉบับของหน่วยงานและแทน URL ก่อนใช้งานจริง

## Official source check (2026-12-05, as the owner asked)

Both URLs now point to the agency's own website. The status stays `mock_unreviewed`.

| Claim in the KB text | 1669 on niems.go.th | 1784 on disaster.go.th |
|---|---|---|
| The number belongs to the agency | **Yes.** Home page header: "เจ็บป่วยฉุกเฉิน โทร.1669" | **Yes.** Page heading "1784 : กรมป้องกันและบรรเทาสาธารณภัย"; [dpmreporter hotline page](https://dpmreporter.disaster.go.th/portal/contact-us/hotline) lists 1784 as สายด่วน |
| 24 hours | Not stated on the page that loaded | **Yes.** "แจ้งเหตุได้ 24 ชม." |
| Free | Not stated | Not stated (the KB text does not claim it) |
| LINE ID | Not part of the 1669 text | @1784DDPM is **not** on these pages |
| Steps to follow when calling | Not stated | Not stated |

What could not be checked:

- Six สพฉ. news and sub-site pages returned 404, and the non-www site timed out. Only the home page loaded.
- So "24 hours", "free", and the 9 steps in the 1669 text, and the LINE ID and steps 1–5 in the 1784 text, still rest on secondary sources. The approver should confirm them with each agency, or remove them.

These notes were also added to `review_notes` on both rows.

## Claude's earlier check for the approver (2026-12-05 web search)

Numbers and owning agencies:

- **1669** belongs to สพฉ. and is free, 24 hours ([Bangkok Biznews](https://www.bangkokbiznews.com/social/705489)).
- On 2023-01-01, 1669 failed in some provinces, and สพฉ. advised 191 or 02-872-1669 instead ([Prachachat](https://www.prachachat.net/hilight-prachachat/news-1165137)). Check whether that backup still applies.
- **1784** is ปภ.'s 24-hour line, with LINE @1784DDPM ([PRD](https://www.prd.go.th/th/content/category/detail/id/35/iid/330400)).
- ปภ. added 30 more lines on 2025-11-27 ([Thai PBS](https://www.thaipbs.or.th/news/content/358908)).

Concerns with the sources:

- ~~Both sources are secondary.~~ Replaced with the agencies' own websites (see above); some details are still only in secondary sources.
- **Some steps are rewritten.** The 1669 doc rewrites part of the 9 steps (items 3, 5 and 6). The 1784 doc assembles steps 1–5 from LINE reporting guidance. The agency should confirm both.
- **Water level appears only as advice.** Both texts tell the caller to tell the hotline the water level. The bot never asks this itself (owner's rule). Remove the line if it should not appear at all.

## To approve (done by the owner or a designated reviewer, not by Claude)

In `dspy-agent/app/knowledge_th.csv`, set these on both rows:

- `status=approved`
- `reviewed_by=<name>`
- `reviewed_at=<YYYY-MM-DD>`
- preferably an official `url`

`missing_emergency_contacts()` then returns `[]`, and production can start.
