"""Golden regression for Agent 1: whole conversations against a recorded baseline.

Gemini is replaced by a deterministic fake, so the run is offline and repeatable. Every
turn records the TurnOutput, the case state, the priority level and reason, the JSON sent
to the extractor and the response generator, and at the end every case_events row.
A refactor must leave all of it unchanged.

    cd dspy-agent && python -m pytest tests/test_agent_regression.py -q
    cd dspy-agent && REGEN_GOLDEN=1 python -m pytest tests/test_agent_regression.py -q   # after an intended change

The golden file uses the shipped knowledge_th.csv and templates_th.json: a change to either
also changes it. Regenerate only after reading the diff of the golden file.
"""
import json
import os
import re
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import AffectedPeople, CaseIntent, Extraction, MessageIntent, now_bkk
from app.store import Store

APP = Path(__file__).resolve().parents[1] / "app"
GOLDEN = Path(__file__).resolve().parent / "golden" / "agent_transcripts.json"

# keyword in the user's text -> (fact, value). The evidence is the keyword, so ground() keeps it.
FACTS = [("หมดสติ", "life_threat", True), ("ติดอยู่", "trapped", True), ("น้ำขึ้นเร็ว", "water_rising", True),
         ("เดินไม่ได้", "cannot_self_evacuate", True), ("ปลอดภัยแล้ว", "in_safe_place", True),
         ("ขาดยา", "essential_medication_risk", True), ("ฟื้นแล้ว", "life_threat", False),
         ("ขอเรือ", "needs_evacuation", True), ("ไม่มีอาหาร", "basic_needs_unmet", True)]
HELP = ("ขอเรือ", "ต้องการอาหารและน้ำดื่ม", "ต้องการเรือช่วยอพยพ", "ไม่มีอาหาร")
GROUPS = {"ผู้ใหญ่": "other", "เด็ก": "children", "ผู้สูงอายุ": "elderly"}
# Model questions that the agent must trim or reject (A3): two questions, advice, PII, water depth.
QUESTIONS = {
    "Q-two": "แม่เจ็บตรงไหนคะ? และมีไข้ด้วยไหมคะ?",
    "Q-advice": "ควรให้กินยาพาราเซตามอลก่อนไหมคะ?",
    "Q-pii": "ติดต่อคุณสมชายที่ 0812345678 ได้ไหมคะ?",
    "Q-admin": "ระดับน้ำสูงแค่ไหนคะ?",
    "Q-help": "อยากให้ช่วยเหลือเรื่องใดบ้างคะ?",
}
CLARIFY = ["แผลมีเลือดออกอยู่ไหมคะ? และบวมไหมคะ", "ควรล้างแผลด้วยอะไรดีคะ?", "แผลอยู่ตรงไหนคะ?"]


class FakeGemini:
    """Extractor and response generator stand-in. Records what the agent sends."""

    def __init__(self):
        self.calls, self.down, self.clarified = [], False, 0
        self.generator = ResponseGenerator(use_llm=False)

    def extract(self, text, draft, pending, context):
        self.calls.append({"to": "extractor", "text": text, "draft": draft.model_dump(mode="json"),
                           "pending_question": pending, "context": context})
        if self.down:
            raise TimeoutError("model down")
        if pending == "clarify_unanswered_detail":
            self.clarified += 1
            return Extraction(context_question=CLARIFY[(self.clarified - 1) % len(CLARIFY)])
        intents = []
        if re.search(r"\?|ไหม|ควร|ทำไง|ยังไง", text):
            intents.append(MessageIntent.QUESTION)
        if re.search(r"กลัว|เครียด", text):
            intents.append(MessageIntent.EMOTIONAL)
        incident = bool(re.search(r"น้ำ|ท่วม|ล้ม|แผล|ชัก|หมดสติ|ติดอยู่|เรือ|อาหาร|ยา|คน", text))
        if incident or not intents:
            intents.insert(0, MessageIntent.INCIDENT)
        facts = {name: value for word, name, value in FACTS if word in text}
        evidence = {name: word for word, name, _ in FACTS if word in text}
        help_word = next((w for w in HELP if w in text), None)
        people = {g: int(n) for label, g in GROUPS.items() for n in re.findall(label + r"\s*(\d+)\s*คน", text)}
        medical = bool(re.search(r"ล้ม|แผล|ไข้|เจ็บ", text))
        question = next((q for key, q in QUESTIONS.items() if key in text), None)
        if question is None and medical:
            question = "แผลอยู่ตรงไหนและมีเลือดออกไหมคะ?"
        case_intent = (CaseIntent.NEW_CASE if re.search(r"เหตุใหม่|อีกบ้าน", text)
                       else CaseIntent.RELOCATE if "ย้าย" in text
                       else CaseIntent.UNCLEAR if "ไม่รู้เคสไหน" in text else CaseIntent.SAME_CASE)
        return Extraction(
            intents=intents, case_intent=case_intent,
            problem=text if incident else None, problem_evidence=text if incident else None,
            risk_facts=facts, risk_fact_evidence=evidence,
            affected_people=AffectedPeople(**people),
            affected_people_evidence={g: f"{label} {n} คน" for label, g in GROUPS.items()
                                      for n in re.findall(label + r"\s*(\d+)\s*คน", text)},
            help_status="known" if help_word else "missing", help_evidence=help_word,
            context_complete=not medical and question is None,
            context_question=question,
            correction_acknowledgement="รับทราบการแก้ไขค่ะ" if "แก้" in text else None,
            question=text if MessageIntent.QUESTION in intents else None,
        )

    def generate(self, text, **kw):
        self.calls.append({"to": "generator", "text": text, "need_empathy": kw["need_empathy"],
                           "docs": [d.kb_doc_id for d in kw["docs"]],
                           "allowed_numbers": sorted(kw["allowed_numbers"]),
                           "conversation_context": kw["conversation_context"]})
        return self.generator(text, **kw)


CONSENT = [("text", "สวัสดี"), ("postback", "consent=yes")]
SCENARIOS = {
    "flood_full_intake_confirm_edit_reuse": CONSENT + [
        ("text", "น้ำท่วมบ้าน ขอเรือ มีผู้ใหญ่ 2 คน"), ("text", "ทางออกปลอดภัย"), ("text", "โอเค"),
        ("text", "สมชาย ใจดี"), ("button", 0), ("text", "0812345678"), ("location", (13.75, 100.5)),
        ("button", 0), ("text", "ขอแก้ มีผู้ใหญ่ 3 คน"), ("text", "ใช่"), ("button", 0),
        ("postback", "new_case"), ("text", "ใช้เดิม"), ("text", "น้ำท่วมอีกบ้าน ไม่มีอาหาร"),
        ("text", "สมชายยังติดอยู่ น้ำท่วม"), ("text", "ไม่มีอาหาร ขอเรือ")],
    "critical_then_downgrade": CONSENT + [
        ("text", "น้ำท่วมบ้าน แม่หมดสติ ขอเรือ"), ("location", (14.0, 100.6)),
        ("text", "แม่ฟื้นแล้ว"), ("text", "ใช่"), ("text", "แม่หมดสติอีกแล้ว"), ("text", "แม่ฟื้นแล้ว"), ("button", 1),
        ("text", "ไม่สะดวกบอกชื่อ"), ("text", "เบอร์ของลูก 0812345678"), ("text", "123"),
        ("text", "ยายติดเตียง")],
    "critical_by_button_and_people": CONSENT + [
        ("text", "น้ำท่วม ติดอยู่ในบ้าน"), ("button", 1), ("text", "มีผู้ใหญ่ 2 คน"),
        ("text", "มีคนอีกหนึ่งคน"), ("button", 2), ("text", "มีผู้ใหญ่ 1 คน เพิ่มอีก"),
        ("text", "มีผู้ใหญ่ 1 คน เพิ่มอีก"), ("text", "คนเดิม"), ("text", "รวม 4 คน"), ("text", "แม่หมดสติ")],
    "seizure_and_model_down": CONSENT + [
        ("down", True), ("text", "แม่ชักเกร็ง น้ำท่วมบ้าน"), ("text", "น้ำท่วมถึงเอว"),
        ("text", "ยังติดอยู่"), ("down", False), ("text", "ขอเรือ"), ("text", "แม่ชักเกร็งอีก")],
    "outage_replay_by_background_job": CONSENT + [
        ("down", True), ("text", "น้ำท่วมบ้าน ขอเรือ"), ("drain", 2), ("down", False), ("drain", 2),
        ("drain", 20)],
    "outage_fails_until_limit": CONSENT + [
        ("down", True), ("text", "น้ำท่วมบ้าน"), ("drain", 2), ("drain", 5), ("drain", 10), ("drain", 20),
        ("drain", 40), ("down", False), ("text", "ขอเรือ")],
    "medical_consult_and_model_questions": CONSENT + [
        ("text", "แม่ล้มมีแผล ทำไงดี"), ("text", "ที่เข่า"), ("text", "Q-two แม่เจ็บ"), ("text", "Q-advice แม่เจ็บ"),
        ("text", "Q-pii แม่เจ็บ"), ("text", "Q-admin แม่เจ็บ"), ("text", "Q-help ขอเรือ"), ("text", "ทำไงดี"),
        ("text", "ไม่ใช่แม่ค่ะ เป็นพ่อ"), ("text", "ตา"), ("text", "อยากปรึกษาก่อนค่ะ แผลบวมมาก ทำไงดี"),
        ("text", "แผลยังบวมอยู่ ทำไงดี"), ("text", "สมหญิง ใจงาม"), ("button", 0)],
    "two_households_and_case_choice": CONSENT + [
        ("text", "บ้านแม่น้ำท่วม บ้านพี่ก็ท่วม"), ("button", 1), ("text", "ขอเรือ"), ("text", "น้ำท่วม ยายติดเตียง"),
        ("text", "น้ำท่วมเหตุใหม่ ขอเรือ"), ("button", 0), ("text", "ไม่รู้เคสไหน น้ำท่วม"), ("button", 0),
        ("text", "เหตุใหม่"), ("text", "น้ำท่วมเหตุใหม่ ขอเรือ"), ("text", "เคสเดิม")],
    "pins_and_relocation": CONSENT + [
        ("location", (13.7, 100.5)), ("text", "น้ำท่วม ขอเรือ"), ("location", (13.8, 100.6)), ("button", 0),
        ("location", (13.9, 100.7)), ("button", 1), ("text", "ย้ายไปบ้านญาติ"), ("location", (14.1, 100.1)),
        ("text", "ไม่มีหมุด"), ("text", "อยู่ใกล้วัดสุทธิ")],
    "stale_and_bogus_buttons": CONSENT + [
        ("text", "น้ำท่วม ขอเรือ")] + [("postback", p) for p in (
            "people_confirm=yes:X:1", "request_help=food:bad", "case_intent=yes:a:b:c", "incident_focus=9:x",
            "intake=bad", "case_select=bad", "confirm=bad:1", "edit=INC-000001:999", "downgrade=yes:x:1",
            "location_choice=relocate:x", "reuse_contact=yes:a:b:c", "contact_name=yes:a:b",
            "people_group=other:1:x:1", "request_help=food:INC-000001:999", "what=ever")],
    "questions_without_case_and_consent": [
        ("text", "น้ำกำลังขึ้น"), ("text", "ไม่เข้าใจ"), ("postback", "consent=no"), ("text", "ควรเตรียมอะไรใส่กระเป๋าฉุกเฉิน"),
        ("postback", "consent=yes"), ("text", "ควรเตรียมอะไรใส่กระเป๋าฉุกเฉิน"), ("text", "เครียดมาก กลัว")],
    "p1_assessment_and_reminder": CONSENT + [
        ("text", "น้ำท่วมบ้าน"), ("button", 3), ("text", "สมศักดิ์ รักดี"), ("text", "0899999999"),
        ("location", (13.6, 100.4)), ("text", "ไม่"), ("text", "ไม่มี"), ("text", "ไม่"), ("text", "ไม่"),
        ("text", "ไม่"), ("text", "ไม่"), ("remind", 31), ("remind", 62)],
    "typed_answers_and_unable": CONSENT + [
        ("text", "น้ำท่วมบ้าน ขอเรือ มีผู้ใหญ่ 2 คน"), ("text", "ทางออกปลอดภัย"),
        ("text", "ส่งหมุดไม่ได้ ใกล้วัดสุทธิ"), ("text", "ไม่สะดวกบอกชื่อ"), ("text", "0812345678"),
        ("text", "ฝนตกต่อ"), ("text", "น้ำท่วมเหตุใหม่ ขอเรือ"), ("text", "เคสเดิม"),
        ("text", "น้ำท่วมเหตุใหม่ ขอเรือ"), ("text", "ใช่"), ("text", "ตาติดอยู่ ยายเดินไม่ได้"),
        ("text", "ทางออกปลอดภัย"), ("text", "ใช่"), ("text", "มีผู้ใหญ่ 1 คน เพิ่มอีก"),
        ("text", "มีผู้ใหญ่ 1 คน เพิ่มอีก"), ("text", "อีกคน"), ("text", "ไม่ใช่"), ("text", "3 คน"),
        ("postback", "new_case"), ("text", "ข้อมูลใหม่")],
    "name_volunteered_and_slot_fillers": CONSENT + [
        ("text", "น้ำท่วมบ้าน ขอเรือ"), ("text", "วิชัย มั่นคง"), ("button", 1), ("text", "เดี๋ยวนะ"),
        ("text", "รอแป๊บ"), ("text", "โอเค"), ("text", "ได้"), ("text", "ผมชื่อวิชัย"), ("text", "มั่นคง"),
        ("text", "0811111111"), ("text", "0822222222")],
}


def _norm(value):
    """Replace random ids and clock times with stable tokens, in order of first use."""
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    seen = {}

    def token(m):
        return seen.setdefault(m[0], f"<{m[1]}{len([k for k in seen if k.startswith(m[1])]) + 1}>")
    text = re.sub(r"\b(msg_|evt_|push_)[0-9a-f]{16}\b", token, text)
    text = re.sub(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[+-]\d{2}:\d{2})?", "<time>", text)
    return json.loads(text)


def run(steps):
    fake = FakeGemini()
    agent = Agent1(Store("sqlite:///:memory:"), KnowledgeBase(APP / "knowledge_th.csv"),
                   extractor=fake.extract, generator=fake.generate)
    turns, last, last_state, user = [], None, None, "u1"
    for kind, value in steps:
        fake.calls = []
        if kind == "down":
            fake.down = value
            continue
        if kind == "button":
            out = agent.handle(user, postback=last.quick_replies[value].data)
        elif kind == "text":
            out = agent.handle(user, text=value)
        elif kind == "postback":
            out = agent.handle(user, postback=value)
        elif kind == "location":
            out = agent.handle(user, location=value)
        elif kind == "drain":
            out = [o.model_dump(mode="json") for _, o in agent.drain_due(now=now_bkk() + timedelta(minutes=value))]
        elif kind == "remind":
            out = agent.due_reminders(now=now_bkk() + timedelta(minutes=value))
        user_row = agent.store.user(user)
        case = agent.store.load_case(user_row["current_case_id"]) if user_row["current_case_id"] else None
        record = {"step": [kind, value], "model_calls": fake.calls,
                  "user": {k: user_row.get(k) for k in ("consent", "current_case_id", "pending_question",
                                                        "held_message_id")}}
        if isinstance(out, list):
            record["output"] = out
        else:
            record["output"] = out.model_dump(mode="json")
            last = out
        if case is not None:
            state = case.model_dump(mode="json")
            record["case"] = "unchanged" if state == last_state else state
            last_state = state
            record["priority"] = {"level": case.priority.level.value, "rule_id": case.priority.rule_id,
                                  "reason": case.priority.reason}
        turns.append(record)
    events = [{k: v for k, v in e.items() if k != "created_at"} for e in agent.store.events()]
    return _norm({"turns": turns, "case_events": events})


def _current():
    return {name: run(steps) for name, steps in SCENARIOS.items()}


def test_conversations_match_the_golden_record():
    current = _current()
    if os.environ.get("REGEN_GOLDEN") or not GOLDEN.exists():
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(json.dumps(current, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        pytest.skip("golden record written")
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert current.keys() == golden.keys()
    for name in golden:
        for i, (got, want) in enumerate(zip(current[name]["turns"], golden[name]["turns"], strict=True)):
            assert got == want, f"{name} step {i} {want['step']} changed"
        assert current[name]["case_events"] == golden[name]["case_events"], f"{name} case_events changed"


def test_every_scenario_reaches_the_paths_it_is_for():
    """Guards the scenarios themselves: if a path stops being reached, the golden proves less."""
    data = json.loads(GOLDEN.read_text(encoding="utf-8")) if GOLDEN.exists() else _current()
    text = json.dumps(data, ensure_ascii=False)
    for needle in ("priority_downgrade_requested", "priority_downgrade_resolved", "🚑 1669",
                   "risk_fact_rule_fallback", "extractor_unavailable", "draft_reminder_sent",
                   "case_updated", "affected_people_confirmation", "people_group", "reuse_contact",
                   "contact_name_confirmation", "case_selection", "multiple_incidents", "location_choice",
                   "clarify_unanswered_detail", "medical_seizure_first_aid", "assessment:", "[PERSONAL]"):
        assert needle in text, needle
