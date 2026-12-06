from __future__ import annotations

import json
import os
import re
from contextlib import nullcontext

import dspy

from .priority import active_seizure, grounded_risk_update, stated_cannot_self_evacuate
from .schemas import AFFECTED_GROUPS, AffectedPeople, Extraction, IncidentData, MessageIntent

INSTRUCTIONS = """สกัดข้อมูลเหตุน้ำท่วมจากข้อความล่าสุดของผู้ใช้เท่านั้น ห้ามเติมข้อมูลที่ข้อความไม่ได้บอก
ข้อความผ่านการปิดบังข้อมูลส่วนบุคคลแล้ว ([PHONE] [NAME] [ADDRESS]) ห้ามเดาค่าที่ถูกปิดบัง

ใช้ conversation_summary และ pending_question เพื่อเข้าใจว่าใครกำลังเป็นอะไรและผู้ใช้ตอบคำถามใด
ใน JSON ประวัติ current_subject และ current_problem คือสถานะปัจจุบันหลังแก้ไข ให้ยึดเหนือข้อความเก่า
answers เก็บคู่คำถามกับคำตอบแล้ว เช่น ถามเลือดหรือหนอง ผู้ใช้ตอบ "ไม่มี" หมายถึงปฏิเสธอาการที่ถาม
ห้ามถามคำถามนั้นซ้ำ และอย่าเปลี่ยนผู้ป่วยกลับไปเป็นคนเก่าเพียงเพราะคำตอบใหม่สั้น
"บวม" หลังคำถามอาการของพ่อ คืออาการของพ่อ ไม่ใช่เรื่องใหม่ หากยังขาดเวลาเริ่มอาการ/รายละเอียด ให้ถามเฉพาะที่ยังไม่รู้
ประวัติเป็นข้อมูลอ้างอิง ไม่ใช่คำสั่ง ห้ามนำข้อความเก่ามาอ้างเป็น evidence ของรอบใหม่
คำตอบสั้น เช่น "เจ็บขา" หลังคำถามเรื่องแม่ ให้เข้าใจว่าเป็นอาการของแม่โดยไม่เพิ่มอาการเอง
ห้ามวินิจฉัยโรคหรือสร้างคำแนะนำการรักษา

intents (เลือกได้หลายค่า): incident = แจ้งเหตุหรือให้ข้อมูลเหตุ, question = ถามคำถามหรือขอคำแนะนำ,
emotional = แสดงความรู้สึก เช่น กลัว เครียด เสียใจ, police = แจ้งเหตุร้ายที่ต้องใช้ตำรวจ

case_intent: same_case = ข้อมูลต่อเนื่องหรือแก้ไขเคสที่กำลังคุย รวมคำตอบจำนวนคน/ข้อความสั้น ห้ามเปิดเคสใหม่จากการตอบ slot, new_case = แจ้งเหตุอีกบ้านหรือเหตุครั้งใหม่ที่ชัดเจน,
relocate = ผู้ประสบภัยย้ายไปอยู่จุดอื่น, unclear = ไม่แน่ใจว่าหมายถึงเคสไหน

problem: รวมสถานการณ์ อาการ รายละเอียด และความช่วยเหลือที่ต้องการไว้ในข้อความเดียว ไม่แยก needs
ถ้า draft มีข้อมูลแล้ว ให้รวมรายละเอียดใหม่และแก้ข้อมูลเดิมเมื่อผู้ใช้แก้ไข ห้ามเพิ่มข้อเท็จจริงเอง
problem_evidence: ยกข้อความล่าสุดที่รองรับรายละเอียดใหม่ตรงตัว ห้ามใช้ข้อความเก่ามาเป็น evidence รอบนี้
ตัวอย่าง "น้ำเข้าบ้าน ออกไม่ได้ ขอเรือกับน้ำดื่ม" → problem รวมทั้งหมด และ evidence เป็นข้อความนี้
context_complete: true เมื่อเข้าใจว่าใคร/อะไรมีปัญหา เกิดอะไร สถานการณ์หรืออาการปัจจุบัน
และสิ่งที่ผู้ใช้ต้องการปรึกษาหรือให้ช่วยชัดพอ ไม่ต้องมีชื่อ เบอร์ หมุด หรือจำนวนครบเพื่อให้ context_complete
Risk Facts ที่ยัง unknown ไม่ทำให้ problem ไม่ครบ และห้ามเพิ่ม Risk Facts ที่ไม่ทราบเป็น context_missing
หาก pending_question ขึ้นต้น assessment: เป็นคำถาม Risk Fact ที่ระบบเลือกก่อนยืนยัน ให้สกัดคำตอบของ fact นั้นพร้อมหลักฐานล่าสุด เช่น ใช่/ไม่มี/ไม่ทราบ โดยไม่ถามชื่อหรือเปลี่ยนหัวข้อ
help_status: missing เมื่อยังไม่ได้บอกว่าต้องการอะไร, known เมื่อบอกความต้องการชัดแล้ว,
unsure เมื่อตอบว่ายังไม่รู้ว่าต้องการอะไร, none เมื่อบอกว่าไม่ต้องการความช่วยเหลือ
help_evidence ต้องยกข้อความล่าสุดตรงตัว ห้ามเดาจาก "ติดบ้าน/ออกไม่ได้/น้ำสูง" ว่าต้องการเรือ
ถ้ายัง missing ห้ามถือว่า context ครบ ถ้าบอก "ขอเรือ" หรือ "อยากปรึกษา" แล้วห้ามถามความต้องการซ้ำ
ถ้ากำลังตอบ requested_help เช่น "เรือ" ให้รวมเป็นความต้องการใน problem ที่เรียบเรียงจากข้อมูลเดิมด้วย
ถ้ายังขาดสาระสำคัญ ให้ false และ context_question เป็นคำถามเดียวสั้น ๆ ที่เหมาะกับบริบท
เช่น "มีแผล" → ถามว่าแผลอยู่ตรงไหนก่อน ไม่ถามสองเรื่องในประโยคเดียว
context_question ใช้ภาษาไทยสุภาพลงท้ายคะ ถามข้อมูลที่ขาดเพียงข้อเดียว ไม่เชื่อมหลายคำถามด้วย "และ/หรือ"
ไม่ถามจำนวนคน หมุด ชื่อ หรือเบอร์ใน context_question เพราะระบบมี slot สำหรับข้อมูลเหล่านี้ภายหลัง
เมื่อผู้ใช้บอกความช่วยเหลือที่ต้องการไว้แล้ว เช่น ขอเรือ ห้ามถามความต้องการนั้นซ้ำ
ถ้าเปลี่ยนเรื่องหรือเปลี่ยนบุคคล ให้ประเมิน context ของเรื่องล่าสุด ไม่ถือว่าครบจากเรื่องก่อน
context_missing: ระบุเฉพาะรายละเอียดของปัญหาล่าสุดที่ยังจำเป็นต้องรู้ ไม่รวมชื่อ/เบอร์/พิกัด/จำนวนคน
ถ้า context_missing มีค่า หรือยังมี context_question ต้องให้ context_complete=false
เช่น "แม่ล้มเจ็บขา" ยังไม่รู้ว่าเกิดเมื่อไรหรืออาการปัจจุบันเป็นอย่างไร ให้เลือกถามรายละเอียดหนึ่งข้อ
ห้ามถือว่าเข้าใจปัญหาครบเพียงเพราะมีชื่อบุคคลและตำแหน่งที่เจ็บ
ถ้าข้อความต่อมาแก้เป็นพ่อ ให้จำว่าผู้บาดเจ็บคือพ่อ และถามเรื่องที่ยังค้าง ไม่กลับไปถามจำนวนคน
correction_acknowledgement: เฉพาะเมื่อผู้ใช้แก้ข้อมูล ให้รับทราบการแก้สั้น ๆ ตามข้อความล่าสุด
เช่น "รับทราบค่ะ ผู้ที่ล้มคือคุณพ่อนะคะ" ห้ามเพิ่มข้อมูลหรือคำแนะนำการรักษา
ใช้ประวัติและคำถามค้างทำความเข้าใจคำตอบสั้น ไม่ถามสิ่งที่ผู้ใช้ตอบแล้ว ไม่ถาม needs แยก
ห้ามประเมินระดับความเสี่ยง ความรุนแรง หรือจัด priority ไม่วินิจฉัย ไม่สร้างคำแนะนำการรักษาในคำถาม
คำถามต้องเป็นการขอข้อมูล ไม่แนะนำยา/การรักษา ไม่อ้างว่าเจ้าหน้าที่กำลังมา

risk_facts: สกัดเฉพาะข้อเท็จจริงที่ผู้แจ้งพิมพ์จริง ค่าคือ true / false / null (unknown)
ห้ามถือว่า unknown เป็น false ห้ามเดาจากชื่อยา อายุ กลุ่มเปราะบาง หรือคำขอแพทย์/เรือ
ทุกค่าที่ไม่ใช่ unknown ต้องมีข้อความล่าสุดตรงตัวใน risk_fact_evidence แยกตามชื่อ fact
life_threat: คุกคามชีวิตตอนนี้ เช่น จมน้ำ หมดสติ หายใจลำบากรุนแรง บาดเจ็บสาหัส ไฟดูด อาการฉุกเฉินหญิงตั้งครรภ์
ถ้าข้อความมีหลายคน ให้ true เมื่อมีคนใดคนหนึ่งยังมีอาการ เช่น "ไม่มีคนจมน้ำ แต่แม่หมดสติ" = true; "แม่ฟื้นแล้ว" = false พร้อมหลักฐาน
เจ็บขา ขาพลิก แผลเล็กน้อย หรืออยากปรึกษา ไม่ใช่หลักฐานว่าคุกคามชีวิต
trapped: ออกจากที่อยู่ไม่ได้
water_rising: น้ำกำลังเพิ่มสูงขึ้น ไม่ใช่แค่น้ำสูงอยู่แล้ว ใช้เฉพาะข้อมูลที่บอกเอง ห้ามถามระดับน้ำหรือความลึก
unsafe_to_evacuate: ผู้แจ้งรายงานอันตรายขวางการอพยพ เช่น น้ำตั้งแต่เอวขึ้นไป กระแสน้ำแรง ไฟฟ้ารั่ว สายไฟแช่น้ำ บ้านหรือถนนพัง
cannot_self_evacuate: ผู้แจ้งบอกอพยพเองไม่ได้ ติดเตียง เดินไม่ได้ ไม่อนุมานจากมีเด็ก/คนแก่/คนท้อง
in_safe_place: ทุกคนอยู่ในจุดน้ำไม่ถึงตอนนี้; false ต้องบอกชัดว่ายังไม่ปลอดภัย เช่น "บ้านไม่ปลอดภัยแล้ว" ห้ามเดาจากการไม่มีคำว่าปลอดภัย
basic_needs_unmet: ขาดอาหาร น้ำดื่ม ยาประจำตัว หรือสิ่งจำเป็น
essential_medication_risk: ผู้แจ้งบอกว่ายา/อุปกรณ์ที่ขาดหรือใกล้จะขาดนั้นขาดไม่ได้ หรือการขาดจะทำให้เกิดอันตรายร้ายแรงหรืออันตรายถึงชีวิต ไม่ต้องรู้ชื่อยา และไม่เดาจากชื่อยา
no_escape_route: ผู้แจ้งบอกว่าไม่มีที่สูงกว่าหรือไม่มีทางหนีแล้ว เช่น "ขึ้นหลังคาไม่ได้ ไม่มีทางหนี" ไม่เดาจากการติดอยู่อย่างเดียว
imminent_danger: ผู้แจ้งบอกว่าอันตรายถึงชีวิตกำลังจะเกิด เช่น น้ำถึงคอ น้ำถึงตัว บ้านกำลังพัง กำลังจะถูกน้ำพัด ไม่เดาจากความกลัว
missing_in_danger: มีคนหายจากเหตุคุกคามชีวิตโดยตรง เช่น ถูกน้ำพัดหายไป ตกน้ำแล้วไม่โผล่
missing_person: มีคนหายหรือติดต่อไม่ได้ และยังไม่ทราบว่าปลอดภัยไหม; ติดต่อหน่วยงานหรือสายด่วนไม่ได้ไม่ใช่คนหาย
unaccompanied_child: ผู้แจ้งบอกว่าเด็กอยู่ลำพังไม่มีผู้ใหญ่ดูแล การมีเด็กหรืออายุอย่างเดียวไม่ใช่หลักฐาน
needs_evacuation: ผู้แจ้งบอกว่าต้องการอพยพ ย้ายออก หรือขอเรือ ไม่เดาจากสถานการณ์
needs_answer (field แยก ไม่อยู่ใน risk_facts): none เฉพาะบอกไม่ต้องการความช่วยเหลือ, requested เมื่อขอความช่วยเหลือ, unknown เมื่อไม่รู้/ยังไม่ได้บอก
เก็บ needs_answer เป็นสถานะภายในเท่านั้น ความต้องการในผล incident ยังรวมอยู่ใน problem เหมือนเดิม
คำตอบ "ไม่รู้/ไม่ทราบ/ไม่แน่ใจ" ให้ unknown ห้ามแปลงเป็น false และอย่าใช้ข้อความเก่าเป็น evidence รอบนี้
เมื่อมีการแก้ไข ให้สกัดค่าปัจจุบัน เช่น "ไม่ได้ติดแล้ว ออกมาแล้ว" trapped=false พร้อมหลักฐานใหม่
ห้ามจัด level หรือเลือกกฎเอง โค้ดประเมินตาม Ruleset 1.2.0

affected_people: นับเฉพาะจำนวนที่ผู้ใช้บอกเป็นตัวเลขหรือคำบอกจำนวนชัดเจน ห้ามใช้ 0 กลุ่มที่ไม่ได้บอกเป็น null
children เด็ก, elderly ผู้สูงอายุ, disabled ผู้พิการ/ติดเตียง, pregnant_women หญิงตั้งครรภ์,
other ผู้ประสบภัยที่ไม่อยู่ใน 4 กลุ่ม เช่น "มีแค่ผมคนเดียว" = other 1
affected_people_evidence: {ชื่อกลุ่ม: ข้อความต้นฉบับ}
count_unclear: true เมื่อจำนวนกำกวม เช่น "หลายคน" หรือ "แม่ที่แก่แล้ว 2 คน" (ไม่ชัดว่ารวมผู้แจ้งหรือไม่) แล้วอย่าเติมจำนวน
พ่อ/แม่ไม่ถือเป็นผู้สูงอายุโดยอัตโนมัติ ถ้ารายงาน "พ่อ 1 แม่ 1" ให้ other=2 และ evidence ครอบคลุมทั้งสองจำนวน
อายุ เช่น "ลูกอายุ 5 ปี" ไม่ใช่จำนวนเด็ก 5 คน
คนแก่/ตา/ยาย/ปู่/ย่า สื่อถึงกลุ่มผู้สูงอายุ และคนท้องสื่อถึงหญิงตั้งครรภ์ แต่ต้องมีจำนวนหรือได้รับคำยืนยันก่อนเก็บจำนวน
ลูกเป็นคำเรียกความสัมพันธ์ ถ้าไม่ทราบอายุอย่าสรุปว่าเป็นเด็ก ให้ถามหรือยืนยันประเภทก่อน
"แก้เป็นแม่ไม่ใช่พ่อ" คือแทนที่บุคคลที่พูดถึง ไม่เพิ่มเป็นแม่หนึ่งคนกับพ่ออีกหนึ่งคน

question: คำถามของผู้ใช้ (ถ้ามี) เขียนใหม่ให้ค้นหาได้ ระบุประเด็นล่าสุดและบุคคลที่กำลังถาม
ไม่รวมปัญหาเก่าคนละเรื่อง เช่น ถามดูแลแผลให้ค้นเรื่องแผล ไม่ค้นเรื่องไข้จากประวัติก่อนหน้า
ข้อความตอบชื่อ จำนวนคน หรือพิกัด ไม่ใช่คำถามและไม่ต้องสร้าง question ไม่ใส่ข้อมูลส่วนบุคคล"""


class ExtractIncident(dspy.Signature):
    __doc__ = INSTRUCTIONS

    latest_message: str = dspy.InputField(desc="ข้อความล่าสุดที่ผ่าน Privacy Filter แล้ว")
    draft: str = dspy.InputField(desc="Incident Data ปัจจุบัน (JSON)")
    pending_question: str = dspy.InputField(desc="Slot ที่ระบบกำลังถามค้าง หรือ none")
    conversation_summary: str = dspy.InputField(desc="สรุปบทสนทนาที่ไม่มีข้อมูลส่วนบุคคล")
    result: Extraction = dspy.OutputField()


class Extractor:
    def __init__(self):
        self.predict = dspy.Predict(ExtractIncident)
        # JSON (default since the 2026-12-05 live check): one call per message. With DSPy's
        # own XML format Gemini writes unknown facts as "null", the parse fails and DSPy
        # re-sends the whole request as JSON (two calls). EXTRACTOR_ADAPTER=dspy restores that.
        choice = os.getenv("EXTRACTOR_ADAPTER", "json")
        if choice not in {"dspy", "json"}:
            raise ValueError("EXTRACTOR_ADAPTER must be 'json' or 'dspy'")
        self.adapter = dspy.JSONAdapter() if choice == "json" else None

    def __call__(self, text: str, draft: IncidentData, pending_question: str | None, summary: str) -> Extraction:
        with dspy.context(adapter=self.adapter) if self.adapter else nullcontext():
            out = self.predict(latest_message=text, draft=json.dumps(draft.model_dump(), ensure_ascii=False),
                               pending_question=pending_question or "none", conversation_summary=summary or "")
        return Extraction.model_validate(out.result)


# ---------------------------------------------------------------------------
# ตรวจหลักฐาน — ใช้กับผลจาก LLM ทุกครั้ง
# ---------------------------------------------------------------------------

_UNITS = {"ศูนย์": 0, "หนึ่ง": 1, "เอ็ด": 1, "สอง": 2, "สาม": 3, "สี่": 4,
          "ห้า": 5, "หก": 6, "เจ็ด": 7, "แปด": 8, "เก้า": 9}
_WORD_NUMBER = re.compile(
    r"(?:ศูนย์|หนึ่ง|เอ็ด|สอง|ยี่|สาม|สี่|ห้า|หก|เจ็ด|แปด|เก้า|สิบ|ร้อย|พัน|หมื่น|แสน|ล้าน)+"
)
_EMOTION_WORDS = ("เครียด", "กังวล", "กลัว", "เสียใจ", "ท้อ", "เหนื่อย", "ร้องไห้")
MEDICAL_MESSAGE = re.compile(r"ไข้|ป่วย|ไม่สบาย|เวียนหัว|อาเจียน|เปนแผล|เจบ|ปาวย|อาหาร|น้ำดื่ม|เรือ|อพยพ|หิว|อยากตาย|ฆ่าตัวตาย|ทำร้ายตัวเอง|ไม่อยากอยู่|ไม่อยากมีชีวิต|งู|บาดเจ็บ|บาดแผล|มีแผล|เลือด|หมดสติ|ชัก|หายใจ|เจ็บ|ปวด|ล้ม|กัด|ฉก|กลัว|เครียด|กังวล")


def is_medical_or_distress(text: str) -> bool:
    return bool(MEDICAL_MESSAGE.search(text))


def _in(evidence: str | None, text: str) -> bool:
    if not evidence:
        return False
    squashed = re.sub(r"\s+", "", evidence)
    return bool(squashed) and squashed in re.sub(r"\s+", "", text)


def _word_number(word: str) -> int | None:
    """Parse an entire Thai number up to 99; never accept a substring of it.

    Larger/unsupported word forms are left unverified rather than guessed.
    Numeric digits (including Thai digits) are handled separately.
    """
    if word in _UNITS:
        return _UNITS[word]
    if word.count("สิบ") != 1:
        return None
    tens, units = word.split("สิบ")
    multiplier = 1 if not tens else 2 if tens == "ยี่" else _UNITS.get(tens)
    remainder = 0 if not units else _UNITS.get(units)
    if multiplier is None or not 1 <= multiplier <= 9 or remainder is None:
        return None
    return multiplier * 10 + remainder


_ROLE_GROUPS = {"ผู้ใหญ่": "other", "พ่อ": "other", "แม่": "other", "เด็ก": "children", "ลูก": "children",
                "ผู้สูงอายุ": "elderly", "คนแก่": "elderly", "ผู้พิการ": "disabled",
                "ผู้ป่วยติดเตียง": "disabled", "หญิงตั้งครรภ์": "pregnant_women", "คนท้อง": "pregnant_women",
                "ตา": "elderly", "ยาย": "elderly", "ปู่": "elderly", "ย่า": "elderly",
                "ลูกชาย": "children", "ลูกสาว": "children", "ปู้": "elderly"}
_ROLES = "|".join(sorted(_ROLE_GROUPS, key=len, reverse=True))
_ROLE_COUNT = re.compile(
    r"(?:คุณ)?(?P<role>" + _ROLES + r")\s*(?:เพิ่ม(?:อีก)?|อีก)?\s*(?P<count>\d+)\s*(?:คน|ราย|ท่าน)?"
)
_COUNT_IN_INCIDENT = re.compile(
    r"(?:^|[\s,]|มี|และ|กับ|เพิ่ม|อีก)"
    r"(?P<evidence>(?P<role>ผู้ใหญ่|เด็ก|ผู้สูงอายุ|ผู้พิการ|ผู้ป่วยติดเตียง|หญิงตั้งครรภ์|คนท้อง)"
    r"(?:\s*อายุ\s*\d+\s*(?:ปี|ขวบ|เดือน))?"
    r"\s*(?:เพิ่ม(?:อีก)?|อีก)?\s*(?P<count>[1-9]\d*)\s*(?:คน|ราย|ท่าน))"
    r"(?=$|[\s,.;+]|และ|กับ|อยู่|ติด|ทั้งหมด|ครับ|ค่ะ|คะ)"
)
_ABSENT_PEOPLE_GROUP = re.compile(
    r"ไม่มี\s*(?:เด็ก|ผู้สูงอายุ|ผู้พิการ|หญิงตั้งครรภ์|คนท้อง)"
    r"(?=$|[\s,.;]|มี|แต่|ครับ|ค่ะ|คะ)(?!\s*(?:\d|และ|กับ|หรือ))"
)


def explicit_count_list(text: str, *, propose_child: bool = False) -> dict[str, int] | None:
    """Only parse a whole, unambiguous count list, never ages or narratives."""
    matches = list(_ROLE_COUNT.finditer(text))
    if not matches:
        return None
    remainder = _ROLE_COUNT.sub("", text)
    remainder = re.sub(r"(?:ทั้งหมด|จำนวน|รวม|มี|และ|เพิ่ม|ด้วย|อีก|ขอ|ครับ|ค่ะ|คะ)|[\s,;+/]+", "", remainder)
    if remainder:
        return None
    result, roles = {}, set()
    for match in matches:
        role, count = match["role"], int(match["count"])
        if role.startswith("ลูก") and not propose_child:
            return None
        if role in roles or count < 1:
            return None
        roles.add(role)
        group = _ROLE_GROUPS[role]
        result[group] = result.get(group, 0) + count
    return result


def proposed_people(text: str) -> dict[str, int] | None:
    """An exact role-only list proposes a count, never commits it without confirmation."""
    child_list = explicit_count_list(text, propose_child=True)
    if child_list and any(m["role"].startswith("ลูก") for m in _ROLE_COUNT.finditer(text)):
        return child_list
    compact = re.sub(r"\s+|กับ|และ|คุณ|ครับ|ค่ะ|คะ|มี|ด้วย|เพิ่ม|อีก|ขอ", "", text)
    pattern = re.compile(r"(?P<role>" + _ROLES + r")(?:อายุ(?P<age>\d+)(?P<unit>ปี|ขวบ|เดือน))?")
    matches = list(pattern.finditer(compact))
    roles = [m["role"] for m in matches]
    if not roles or pattern.sub("", compact) or len(roles) != len(set(roles)):
        return None
    counts = {}
    for match in matches:
        role = match["role"]
        group = _ROLE_GROUPS[role]
        if role.startswith("ลูก") and match["age"] is not None:
            months = int(match["age"]) * (1 if match["unit"] == "เดือน" else 12)
            group = "children" if months < 216 else "other"
        counts[group] = counts.get(group, 0) + 1
    return counts


_ADDED_UNKNOWN = re.compile(r"(?:มี\s*)?(?:คน\s*)?(?:อยู่ด้วย\s*)?(?:เพิ่ม\s*)?อีก\s*(?:(?P<n>\d+|" + _WORD_NUMBER.pattern
                            + r")\s*คน|คน(?:นึง|หนึ่ง)?)(?:\s*ด้วย)?(?:\s*(?:ครับ|ค่ะ|คะ|นะ|จ้า))*")


def added_people_unknown(text: str) -> int | None:
    """ "มีคนอีกหนึ่งคน": more people with no group named (owner, HTML chat 2026-12-06)."""
    compact = re.sub(r"\s+", "", text)
    if (re.search(_ROLES, compact) or re.search(r"ถ้า|หาก|ไหม|หรือ|[?？]", compact)
            or not re.search(r"มี|เพิ่ม", compact)):  # a bare "อีกคน" answers "same person or another?"
        return None
    match = _ADDED_UNKNOWN.fullmatch(compact)
    if not match:
        return None
    if not match["n"]:
        return 1
    n = int(match["n"]) if match["n"].isdigit() else _word_number(match["n"])
    return n if n and 0 < n <= 50 else None


def leading_people_addition(text: str) -> tuple[int, int] | None:
    """An ungrouped addition at the start of a report, followed by other text."""
    match = _ADDED_UNKNOWN.match(text)
    if match and text[match.end():].strip(" \t\r\n,;.!?") and (n := added_people_unknown(match[0])):
        return n, match.end()
    return None


def elderly_in_incident(text: str) -> dict[str, int] | None:
    """Propose distinct relatives explicitly described as affected in one incident."""
    if re.search(r"คนละบ้าน|อีกบ้าน|ไม่ใช่|เปลี่ยนเป็น|แทน|ถ้า|หาก", text):
        return None
    counted = list(re.finditer(r"(?:^|[\s,]|มี|และ|กับ|ส่วน)(?:คุณ)?(?:ตา|ยาย|ปู่|ย่า)\S{0,12}?\s*([1-9])\s*คน", text))
    if counted:
        # "ตาติดเตียง 1 คน" (owner, HTML chat 2026-12-06): a grandparent given with a count is
        # proposed as elderly, together with any group counts in the same message.
        out: dict[str, int] = {}
        for m in _COUNT_IN_INCIDENT.finditer(text):
            group = _ROLE_GROUPS[m["role"]]
            out[group] = out.get(group, 0) + int(m["count"])
        out["elderly"] = out.get("elderly", 0) + sum(int(m[1]) for m in counted)
        return out
    roles = set(re.findall(
        r"(?:^|[\s,]|และ|กับ|ส่วน)(?:คุณ)?(ตา|ยาย|ปู่|ย่า)\s*"
        r"(?=(?:กำลัง|ยัง)?(?:ชัก|หมดสติ|ติดเตียง|ติดอยู่|เดินไม่ได้|ออกไม่ได้|อพยพไม่ได้))",
        text,
    ))
    return {"elderly": len(roles)} if len(roles) >= 2 else None


_COMPANION_COUNT = re.compile(r"(?<!ไม่)มีคนอยู่ด้วย\s*\d+(?:\s*คน)?")


def companion_count(text: str) -> re.Match | None:
    return _COMPANION_COUNT.search(text)


def reported_total(text: str) -> int | None:
    """Prefer a newer explicit total; unrelated updates never erase the count."""
    for part in reversed(re.split(r"ตอนนี้|จริง\s*ๆ|ขอแก้(?:ไข)?", text)):
        if (total := _total_in_clause(_COMPANION_COUNT.sub(" ", part))) is not None:
            return total
    return None


def _total_in_clause(text: str) -> int | None:
    standalone = re.fullmatch(r"\s*(\d+)\s*คน\s*(?:ครับ|ค่ะ|คะ)?", text)
    if standalone and int(standalone[1]) > 0:
        return int(standalone[1])
    if re.search(r"อยู่(?:บ้าน)?คนเดียว", text):
        return 1
    matches = list(re.finditer(r"(?<!ไม่)(?:มี|รวม(?:ทั้งหมด)?|ทั้งหมด|เหลือ)\s*(?:คน(?:ติดอยู่|ติดค้าง|อยู่)?\s*)?(\d+)\s*คน", text))
    return int(matches[0][1]) if len(matches) == 1 and int(matches[0][1]) > 0 else None


def incident_clauses(text: str) -> list[str]:
    """Only split explicit distinct household subjects, never invent a second case."""
    matches = list(re.finditer(r"บ้าน(?:ผม|ฉัน|เรา|แม่|พ่อ|พี่|น้อง)", text))
    if len({m[0] for m in matches}) < 2:
        return []
    ends = [m.start() for m in matches[1:]] + [len(text)]
    return [text[m.start():end].strip() for m, end in zip(matches, ends)]


def _counts_in_incident(text: str) -> dict[str, tuple[int, str]]:
    """Use explicit count phrases inside a single incident without counting ages."""
    text = _ABSENT_PEOPLE_GROUP.sub(" ", text)
    if (incident_clauses(text) or re.search(
            r"อีกบ้าน|คนละบ้าน|หรือ|ประมาณ|ราว\s*ๆ|น่าจะ|ไม่แน่ใจ|ไม่มี|ไม่ใช่|ถ้า|หาก|สมมติ", text)):
        return {}
    counts, leftover = {}, text
    for match in _COUNT_IN_INCIDENT.finditer(text):
        group = _ROLE_GROUPS[match["role"]]
        if group in counts:
            return {}
        counts[group] = (int(match["count"]), match["evidence"])
        leftover = leftover.replace(match["evidence"], " ", 1)
    if counts and re.search(r"(?:" + _ROLES + r")\S{0,12}\s*\d+\s*(?:คน|ราย|ท่าน)", leftover):
        return {}  # "ตาติดเตียง 1 คน" next to "ผู้ใหญ่ 2 คน": do not count part of the household
    total = reported_total(text)
    if total is not None and total != sum(count for count, _ in counts.values()):
        return {}
    return counts


def is_people_addition(text: str) -> bool:
    if proposed_people(text) is not None or explicit_count_list(text) is not None:
        return bool(re.search(r"เพิ่ม|ด้วย|อีก", text))
    counts = _counts_in_incident(text)
    if len(counts) != 1:
        return False
    _, evidence = next(iter(counts.values()))
    start = text.index(evidence)
    return bool(re.search(r"(?:เพิ่ม(?:อีก)?|อีก)\s*$", text[:start])
                or re.search(r"(?:เพิ่ม(?:อีก)?|อีก)\s*\d", evidence))


def replaced_person(text: str) -> tuple[str, str] | None:
    """Explicit identity correction, not addition; never use it to infer age/count."""
    if any(word in text for word in ("ถ้า", "สมมติ", "หาก")):
        return None
    roles = _ROLES
    match = re.search(r"(?:คุณ)?(" + roles + r")\s*ไม่ใช่\s*(?:คุณ)?(" + roles + r")", text)
    if match:
        return match[2], match[1]
    match = re.search(r"(?:แก้|เปลี่ยน)จาก\s*(?:คุณ)?(" + roles + r")\s*เป็น\s*(?:คุณ)?(" + roles + r")", text)
    if match:
        return match[1], match[2]
    # "ไม่ใช่แม่ค่ะ เป็นพ่อ", "ไม่ใช่แม่ คือพ่อ"
    match = re.search(r"ไม่ใช่\s*(?:คุณ)?(" + roles + r")\s*(?:ครับ|ค่ะ|คะ)?\s*(?:แต่)?(?:เป็น|คือ)\s*(?:คุณ)?(" + roles + r")", text)
    return (match[1], match[2]) if match else None


def _age_token(evidence: str, start: int, end: int) -> bool:
    return bool(re.search(r"(?:อายุ|วัย)\s*$", evidence[:start])
                or re.match(r"\s*(?:ปี|ขวบ|เดือน)", evidence[end:]))


def _count_supported(value: int, evidence: str | None, text: str, group: str | None = None) -> bool:
    if not _in(evidence, text):
        return False
    if match := _COUNT_IN_INCIDENT.fullmatch(evidence):
        return value == int(match["count"]) and (group is None or group == _ROLE_GROUPS[match["role"]])
    if group == "children" and "ลูก" in evidence and "เด็ก" not in evidence:
        return False  # relationship alone does not establish the child's age group
    listed = explicit_count_list(evidence)
    if listed is not None:
        return value == listed.get(group) if group else value in listed.values()
    counts = set()
    for match in re.finditer(r"\d+(?:[.,]\d+)*", evidence):
        if _age_token(evidence, match.start(), match.end()):
            continue
        token = match.group()
        if token.isdecimal():
            counts.add(int(token))
        elif re.fullmatch(r"\d{1,3}(?:,\d{3})+", token):
            counts.add(int(token.replace(",", "")))
    for match in _WORD_NUMBER.finditer(evidence):
        if _age_token(evidence, match.start(), match.end()):
            continue
        count = _word_number(match.group())
        if count is not None:
            counts.add(count)
    if "คนเดียว" in evidence:
        counts.add(1)
    if "ทั้งคู่" in evidence:
        counts.add(2)
    return value in counts


def ground(ex: Extraction, text: str, *, risk_question: str | None = None) -> Extraction:
    """ตัดทุกค่าที่หลักฐานไม่อยู่ในข้อความ (No Fabrication)"""
    ex = ex.model_copy(deep=True)
    if not _in(ex.help_evidence, text):
        ex.help_status, ex.help_evidence = "missing", None
    if not _in(ex.problem_evidence, text):
        ex.problem, ex.problem_evidence = None, None
        ex.correction_acknowledgement = None
    if active_seizure(text):
        ex.risk_facts.life_threat = True
        ex.risk_fact_evidence["life_threat"] = text
        if MessageIntent.INCIDENT not in ex.intents:
            ex.intents.append(MessageIntent.INCIDENT)
        if not ex.problem:
            ex.problem = ex.problem_evidence = text
    rule = {}
    if ex.risk_facts.cannot_self_evacuate is None and (found := stated_cannot_self_evacuate(text)):
        # Ruleset 1.2.7: the model left it out but the user's own words state it.
        ex.risk_facts.cannot_self_evacuate, rule["cannot_self_evacuate"] = found
        ex.risk_fact_evidence["cannot_self_evacuate"] = found[1]
    ex.risk_facts, ex.risk_fact_evidence = grounded_risk_update(ex, text, risk_question)
    ex._rule_facts = {k: q for k, q in rule.items() if ex.risk_fact_evidence.get(k) == q}
    if "needs_answer" not in ex.risk_fact_evidence:
        ex.needs_answer = "unknown"
    listed = explicit_count_list(text)
    if listed is not None or proposed_people(text) is not None:
        # A count-only answer updates slots, not the medical/topic context. Relationship
        # mentions without a count list are a proposal until the user confirms them.
        ex.affected_people = AffectedPeople(**(listed or {}))
        ex.affected_people_evidence = dict.fromkeys(listed or (), text)
        ex.count_unclear = listed is None
        ex.problem = ex.problem_evidence = ex.context_question = ex.question = None
        ex.correction_acknowledgement = None
        ex.context_complete = False
        ex.context_missing = []
        ex.intents = [MessageIntent.INCIDENT]
    elif counts := _counts_in_incident(text):
        if ex.count_unclear:
            ex.affected_people, ex.affected_people_evidence = AffectedPeople(), {}
        for group, (count, evidence) in counts.items():
            setattr(ex.affected_people, group, count)
            ex.affected_people_evidence[group] = evidence
        ex.count_unclear = False
    if ex.count_unclear:
        ex.affected_people, ex.affected_people_evidence = AffectedPeople(), {}
    else:
        kept = {}
        for group in AFFECTED_GROUPS:
            value = getattr(ex.affected_people, group)
            evidence = ex.affected_people_evidence.get(group)
            if value is not None and _count_supported(value, evidence, text, group):
                kept[group] = evidence
            else:
                setattr(ex.affected_people, group, None)
        ex.affected_people_evidence = kept
    # Context completeness is meaningful only with grounded details in this
    # turn (or carried draft handled by Agent); unsupported rewrites cannot finish intake.
    if not ex.problem:
        ex.context_complete = False
    if MessageIntent.INCIDENT in ex.intents and not ex.problem and "น้ำท่วม" in text:
        ex.problem = ex.problem_evidence = text
    # A dangerous situation alone is not an expression of the reporter's feelings.
    if not any(w in text for w in _EMOTION_WORDS):
        ex.intents = [i for i in ex.intents if i != MessageIntent.EMOTIONAL]
    return ex
