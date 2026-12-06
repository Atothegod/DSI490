# สถานะรายการปัญหาเฟส 1 เทียบกับโค้ดปัจจุบัน

ตรวจเมื่อ 6 ธ.ค. 2569 บน branch `deploy-readiness` ที่ HEAD `dca49c2` · รายการต้นทาง: `reports/phase1-audit-2026-12-05.md` (26 ข้อ)
ตรวจโดยอ่านโค้ด รันสคริปต์ตรวจพฤติกรรมจริง (ไม่เรียก Gemini หรือ LINE ไม่แตะ Postgres ที่ใช้งานจริง) และไม่ได้แก้โค้ด

## วิธีตรวจและข้อจำกัดของหลักฐานเรื่องเทสต์

- เทสต์ใน HEAD ตอนนี้: 13 ไฟล์ใน `dspy-agent/tests/` (143 ฟังก์ชันเทสต์ รวม golden regression) รันได้ **656 ผ่าน / 2 ข้าม / 0 ไม่ผ่าน**
- เจ้าของลบชุดเทสต์เดิมใน `63acfff` (รวม `requirements.lock` และ `docker-compose.dev.yml`) ชุดเดิมยังอยู่ที่ commit `e27a3c0` เทสต์ที่ "ไม่อยู่ใน HEAD" ในตารางจึงนับเป็น **ไม่มีเทสต์ใน repo**
  แต่เพื่อให้เห็นว่าโค้ดยังทำงานตามนั้นไหม ผมแตกชุดเดิมไปไว้ในโฟลเดอร์ชั่วคราวนอก repo แล้วรันกับ `app/` ของ HEAD ผลคือ **443 ผ่าน / 27 ไม่ผ่าน / 17 ข้าม (Postgres)** และอีก 4 ไฟล์ import ไม่ได้
  (`test_cannot_walk_ruleset_124`, `test_needs_met_ruleset_125`, `test_ruleset_120` เรียก `merge_facts` ที่ถูกลบไปแล้ว `test_outage_replay` เรียก `MAX_REPLAY_ATTEMPTS` ซึ่งย้ายไป `app/agent/_common.py:142`)
- 27 ตัวที่ไม่ผ่าน ผมไล่เฉพาะที่เกี่ยวกับ 26 ข้อ: ล้มเพราะข้อความ template เปลี่ยน (`test_first_message_emergency_gets_approved_numbers_before_consent`, `test_agent_timeout_gives_line_user_an_error_response`),
  เพราะเจ้าของลบไฟล์ที่เทสต์ต้องใช้ (`requirements.lock`, `docker-compose.dev.yml`), เพราะ KB เป็น approved แล้ว (`test_production_refuses_the_shipped_mock_kb`) และเพราะเวอร์ชันกฎเป็น 1.2.8 (`test_ruleset_127`)
  ส่วนที่เหลือ (ชื่อ, จำนวนคน, `test_assessment_flow` 2 ตัว) ผมเห็นว่าเกิดจาก flow ที่เจ้าของสั่งเปลี่ยนใน `78c4b23` และ `5bdc325` แต่ **ยังไม่ได้ไล่ทีละตัว**จึงยังไม่ยืนยันว่าไม่มีบั๊กปนอยู่
- **ไม่ได้รันเทสต์ Postgres และ Docker รอบนี้** การยืนยันบน Postgres ครั้งล่าสุด (Phase 3, 30/30) ทำก่อน `5bdc325`, `53eeca4` และ `dca49c2`

## ตารางสถานะ

สถานะ: **แก้แล้ว** / **แก้แล้ว ไม่มีเทส** (ไม่มีเทสต์ใน HEAD คุมข้อนั้น) / **แก้บางส่วน** / **ยังไม่แก้** / **ไม่เกี่ยวแล้ว**

| # | ระดับเดิม | ปัญหา | สถานะ | หลักฐาน | เทสต์ที่คุม |
| --- | --- | --- | --- | --- | --- |
| 1 | Blocker | "ไม่รู้สึกตัว" และคำตื่นตระหนกทำให้ life_threat ถูกทิ้ง | **แก้แล้ว** (เทสต์ครึ่งเดียว) | `48456f1` (ตรวจเป็นประโยค), `5bdc325` (ruleset 1.2.8); `priority.py:31` (`ไม่รู้(?!สึก…)`), `priority.py:128-172` (ตัดสินตามประโยครอบ anchor) ตรวจจริง: quote "แม่ไม่รู้สึกตัว" และ "ลูกหายใจไม่ออก ไม่รู้จะทำยังไง" ได้ life_threat=true | HEAD: `test_risk_not_swallowed.py::test_stated_danger_is_critical_in_every_state` คุม "ไม่รู้จะทำยังไง" แต่ **ไม่มีเทสต์ใน HEAD คุม "ไม่รู้สึกตัว"** (เดิม `test_unconscious_report_is_critical_and_asks_for_location` ที่ `e27a3c0` ผ่านเมื่อรันนอก repo) |
| 2 | Blocker | KB approved 0 ฉบับ เบอร์ฉุกเฉินไม่ออก | **แก้บางส่วน** | โค้ด: `0933dfe`; `knowledge.py:174-190`, `main.py:258-259`, `main.py:273-276` (production ไม่ start ถ้าไม่มี 1669/1784 ที่ approved หรือเปิด `KB_ALLOW_UNREVIEWED`) เนื้อหา: `ccbc332` ตั้ง 110/110 เป็น approved โดย `reviewed_by=UNREVIEWED` (เจ้าของสั่งเพื่อทดลอง) ยังไม่มีคนตรวจจริง ดูข้อ 27 | ไม่มีเทสต์ใน HEAD (เดิม `test_emergency_contacts_config.py` ผ่าน 6 จาก 7 เมื่อรันนอก repo ตัวที่ล้มคือ `test_production_refuses_the_shipped_mock_kb` เพราะ KB เป็น approved แล้ว) |
| 3 | Blocker | Gemini ล่มแล้วไม่มีช่องทางฉุกเฉิน | **แก้แล้ว** | `10afb58`, `f869959`; `replay.py:19-40` (ตอบเบอร์จาก KB และเก็บข้อความไว้ประเมินทีหลัง), `main.py:487-499` (error ทั่วไปก็ตอบเบอร์), `text.py:272` ตรวจจริง: extractor ล่ม → ตอบ 1669 และ 1784 | HEAD: golden `seizure_and_model_down` (ช่วง model down) เดิม `test_emergency_fallback.py` ผ่านนอก repo แต่ `test_outage_replay.py` import ไม่ได้ (ยังไม่ได้ยืนยันการ replay และ retry) |
| 4 | Blocker | Webhook ประมวลผลใน request ใต้ lock เดียว | **แก้แล้ว ไม่มีเทส** | `2cf2aed`; `main.py:86-129` (คิวต่อผู้ใช้บน worker pool), `main.py:547-569` (เก็บลง `webhook_inbox` แล้วตอบ 200 ทันที), `main.py:514-535` (กู้ event ค้าง) | ไม่มีใน HEAD (เดิม `test_async_webhook.py` 10 ตัว ผ่านนอก repo) |
| 5 | Blocker | DB connection เดียว และ `/health` ไม่เช็ก DB | **แก้แล้ว ไม่มีเทส** | `d333828`, `00ce972`; `store.py:237-251` (pool, timeout), `main.py:337-343` (`/health` เช็ก DB ตอบ 503 ถ้าล้ม), `requirements.txt` มี `psycopg-pool` | ไม่มีใน HEAD (เดิม `test_db_resilience.py` ฝั่ง SQLite ผ่านนอก repo ฝั่ง Postgres ข้ามเพราะไม่มี DB) |
| 6 | High | ก่อน consent ไม่มีเบอร์ฉุกเฉิน | **แก้แล้ว ไม่มีเทส** | `636dfe6`; `core.py:86-89` ตรวจจริง: ข้อความแรก "แม่ไม่รู้สึกตัว ช่วยด้วย" ก่อน consent ได้ 1669/1784 ก่อนข้อความขอ consent | ไม่มีใน HEAD (เดิม `test_pre_consent_emergency.py` ล้มเมื่อรันนอก repo เพราะข้อความทักทายเปลี่ยน พฤติกรรมยังอยู่) |
| 7 | High | `/dev/database` และ `/docs` เปิดใน production | **แก้แล้ว ไม่มีเทส** | `8af480d`; `main.py:314` (ปิด docs/redoc/openapi), `main.py:317` (`require_development`), `main.py:444` | ไม่มีใน HEAD (เดิม `test_production_hardening.py` ผ่านนอก repo) |
| 8 | High | `APP_ENV` ไม่ fail-closed | **แก้แล้ว ไม่มีเทส** | `8af480d`; `main.py:164-166` (ไม่ใช่ `development` ถือเป็น production), `docker-compose.yml:12` | เหมือนข้อ 7 |
| 9 | High | รหัส Postgres hard-code และเปิดพอร์ต 5432 | **แก้แล้ว ไม่มีเทส** | `8af480d`; `docker-compose.yml:14,32` (บังคับ `POSTGRES_PASSWORD`), ไม่มี `ports` ที่ service `db` ส่วน compose แยก dev ถูกเจ้าของลบใน `63acfff` ใช้ `python -m app.dev_chat` แทน | เหมือนข้อ 7 |
| 10 | High | dependency ไม่ pin และพบ diskcache | **แก้บางส่วน** | pin: `requirements.txt:1-9`; ปิด disk cache: `main.py:176-178` (`8af480d`) แต่ `requirements.lock` พร้อม hash ถูกลบใน `63acfff` จึงไม่มี `--require-hashes` และไม่มี `pip-audit` ใน CI | ไม่มีใน HEAD (เดิม `test_dependencies_are_pinned` ล้มนอก repo เพราะไฟล์ lock ถูกลบ) |
| 11 | High | container รันเป็น root ไม่มี HEALTHCHECK | **แก้แล้ว ไม่มีเทส** | `8af480d`, `469ceaf`; `dockerfile:16` (`USER agent`), `dockerfile:18` (`HEALTHCHECK`) | ไม่มีใน HEAD |
| 12 | High | ไม่มีระบบ migration และ GRANT ทำมือ | **แก้แล้ว ไม่มีเทส** | `fa4582a`; `store.py:95-100` (migration 0001-0005), `store.py:255-310` (รันทุกครั้งที่ start มี advisory lock และ GRANT ให้ role ที่มีอยู่), `migrations/pipeline_roles.sql` (DBA สร้าง role) ใช้ระบบ migration ของตัวเองไม่ใช่ Alembic | ไม่มีใน HEAD (เดิม `test_migrations.py` ฝั่ง SQLite ผ่านนอก repo ฝั่ง Postgres ข้าม) |
| 13 | High | ไม่มี retention หรือ anonymize (PDPA) | **ยังไม่แก้** (รอคน) | ไม่มี job ลบหรือ anonymize ในโค้ด (`DELETE` มีแค่ `store.py:140` ลบคิว push) ข้อเสนอ `reports/high-13-14-proposals.md` (`6091849`) เจ้าของพักไว้จนกว่าจะมีผู้ควบคุมข้อมูล; `README.md` หัวข้อ "ยังค้างก่อนเปิดให้ประชาชนใช้"; `case_raw_messages` เก็บข้อความก่อน filter ดู `docs/known-issues.md` ข้อ 2 | ไม่มี |
| 14 | High | เคส critical ที่ยังไม่ยืนยันหลังบ้านมองไม่เห็น | **ไม่เกี่ยวแล้ว (เจ้าของตัดสินใจไม่ทำ)** แต่ความเสี่ยงยังอยู่ | `e27a3c0`: เจ้าของเลือกทาง C "เก็บเหมือนเคสอื่น" ไม่ทำ v5 ยังคงต้องครบ ชื่อ เบอร์ หมุด และยืนยันก่อนเข้า Pipeline (`intake.py:272-284`) | ไม่มี |
| 15 | High | โค้ดที่ผ่านเทสไม่ได้ commit | **แก้แล้ว** | งานทั้งหมดอยู่ใน commit บน `deploy-readiness` (ล่าสุด `dca49c2`) `git status` ว่าง ยกเว้น scratchpad **ยังไม่ได้ push** ตามกติกา | ไม่เกี่ยว |
| 16 | Medium | confirm ไม่ atomic | **ยังไม่แก้** | `intake.py:282` (`add_version` มี transaction ของตัวเอง `store.py:474-485`) แล้ว `intake.py:284` (`add_event`) เป็นอีก transaction ถ้าล้มตรงกลางจะมี version แต่ไม่มี event | ไม่มี |
| 17 | Medium | view v4 ใช้ `COALESCE(priority_level,'medium')` | **ยังไม่แก้** | `store.py:73` ตอนนี้ `add_version` เขียน level เสมอ (`store.py:474-485`) และ P1 ยืนยันไม่ได้ (`intake.py:272-274`) จึงเสี่ยงเฉพาะแถวเก่าที่อาจมีในฐานข้อมูลจริง (ไม่ได้เช็ก เพราะห้ามแตะ) ห้ามแก้ v4 ต้องทำเป็น v5 | ไม่มี |
| 18 | Medium | reminder โหลดทุกเคสใต้ lock เดียว ไม่มี index | **แก้บางส่วน** | ที่แก้: ไม่มี lock เดียวทั้งระบบแล้ว ใช้ lock ต่อผู้ใช้ (`main.py:79`, reminder ถือ lock ผู้ใช้ `reminders.py:20-22`) ที่ยังค้าง: ไม่มี `CREATE INDEX` ใน `store.py` เลย, `due_reminders` ยังโหลดเคส active ทั้งหมดทุกนาที (`reminders.py:31`, `store.py:467-470`), `seq` ยังเป็น `MAX+1` (`store.py:387`) | HEAD: ไม่มี (เดิม `test_reminders_take_the_user_lock` ผ่านนอก repo) |
| 19 | Medium | ไม่มี structured log, request id, metric | **ยังไม่แก้** | `main.py:45` มีแค่ logger ชื่อ `agent1` (16 จุดที่ log ในโค้ดทั้งหมด) ไม่มี JSON log ไม่มี `/metrics` | ไม่มี |
| 20 | Medium | ไม่มี rate limit และไม่จำกัดขนาด body | **ยังไม่แก้** | `main.py:548` อ่าน `request.body()` ไม่จำกัดขนาด ไม่มี rate limit ต่อผู้ใช้ ข้อความไม่ถูกตัดก่อนส่ง Gemini | ไม่มี |
| 21 | Medium | privacy filter ไม่จับชื่อที่ไม่มีคำนำหน้า | **ยังไม่แก้** | `privacy.py:44-45` จับเฉพาะ "ชื่อ…", "นาย/นาง…", "นามสกุล…" ตรวจจริง: "สมชาย ใจดี น้ำท่วม" และ "สมชายยังติดอยู่" ผ่าน filter ไม่ถูกปิด จดไว้ใน `docs/known-issues.md` ข้อ 4 นโยบายส่งข้อมูลไป Gemini ต้องให้คนตัดสิน | ไม่มี |
| 22 | Medium | P1 เก็บเป็น level `medium` | **ยังไม่แก้** | `priority.py:458` (`"P": "medium"`) ตรวจจริง: `evaluate_priority` ของ facts ว่างได้ `P1` + `PriorityLevel.MEDIUM` ที่ช่วยได้: event `priority_evaluated` มี `rule_id` ด้วย (`risk.py:200-205`) | ไม่มี |
| 23 | Medium | ชุด regression offline ไม่มีเคสจริงหลายแบบ | **แก้แล้ว** | `5bdc325` เพิ่ม `tests/test_agent_regression.py` + `tests/golden/agent_transcripts.json` (14 ฉาก 181 turn) และเทสต์เฉพาะเรื่องอีก 12 ไฟล์ (รวม 143 ฟังก์ชันเทสต์) | `test_agent_regression.py::test_conversations_match_the_golden_record`, `test_risk_not_swallowed.py` ทั้งไฟล์ |
| 24 | Low | event หนึ่งใน batch ล้มแล้วที่เหลือไม่ถูกประมวลผล | **แก้แล้ว ไม่มีเทส** | แก้พร้อมข้อ 4: แต่ละ event เก็บลง inbox แล้วประมวลผลแยกกัน (`main.py:547-569`, `main.py:514-535`) | ไม่มีใน HEAD (เดิม `test_undeliverable_event_stops_after_max_attempts` ผ่านนอก repo) |
| 25 | Low | anchor `ชัก` จับ "ชักช้า" | **แก้บางส่วน** | `7e1d77e`: `active_seizure` ตัด "ชักช้า/ชักจะ/ชักธง" แล้ว (`priority.py:248-255`) แต่ anchor ของ `life_threat` ยังมี `ชัก` เปล่า (`priority.py:14`) ตรวจจริง: ถ้าโมเดลเสนอ life_threat พร้อม quote "ชักช้า" ระบบรับเป็น true การแก้ต้องเปลี่ยนกฎ จึงต้องได้อนุมัติและ bump `RULESET_VERSION` | ไม่มีใน HEAD (เดิม `test_other_uses_of_chak_are_not_a_seizure` คุมเฉพาะ `active_seizure`) |
| 26 | Low | เอกสารไม่ตรงหรือขาด | **แก้บางส่วน** | แก้แล้ว: `DEPLOY_LINE.md:19` ตรงกับโค้ด (`8af480d`), README มีรายการ "ยังค้าง" ที่ยังขาด: runbook, backup, rollback และ README ไม่พูดถึง `/dev/database` (`tests/README.md` ถูกลบพร้อมชุดเทสต์) | ไม่เกี่ยว |
| 27 | **High (ใหม่)** | KB ทั้ง 110 ฉบับเป็น approved โดยไม่มีผู้ตรวจ ทำให้ production gate ของข้อ 2 ผ่านโดยไม่มีการตรวจจริง | **ยังไม่แก้** (รอคน) | `ccbc332`, `knowledge_th.csv` (110/110 `approved`, `reviewed_by=UNREVIEWED`) บอตอ้างข้อมูล "เปิด 24 ชม. โทรฟรี ขั้นตอนโทร" ของ 1669/1784 กับผู้ประสบภัย เจ้าของรับทราบและจดไว้ใน README | ไม่มี |
| 28 | **High (ใหม่)** | ไม่มีเทสต์คุมโครงสร้างและ security ใน repo และไม่ได้ยืนยันบน Postgres/Docker หลังโค้ดเปลี่ยน | **ยังไม่แก้** (รอคนตัดสินใจ) | `63acfff` ลบชุดเทสต์ ตัว harness ของ Phase 3 และ live check ไปด้วย ที่เหลือคุมเฉพาะ flow ของ agent ข้อ 3-12 และ 24 จึง "ไม่มีเทส" ในตาราง งานที่แก้ตั้งแต่ `5bdc325` (28 ไฟล์), `53eeca4` (แยก `app/agent/`) และ `dca49c2` ยังไม่เคยรันบน Postgres หรือ Docker | ไม่มี |

## 1. Blocker หรือ High ที่ยังค้าง (เรียงตามที่ควรทำก่อน)

1. **#28 เทสต์โครงสร้างและการยืนยันบน Postgres/Docker** (งานโค้ดเล็ก ทำได้ทันทีถ้าเจ้าของอนุญาต) รัน Postgres ชั่วคราว DB `verification` กับ `app/` ของ HEAD เพื่อดูว่าข้อ 3-5, 12 ยังผ่านหลังการแยกไฟล์
   ต้องเลือกว่าจะเอาเทสต์โครงสร้างกลับมาไหม ผมไม่เอากลับเองเพราะเจ้าของลบตั้งใจ ทางที่ปลอดภัยคือรันชุดเดิมจากโฟลเดอร์ชั่วคราวเป็นเช็กก่อนปล่อย โดยไม่เพิ่มเข้า repo
2. **#2/#27 ตรวจ KB จริง** อย่างน้อยเอกสาร 1669 และ 1784 ก่อนเปิดให้ประชาชน (คนทำ)
3. **#13 PDPA** (คนตัดสินใจ) ผู้ควบคุมข้อมูล ระยะเวลาเก็บ ข้อความ notice แล้วจึงเขียน retention job และกรองข้อความดิบก่อนเก็บ (`known-issues` ข้อ 2-3)
4. **#10 lock พร้อม hash และ pip-audit** (S) ต้องถามว่าที่ลบ `requirements.lock` ใน `63acfff` ตั้งใจให้เลิกใช้เลยไหม
5. **#14 ความเสี่ยงที่เจ้าของรับไว้** เคส critical ที่ผู้ใช้ไม่กรอกครบจะไม่ถึงหลังบ้าน ควรยืนยันว่ารับความเสี่ยงนี้ตอนเปิดจริง

Medium ที่ควรทำก่อนเปิดจริง: #16 (confirm ไม่ atomic), #20 (rate limit และขนาด body), #21 (ชื่อลอยๆ หลุดไป Gemini)

## 2. สิ่งที่ต้องให้คนตัดสินใจหรือคนทำ

- **KB:** ตรวจเนื้อหาจริงและกรอกผู้ตรวจ แทน `UNREVIEWED` (#2, #27)
- **PDPA:** ผู้ควบคุมข้อมูล ระยะเวลาเก็บ ช่องทางติดต่อ ข้อความ notice และนโยบายส่งข้อมูลไป Gemini ซึ่งอยู่ต่างประเทศ (#13, #21)
- **DBA:** สร้าง role ด้วย `migrations/pipeline_roles.sql` และตั้ง secrets จริง (Gemini, LINE, HMAC, admin, รหัส DB)
- **ฝั่ง LINE:** ตั้ง channel และ webhook เปิด redelivery ปิด auto-reply โดเมน HTTPS ทดสอบบน iOS/Android จริง
- **ฝั่ง Pipeline (เพื่อน):** รับ v4 ต่อได้โดยไม่ต้องแก้ ถ้าต้องการรายละเอียด risk เพิ่มต้องทำ view v5 (`known-issues` ข้อ 1) และต้องรู้ว่า `incident.problem` เป็นข้อความสรุปที่อาจมีชื่อคนลอย (`known-issues` ข้อ 4)
- **เทสต์:** จะเอาเทสต์โครงสร้างกลับมาไหม หรือใช้ชุดเดิมจาก `e27a3c0` รันนอก repo (#28)
- **Ruleset:** #25 ต้องอนุมัติและ bump `RULESET_VERSION` ถ้าจะแก้ anchor `ชัก`
- **ปฏิบัติการ:** runbook, backup, rollback และการทดสอบโหลด (#26)

## 3. ความเห็น: พร้อมเข้าเฟส 3 (ทดสอบหน้า LINE + HANDOFF.md) หรือยัง

**พร้อมเข้าเฟส 3 แบบจำกัด ยังไม่พร้อมเปิดให้ประชาชน** Blocker ทั้ง 5 ข้อแก้ในโค้ดแล้ว และ High ฝั่ง security/config (#6-#12) แก้แล้ว ข้อที่เหลือส่วนใหญ่เป็นงานของคนมากกว่างานโค้ด

เงื่อนไขก่อนเริ่มเฟส 3:
1. รันการยืนยันบน Postgres และ Docker กับ HEAD ก่อน (#28) เพราะครั้งล่าสุดอยู่ก่อนการแยกไฟล์ และชุดเทสต์โครงสร้างไม่อยู่ใน repo แล้ว
2. ทดสอบกับบัญชี LINE ทดสอบและข้อมูลสมมติเท่านั้น เพราะ KB ยังไม่มีผู้ตรวจ (#27) และยังไม่มี PDPA (#13)
3. HANDOFF.md ควรระบุรายการค้างข้างบน โดยเฉพาะ #14 (critical ที่ไม่กรอกครบไม่ถึงหลังบ้าน), `known-issues` ข้อ 1-4 และข้อจำกัดว่าเทสต์โครงสร้างไม่อยู่ใน repo
