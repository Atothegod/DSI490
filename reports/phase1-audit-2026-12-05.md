# เฟส 1: รายงานตรวจความพร้อม deploy (Agent 1 Flood Intake)

วันที่ตรวจ: 5 ธ.ค. 2569 · branch: `deploy-readiness` (แตกจาก `agent-citizen-01` พร้อมงานที่ยังไม่ commit) · ยังไม่แก้โค้ดหรือ config
ไม่ได้เรียก Gemini หรือ LINE จริง และไม่ได้แตะ Postgres ที่ใช้งานจริง (เครื่องนี้ไม่มี volume ของ dsi490 อยู่เลย)

## สรุป

- **ยังไม่พร้อม deploy** เพราะมี Blocker 5 ข้อ
- ข้อที่อันตรายที่สุด: ข้อความ "แม่ไม่รู้สึกตัว" ถูกจัดเป็น P1 แทน critical และ KB ที่ approved มี 0/69 ฉบับ ทำให้เคส critical ใน production ไม่ได้เบอร์ 1669/1784 เลย
- ถ้า Gemini ล่ม บอทตอบแค่ "ลองใหม่" โดยไม่ให้ช่องทางฉุกเฉิน, webhook ประมวลผลแบบ synchronous ใต้ lock เดียว (ช้ากว่าที่ LINE รอ 2 วินาที) และใช้ DB connection เดียวที่ต่อใหม่เองไม่ได้
- ส่วนที่ดี: ลำดับกฎตรงกับ README, การจัดการ unknown/P1 ถูกต้อง, contract v4, การกันปุ่มเก่าและ event ซ้ำ, การตรวจ signature และ git history ไม่มี secret
- ประเมินว่า Blocker ใช้งานโค้ดประมาณ 1–1.5 สัปดาห์ แต่ต้องรอคนอนุมัติ KB ก่อนจึงจะเปิดใช้จริงได้

## Baseline (รันจริง)

| คำสั่ง | ผลรอบนี้ | ผลเดิม (`reports/*-final.log`) |
| --- | --- | --- |
| `python -m pytest dspy-agent/tests -q` (Python 3.12 venv, SQLite) | 193 passed, 7 skipped (Postgres) | `offline-final.log`: 200 passed |
| ชุดเดียวกัน + `VERIFICATION_POSTGRES_URL` (Postgres 16 ชั่วคราว DB `verification`, tmpfs, ลบแล้ว) | **200 passed** | 200 passed |
| `node dspy-agent/tests/web_checks.cjs` | PASS: JS syntax, 8 postback actions, location button, busy guard | เหมือนกัน |
| `docker compose build agent` | สำเร็จ (exit 0) | `docker-build.log` สำเร็จ |
| `docker compose config -q` | error: `dspy-agent/.env not found` (ยังไม่มีไฟล์ .env ในเครื่อง ซึ่งเป็นไปตามคาด) | – |
| `pip-audit -r dspy-agent/requirements.txt` | พบ `diskcache 5.6.3` PYSEC-2026-2447 (dependency ของ dspy) | – |

หมายเหตุ: `api-final.log` เดิมมี 1 fail (oversized LINE output) แต่ชุดปัจจุบันผ่านแล้ว
โค้ดที่ทดสอบผ่านทั้งหมดนี้**ยังไม่ได้ commit** (`git status`: แก้ไข 8 ไฟล์ใน app/, ส่วน `tests/` กับ `reports/` ยังเป็น untracked)

## ผลสกัดจาก `reports/live-*.json` (ไม่ได้เรียกใหม่)

- `live-extraction-results.json` (รอบสุดท้าย): ระดับ priority ถูก 24/24 แต่ LLM เสนอ fact ผิด 5 จาก 29 fact ที่ไม่ใช่ null (เช่น `งูกัด`→life_threat, `ขาดยาอินซูลิน`→essential_medication_risk, `แม่ติดเตียง`→trapped) และ grounding ตัดทิ้งได้ทั้ง 5
- `live-extraction-firstpass.json`: ถูก 20/24 โดยผิด 4 ข้อเป็น L1 ที่กลายเป็น P1 และมี fact ผิด 5 ฉบับที่ถูกตัด
- `live-conversation-results.json`: 6/6 scenario ผ่าน รวม `injection`
- ข้อจำกัด: ชุดทดสอบมีแค่ 24 ข้อความแบบเทิร์นเดียว และไม่มีเคส "ไม่รู้สึกตัว" ซึ่งทำให้ไม่เจอ Blocker #1

## ตารางปัญหา

| # | ระดับ | หมวด | ปัญหา | หลักฐาน | ผลเสียที่อาจเกิด | วิธีแก้ที่เสนอ | งาน |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Blocker | Priority | `_UNCERTAIN` จับ "ไม่รู้" ที่อยู่ข้างใน "ไม่รู้สึกตัว" ซึ่งเป็น anchor ของ life_threat เอง ทำให้ fact ถูกทิ้ง ส่วนคำพูดตื่นตระหนกอย่าง "ไม่รู้จะทำยังไง" หรือ "น่าจะ" ที่อยู่ใน quote เดียวกันก็ทำให้ fact ถูกทิ้งเหมือนกัน | `priority.py:14`, `:23`, `:67`; สคริปต์ทดสอบ: `แม่ไม่รู้สึกตัว` → P1 แล้วบอทถามว่า "อยากให้ช่วยเรื่องอะไร" ไม่ให้ 1669; `ลูกหายใจไม่ออก ไม่รู้จะทำยังไง`, `พ่อหมดสติ น่าจะจมน้ำ`, `น้ำขึ้นเรื่อยๆ ไม่รู้ต้องทำไง` ถูกทิ้งทั้งหมด | ผู้หมดสติถูกจัดเป็น under-triage และไม่ได้ช่องทางฉุกเฉิน | ให้ "ไม่รู้" ไม่จับ "ไม่รู้สึก" (`ไม่รู้(?!สึก)`) และตรวจความไม่แน่นอนเฉพาะช่วงข้อความรอบ anchor ไม่ใช่ทั้ง quote แก้ตรงนี้ไม่เปลี่ยนตารางกฎ แต่ผลจะเปลี่ยน จึงรอให้คุณตอบว่าจะ bump `ruleset_version` หรือไม่ | S |
| 2 | Blocker | KB | ใน `knowledge_th.csv` เอกสาร approved มี 0/69 ฉบับ (ทั้ง 69 ฉบับเป็น `mock_unreviewed` และ reviewed_by ว่าง) โหมด production จึงไม่มีเบอร์ฉุกเฉินเลย | `knowledge.py:105-106`; `KnowledgeBase(...).docs` = 0, `hotline('1669')` = None; สคริปต์ทดสอบ: `แม่หมดสติ` ได้ C1 แต่ตอบว่า "เรื่องนี้ยังไม่มีข้อมูลที่ยืนยันได้ค่ะ" | เคส critical ไม่ได้รับเบอร์ 1669/1784 | ต้องให้คนตรวจและอนุมัติเอกสาร emergency ก่อน แล้วเพิ่ม startup check ว่าถ้า `APP_ENV=production` แต่ไม่มี hotline 1669/1784 ที่ approved ให้ไม่ start | S + คน |
| 3 | Blocker | Reliability | Extractor ไม่มี fallback เมื่อ Gemini error หรือ timeout จะ raise ไปถึง webhook แล้วบอทตอบ "ระบบตอบไม่สำเร็จ…ลองอีกครั้ง" โดยไม่มีช่องทางฉุกเฉิน ข้อความถูกเก็บแค่เป็น raw และไม่เข้า draft | `extraction.py` (`Extractor.__call__` ไม่มี try), `agent.py:262`, `main.py:331-335`; สคริปต์ทดสอบ: extractor ที่ raise ทำให้ `agent.handle` raise `TimeoutError` | ตอน Gemini ล่มหรือติด rate limit กลางเหตุน้ำท่วม ทุกคนได้แค่ข้อความ error | จับ exception แล้วใช้ deterministic fallback (regex anchor เดียวกับ grounding) ให้ประเมิน C1 ได้ ข้อความ error ต้องมีช่องทางฉุกเฉินที่ approved เสมอ และ mark ข้อความไว้ประมวลผลใหม่ | M |
| 4 | Blocker | Reliability/LINE | Webhook ประมวลผล LLM ใน request ภายใต้ `threading.Lock` เดียวของทั้งระบบ timeout 20 วินาทีต่อ call (extract 1 ครั้ง + generate สูงสุด 2 ครั้ง) LINE รอ 2xx แค่ 2 วินาที และ reply token ใช้ได้ประมาณ 1 นาที | `main.py:108`, `:149`, `:321`, `:352`; `response.py` (`for _ in range(2)`); `live-*.log` วัดได้ 1–5 วินาทีต่อ call; [LINE: webhook 2s](https://developers.line.biz/en/docs/messaging-api/check-webhook-error-statistics/), [reply token 1 min](https://developers.line.biz/en/reference/messaging-api/nojs/) | ช่วงคนแจ้งพร้อมกันมาก คิวยาว reply token หมดอายุ ผู้ใช้ไม่ได้คำตอบ และ LINE redeliver ซ้ำ | ตอบ 200 ทันทีแล้วประมวลผลใน worker queue โดย serialize รายผู้ใช้แทน lock เดียวทั้งระบบ ถ้า reply token หมดอายุให้ fallback เป็น Push และลด timeout | L |
| 5 | Blocker | DB/Reliability | `Store` ใช้ `psycopg.connect` เพียง connection เดียว ไม่มี pool และไม่ reconnect ส่วน `/health` ตอบ ok โดยไม่เช็ก DB | `store.py:79-83`, `main.py:173-175` | ถ้า Postgres restart หรือเน็ตสะดุด ทุก request จะ fail จนกว่าจะมีคน restart แอป และ orchestrator ไม่รู้ว่าแอปเสีย | ใช้ `psycopg_pool` พร้อม check/reconnect และให้ `/health` รัน `SELECT 1` (ตอบ 503 ถ้าล้ม) | M |
| 6 | High | Flow | ก่อน consent ถ้าข้อความแรกคือ "แม่หมดสติ ช่วยด้วย" บอทจะได้แค่ privacy notice ไม่มีเบอร์ฉุกเฉิน | `agent.py:125-126`, `:139-155`; สคริปต์ทดสอบ A ไม่มี 1669 ในคำตอบ | ช่องทางฉุกเฉินล่าช้าตั้งแต่ข้อความแรก | ใส่ช่องทางฉุกเฉินจาก KB ที่ approved ไว้ใน privacy notice (ส่วนนี้ไม่ต้องประมวลผลข้อมูลผู้ใช้) **รอคุณตัดสินใจ** | S |
| 7 | High | Security/Privacy | `/dev/database` ยังเปิดใน production (ต้องใช้ admin token) และคืนข้อมูล PII ทั้งหมดรวม raw messages ส่วน `/docs` ก็เปิดอยู่ | `main.py:270-290` (ไม่มีเช็ก `APP_ENV`), `main.py:170` | ถ้า admin token รั่ว ข้อมูลส่วนตัวผู้ประสบภัยรั่วทั้งหมด ซึ่งขัดกับกติกาว่า "/dev/* ปิดใน production" | ให้ `/dev/database` ตอบ 404 ใน production และปิด `docs_url`/`openapi_url` | S |
| 8 | High | Config/Security | compose ไม่ได้ตั้ง `APP_ENV` เลย ค่ามาจาก `.env` อย่างเดียว ถ้าลืมหรือพิมพ์ผิด `/chat` จะเปิดโดยไม่ต้องยืนยันตัวตน (ใส่ user_id ใดก็ได้) และ `/dev/chat` ก็เปิด | `docker-compose.yml:8-10`, `main.py:178-180`, `:197` | ปลอมตัวเป็นผู้ใช้ สร้างหรือแก้เคสเท็จเข้า Pipeline ได้ | ทำให้ fail-closed คือถือเป็น production เว้นแต่ระบุ `APP_ENV=development` และใส่ไว้ใน compose prod | S |
| 9 | High | Config | รหัส Postgres hard-code และ publish port 5432 ออก host และไม่มีการแยก compose prod/dev | `docker-compose.yml:10`, `:20-25` | รหัสเดาได้ และ DB เปิดบน host | แยก `compose.prod.yml` ให้อ่านรหัสจาก env/secret, ไม่ publish 5432 และตรวจ env ที่จำเป็นตอน startup | S |
| 10 | High | Security | dependency ไม่ pin version (`fastapi`, `uvicorn`, `dspy-ai`) ทำให้ build ใหม่อาจได้ dspy คนละรุ่นที่ parse output ต่างไป ส่วน pip-audit พบ diskcache PYSEC-2026-2447 | `requirements.txt:1-3`; ผล pip-audit | พฤติกรรมเปลี่ยนเงียบ ๆ หลัง rebuild | ทำ lock file พร้อม hash และใส่ pip-audit ใน CI | S |
| 11 | High | Container | container รันเป็น root และไม่มี `HEALTHCHECK` | `dspy-agent/dockerfile` (ไม่มี `USER`/`HEALTHCHECK`) | ถ้ามีช่องโหว่ จะได้สิทธิ์ root ใน container และระบบไม่รู้ว่าแอปตาย | เพิ่ม user ไม่ใช่ root และ HEALTHCHECK `/health` | S |
| 12 | High | DB | ไม่มีระบบ migration โดยสร้าง schema/view ตอน startup และใน PG ถ้าคอลัมน์เปลี่ยน `CREATE OR REPLACE VIEW` จะ fail ส่วน GRANT ต้องทำมือ (README:22) และโค้ดไม่สร้าง role `pipeline_reader` | `store.py:84-95` | deploy เวอร์ชันใหม่แล้ว start ไม่ขึ้น หรือ Pipeline ไม่มีสิทธิ์อ่าน | ทำ Alembic baseline ให้ตรง schema ปัจจุบัน และ migration GRANT/role (ไม่เปลี่ยน view เดิม) | M |
| 13 | High | Privacy/PDPA | ไม่มีการลบหรือ anonymize ข้อมูลเลย raw message เก็บข้อความดิบที่มีเบอร์ ชื่อ และที่อยู่ `webhook_receipts` โตไม่จำกัด และ privacy notice ไม่บอกระยะเวลาเก็บ สิทธิ์เจ้าของข้อมูล หรือผู้ควบคุมข้อมูล | grep ไม่พบ `DELETE`/retention; `agent.py:167`; `store.py:288-293`; `templates_th.json` (`privacy_notice`) | ไม่ตรงตาม PDPA | ทำ retention job (anonymize raw/contacts หลังปิดเคส N วัน) และแก้ notice ส่วนระยะเวลาต้องให้คุณหรือฝ่ายกฎหมายกำหนด | M + คน |
| 14 | High | Flow/Pipeline | เคส critical ต้องรอชื่อ นามสกุล เบอร์ หมุด และกดยืนยันก่อน จึงจะเข้า Pipeline ส่วน draft หรือ P1 หลังบ้านมองไม่เห็นเลย | `agent.py:742-751`, `:816-818` | ผู้ใช้ที่หนีน้ำอยู่อาจไม่ได้กรอกครบ ทำให้หลังบ้านไม่รู้ว่ามีเคส critical | ทำเป็นข้อเสนอ เช่นเพิ่ม view v5 แบบเพิ่มเข้าไป สำหรับ "critical alert ที่ยังไม่ยืนยัน" (ไม่มี PII) **ต้องให้คุณตัดสินใจ** เพราะเปลี่ยนนโยบาย draft | M |
| 15 | High | Release | โค้ดที่ผ่านเทสยังไม่ได้ commit และ tests/reports เป็น untracked | `git status` | ถ้า deploy จาก git จะได้โค้ดเก่าที่ไม่มีเทส | commit งานปัจจุบันเป็น commit แรกบน `deploy-readiness` (รออนุมัติ) | S |
| 16 | Medium | Data | การ confirm ไม่ atomic เพราะ `add_version` กับ `add_event(incident_submitted)` อยู่คนละ transaction | `agent.py:828-834` | ถ้า crash ตรงกลาง จะมี version แต่ไม่มี event ทำให้ Pipeline ที่ตรวจจับผ่าน case_events พลาดเคส | รวมเป็น transaction เดียว | S |
| 17 | Medium | Data/Pipeline | view v4 ใช้ `COALESCE(priority_level,'medium')` ทำให้แถวเก่าที่ priority เป็น null ถูกส่งเป็น medium ซึ่งเป็นการเดา ขัดกับ README:12 | `store.py:66` | Pipeline เห็นระดับที่ไม่ได้ประเมินจริง | ตรวจว่ามีแถวแบบนี้ไหม ถ้าต้องแก้ทำเป็น v5 แบบเพิ่มเข้าไป ห้ามแก้ v4 | S |
| 18 | Medium | Scale | งาน reminder โหลดเคส active ทั้งหมดทุก 60 วินาทีใต้ lock เดียวกับแชต ไม่มี index (`cases.user_ref`, `case_events.case_id`, `case_raw_messages.user_ref`) และ `seq` ใช้ MAX+1 | `main.py:152-156`, `agent.py:1076-1090`, `store.py:21-49`, `:157` | ยิ่งเคสเยอะยิ่งบล็อกแชต และขยายเป็นหลาย worker ไม่ได้ | ใช้ query เฉพาะเคสที่ถึงเวลา, เพิ่ม index ผ่าน migration และใช้ sequence ของ DB | M |
| 19 | Medium | Observability | ไม่ตั้ง logging/structured log ไม่มี request id log มีแค่ชื่อ exception ไม่มี trace และไม่มี metric (latency, error rate, เคสตาม priority, LLM fail) | `main.py:37`, `:190`, `:334` | ตอนระบบล่มกลางเหตุน้ำท่วมจะวินิจฉัยไม่ได้ | ทำ JSON logging ไม่มี PII, ใส่ trace ที่ตัดข้อความแล้ว และ `/metrics` แบบ Prometheus | M |
| 20 | Medium | Security | ไม่มี rate limit ต่อผู้ใช้และไม่จำกัดขนาด body ของ webhook | `main.py:306` | spam ทำให้คิวเต็มและค่า Gemini พุ่ง | จำกัดขนาด body, rate limit ต่อ `user_ref` และตัดข้อความก่อนส่ง LLM | S |
| 21 | Medium | Privacy | Privacy filter ไม่จับชื่อที่ไม่มีคำนำหน้า เช่น "สมชาย ใจดี" ในข้อความเหตุ อาจหลุดไป Gemini ได้ (มีการกันบางกรณีที่ `agent.py:247`) | `privacy.py:37` | PII ส่งออกนอกประเทศ | เพิ่มเทสและกฎ แต่จะไม่มีทางครบ 100% จึงต้องให้คนตัดสินใจเรื่อง data policy ของ Gemini | M |
| 22 | Medium | Audit | P1 ถูกเก็บเป็น level `medium` ใน `cases.priority_level` และใน event `priority_evaluated` | `priority.py:117`, `agent.py:529-534` | ถ้ามีคนอ่านตาราง/event นี้ จะเข้าใจผิดว่า P1 เป็น medium | บันทึกเป็น pending หรือ null ในคอลัมน์ภายใน (ไม่กระทบ v4) | S |
| 23 | Medium | Test | ชุด live มีแค่ 24 ข้อความแบบเทิร์นเดียว ไม่มีเคส "ไม่รู้สึกตัว" หรือคำพูดตื่นตระหนก | `reports/live-extraction-results.json` | under-triage หลุดไปโดยไม่มีใครเห็น | เพิ่มชุด regression แบบ offline ที่มี quote จริงหลายแบบ | S |
| 24 | Low | LINE | ถ้า reply event หนึ่งใน batch fail จะ raise 502 แล้ว event ที่เหลือใน batch ไม่ถูกประมวลผล ต้องพึ่ง redelivery | `main.py:343-344` | ข้อความช้าหรือหาย ถ้าไม่ได้เปิด redelivery | ประมวลผลต่อแล้วค่อยรายงานรวม (แก้ไปพร้อมข้อ 4) | S |
| 25 | Low | Priority | anchor `ชัก` อาจจับ "ชักช้า" ทำให้ over-triage | `priority.py:14` | ส่งเคส critical เกินจริง | เปลี่ยนเป็น `ชัก(?!ช้า)` หรือใช้คำว่า ชักเกร็ง/ชักกระตุก (ถือเป็นการเปลี่ยนผล ต้องอนุมัติ) | S |
| 26 | Low | เอกสาร | ลิงก์ `reports/verification-latest.md` เสีย (ยังไม่มีไฟล์), README ไม่ได้ระบุ `/dev/database`, DEPLOY_LINE:19 บอกว่า production ปิด /dev แต่ /dev/database ยังเปิด, README ไม่มี runbook/backup/rollback | `dspy-agent/tests/README.md` (บรรทัดท้าย), `README.md:83-87`, `DEPLOY_LINE.md:19` | คน deploy เข้าใจผิด | อัปเดตพร้อมแต่ละข้อที่แก้ และเขียน runbook | S |

## ข้อที่ตรวจแล้วผ่าน

- ลำดับ first-match C1→H1→H2→H3→H4→H5→M1→M2→L1→P1 และเงื่อนไขตรงกับตารางใน README (`priority.py:118-135`)
- H2 ใช้ `in_safe_place is not True` (unknown นับเป็นไม่ใช่ true) และ H3 ใช้ `is False` เท่านั้น (`priority.py:122`, `:124`)
- unknown ไม่ล้างค่าเดิมและไม่ถูกแปลงเป็น false (`priority.py:65`, `:102-109`) ส่วนกลุ่มเปราะบางและระดับน้ำไม่อยู่ในกฎใดเลย
- ตรวจแล้วว่าวงเล็บใน L1 ไม่มีปัญหา precedence (ทดสอบแล้ว: needs="ไม่" ที่ไม่มี in_safe_place ยังได้ P1)
- P1 ยืนยันหรือส่งออกไม่ได้ (`agent.py:818`, `schemas.py:266`)
- ปุ่มเก่าและการยืนยันซ้ำถูกปฏิเสธด้วย `draft_rev` + `intake_status` (`agent.py:964-966`) มีเทสครอบคลุม
- webhook ซ้ำ: มี `webhook_receipts` + `EventLocks` (`main.py:44-63`, `:322-345`)
- LINE signature ใช้ raw body + `compare_digest`, user id เป็น HMAC (`line_adapter.py:29-41`), admin token ใช้ `compare_digest`
- v4 ส่งแค่ `{level, reason}` (`store.py:267`), versions เขียนแบบ INSERT โดยมี PK (case_id, version), contacts แยก view
- `.gitignore` ครอบ `.env` และ `lab/1/.env` และ `git log --all -p` ไม่พบ pattern ของ key/secret

## แผนแก้ (เรียงลำดับ)

1. commit งานปัจจุบันลง `deploy-readiness` (#15)
2. Blocker: #1 → #2 (โค้ด fail-fast รอ KB) → #3 → #5 → #4
3. High: #6, #7, #8, #9, #10, #11 (S ทั้งหมด) → #12 → #13 → #14 (หลังคุณตัดสินใจ)
4. Medium/Low: #16, #22, #17, #20, #18, #19, #21, #23, #24, #25, #26

## สิ่งที่ต้องให้คนทำ

- ตรวจและอนุมัติเนื้อหา KB อย่างน้อยเอกสาร emergency (1669, 1784) และกรอก reviewed_by/reviewed_at
- ตัดสินใจ: #1 bump ruleset_version ไหม, #6 ใส่เบอร์ฉุกเฉินก่อน consent, #14 ให้หลังบ้านเห็น critical ที่ยังไม่ยืนยันหรือไม่, #25
- PDPA: ระยะเวลาเก็บข้อมูล, ผู้ควบคุมข้อมูล, ข้อความ notice และการยอมรับว่าข้อมูลส่งไป Gemini (ข้ามประเทศ, เงื่อนไข paid tier)
- ตั้ง LINE channel, webhook, เปิด redelivery และปิด auto-reply
- โดเมน + HTTPS reverse proxy, เตรียม server, backup Postgres และทดสอบ restore
- สร้าง secrets จริง (Gemini, LINE, HMAC, admin, รหัส DB) และ role `pipeline_reader`
- ทดสอบบน LINE iOS/Android จริง และทดสอบโหลด
