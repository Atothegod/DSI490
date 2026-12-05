"""Regression: a hedge, question or condition elsewhere in the quote must not
erase a clearly reported risk fact (audit #1, 2026-12-05).

`_UNCERTAIN` matched "ไม่รู้" inside "ไม่รู้สึกตัว" (unconscious), so the
life-threat anchor itself discarded the fact and the case stayed P1 without
emergency channels. Uncertainty, question and conditional markers are now
judged only in the anchor's own clause. Negations and false reports are still
judged on the whole quote so that corrections ("...ตอนนี้ออกมาได้แล้ว") win.
"""
from pathlib import Path

import pytest

from app.agent import Agent1
from app.extraction import ground
from app.knowledge import KnowledgeBase
from app.priority import RULESET_VERSION, evaluate_priority
from app.response import ResponseGenerator
from app.schemas import Extraction, MessageIntent, RiskFacts
from app.store import Store

KB_PATH = Path(__file__).resolve().parents[1] / 'app' / 'knowledge_th.csv'


def grounded(field, text, value=True):
    ex = ground(Extraction(risk_facts={field: value}, risk_fact_evidence={field: text}), text)
    return getattr(ex.risk_facts, field), ex


@pytest.mark.parametrize('field,text', [
    ('life_threat', 'แม่ไม่รู้สึกตัว'),
    ('life_threat', 'พ่อไม่รู้สึกตัวแล้ว ช่วยด้วย'),
    ('life_threat', 'แม่ไม่รู้สึกตัวไม่รู้จะทำยังไง'),
    ('life_threat', 'ลูกหายใจไม่ออก ไม่รู้จะทำยังไง'),
    ('life_threat', 'พ่อหมดสติ น่าจะจมน้ำ'),
    ('life_threat', 'คนจมน้ำ ถ้าไม่มาตอนนี้จะไม่ทัน'),
    ('life_threat', 'แม่หมดสติ ต้องทำยังไงคะ?'),
    ('life_threat', 'บ้านจมน้ำ แม่หมดสติ'),
    ('water_rising', 'น้ำขึ้นเรื่อยๆ ไม่รู้ต้องทำไง'),
    ('trapped', 'ออกจากบ้านไม่ได้ ไม่รู้จะทำยังไงดี'),
])
def test_clear_report_survives_marker_in_another_clause(field, text):
    value, ex = grounded(field, text)
    assert value is True
    assert ex.risk_fact_evidence[field] == text


@pytest.mark.parametrize('field,text', [
    ('life_threat', 'ไม่แน่ใจว่าแม่หมดสติ'),
    ('life_threat', 'แม่อาจจะหมดสติ'),
    ('life_threat', 'แม่น่าจะไม่รู้สึกตัว'),
    ('life_threat', 'ถ้ามีคนหมดสติควรทำไง'),
    ('life_threat', 'แม่หมดสติไหม'),
    ('life_threat', 'แม่หมดสติหรือเปล่าไม่รู้'),
    ('life_threat', 'บ้านจมน้ำ ไม่รู้จะทำยังไง'),
    ('life_threat', 'แม่ไม่ได้หมดสติ'),
    ('life_threat', 'กลัวว่าลูกจะจมน้ำ'),
    ('water_rising', 'ไม่รู้ว่าน้ำขึ้นไหม'),
    ('water_rising', 'น้ำไม่ขึ้นแล้ว'),
    ('trapped', 'ไม่แน่ใจว่าติดอยู่'),
    ('trapped', 'ติดอยู่ในบ้าน ตอนนี้ออกมาได้แล้ว'),
    ('life_threat', 'เมื่อกี้หมดสติ ตอนนี้ไม่ได้หมดสติแล้ว'),
])
def test_uncertain_conditional_question_or_negated_report_stays_unknown(field, text):
    value, _ = grounded(field, text)
    assert value is None


def test_unconscious_report_is_critical_and_asks_for_location():
    def extractor(text, *args):
        return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                          risk_facts=RiskFacts(life_threat=True), risk_fact_evidence={'life_threat': text})
    agent = Agent1(Store('sqlite:///:memory:'),
                   KnowledgeBase(KB_PATH, allow_unreviewed=True),
                   extractor=extractor, generator=ResponseGenerator(use_llm=False))
    agent.handle('u_unconscious', postback='consent=yes')
    out = agent.handle('u_unconscious', text='แม่ไม่รู้สึกตัว')
    case = agent.store.load_case(out.case_id)
    assert (case.priority.rule_id, case.priority.level.value) == ('C1', 'critical')
    assert out.pending_question == 'location'


def test_ruleset_version_bumped_for_changed_grounding():
    # 1.1.2 introduced this grounding change; later rulesets must keep a bumped version.
    assert RULESET_VERSION not in {'1.1.1'}
    assert evaluate_priority(RiskFacts(), {}).ruleset_version == RULESET_VERSION
