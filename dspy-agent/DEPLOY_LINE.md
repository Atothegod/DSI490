# ต่อ Flood Care เข้า LINE Official Account

โค้ดพร้อมรับ webhook และสร้าง Flex Messages แล้ว ขั้นตอนนี้ยังไม่ส่งข้อความหรือ deploy เข้า LINE จนกว่าจะตั้งค่า channel และ HTTPS ของจริง

## 1. ตั้งค่าในเครื่องเซิร์ฟเวอร์

```bash
cp dspy-agent/.env.line.example dspy-agent/.env
```

กรอก `GEMINI_API_KEY`, `LINE_CHANNEL_SECRET`, `LINE_CHANNEL_ACCESS_TOKEN` ใน `.env` โดยไม่ส่งค่าลับผ่านแชตหรือ commit ลง Git
สร้าง `LINE_USER_HMAC_SECRET` และ `AGENT_ADMIN_TOKEN` แยกกัน ด้วยคำสั่งนี้ครั้งละหนึ่งค่า:

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
```

เก็บ HMAC secret ให้คงที่ เพราะใช้ผูก LINE user กับบัญชีภายใน การเปลี่ยนค่าจะเปลี่ยนรหัสบัญชีภายใน
`APP_ENV=production` ปิด `/dev/chat`, `/dev/inspector`, `/dev/database`, `/docs`, `/redoc` และ `/openapi.json` (ตอบ 404); `/chat` ต้องใช้ admin bearer token
ค่าใดที่ไม่ใช่ `development` รวมถึงไม่ได้ตั้งค่า ถือเป็น production และ `docker-compose.yml` ตั้ง `APP_ENV=production` ไว้เองแล้ว
`LINE_MESSAGE_STYLE=flex` เปิดการ์ด หรือใช้ `text` เพื่อกลับเป็นข้อความและ Quick Reply

## 2. เอกสารความรู้

โหมด production อ่านเฉพาะเอกสาร `approved` ใน `app/knowledge_th.csv` เอกสารร่าง `mock_unreviewed` จะไม่ถูกนำมาตอบ
ต้องให้ผู้รับผิดชอบตรวจเนื้อหาและแหล่งข้อมูลก่อนเปลี่ยนสถานะเป็น approved โค้ดไม่ได้อนุมัติเนื้อหาให้โดยอัตโนมัติ
หาก KB ยังว่าง บอทไม่สามารถให้คำแนะนำหรือช่องทางฉุกเฉินที่ตรวจสอบแล้วได้ จึงต้องจัดการข้อนี้ก่อนเปิดรับผู้ใช้จริง

`APP_ENV=production` จะไม่ยอม start (RuntimeError ตอนเปิดบริการ) ถ้าเข้าเงื่อนไขข้อใดข้อหนึ่ง
- ไม่มีเอกสาร `category=emergency` ที่ `approved` มี `reviewed_by` และ `reviewed_at` และระบุเบอร์ทั้งในช่อง `hotline` และในหัวเรื่องหรือเนื้อหา ครบทั้ง 1669 และ 1784
- ตั้ง `KB_ALLOW_UNREVIEWED=1`

เบอร์ฉุกเฉินที่บอทส่งให้ผู้ใช้มาจากเอกสารเหล่านี้เท่านั้น LLM สร้างเบอร์เองไม่ได้
เมื่อ Gemini ล่ม หมดเวลา (`GEMINI_TIMEOUT_SECONDS`) หรือ API error บอทตอบข้อความสำรองแบบตายตัวพร้อม 1669 และ 1784
ระบบบันทึก event `extractor_unavailable` และเก็บข้อความนั้นไว้ (ตาราง `pending_turns` เก็บแค่ message_id ข้อความอยู่ใน `case_raw_messages` ตามนโยบายข้อมูลเดิม)
เมื่อ Gemini กลับมา ระบบประเมินข้อความที่ค้างให้อัตโนมัติตามลำดับที่ส่ง ครั้งเดียวต่อข้อความ แล้วส่งผลทาง push พร้อมช่องทางฉุกเฉินถ้าเคสเป็น Critical
- ลองใหม่หลัง 1, 2, 4 และ 8 นาที รวมไม่เกิน 5 ครั้ง ถ้ายังไม่ได้ จะแจ้งผู้ใช้ครั้งเดียวให้พิมพ์ใหม่ พร้อมช่องทางฉุกเฉิน
- ข้อความใหม่ที่ส่งมาระหว่างนั้นจะประมวลผลหลังข้อความที่ค้างเสมอ ถ้า Gemini ยังล่ม ข้อความใหม่ก็ถูกเก็บต่อคิว

## 3. เปิดบริการและ HTTPS

จากโฟลเดอร์หลักของโปรเจกต์:

```bash
export POSTGRES_PASSWORD=...   # ตัวอักษรและตัวเลข; volume เดิมต้องใช้รหัสเดิม
docker compose up -d --build
curl http://127.0.0.1:8010/health
```

Postgres ไม่เปิดพอร์ตออก host มีแค่ agent ที่เข้าถึงได้ผ่าน network ของ compose ส่วน container agent รันด้วย user ที่ไม่ใช่ root และมี HEALTHCHECK ที่เรียก `/health`

`/health` ตอบ 200 เมื่อฐานข้อมูลใช้ได้ และ 503 เมื่อเชื่อมต่อไม่ได้หรือ connection เต็ม (รอไม่เกิน 2 วินาที) ถ้า PostgreSQL restart ระบบจะเชื่อมต่อใหม่เองในคำขอถัดไป
Webhook ตรวจ signature บันทึก event ลงตาราง `webhook_inbox` แล้วตอบ 200 ทันที โดยไม่รอ Gemini ส่วนการประมวลผลทำใน worker (`LINE_WORKERS` ค่าเริ่มต้น 4)
- ข้อความของผู้ใช้คนเดียวกันจะประมวลผลตามลำดับ ส่วนผู้ใช้ต่างคนจะทำพร้อมกัน
- event ที่ได้ซ้ำจะไม่ทำ turn ซ้ำ เพราะผลแต่ละ event เก็บไว้ใน `webhook_receipts`
- ถ้า worker หรือ process ล่ม ระบบจะดึง event ที่ค้างกลับมาทำใหม่ตอนเริ่มบริการและทุก 15 วินาที (event ที่ค้างสถานะ processing เกิน 120 วินาที) ลองได้สูงสุด 3 ครั้ง แล้วจึงบันทึกเป็น failed
- ถ้า reply token ใช้ไม่ได้ (LINE ตอบ 400 เช่นหมดอายุหลัง restart) จะส่งแบบ push แทน ซึ่งนับรวมในโควตาข้อความของ LINE OA
- เมื่อทำเสร็จ ระบบจะลบข้อความของผู้ใช้ออกจาก `webhook_inbox`

PostgreSQL ใช้ connection pool ตั้งค่าด้วย `DB_POOL_SIZE` (ค่าเริ่มต้น 5), `DB_POOL_TIMEOUT_SECONDS` (5) และ `DB_STATEMENT_TIMEOUT_MS` (10000)

Compose ใช้ PostgreSQL พร้อม persistent volume จากนั้นตั้ง reverse proxy ของเซิร์ฟเวอร์ให้โดเมน HTTPS ชี้มายัง port 8010
Webhook ที่ตั้งใน LINE Developers คือ:

```text
https://YOUR-DOMAIN/line/webhook
```

การเปิด `/health` ได้บน localhost ยังไม่ยืนยันว่า LINE เข้าถึง HTTPS ภายนอกได้ ต้องใช้ Verify ของ LINE ทดสอบด้วย

## 4. ตั้งค่า LINE

ใน channel ของ LINE Official Account:

1. กรอก Webhook URL ด้านบน แล้วกด Verify
2. เปิด Use webhook และ webhook redelivery
3. ปิดข้อความตอบกลับอัตโนมัติและข้อความทักทายเดิมที่ซ้ำกับบอท
4. เพิ่มเพื่อนบัญชีทดสอบ บอทจะเริ่มด้วยการขอ consent
5. ทดสอบยินยอม → แจ้งเหตุ → แชร์หมุด → ชื่อ/เบอร์ → ตรวจสรุป → ยืนยัน

ปุ่มยินยอม/ยืนยัน/แก้ไขเป็นปุ่มในการ์ด Flex สีเขียวและสีรอง ส่วนแชร์หมุดเป็น Location Quick Reply ของ LINE โดยตรง
ปุ่มยังมี case_id และ draft_rev เดิม จึงปฏิเสธปุ่มจากสรุปฉบับเก่าได้
ข้อความยาวจะกลับเป็นข้อความธรรมดา เพื่อรักษาคำแนะนำครบถ้วน ไม่มีการย่อเนื้อหาทางการแพทย์ใน renderer
ยังมี Quick Reply กำกับการ์ดเพื่อให้กดตอบได้สะดวก

## 5. ตรวจข้อมูลหลังยืนยัน

Pipeline อ่าน `pipeline_confirmed_cases_v4` ใน PostgreSQL ได้เฉพาะ Confirmed Version เท่านั้น
`incident_priority` มีเพียง level และ reason; audit ของกฎอยู่ใน case_events
Draft, ชื่อ และเบอร์โทรไม่อยู่ใน view นี้ ข้อมูลติดต่อแยกใน `pipeline_case_contacts`
ถ้าใช้ role เดิม ให้ผู้ดูแล DB เพิ่มสิทธิ์อ่าน view v4 ให้ role ที่โครงการกำหนด

## ขอบเขตที่ยังต้องตรวจบนระบบจริง

ชุดทดสอบใช้ LINE transport จำลอง ไม่ได้ยืนยัน credential, DNS, ใบรับรอง HTTPS หรือหน้าตาบนอุปกรณ์จริง
ต้องลองบน LINE iOS/Android และตรวจพฤติกรรมเมื่อ LLM ตอบช้า ก่อนเปิดใช้งานในวงกว้าง
ปัจจุบันการประมวลผลยังใช้ lock เดียว จึงควรทดสอบโหลดตามจำนวนผู้ใช้จริง ไม่ควรเพิ่มหลาย worker เพื่อแก้คิวโดยไม่จัดการ case concurrency

อ้างอิง: [Flex Messages](https://developers.line.biz/en/docs/messaging-api/using-flex-messages/), [Quick Reply](https://developers.line.biz/en/docs/messaging-api/using-quick-reply/), [Webhook](https://developers.line.biz/en/docs/messaging-api/receiving-messages/)
