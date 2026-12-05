# DSI490 — Agent 1 (Flood Incident Intake & Support)

FastAPI service ของ Agent 1 บน LINE Official Account: รับแจ้งเหตุน้ำท่วม ให้คำแนะนำเบื้องต้นจาก Knowledge Base
รับฟังความกังวล และบันทึกเคสที่ผู้ใช้ยืนยันแล้วลง PostgreSQL ใช้ DSPy + Gemini

โค้ดหลักอยู่ใน `dspy-agent/app` ทดลองผ่านหน้าเว็บหรือ notebook ใน `lab/1` ได้

## Current data contract (v4)

`problem` รวมปัญหา สถานการณ์ อาการ และความช่วยเหลือที่ต้องการไว้ด้วยกัน ไม่มี `needs` แยก
Priority คือความเร่งด่วนในการช่วยเหลือ ไม่ใช่ความรุนแรงของน้ำท่วม ใช้ Project-defined Ruleset `1.2.6` ใน `app/priority.py`
DSPy สกัด Risk Facts แบบ true / false / unknown พร้อมหลักฐานราย fact โค้ดเลือกกฎแรกที่เข้าเงื่อนไข ข้อมูลไม่พอจะพักเป็น P1 และถามข้อมูลเพิ่มก่อนยืนยัน ไม่ส่งระดับที่เดาหรือ null ไป Pipeline
เมื่อ context ครบ ให้ผู้ใช้ตรวจและยืนยันก่อนส่งหลังบ้าน สำหรับการปรึกษาจะคุยต่อได้โดยไม่บังคับถามข้อมูลติดต่อ
เมื่อพร้อมส่งต่อกด “กรอกข้อมูลส่งต่อ” เพื่อเติมจำนวนคน พิกัด และข้อมูลติดต่อ
`problem` ในฉบับยืนยันใช้ข้อความปัจจุบันที่ LLM เรียบเรียงและแก้ข้อมูลเก่าแล้ว ไม่ส่งข้อความ “ขอแก้…” ทั้งบทสนทนา
ข้อความดิบยังอยู่ใน `case_raw_messages` และร่าง เพื่อเก็บประวัติ; confirmed version เก่าไม่ถูกเขียนทับ

Pipeline ปัจจุบันอ่าน `pipeline_confirmed_cases_v4` ผ่าน `Store.pipeline_rows()` (schema_version `4.0`)
ผลเป็น `incident_priority: {level, reason}` เท่านั้น ไม่ส่ง Risk Facts, source, rule_id, ruleset_version หรือเวลาประเมิน
Audit ทุกการประเมินอยู่ใน `case_events`: `rule_id`, `ruleset_version`, `evaluated_at` พร้อม level และ reason
`pipeline_case_contacts` แยกข้อมูลติดต่อ ส่วน views v2/v3 และ confirmed versions เก่ายังคงไว้โดยไม่เขียนทับ
Schema ใช้ migration แบบมีหมายเลข (`schema_migrations` บันทึกว่าลงอะไรแล้ว) ทำใต้ advisory lock จึงเปิดหลาย process พร้อมกันได้ ทุก migration รันซ้ำได้และไม่แก้ view เดิม รูปแบบใหม่ต้องเพิ่มเป็น view ใหม่ (v5)
แอปไม่สร้าง role เอง ให้ DBA รัน [`dspy-agent/migrations/pipeline_roles.sql`](dspy-agent/migrations/pipeline_roles.sql) ครั้งเดียว แล้วทุกครั้งที่ start แอปจะ GRANT SELECT ให้ role ที่มีอยู่:
`pipeline_reader` อ่าน views v1–v4 และ `case_events` (ไม่มีชื่อหรือเบอร์) ส่วน `pipeline_contacts_reader` อ่านได้เฉพาะ `pipeline_case_contacts` เปลี่ยนชื่อได้ด้วย `PIPELINE_DB_ROLE` และ `PIPELINE_CONTACTS_ROLE`

| Rule | เงื่อนไข | ระดับ |
| --- | --- | --- |
| C1 | life_threat=true (รวมไฟดูด) | critical |
| C2 | no_escape_route=true และ imminent_danger=true | critical |
| C3 | missing_in_danger=true (สูญหายจากเหตุคุกคามชีวิตโดยตรง) | critical |
| H1 | trapped=true และ water_rising=true | high |
| H2 | cannot_self_evacuate=true และ in_safe_place ไม่ใช่ true (รวม unknown) | high |
| H3 | in_safe_place=false | high |
| H4 | essential_medication_risk=true (ขาดหรือใกล้จะขาด และผู้แจ้งบอกว่าขาดไม่ได้/อันตรายร้ายแรง) | high |
| H5 | unsafe_to_evacuate=true และ (trapped=true หรือ needs_evacuation=true) | high |
| H6 | unaccompanied_child=true | high |
| H7 | missing_person=true | high |
| H8 | no_escape_route=true และ in_safe_place ไม่ใช่ true (บอทถามต่อเรื่องอันตรายใกล้ตัว) | high |
| M1 | basic_needs_unmet=true | medium |
| M2 | trapped=true หรือ needs_evacuation=true | medium |
| L1 | in_safe_place=true และผู้แจ้งบอกว่าไม่ต้องการความช่วยเหลือ | low |
| P1 | ไม่เข้ากฎใด / ข้อมูลไม่พอ | รอประเมิน — ยังยืนยันหรือส่งต่อไม่ได้ |

1.2.0 (อนุมัติ 5 ธ.ค. 2569) ไม่ประเมินต่ำกว่า 1.1.2 ในชุดค่าใดเลย (เทส truth table ครบทุกชุด)
1.2.1 (อนุมัติ 5 ธ.ค. 2569) เปลี่ยนเฉพาะ grounding: "ปลอดภัยดี" นับเป็นหลักฐานว่าอยู่ในจุดปลอดภัย แต่ถ้ามีคำปฏิเสธ (เช่น "ยังไม่ปลอดภัยดี" "ไม่ค่อยปลอดภัย") คำถาม เงื่อนไข หรือคำที่แสดงความไม่แน่ใจ จะไม่นับ ตารางกฎไม่เปลี่ยน
1.2.2 (อนุมัติ 5 ธ.ค. 2569) เปลี่ยนเฉพาะ grounding ของ H4: ยาหรืออุปกรณ์ที่หมดหรือใกล้หมด และการขาดจะ "อันตรายถึงชีวิต/ต่อชีวิต" "ถึงแก่ชีวิต" หรือ "ถึงตาย" ได้ H4 โดยไม่ต้องระบุชื่อยา ถ้ามีอาการคุกคามชีวิตเกิดขึ้นแล้วจะได้ C1 ตามลำดับกฎเดิม ส่วนข้อความปฏิเสธ ("ไม่อันตรายถึงชีวิต" "ไม่ถึงตาย") คำถาม และคำที่แสดงความไม่แน่ใจจะไม่นับ
1.2.3 (5 ธ.ค. 2569 เจ้าของโครงการให้เลือกทางที่ดีที่สุด) รายงานว่ามีคนกำลังชักอยู่ ("พ่อกำลังชัก" "ลูกชักเกร็ง" "ตาชัก") ได้ life_threat ด้วยโค้ดแม้โมเดลไม่จับ จึงได้ C1 แม้ Gemini ล่ม ส่วน "ชักจะ" "ชักช้า" "ชักชวน" "ชักธง" "ชักผ้าห่ม" และ "หยุดชักแล้ว" ไม่นับ
1.2.4 (6 ธ.ค. 2569 บั๊กที่เจ้าของโครงการแจ้ง) "ยายเดินเองไม่ได้" และ "เดินเองไม่ไหว" นับเป็นอพยพเองไม่ได้ (cannot_self_evacuate) แล้ว เดิมนับแค่ "เดินไม่ได้" ทำให้ "น้ำท่วมบ้าน ยายเดินเองไม่ได้ ขอเรืออพยพ" ได้ M2 แทน H2 ส่วน "เดินเองได้" นับว่าอพยพเองได้
1.2.5 (6 ธ.ค. 2569 บั๊กที่เจ้าของโครงการแจ้ง) "ได้รับอาหารแล้ว" "อาหารมาถึงแล้ว" "ไม่ต้องการ/ไม่เอาอาหารแล้ว" และ "เปลี่ยนจากขออาหารเป็นขอเรือ" นับว่าความต้องการสิ่งจำเป็นจบแล้ว ระดับจึงออกจาก M1 และเหตุผลไม่อ้างคำขออาหารเดิม ส่วน "ยังไม่ได้รับอาหาร" ยังเป็น M1 และ "ได้รับน้ำดื่มแล้ว แต่ยังขาดอาหาร" ยังเป็น M1
1.2.6 (6 ธ.ค. 2569 บั๊ก Blocker ที่เจ้าของโครงการแจ้ง) คนหนึ่งฟื้นไม่ทำให้ life_threat จบ ถ้ายังมีอีกคนที่มีอาการอยู่ เช่น "พ่อหมดสติ แม่ก็หมดสติ" แล้ว "แม่ฟื้นแล้ว" ยังเป็น C1 และไม่ถามยืนยันลดระดับ ถ้าคนที่ฟื้นเป็นคนเดียวที่มีอาการ ยังถามยืนยันก่อนลดระดับเหมือนเดิม
life_threat ตรวจคำปฏิเสธและการฟื้นแยกตามบุคคล อาการ และเวลา เช่น "ไม่มีคนจมน้ำ แต่แม่หมดสติ" เป็น C1
คำตอบ "ไม่รู้" ไม่ลดระดับ หลักฐานใหม่ว่าความเสี่ยงหมดไปลดระดับได้ แต่ life_threat และ essential_medication_risk
ต้องให้ผู้แจ้งยืนยันก่อน (event `priority_downgrade_requested` / `priority_downgrade_resolved`) ระหว่างรอระดับคงเดิม
คำถามติดตามถามเรื่องทางหนี อันตรายใกล้ตัว และอันตรายบนทางอพยพ ไม่ถามความลึกของน้ำ
1.1.2 แก้การตรวจหลักฐาน: คำลังเล คำถาม หรือเงื่อนไข ตัดเฉพาะวลีที่มีคำบ่งชี้นั้น ไม่ตัดทั้งข้อความ
Confirmed version เดิมเก็บ `ruleset_version` เดิมไว้ ไม่ประเมินย้อนหลัง

Extractor ใช้ JSONAdapter เป็นค่าเริ่มต้น (`EXTRACTOR_ADAPTER=json`, อนุมัติหลัง live check 5 ธ.ค. 2569): เรียก Gemini 1 ครั้งต่อข้อความ ตั้ง `EXTRACTOR_ADAPTER=dspy` เพื่อกลับไปใช้รูปแบบเดิมของ DSPy (2 ครั้งเมื่อ Gemini ตอบ null) ผลเทียบอยู่ที่ `reports/json-adapter-comparison.md`

กลุ่มเปราะบาง อายุ ชื่อยา คำขอแพทย์ หรือระดับน้ำอย่างเดียวไม่ยกระดับอัตโนมัติ ไม่ถามระดับน้ำเพื่อจัด priority
ข้อความใหม่ที่มีหลักฐานแก้ข้อเท็จจริงเดิมได้ ส่วน unknown ไม่ล้างค่าที่มีหลักฐานแล้ว
ข้อความแรกก่อนให้ความยินยอม: บอทแสดง privacy notice พร้อมเบอร์ 1669/1784 จากเอกสาร KB ที่ approved โดยไม่อ่านหรือเก็บข้อความนั้น
ทุกระดับ (Critical, High, Medium, Low) ใช้ process เดียวกัน: ประเมินระดับใหม่ทุกข้อความ ถามเฉพาะข้อที่ยังขาด และสรุปให้ยืนยันเมื่อครบเงื่อนไขเดียวกัน
(ปัญหาและความต้องการ, จำนวนคน, หมุด, ชื่อ, นามสกุล, เบอร์ และระดับไม่ใช่ P1) Critical ต่างแค่ได้ช่องทางฉุกเฉินทันทีและถามหมุดก่อน
ไม่มีเพดานจำนวนครั้งที่ถามต่อข้อ: ครั้งที่สองขึ้นไปเปลี่ยนวิธีถามและเสนอทางอื่น ถ้าผู้ใช้บอกว่าให้ไม่ได้ (เช่น "ไม่มีเบอร์" "ส่งหมุดไม่ได้") ข้อนั้นยังจำเป็นอยู่ (เจ้าของโครงการ 14:41 "ยังไงก็ต้องตอบครบ") บอทแจ้งว่าเจ้าหน้าที่ยังต้องใช้ข้อมูลนี้ แนะนำให้ถามคนใกล้ตัวหรือญาติ ให้เบอร์ฉุกเฉิน 1669/1784 แล้วพักข้อนั้นไว้ เมื่อผู้ใช้ส่งข้อมูลใหม่จึงถามอีกครั้งด้วยถ้อยคำว่าจำเป็น และรับทันทีถ้าส่งมาเอง เคสจะไม่ขึ้นสรุปยืนยันจนกว่าจะครบ
ถ้าถามแล้วผู้ใช้ไม่ได้ให้ข้อมูลใหม่ 2 ครั้งติด จะพักข้อนั้นจนกว่าจะมีข้อมูลใหม่ บอทจึงไม่ถามซ้ำเองไม่รู้จบ
กติกาเดียวกันใช้กับคำถามรายละเอียดปัญหาด้วย ไม่มีเพดาน 3 ครั้งแล้ว (เจ้าของโครงการ 17:53 "ทุกคนต้องแชร์ตำแหน่ง และตอบครบ")
เบอร์ที่ผู้ใช้บอกว่าเป็นของคนอื่น (เช่น "เบอร์ลูก" "เบอร์ญาติ") ไม่นับเป็นเบอร์ผู้แจ้ง เบอร์นั้นอยู่ใน raw message เท่านั้น

คำถามที่ไม่มีเหตุ (เช่น "ควรเตรียมอะไรใส่กระเป๋าฉุกเฉิน น้ำยังไม่เข้าบ้าน") ตอบจาก KB โดยไม่เปิดเคส: เมื่อโมเดลบอกว่าเป็นคำถามหรือการระบายเท่านั้น และไม่มีจำนวนคน คำขอความช่วยเหลือ หรือข้อเท็จจริงความเสี่ยงที่มีหลักฐาน

แก้ไขบุคคล ("ขอแก้เป็นพ่อ ไม่ใช่แม่" "แก้จากแม่เป็นพ่อ" "ไม่ใช่แม่ค่ะ เป็นพ่อ") เปลี่ยนชื่อบุคคลในสรุปเดิมโดยเก็บรายละเอียดอื่นไว้ครบ และเปลี่ยนหลักฐานของระดับให้ตรงกัน โดยต่อท้ายข้อความแก้ไขของผู้ใช้ไว้ เช่น "พบภาวะคุกคามชีวิต: พ่อหมดสติ น้ำท่วมบ้าน (แก้ไข: ขอแก้เป็นพ่อ ไม่ใช่แม่)" ข้อความต้นฉบับยังอยู่ใน raw message คำว่า "แม่น้ำ" หรือ "ตาย" ไม่ถูกเปลี่ยน
จุดสังเกตหรือที่อยู่ที่พิมพ์มาตอนบอทขอหมุด (เช่น "ใกล้วัดบางพูด") เก็บต่อท้ายปัญหาที่พบ (เจ้าของโครงการ 17:54 "เก็บใน problem") บ้านเลขที่ หมู่ ซอย และถนนยังเป็น [ADDRESS] และยังต้องส่งหมุด ข้อความอัตโนมัติมีแค่การเตือนครั้งเดียวหลัง 30 นาที
Critical ให้คำแนะนำจาก KB และช่องทางฉุกเฉินที่มีใน KB ก่อนถามข้อมูล ขอหมุดก่อนเมื่อยังไม่มีพิกัด
จากนั้นเก็บข้อมูลและให้ผู้ใช้ยืนยันตาม flow เดิม Draft ไม่ถูกส่งเข้า Pipeline และไม่อ้างว่าเจ้าหน้าที่รับเคสแล้ว

## Run

เชื่อมบัญชี LINE จริง: [คู่มือ deploy และ Flex Messages](dspy-agent/DEPLOY_LINE.md)
พร้อมไฟล์ตั้งค่าตัวอย่าง [`.env.line.example`](dspy-agent/.env.line.example)

`docker-compose.yml` เป็นค่าสำหรับ production: ตั้ง `APP_ENV=production` เอง ไม่เปิดพอร์ต 5432 ออก host และต้องตั้ง `POSTGRES_PASSWORD` (ตัวอักษรและตัวเลข) ใน shell หรือไฟล์ `.env` ที่โฟลเดอร์หลัก (ห้าม commit)
ถ้าใช้ volume เดิมที่สร้างไว้แล้ว รหัสต้องตรงกับตอนที่สร้าง volume เพราะ Postgres อ่าน `POSTGRES_PASSWORD` แค่ครั้งแรก

```bash
docker compose up -d --build                                              # production
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build  # development: APP_ENV=development, 5432 เปิดที่ 127.0.0.1
```

API อยู่ที่ `http://localhost:8010` ตัวอย่าง `/chat` ด้านล่างใช้ได้โดยไม่ต้องมี token เฉพาะโหมด development
`APP_ENV` ที่ไม่ใช่ `development` (รวมถึงไม่ได้ตั้ง หรือพิมพ์ผิด) ถือเป็น production เสมอ
Container รันด้วย user `agent` (ไม่ใช่ root) มี HEALTHCHECK เรียก `/health` และติดตั้ง package จาก `requirements.lock` ที่ pin เวอร์ชันพร้อม hash
DSPy ไม่ใช้ disk cache (diskcache มีช่องโหว่ PYSEC-2026-2447 ที่ยังไม่มีเวอร์ชันแก้ และ cache จะเก็บข้อความผู้ใช้ไว้บนดิสก์)

ถ้า `APP_ENV=production` ระบบจะไม่ start จนกว่า KB จะมีเอกสารฉุกเฉิน 1669 และ 1784 ที่ผ่านการตรวจ (approved) แล้ว
เมื่อ Gemini ใช้ไม่ได้ บอทยังตอบเบอร์ฉุกเฉินจากเอกสารเหล่านั้นได้ (ดู [DEPLOY_LINE.md](dspy-agent/DEPLOY_LINE.md) หัวข้อ 2)

## หน้าแชตจำลอง LINE และแผงหลังบ้าน

```bash
cd dspy-agent
python -m app.dev_chat
```

เปิด http://127.0.0.1:8011/dev/chat มีปุ่มยินยอม ส่งพิกัด ยืนยัน และแผงอ่านข้อมูลร่าง/ฉบับยืนยันจาก Database จริง อัปเดตหลังทุกข้อความ
ก่อนยืนยัน Pipeline จะเป็น `[]`; หลังยืนยันแสดง payload พร้อม `incident_priority` จาก `pipeline_confirmed_cases_v4` และข้อมูลติดต่อแยกส่วน
ใช้ Python environment ที่ติดตั้ง requirements แล้ว อ่าน key จาก `dspy-agent/.env` หรือ `lab/1/.env`
SQLite ชั่วคราวแยกจากฐานข้อมูลเดิม ปิด server แล้วข้อมูลหาย เปิดรับเฉพาะ localhost และปิด LINE transport
แผงตรวจข้อมูลเปิดเฉพาะ launcher นี้กับฐานข้อมูลในหน่วยความจำ ใช้ session cookie และไม่เปลี่ยนสิทธิ์ admin ของแอปปกติ
ใช้ข้อมูลสมมติ เรียก Gemini จริงมีค่าใช้จ่าย เปลี่ยนพอร์ตด้วย `python -m app.dev_chat --port 8012`

## ทดลองคุย

```bash
curl -X POST http://localhost:8010/chat -H "Content-Type: application/json" \
  -d '{"user_id": "test01", "postback": "consent=yes"}'
curl -X POST http://localhost:8010/chat -H "Content-Type: application/json" \
  -d '{"user_id": "test01", "input_text": "น้ำท่วมบ้านสูงถึงเอว ออกไม่ได้ มีเด็ก 2 คน"}'
curl -X POST http://localhost:8010/chat -H "Content-Type: application/json" \
  -d '{"user_id": "test01", "location": {"latitude": 14.95, "longitude": 100.36}}'
```

ส่ง `input_text`, `location` หรือ `postback` อย่างใดอย่างหนึ่ง ระบบโหลดเคสจาก Database เอง จึงไม่ต้องส่ง history
คำตอบมี `output_text`, `quick_replies` (กดปุ่มโดยส่ง `data` เป็น `postback`), `case_id`, `intake_status`, `pending_question`, `missing_slots`

## Endpoints

- `GET /health` ตรวจฐานข้อมูลจริงทุกครั้ง ได้ 200 `database: ok` หรือ 503 `database: unavailable`
- `POST /chat`
- `POST /line/webhook` ตรวจ signature และตอบผ่าน LINE Reply API
- `POST /cases/{case_id}/close` เจ้าหน้าที่หลังบ้านปิดเคส ต้องใช้ admin bearer token
- `GET /docs`, `/redoc`, `/openapi.json` เฉพาะ development (production ตอบ 404)
- `GET /dev/database` เฉพาะ development และต้องใช้ admin bearer token (production ตอบ 404)

## Pipeline

Pipeline ไม่เรียก API ของ Agent 1 แต่อ่านจาก PostgreSQL โดยตรง

- `pipeline_confirmed_cases_v4` — Confirmed Version ล่าสุดพร้อม `incident_priority` เฉพาะ level/reason ไม่มีข้อมูล audit หรือข้อมูลติดต่อ
- `pipeline_confirmed_cases_v3` — View สำหรับ integration รุ่นเดิม
- `pipeline_confirmed_cases_v2` — Confirmed Version ล่าสุด ไม่มีชื่อ เบอร์ หรือ priority (schema_version ของแถวใหม่เป็น 4.0 ตามเวอร์ชันที่บันทึก)
- `pipeline_case_contacts` — ชื่อ นามสกุล เบอร์ เฉพาะ Role ที่ต้องติดต่อผู้แจ้ง
- `case_events` — `incident_submitted`, `case_updated` ใช้ตรวจจับเคสใหม่และเคสที่แก้ไข

กำหนดสิทธิ์หลังบ้านผ่าน SQL views โดยแยกสิทธิ์ข้อมูลติดต่อออกจากข้อมูลเหตุ

## Notebook สำหรับทดสอบ

- [agent1_line_chat.ipynb](lab/1/agent1_line_chat.ipynb) — หน้าแชตจำลอง LINE กับ Gemini จริง
- [test_extraction_v2.ipynb](lab/1/test_extraction_v2.ipynb) — ตรวจผลสกัด หลักฐาน และข้อมูลที่บันทึกในฐานข้อมูล

เมื่อช่องข้อมูลครบแต่ยัง P1 บอทถาม Risk Facts ที่ยังขาดทีละเรื่อง ไม่ถามระดับน้ำเชิงความลึก ไม่ถามคำถามเดิมซ้ำ หากผู้แจ้งไม่ทราบจริง ๆ จะพักเคสไว้รับข้อมูลใหม่ โดยไม่แปลง unknown เป็น false
