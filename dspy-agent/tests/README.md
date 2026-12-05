# ชุดทดสอบระบบ

รันจากโฟลเดอร์หลักของโปรเจกต์ ติดตั้ง `dspy-agent/requirements-test.txt` ใน Python environment ที่ใช้ทดสอบก่อน

```bash
python -m pytest dspy-agent/tests -q
node dspy-agent/tests/web_checks.cjs
```

pytest ไม่เรียก LLM และไม่ส่งข้อความ LINE ใช้ SQLite ในหน่วยความจำ
ถ้าไม่กำหนด `VERIFICATION_POSTGRES_URL` จะข้าม integration tests ของ PostgreSQL
หากต้องการทดสอบ PostgreSQL ให้ใช้ DB ชั่วคราวชื่อ `verification` เท่านั้น แต่ละเทสสร้างและลบ schema ของตัวเอง ห้ามชี้ไปฐานข้อมูลใช้งานจริง

เทสกฎตรวจค่า true/false/unknown ครบ 6,561 ชุด ร่วมกับเคส L1, หลักฐาน, คำปฏิเสธ, จำนวนคน, ชื่อ/เบอร์,
หลายบ้าน, ปุ่มเก่า, การยืนยันซ้ำ, privacy, API, webhook ที่ส่งพร้อมกัน, Docker, draft reminders และขอบเขตข้อความ LINE

## ทดสอบ Gemini จริงแบบ opt-in

```bash
python dspy-agent/tests/live_extraction_checks.py
python dspy-agent/tests/live_checks.py
```

อ่าน key จาก `dspy-agent/.env` หรือ `lab/1/.env` โดยไม่แสดงค่า เรียก API จริงและมีค่าใช้จ่าย ใช้เฉพาะข้อความ/ข้อมูลติดต่อสมมติ ไม่ส่งข้อความเข้า LINE
ผลอยู่ใน `reports/live-extraction-results.json` และ `reports/live-conversation-results.json`
KB ที่ใช้ในบทสนทนาจำลองเปิดเอกสารร่างได้เพื่อทดสอบ flow จึงไม่ใช่การรับรองความถูกต้องทางการแพทย์หรือการอนุมัติเอกสาร

รายงานการทดสอบรอบล่าสุดอยู่ที่ [verification-latest.md](../../reports/verification-latest.md)

Phase 3 (production compose, isolated, no real Gemini or LINE): `bash dspy-agent/tests/phase3/run_phase3.sh > reports/phase3-run.jsonl` (needs Docker; creates and removes its own `verification` database)
