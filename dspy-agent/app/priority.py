"""Project-defined incident response priority (not flood severity). Rule table and changelog: README.md."""
from __future__ import annotations

import re

from .schemas import CasePriority, Extraction, RiskFacts, now_bkk, requested_help_from_text

RULESET_VERSION = "1.2.8"  # any rule or grounding change needs owner approval and a version bump
INSUFFICIENT_REASON = "ข้อมูลไม่เพียงพอสำหรับการประเมิน"

# Evidence must report the fact itself; age, family roles and drug names alone
# cannot support a risk fact. This is a conservative gate, not a clinical model.
_ANCHORS = {
    "life_threat": r"จมน้ำ|หมดสติ|ไม่รู้สึกตัว|ไม่ตอบสนอง|ไม่หายใจ|หายใจ(?:ไม่ออก|ลำบากรุนแรง|ลำบากมาก)|บาดเจ็บสาหัส|เลือดออกไม่หยุด|เสียเลือดมาก|ตกเลือด|ชัก|ไฟ(?:ฟ้า)?(?:ดูด|ช็อต|ช๊อต)|ภาวะคุกคามชีวิต|อาการฉุกเฉิน",
    "trapped": r"ออกมาได้แล้ว|ออกจากบ้านได้แล้ว|ติด(?:อยู่|ค้าง|ในบ้าน|บ้าน)|ออก(?:จาก[^ ]{0,25})?ไม่ได้|ออกไม่ไหว",
    "water_rising": r"น้ำ.{0,20}(?:เพิ่ม|ขึ้น|สูงขึ้น)|ระดับน้ำ.{0,15}(?:เพิ่ม|ขึ้น)",
    "unsafe_to_evacuate": r"น้ำ.{0,15}(?:เอว|อก|คอ|เหนือหัว|เชี่ยว|ไหลแรง)|กระแสน้ำแรง|อันตราย.{0,15}อพยพ|อพยพ.{0,15}(?:อันตราย|ไม่ปลอดภัย)|ไฟ(?:ฟ้า)?รั่ว|สายไฟ.{0,15}(?:ขาด|ตก|แช่|จม|ลงน้ำ)|(?:บ้าน|ตึก|อาคาร|สะพาน|ถนน|กำแพง).{0,10}(?:พัง|ถล่ม|ทรุด|ขาด)",
    "cannot_self_evacuate": r"ติดเตียง|เดิน(?:เอง)?ไม่(?:ได้|ไหว)|อพยพ(?:เอง)?ไม่ได้|เคลื่อนย้าย(?:เอง)?ไม่ได้|ช่วย(?:เหลือ)?ตัวเองไม่ได้",
    "in_safe_place": r"ทุกคน.{0,40}(?:ปลอดภัย|น้ำไม่ถึง)|ทั้งหมด.{0,40}(?:ปลอดภัย|น้ำไม่ถึง)|ยังไม่(?:อยู่ในจุด)?ปลอดภัย|ไม่ได้อยู่ในจุดปลอดภัย|ไม่อยู่ในจุดปลอดภัย|น้ำถึงตัว|(?:บ้าน|ตรงนี้|ที่นี่|ที่พัก|จุดนี้|ที่อยู่).{0,10}ไม่ปลอดภัย|(?<!ไม่)(?<!ค่อย)(?<!ได้)ปลอดภัยดี",
    "basic_needs_unmet": r"ขาด|หมด|ไม่มี|ไม่พอ|ไม่เหลือ|ยังไม่ได้|ต้องการ|ขอ",
    "essential_medication_risk": r"(?:ยา|อุปกรณ์|เครื่อง|ออกซิเจน).{0,60}(?:ขาดไม่ได้|อันตรายร้ายแรง|จำเป็นต่อชีวิต|เสียชีวิต|อันตราย(?:ถึง|ต่อ)ชีวิต|ถึงแก่ชีวิต|ถึงตาย)|(?:ขาดไม่ได้|อันตรายร้ายแรง|จำเป็นต่อชีวิต|อันตราย(?:ถึง|ต่อ)ชีวิต).{0,40}(?:ยา|อุปกรณ์|เครื่อง|ออกซิเจน)",
    # 1.2.0 facts. Vulnerable groups alone never satisfy these anchors.
    "no_escape_route": r"ไม่มีทาง(?:หนี|ออก|ไป)|หมดทางหนี|หนี(?:ไป(?:ไหน|ที่ไหน))?ไม่ได้|ไม่มีที่(?:สูง|หนี|ให้หนี|ไป)|ขึ้น(?:หลังคา|ที่สูง|ชั้น(?:สอง|บน))ไม่ได้",
    "imminent_danger": r"น้ำ.{0,15}(?:ถึงคอ|ท่วมหัว|เหนือหัว|มิดหัว|ท่วมมิด|ถึงหลังคา|ถึงเพดาน)|น้ำถึงตัว|(?:บ้าน|ตึก|อาคาร|หลังคา).{0,10}(?:กำลัง(?:จะ)?)?(?:พัง|ถล่ม|ทรุด)|กำลังจะ(?:จม|ถูกน้ำพัด|โดนน้ำพัด)|จะ(?:จมน้ำ|ตาย)แล้ว",
    "missing_in_danger": r"น้ำ(?:พัด|ซัด).{0,10}(?:หาย|ไป)|ตกน้ำ.{0,20}(?:หาย|ไม่โผล่|ไม่เจอ)|จมน้ำ.{0,10}(?:หาย|ไม่โผล่|ไม่เจอ)|หายไป(?:ใน|กับ)(?:กระแส)?น้ำ",
    "missing_person": r"(?:พ่อ|แม่|ลูก|ยาย|ปู่|ย่า|เด็ก|น้อง|พี่|สามี|ภรรยา|เมีย|ผัว|หลาน|ป้า|ลุง|เพื่อน|คน)\S{0,10}หาย(?:ไป|ตัว)|ติดต่อ\S{0,4}(?:พ่อ|แม่|ลูก|ยาย|ปู่|ย่า|น้อง|พี่|สามี|ภรรยา|หลาน|ป้า|ลุง|เพื่อน|ครอบครัว|ญาติ)\S{0,8}(?:ไม่ได้|ไม่ติด)|โทรหา\S{0,10}ไม่ติด|ตามหา\S{0,15}ไม่เจอ|ขาดการติดต่อ|ไม่รู้ว่า.{0,15}อยู่(?:ที่)?ไหน",
    "unaccompanied_child": r"(?:เด็ก|ลูก|หลาน|น้อง).{0,30}(?:อยู่(?:บ้าน)?(?:คนเดียว|ลำพัง)|ไม่มีผู้ใหญ่)|(?:อยู่ลำพัง|อยู่คนเดียว).{0,10}เด็ก",
    "needs_evacuation": r"(?:ต้องการ|ต้อง|อยาก|ขอ)(?:ให้ช่วย)?(?:อพยพ|ย้ายออก|ออกจาก(?:บ้าน|ที่นี่|ตรงนี้)|ไปจุดปลอดภัย|ไปศูนย์อพยพ)|(?:ขอ|ต้องการ)เรือ|ช่วยพา.{0,15}ออก",
}
# "ไม่รู้สึกตัว" (unconscious) and "ไม่รู้จะทำยังไง" (panic) are not uncertainty.
_UNCERTAIN = re.compile(r"ไม่รู้(?!สึก|จะทำ|ต้องทำ|ว่า.{0,15}อยู่(?:ที่)?ไหน)|ไม่ทราบ|ไม่แน่ใจ|สมมติ|อาจจะ|น่าจะ|เสี่ยงที่จะ")
_QUESTION = re.compile(r"ไหม|หรือเปล่า|หรือไม่|[?？]")
_PROPERTY_DROWNING = r"(?:บ้าน|รถ|ถนน|สิ่งของ|ทรัพย์สิน)จมน้ำ"
_PERSON_DROWNING = r"คนจมน้ำ|พ่อจมน้ำ|แม่จมน้ำ|ลูกจมน้ำ|เด็กจมน้ำ|ผมจมน้ำ"
_BASIC_ITEMS = re.compile(r"อาหาร|น้ำดื่ม|ยา|สิ่งจำเป็น|ของจำเป็น|อุปกรณ์การแพทย์|นม|ผ้าอ้อม")
_FALSE_REPORTS = {
    "life_threat": r"ไม่มี(?:ภาวะคุกคามชีวิต|อาการฉุกเฉิน|คนหมดสติ|คนจมน้ำ)|ไม่ได้(?:จมน้ำ|หมดสติ|บาดเจ็บสาหัส)|(?<!ไม่)(?<!ยังไม่)(?:ฟื้นแล้ว|รู้สึกตัว(?:ดี)?แล้ว|ได้สติแล้ว|หายใจ(?:ได้)?(?:ปกติ|สะดวก)(?:แล้ว)?|หายใจได้แล้ว)",
    "trapped": r"ไม่ได้ติด|ไม่ติด|ไม่มีคนติด|ออก(?:มา|จากบ้าน)?ได้(?:แล้ว)?",
    "water_rising": r"น้ำ.{0,20}(?:ไม่(?:ได้)?(?:เพิ่ม|สูงขึ้น|ขึ้น)|คงที่|ลดลง)",
    "unsafe_to_evacuate": r"อพยพได้อย่างปลอดภัย|ไม่มีอันตราย.{0,15}อพยพ|น้ำ.{0,12}ยังไม่ถึงเอว",
    "cannot_self_evacuate": r"อพยพเองได้|เดิน(?:ได้เอง|เองได้)|ช่วย(?:เหลือ)?ตัวเองได้",
    "in_safe_place": r"ยังไม่(?:อยู่ในจุด)?ปลอดภัย|ไม่ได้อยู่ในจุดปลอดภัย|ไม่อยู่ในจุดปลอดภัย|น้ำถึงตัว|(?:บ้าน|ตรงนี้|ที่นี่|ที่พัก|จุดนี้|ที่อยู่).{0,10}ไม่ปลอดภัย",
    "basic_needs_unmet": r"ไม่(?:ได้)?ขาด|มี.{0,30}(?:อาหาร|น้ำดื่ม|สิ่งจำเป็น).{0,20}(?:เพียงพอ|ครบ)|ไม่มีสิ่งจำเป็นที่ขาด"
                         r"|(?<!ไม่)ได้(?:รับ)?(?:อาหาร|น้ำดื่ม|ถุงยังชีพ|ของ|ยา|นม|ผ้าอ้อม).{0,20}แล้ว"
                         r"|(?:อาหาร|น้ำดื่ม|ถุงยังชีพ|ของ).{0,10}(?<!ไม่)(?:มา)?ถึงแล้ว",
    # 1.2.7 (owner): a changed request ("ไม่เอาอาหารแล้ว", "เปลี่ยนจากขออาหารเป็นขอเรือ") is not
    # evidence that the shortage is solved; only receiving it is.
    "essential_medication_risk": r"ไม่(?:ได้|มี)?อันตราย(?:ถึง|ต่อ)ชีวิต|ไม่ถึง(?:ตาย|แก่ชีวิต)|ไม่ใช่ยาที่ขาดไม่ได้|ขาดยา.{0,20}ไม่(?:มี)?อันตราย|ไม่มียาที่ขาดไม่ได้|ไม่(?:ได้)?มีความเสี่ยงร้ายแรง|ได้ยา(?:แล้ว|ครบแล้ว)",
    "no_escape_route": r"(?<!ไม่)มีทาง(?:หนี|ออก)|(?<!ไม่)(?:หนี|ขึ้น(?:หลังคา|ที่สูง|ชั้น(?:สอง|บน)))ได้",
    "imminent_danger": r"น้ำ.{0,15}ยังไม่ถึง(?:คอ|ตัว|หลังคา)|(?:บ้าน|ตึก|อาคาร|หลังคา).{0,10}ไม่(?:ได้)?(?:พัง|ถล่ม|ทรุด)",
    "missing_in_danger": r"เจอ(?:ตัว)?แล้ว|ช่วยขึ้นมาได้|กลับมาแล้ว",
    "missing_person": r"เจอ(?:ตัว)?แล้ว|เจอ\S{0,8}แล้ว|ติดต่อได้แล้ว|โทรติดแล้ว|กลับมาแล้ว",
    "unaccompanied_child": r"มีผู้ใหญ่(?:อยู่)?ด้วย|ไม่ได้อยู่(?:คนเดียว|ลำพัง)|อยู่กับ(?:พ่อ|แม่|ผู้ใหญ่|ยาย|ตา|ปู่|ย่า|ญาติ)",
    "needs_evacuation": r"ไม่(?:ต้องการ|ต้อง|อยาก)(?:ให้ช่วย)?(?:อพยพ|ย้าย|ออก)|ไม่ขอเรือ",
}

# Answers to the system's own 1.2.0 assessment questions (question text, fact,
# answer meaning true, answer meaning false). Other short answers stay unknown.
_POLITE_END = r"(?:ครับ|ค่ะ|คะ|ค่า|จ้า)?"
_ASKED = (
    ("life_threat", r"ขอยืนยันเพื่อความปลอดภัย.*มีอาการแบบนั้นอยู่จริงไหม", r"ใช่|มี|จริง|ใช่แล้ว|ยังเป็นอยู่", r"ไม่ใช่|ไม่มี|ไม่|เปล่า|ไม่จริง"),
    ("missing_in_danger", r"ขอยืนยันเพื่อความปลอดภัย.*ยังหาตัวไม่เจอใช่ไหม", r"ใช่|ยัง|ยังไม่เจอ|ใช่แล้ว", r"ไม่ใช่|เจอแล้ว|ไม่"),
    ("no_escape_route", r"หนีไปที่สูง", r"(?:หนี)?ไม่ได้(?:แล้ว)?|ไม่มี(?:ทาง)?", r"(?:ยัง)?(?:หนี)?ได้"),
    ("imminent_danger", r"อันตรายที่อาจถึงชีวิต", r"ใช่|มี", r"ไม่มี|ไม่|เปล่า"),
    ("unsafe_to_evacuate", r"ทางออก.{0,30}อันตราย", r"ใช่|มี", r"ไม่มี|ไม่|เปล่า"),
)
_SAFE_NEGATED = re.compile(r"ไม่\S{0,6}ปลอดภัย")
MEDICAL_FACTS = ("life_threat", "essential_medication_risk")

# life_threat: negations and recoveries cancel only the same person + symptom,
# and only earlier statements; a later report of danger stays in force.
_PERSON = r"พ่อ|แม่|ลูก|ตา(?=กำลัง|ยัง|ไม่|หยุด|ชัก|หมดสติ|ติดเตียง)|ยาย|ปู่|ย่า|เด็ก|น้อง|พี่|สามี|ภรรยา|เมีย|ผัว|หลาน|ป้า|ลุง|เพื่อน|ผม|หนู|ฉัน|ดิฉัน"
_LT_SYMPTOMS = {
    "drowning": r"จมน้ำ",
    "unconscious": r"หมดสติ|ไม่รู้สึกตัว|ไม่ตอบสนอง|สลบ",
    "breathing": r"ไม่หายใจ|หายใจ(?:ไม่ออก|ลำบากรุนแรง|ลำบากมาก)",
    "bleeding": r"บาดเจ็บสาหัส|เลือดออกไม่หยุด|เสียเลือดมาก|ตกเลือด",
    "seizure": r"ชัก",
    "electric": r"ไฟ(?:ฟ้า)?(?:ดูด|ช็อต|ช๊อต)",
    "general": r"ภาวะคุกคามชีวิต|อาการฉุกเฉิน",
}
_LT_RECOVERY = {
    "unconscious": r"ฟื้น|รู้สึกตัว(?:ดี)?แล้ว|ได้สติ",
    "breathing": r"หายใจ(?:ได้|ปกติ|สะดวก)",
    "drowning": r"(?:ช่วย|ดึง)ขึ้นมาได้|ขึ้นมาได้แล้ว",
    "seizure": r"หยุดชักแล้ว|หายชักแล้ว",
}
_LT_NEGATION = re.compile(r"ไม่(?:ได้|มี(?:ใคร|คน)?)?\S{0,3}$")
_LT_UNIVERSAL = re.compile(r"ไม่มี(?:ใคร|คน)\S{0,3}$")


def _anchor_clauses(name: str, quote: str) -> list[str]:
    """The whitespace-delimited clause around each anchor match."""
    clauses = []
    for m in re.finditer(_ANCHORS[name], quote):
        start = re.search(r"\S*$", quote[:m.start()]).start()
        end = m.end() + re.match(r"\S*", quote[m.end():]).end()
        clauses.append(quote[start:end])
    return clauses


def _clause_asserts(name: str, clause: str) -> bool:
    """A hedge, question or condition only cancels the clause it is in."""
    if _UNCERTAIN.search(clause) or _QUESTION.search(clause):
        return False
    if name != "essential_medication_risk" and re.search(r"ถ้า|หาก", clause):
        return False
    if name == "life_threat":
        if re.search(_PROPERTY_DROWNING, clause) and not re.search(_PERSON_DROWNING, clause):
            return False
        if re.search(r"กลัวว่า|เสี่ยง", clause):
            return False
    return True


# 1.2.8: a hedge, question or negation is judged on the user's clause around the words, not on
# the model's quote alone ("ไม่แน่ใจว่ายายติดอยู่ไหม" quoted as "ติดอยู่"), and only over the words
# it applies to. Thai often has no space between clauses; a chunk ending in an open word joins
# the next one ("ไม่แน่ใจว่า ยายหมดสติ").
_CLAUSE_CUT = re.compile(r"[\s,.;!\n]+|(?=แต่)|(?=ส่วน)")
_OPEN_END = re.compile(r"(?:ว่า|อาจ(?:จะ)?|น่าจะ|ถ้า|หาก|สมมติ|เผื่อ|กลัว|ไม่แน่ใจ|ไม่รู้|ไม่ทราบ)$")
_HEDGE = re.compile(_UNCERTAIN.pattern + r"|ถ้า|หาก|สมมติ|เผื่อ|กลัวว่า|เสี่ยง")
_HYPOTHESIS = re.compile(r"ถ้า|หาก|สมมติ|เผื่อ")
_YES_NO = re.compile(r"ไหม|มั้ย|หรือเปล่า|รึเปล่า|หรือไม่")
_WH = re.compile(r"ยังไง|ทำไง|อย่างไร|อะไร|ที่ไหน|ใคร|เมื่อไหร่|กี่")


def _clause_spans(text: str) -> list[tuple[int, int]]:
    spans, start = [], 0
    for m in _CLAUSE_CUT.finditer(text):
        if m.start() > start:
            spans.append([start, m.start()])
        start = max(start, m.end())
    if start < len(text):
        spans.append([start, len(text)])
    merged: list[list[int]] = []
    for s, e in spans:
        if merged and _OPEN_END.search(text[merged[-1][0]:merged[-1][1]]):
            merged[-1][1] = e
        else:
            merged.append([s, e])
    return [(s, e) for s, e in merged]


def _context(quote: str, text: str) -> str:
    """The user's clauses that hold the quote (the first time it appears)."""
    at = text.find(quote)
    spans = [(s, e) for s, e in _clause_spans(text) if s < at + len(quote) and e > at]
    return text[spans[0][0]:spans[-1][1]] if at >= 0 and spans else quote


def _anchor_state(name: str, text: str, start: int, end: int) -> str:
    """"asserted", "negated", "hypothetical" or "hedged" (unsure or asked) for text[start:end]."""
    spans = _clause_spans(text)
    s = next((s for s, e in spans if s <= start < e), 0)
    e = next((e for s, e in spans if s < end <= e), len(text))  # an anchor may span clauses (H4)
    head, inside, tail = text[s:start], text[start:end], text[end:max(e, end)]
    clause = text[s:max(e, end)]
    if _LT_NEGATION.search(head):
        return "negated"
    if name == "life_threat" and re.search(_PROPERTY_DROWNING, clause) and not re.search(_PERSON_DROWNING, clause):
        return "negated"
    hedges = [m for m in _HEDGE.finditer(head + inside)
              if not (name == "essential_medication_risk" and m[0] in ("ถ้า", "หาก"))]
    if hedges and not _YES_NO.search((head + inside)[hedges[-1].end():]):  # "ไม่แน่ใจว่าน้ำจะขึ้นไหม ยาย…" is closed
        return "hypothetical" if _HYPOTHESIS.fullmatch(hedges[-1][0]) else "hedged"
    opened = _HEDGE.search(tail)  # "พ่อหมดสติ ไม่แน่ใจว่าจะรอดไหม": the question is about the later words
    asked = tail[:opened.start()] if opened else tail
    if _YES_NO.search(asked) or (re.search(r"[?？]", asked) and not _WH.search(asked)):
        return "hedged"
    return "asserted"


def _life_threat_active(quote: str, *, symptom_only: str | None = None) -> bool:
    """True when some person still has a reported life-threatening symptom."""
    state: dict[tuple[str | None, str], bool] = {}
    person = None

    def cancel(who, symptom, universal):
        for key in list(state):
            if key[1] == symptom and (universal or who is None or key[0] is None or key[0] == who):
                state[key] = False

    for clause in (quote[s:e] for s, e in _clause_spans(quote)):
        found = re.search(_PERSON, clause)
        if found:
            person = found[0]
        for symptom, pattern in _LT_SYMPTOMS.items():
            for m in re.finditer(pattern, clause):
                before = clause[:m.start()]
                if _LT_NEGATION.search(before):
                    cancel(person, symptom, bool(_LT_UNIVERSAL.search(before)))
                elif _anchor_state("life_threat", clause, m.start(), m.end()) == "asserted":
                    state[(person, symptom)] = True
        for symptom, pattern in _LT_RECOVERY.items():
            for m in re.finditer(pattern, clause):
                if not re.search(r"ไม่\S{0,2}$", clause[:m.start()]):
                    cancel(person, symptom, False)
    return any(active for (_, symptom), active in state.items()
               if symptom_only is None or symptom == symptom_only)


# 1.2.7 rule-based fallback for cannot_self_evacuate (owner 2026-12-06): used only when the
# model leaves the fact out. Judged per clause: negation, question, hypothesis or hedge,
# past status, and a later "can walk now" for the same person all count.
_CSE_TRUE = re.compile(r"(?:ผู้ป่วย)?ติดเตียง|เดิน(?:เอง)?ไม่(?:ได้|ไหว)|อพยพ(?:เอง)?ไม่ได้"
                       r"|เคลื่อนย้าย(?:เอง)?ไม่ได้|ช่วย(?:เหลือ)?ตัวเองไม่ได้")
_CSE_FALSE = re.compile(r"เดิน(?:ได้เอง|เองได้|ได้แล้ว)|อพยพเองได้|ช่วย(?:เหลือ)?ตัวเองได้")
_CSE_BOUNDARY = re.compile(r"แต่|ส่วน|ตอนนี้|[,.;!\n]")
_CSE_HEDGE = re.compile(r"ถ้า|หาก|สมมติ|เผื่อ|กลัว|อาจ(?!ารย์)|น่าจะ|คง(?!ที่)|ไม่แน่ใจ|ไม่รู้ว่า|ไม่ทราบ")
_CSE_PAST = re.compile(r"เคย|เมื่อก่อน|ปีก่อน|ปีที่แล้ว|เมื่อปี|ตอนก่อน|เดือนก่อน")
_CSE_ASKING = re.compile(r"ยังไง|อย่างไร|ทำไง|ไหม|หรือเปล่า|หรือไม่|[?？]")
_CSE_NEGATED = re.compile(r"ไม่(?:ได้|มี(?:ใคร|คน)?(?:ที่)?)?\s*$")


def stated_cannot_self_evacuate(text: str) -> tuple[bool, str] | None:
    """(value, the user's words) when the message itself states whether someone can
    leave on their own now; None when it does not say, or only asks or supposes."""
    events = sorted([(m, True) for m in _CSE_TRUE.finditer(text)] + [(m, False) for m in _CSE_FALSE.finditer(text)],
                    key=lambda e: e[0].start())
    state: dict[str | None, tuple[bool, str]] = {}
    for m, value in events:
        start = re.search(r"\S*$", text[:m.start()]).start()
        end = m.end() + re.match(r"\S*", text[m.end():]).end()
        clause = text[start:end]
        cut = [b.end() for b in _CSE_BOUNDARY.finditer(text[:m.start()])]
        before = text[cut[-1] if cut else 0:m.start()][-30:]
        own = clause[:m.start() - start]
        if _CSE_ASKING.search(clause) or _CSE_HEDGE.search(before) or _CSE_PAST.search(before + clause):
            continue
        if value and _CSE_NEGATED.search(own if own else before):
            continue  # "ไม่ได้ติดเตียง", "ไม่มีใครติดเตียง"
        people = re.findall(_PERSON, clause) or re.findall(_PERSON, before)
        if not re.search(_PERSON, clause) and re.search(_PERSON, before):
            previous = re.search(r"\S+\s*$", text[:start])
            if previous and re.search(_PERSON, previous[0]):
                start = previous.start()  # keep who it is about in the quote
        who = people[-1] if people else None
        for key in ([who] if who or value else list(state) or [None]):
            state[key] = (value, text[start:end].strip())
    if any(v for v, _ in state.values()):
        return next((True, q) for v, q in reversed(list(state.values())) if v)
    if state:
        return False, list(state.values())[-1][1]
    return None


def active_seizure(text: str) -> bool:
    """Recognize explicit current seizure reports using the scoped risk checks."""
    return bool(re.search(
        r"(?:กำลัง|ยัง|เริ่ม|มีอาการ)\s*ชัก(?!ชวน|นำ|จูง|ใย|ดาบ|โครก|จะ|ช้า|ธง|ว่าว|ผ้า|ม่าน|เย่อ|ไม่ไหว|สีหน้า|หน้า)"
        r"|ชัก(?:เกร็ง|กระตุก|อยู่|ไม่หยุด)"
        r"|(?:^|[\s,]|คุณ)(?:ตา|ยาย|ปู่|ย่า|พ่อ|แม่|ลูก|เด็ก|คน)\s*ชัก(?=$|[\s,]|แล้ว|ครับ|ค่ะ|คะ)",
        text,
    ) and _life_threat_active(text, symptom_only="seizure"))


# Not a rule and never sets a fact. The rules' own vocabulary, for and against each fact,
# plus a shortage named with its item and a vulnerable person's condition.
_NEEDS_UNMET_MENTION = r"(?:ขาด|หมด|ไม่มี|ไม่พอ|ไม่เหลือ)\S{0,6}(?:อาหาร|น้ำดื่ม|น้ำกิน|ของกิน|ยา|นม|ผ้าอ้อม|ออกซิเจน)"
_CONDITION_MENTION = r"ตั้งครรภ์|คนท้อง|ท้องแก่|กำลังท้อง|อัมพาต|อัมพฤกษ์|พิการ|บาดเจ็บ|แผล|บวม|ป่วย"
_RISK_MENTION = re.compile("|".join(f"(?:{p})" for p in (
    *(p for name, p in _ANCHORS.items() if name != "basic_needs_unmet"),  # "ขอ", "หมด" alone are too wide
    *_FALSE_REPORTS.values(), *_LT_SYMPTOMS.values(), _CSE_TRUE.pattern, _CSE_FALSE.pattern,
    _NEEDS_UNMET_MENTION, _CONDITION_MENTION)))


def mentions_risk(text: str) -> bool:
    """The message reports, or rules out, a danger, a priority fact or a vulnerable condition.
    Used only to keep such a message out of shortcuts (a name answer, "I can't give this"),
    so that extraction reads it and the priority is assessed again."""
    return bool(_RISK_MENTION.search(text))


# Not a rule and never sets a fact: whether to show emergency numbers before the user picks a
# house or a case. The words of rules C1 (life_threat), C3 (missing_in_danger) and C2 (no escape
# route together with an imminent danger), judged per clause like _life_threat_active.
def _danger_in(clause: str, name: str) -> str | None:
    """"reported", "suspected" (hedged or asked) or None (absent, ruled out or hypothetical)."""
    found = None
    for m in re.finditer(_ANCHORS[name], clause):
        state = _anchor_state(name, clause, m.start(), m.end())
        if state == "asserted":
            return "reported"
        if state == "hedged":
            found = "suspected"
    return found


def danger_signal(text: str) -> str | None:
    """A possible danger to life in the message: "reported", "suspected" or None."""
    clauses = [text[s:e] for s, e in _clause_spans(text)]
    life = [_danger_in(c, "life_threat") for c in clauses]
    if "reported" in life and not _life_threat_active(text):  # "ยายหมดสติ แต่ฟื้นแล้ว"
        life = ["suspected"]
    signals = [*life, *(_danger_in(c, "missing_in_danger") for c in clauses)]
    escape = [s for c in clauses if (s := _danger_in(c, "no_escape_route"))]
    imminent = [s for c in clauses if (s := _danger_in(c, "imminent_danger"))]
    if escape and imminent:  # C2 needs both; the weaker of the two counts
        signals.append("reported" if "reported" in escape and "reported" in imminent else "suspected")
    return "reported" if "reported" in signals else "suspected" if "suspected" in signals else None


def danger_clause(text: str) -> tuple[str, str] | None:
    """The first clause that reports or suspects a danger to life, with its fact (life_threat or
    missing_in_danger). Never sets the fact: the agent asks the user to confirm it."""
    for s, e in _clause_spans(text):
        for name in ("life_threat", "missing_in_danger"):
            if _danger_in(text[s:e], name):
                return name, text[s:e]
    return None


def _asked_answer(text: str, question: str | None) -> tuple[str, bool] | None:
    if not question:
        return None
    answer = re.sub(r"\s+", "", text)
    for name, asked, yes, no in _ASKED:
        if re.search(asked, question):
            if re.fullmatch(f"(?:{yes}){_POLITE_END}", answer):
                return name, True
            if re.fullmatch(f"(?:{no}){_POLITE_END}", answer):
                return name, False
    return None


def grounded_risk_update(ex: Extraction, text: str, question: str | None = None) -> tuple[RiskFacts, dict[str, str]]:
    """Keep only facts supported by an exact quote from the latest message.

    A short negative answer requires the corresponding prior question. An unknown
    answer never clears an existing fact and never becomes false.
    """
    kept, evidence = {}, {}
    asked = _asked_answer(text, question)
    if asked:
        kept[asked[0]], evidence[asked[0]] = asked[1], text
    for name in [*RiskFacts.model_fields, "needs_answer"]:
        if asked and name == asked[0]:
            continue
        value = ex.needs_answer if name == "needs_answer" else getattr(ex.risk_facts, name)
        quote = ex.risk_fact_evidence.get(name, "").strip()
        if (name in RiskFacts.model_fields and value is not None and not quote and len(text) <= 600
                and (re.search(_ANCHORS[name], text) or (value is False and re.search(_FALSE_REPORTS[name], text))
                     or (question and re.search(_ANCHORS[name], question)
                         and re.fullmatch(r"(?:ใช่|มี|ไม่มี|ไม่|เปล่า)(?:ครับ|ค่ะ|คะ)?", text)))):
            # Some model/provider versions omit the evidence map. Recover an
            # exact quote only for a model-proposed fact and run the same lexical,
            # negation and uncertainty checks below. Never infer unknown facts.
            quote = text
        if (name == "needs_answer" and value == "none" and not quote and question
                and re.search(r"ต้องการ|ความช่วยเหลือ", question)
                and re.fullmatch(r"(?:ไม่มี|ไม่ต้องการ|ไม่)(?:ครับ|ค่ะ|คะ)?", text)):
            quote = text
        if name == "needs_answer" and not quote and requested_help_from_text(text) == "none":
            # Need status already exists in the intake contract. Ground the
            # explicit denial once rather than requiring the LLM to duplicate it.
            denial = re.search(r"ไม่ต้องการ(?:ความช่วยเหลือ(?:เพิ่มเติม)?|อะไร(?:เพิ่มเติม)?)|ไม่ต้อง(?:ให้)?ช่วย|ไม่มีความต้องการ(?:เร่งด่วน)?", text)
            if denial:
                value, quote = "none", denial[0]
        if value is None or value == "unknown" or not quote or quote not in text:
            continue
        # 1.2.8: judged on the user's clause around the quote; the quote stays the evidence.
        context = _context(quote, text)
        if name == "life_threat" and value is True and quote in text and re.search(_ANCHORS[name], quote):
            # Negation, recovery and hedges are judged per person, symptom and time.
            if _life_threat_active(context):
                kept[name], evidence[name] = value, quote
            continue
        states = ([_anchor_state(name, context, m.start(), m.end()) for m in re.finditer(_ANCHORS[name], context)]
                  if name in RiskFacts.model_fields and value is True else [])
        if states and "asserted" not in states:
            continue  # every mention is ruled out, asked, hedged or hypothetical: stays unknown
        anchored_true = "asserted" in states
        if not anchored_true:
            if _UNCERTAIN.search(context) or _QUESTION.search(context):
                continue
            if name == "life_threat" and re.search(_PROPERTY_DROWNING, context) and not re.search(_PERSON_DROWNING, context):
                continue
            if name != "essential_medication_risk" and re.search(r"ถ้า|หาก", context):
                continue
        if name == "needs_answer":
            short_none = (value == "none" and re.fullmatch(r"(?:ไม่มี|ไม่ต้องการ|ไม่)(?:ครับ|ค่ะ|คะ)?", quote)
                          and question and re.search(r"ต้องการ|ความช่วยเหลือ", question))
            if value == "none" and not short_none and not re.search(r"ไม่ต้องการ|ไม่ขอ|ไม่มีความต้องการ|ไม่ต้องช่วย|ไม่ต้องการอะไร", quote):
                continue
            if value == "requested" and not re.search(r"ต้องการ|ขอ|ช่วย", quote):
                continue
        else:
            anchored = bool(re.search(_ANCHORS[name], quote))
            short_negative = (value is False and bool(re.fullmatch(r"(?:ไม่มี|ไม่|เปล่า)(?:ครับ|ค่ะ|คะ)?", quote))
                              and question and re.search(_ANCHORS[name], question))
            short_positive = (name != "life_threat" and value is True
                              and re.fullmatch(r"(?:ใช่|มี)(?:ครับ|ค่ะ|คะ)?", quote)
                              and question and re.search(_ANCHORS[name], question))
            false_report = bool(re.search(_FALSE_REPORTS[name], quote))
            if not anchored and not short_negative and not short_positive and not (value is False and false_report):
                continue
            if value is True and false_report and not (name == "basic_needs_unmet" and any(
                    _clause_asserts(name, c) and _BASIC_ITEMS.search(c) and not re.search(_FALSE_REPORTS[name], c)
                    for c in _anchor_clauses(name, quote))):
                continue  # "ได้รับน้ำดื่มแล้ว แต่ยังขาดอาหาร" still reports a missing need
            if name == "in_safe_place" and value is True and _SAFE_NEGATED.search(quote):
                continue  # "ยังไม่ปลอดภัยดี", "ทุกคนไม่ค่อยปลอดภัย"
            if name == "basic_needs_unmet" and not _BASIC_ITEMS.search(quote) and not short_negative and not short_positive:
                continue
            if value is False and not false_report and not short_negative:
                continue
            if name == "life_threat" and value is False and _life_threat_active(quote):
                continue
            if name == "life_threat" and value is True and re.search(r"ไม่(?:ได้)?(?:หมดสติ|จมน้ำ|บาดเจ็บสาหัส)", quote):
                continue
            if name == "life_threat" and value is True and not anchored_true and re.search(r"ถ้า|หาก|กลัวว่า|เสี่ยง", quote):
                continue
        kept[name], evidence[name] = value, quote
    return RiskFacts(**{k: v for k, v in kept.items() if k in RiskFacts.model_fields}), evidence


def merge_facts_with_holds(current: RiskFacts, current_evidence: dict[str, str], ex: Extraction,
                           text: str, question: str | None = None
                           ) -> tuple[RiskFacts, dict[str, str], dict[str, str]]:
    """Apply grounded updates. Unknown never lowers a fact. Evidence that a
    medical risk has ended is held (returned separately) until the reporter
    confirms it; the current value and evidence stay in force meanwhile."""
    update, quotes = grounded_risk_update(ex, text, question)
    values, merged, held = current.model_dump(), dict(current_evidence), {}
    for name, quote in quotes.items():
        if name not in RiskFacts.model_fields:
            merged[name] = quote
            continue
        new = getattr(update, name)
        if (name == "cannot_self_evacuate" and values.get(name) is True and new is False
                and (before := set(re.findall(_PERSON, merged.get(name, ""))))
                and (now := set(re.findall(_PERSON, quote))) and not before & now):
            continue  # "ตาติดเตียง" then "ส่วนยายเดินเองได้": grandfather still cannot walk
        if name in MEDICAL_FACTS and values.get(name) is True and new is False:
            if name == "life_threat" and _life_threat_active(f"{merged.get(name, '')} {quote}"):
                continue  # another person is still in danger: "พ่อหมดสติ แม่ก็หมดสติ" then "แม่ฟื้นแล้ว"
            held[name] = quote
            continue
        values[name], merged[name] = new, quote
    return RiskFacts(**values), merged, held


_REASONS = {
    "C2": "ไม่มีทางหนีและมีอันตรายต่อชีวิตใกล้เกิดขึ้น",
    "C3": "มีผู้สูญหายจากเหตุคุกคามชีวิตโดยตรง",
    "H1": "ติดอยู่ในที่พักและระดับน้ำกำลังสูงขึ้น",
    "H2": "มีผู้ที่อพยพเองไม่ได้และยังไม่อยู่ในจุดปลอดภัย",
    "H3": "จุดที่อยู่ตอนนี้ไม่ปลอดภัย",
    "H4": "ขาดยาหรืออุปกรณ์การแพทย์ที่จำเป็นและมีความเสี่ยงร้ายแรง",
    "H5": "ต้องออกจากที่พักแต่ทางอพยพไม่ปลอดภัย",
    "H6": "มีเด็กอยู่ลำพังโดยไม่มีผู้ใหญ่ดูแล",
    "H7": "มีผู้สูญหายหรือติดต่อไม่ได้ ยังไม่ทราบความปลอดภัย",
    "H8": "ไม่มีทางหนีและยังไม่ยืนยันว่าอยู่ในจุดปลอดภัย",
    "M2": "ติดอยู่หรือต้องการอพยพ แต่ไม่มีรายงานความเสี่ยงเพิ่มเติม",
    "L1": "ทุกคนอยู่ในจุดปลอดภัยและไม่มีความต้องการเร่งด่วน",
}
_LEVELS = {"C": "critical", "H": "high", "M": "medium", "L": "low", "P": "medium"}


def rule_for(f: dict, no_need: bool = False) -> str:
    """Rule table over evidenced tri-state facts (None = unknown).
    First matching rule wins; only H2 and H8 accept unknown safe-place status."""
    t = lambda k: f.get(k) is True  # noqa: E731
    if t("life_threat"): return "C1"  # noqa: E701
    if t("no_escape_route") and t("imminent_danger"): return "C2"  # noqa: E701
    if t("missing_in_danger"): return "C3"  # noqa: E701
    if t("trapped") and t("water_rising"): return "H1"  # noqa: E701
    if t("cannot_self_evacuate") and f.get("in_safe_place") is not True: return "H2"  # noqa: E701
    if f.get("in_safe_place") is False: return "H3"  # noqa: E701
    if t("essential_medication_risk"): return "H4"  # noqa: E701
    if t("unsafe_to_evacuate") and (t("trapped") or t("needs_evacuation")): return "H5"  # noqa: E701
    if t("unaccompanied_child"): return "H6"  # noqa: E701
    if t("missing_person"): return "H7"  # noqa: E701
    if t("no_escape_route") and f.get("in_safe_place") is not True: return "H8"  # noqa: E701
    if t("basic_needs_unmet"): return "M1"  # noqa: E701
    if t("trapped") or t("needs_evacuation"): return "M2"  # noqa: E701
    if f.get("in_safe_place") is True and no_need: return "L1"  # noqa: E701
    return "P1"


def evaluate_priority(facts: RiskFacts, evidence: dict[str, str], *, now=None) -> CasePriority:
    # Defense in depth: an unsupported value cannot participate in a rule.
    supported = {name: value for name, value in facts.model_dump().items() if evidence.get(name)}
    needs = evidence.get("needs_answer", "")
    no_need = bool(re.search(r"ไม่ต้องการ|ไม่ขอ|ไม่มีความต้องการ|ไม่ต้องช่วย", needs)
                   or re.fullmatch(r"(?:ไม่มี|ไม่)(?:ครับ|ค่ะ|คะ)?", needs))
    rule = rule_for(supported, no_need)
    if rule == "P1":
        reason = INSUFFICIENT_REASON
    elif rule == "C1":
        reason = "พบภาวะคุกคามชีวิต: " + evidence["life_threat"]
    elif rule == "M1":
        reason = "ขาดสิ่งจำเป็น: " + evidence["basic_needs_unmet"]
    else:
        reason = _REASONS[rule]
    return CasePriority(level=_LEVELS[rule[0]], reason=reason, rule_id=rule,
                        ruleset_version=RULESET_VERSION, evaluated_at=now or now_bkk())


def initial_priority() -> CasePriority:
    return evaluate_priority(RiskFacts(), {})
