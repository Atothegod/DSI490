"""Ruleset 1.2.0 (approved 2026-12-05): new rules, grounding of new facts,
life-threat negation per person/symptom/time, guarded medical downgrade,
and the invariant that 1.2.0 never rates lower than 1.1.2."""
import itertools
import json
import re
from pathlib import Path

import pytest

from app.agent import Agent1, Reply
from app.case import refresh_slots
from app.extraction import ground
from app.knowledge import KnowledgeBase
from app.priority import RULESET_VERSION, evaluate_priority, merge_facts, merge_facts_with_holds, rule_for
from app.response import ResponseGenerator
from app.schemas import Extraction, IntakeStatus, Location, MessageIntent, PersonalData, RiskFacts
from app.store import Store

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT.parent / 'reports'
OLD_FACTS = ('life_threat', 'trapped', 'water_rising', 'unsafe_to_evacuate', 'cannot_self_evacuate',
             'in_safe_place', 'basic_needs_unmet', 'essential_medication_risk')
NEW_FACTS = ('no_escape_route', 'imminent_danger', 'missing_in_danger', 'missing_person',
             'unaccompanied_child', 'needs_evacuation')
RANK = {'P1': 0, 'low': 1, 'medium': 2, 'high': 3, 'critical': 4}


def assessed(no_need=False, **facts):
    evidence = {k: 'รายงาน ' + k for k in facts}
    if no_need:
        evidence['needs_answer'] = 'ไม่ต้องการความช่วยเหลือ'
    return evaluate_priority(RiskFacts(**facts), evidence)


def old_rule(f, no_need=False):
    """Ruleset 1.1.2 oracle (same table as 1.1.1)."""
    if f['life_threat'] is True: return 'C1'
    if f['trapped'] is True and f['water_rising'] is True: return 'H1'
    if f['cannot_self_evacuate'] is True and f['in_safe_place'] is not True: return 'H2'
    if f['water_rising'] is True and f['in_safe_place'] is False: return 'H3'
    if f['essential_medication_risk'] is True: return 'H4'
    if f['trapped'] is True and f['unsafe_to_evacuate'] is True: return 'H5'
    if f['basic_needs_unmet'] is True: return 'M1'
    if f['trapped'] is True: return 'M2'
    if f['in_safe_place'] is True and no_need: return 'L1'
    return 'P1'


def new_rule(f, no_need=False):
    """Ruleset 1.2.0 oracle written independently of app/priority.py."""
    T = lambda k: f.get(k) is True
    if T('life_threat'): return 'C1'
    if T('no_escape_route') and T('imminent_danger'): return 'C2'
    if T('missing_in_danger'): return 'C3'
    if T('trapped') and T('water_rising'): return 'H1'
    if T('cannot_self_evacuate') and f.get('in_safe_place') is not True: return 'H2'
    if f.get('in_safe_place') is False: return 'H3'
    if T('essential_medication_risk'): return 'H4'
    if T('unsafe_to_evacuate') and (T('trapped') or T('needs_evacuation')): return 'H5'
    if T('unaccompanied_child'): return 'H6'
    if T('missing_person'): return 'H7'
    if T('no_escape_route') and f.get('in_safe_place') is not True: return 'H8'
    if T('basic_needs_unmet'): return 'M1'
    if T('trapped') or T('needs_evacuation'): return 'M2'
    if f.get('in_safe_place') is True and no_need: return 'L1'
    return 'P1'


LEVEL = {'C1': 'critical', 'C2': 'critical', 'C3': 'critical', 'H1': 'high', 'H2': 'high', 'H3': 'high',
         'H4': 'high', 'H5': 'high', 'H6': 'high', 'H7': 'high', 'H8': 'high', 'M1': 'medium',
         'M2': 'medium', 'L1': 'low', 'P1': 'P1'}


def test_version_and_field_set():
    assert RULESET_VERSION.startswith('1.2.')  # 1.2.1 changed grounding only (ปลอดภัยดี)
    assert tuple(RiskFacts.model_fields) == OLD_FACTS + NEW_FACTS


@pytest.mark.parametrize('facts,rule', [
    ({'life_threat': True}, 'C1'),
    ({'no_escape_route': True, 'imminent_danger': True}, 'C2'),
    ({'no_escape_route': True, 'imminent_danger': True, 'in_safe_place': True}, 'C2'),
    ({'missing_in_danger': True}, 'C3'),
    ({'trapped': True, 'water_rising': True}, 'H1'),
    ({'cannot_self_evacuate': True}, 'H2'),
    ({'in_safe_place': False}, 'H3'),
    ({'essential_medication_risk': True}, 'H4'),
    ({'trapped': True, 'unsafe_to_evacuate': True}, 'H5'),
    ({'needs_evacuation': True, 'unsafe_to_evacuate': True}, 'H5'),
    ({'unaccompanied_child': True}, 'H6'),
    ({'missing_person': True}, 'H7'),
    ({'no_escape_route': True}, 'H8'),
    ({'no_escape_route': True, 'in_safe_place': True}, 'P1'),
    ({'imminent_danger': True}, 'P1'),
    ({'basic_needs_unmet': True}, 'M1'),
    ({'trapped': True}, 'M2'),
    ({'needs_evacuation': True}, 'M2'),
    ({'unsafe_to_evacuate': True}, 'P1'),
    ({'water_rising': True}, 'P1'),
    ({}, 'P1'),
])
def test_rule_table(facts, rule):
    p = assessed(**facts)
    assert p.rule_id == rule
    if rule == 'P1':
        with pytest.raises(ValueError):
            p.pipeline_payload()
    else:
        assert p.pipeline_payload() == {'level': LEVEL[rule], 'reason': p.reason}
        assert p.ruleset_version == RULESET_VERSION


def test_l1_still_requires_safe_place_and_explicit_no_need():
    assert assessed(no_need=True, in_safe_place=True).rule_id == 'L1'
    assert assessed(no_need=True).rule_id == 'P1'
    assert assessed(no_need=True, in_safe_place=True, needs_evacuation=True).rule_id == 'M2'


def test_exhaustive_truth_table_and_never_lower_than_1_1_2():
    names = OLD_FACTS + NEW_FACTS
    checked = 0
    for vals in itertools.product((None, False, True), repeat=len(names)):
        f = dict(zip(names, vals))
        for no_need in ((False, True) if f['in_safe_place'] is True else (False,)):
            got = rule_for(f, no_need)
            assert got == new_rule(f, no_need), f
            if all(f[k] is None for k in NEW_FACTS):
                old = old_rule(f, no_need)
                assert RANK[LEVEL[got]] >= RANK[LEVEL[old]], (f, old, got)
            checked += 1
    assert checked == 3 ** 14 + 3 ** 13


def test_unknown_or_unsupported_facts_never_activate():
    assert evaluate_priority(RiskFacts(**{n: True for n in RiskFacts.model_fields}), {}).rule_id == 'P1'


# ---------------------------------------------------------------------------
# Grounding of new and widened facts
# ---------------------------------------------------------------------------

def g(field, text, value=True, question=None):
    ex = ground(Extraction(risk_facts={field: value}, risk_fact_evidence={field: text}), text,
                risk_question=question)
    return getattr(ex.risk_facts, field)


@pytest.mark.parametrize('field,text,expected', [
    ('life_threat', 'ลูกโดนไฟดูด ไม่ตอบสนอง', True),
    ('life_threat', 'ลูกโดนไฟดูด', True),
    ('no_escape_route', 'ขึ้นหลังคาไม่ได้ ไม่มีทางหนี', True),
    ('no_escape_route', 'หนีไม่ได้แล้ว', True),
    ('no_escape_route', 'ยังมีทางหนี', None),
    ('no_escape_route', 'ไม่แน่ใจว่ามีทางหนีไหม', None),
    ('imminent_danger', 'น้ำถึงคอแล้ว', True),
    ('imminent_danger', 'บ้านกำลังพัง', True),
    ('imminent_danger', 'บ้านไม่ได้พัง', None),
    ('missing_in_danger', 'ลูกถูกน้ำพัดหายไป', True),
    ('missing_in_danger', 'พ่อตกน้ำแล้วไม่โผล่ขึ้นมา', True),
    ('missing_person', 'ยายหายไปตั้งแต่เมื่อคืน ตามหาไม่เจอ', True),
    ('missing_person', 'ติดต่อแม่ไม่ได้', True),
    ('missing_person', 'ยังไม่รู้ว่าแม่อยู่ที่ไหน', True),
    ('missing_person', 'ไฟดับหายไปทั้งซอย', None),
    ('missing_person', 'โทร 1669 ไม่ติด', None),
    ('missing_person', 'เจอแม่แล้ว', None),
    ('unaccompanied_child', 'ลูกอายุ 6 ขวบอยู่บ้านคนเดียว', True),
    ('unaccompanied_child', 'เด็กอยู่ลำพังไม่มีผู้ใหญ่', True),
    ('unaccompanied_child', 'มีเด็ก 2 คน', None),
    ('unaccompanied_child', 'ลูกอยู่กับยาย', None),
    ('needs_evacuation', 'ต้องการอพยพ', True),
    ('needs_evacuation', 'ขอเรือช่วยอพยพ', True),
    ('needs_evacuation', 'ไม่อยากอพยพ', None),
    ('in_safe_place', 'บ้านไม่ปลอดภัยแล้ว', None),
    ('unsafe_to_evacuate', 'มีสายไฟขาดแช่น้ำหน้าบ้าน', True),
    ('unsafe_to_evacuate', 'ไฟรั่วทางออก', True),
])
def test_grounding_new_and_widened_facts(field, text, expected):
    assert g(field, text) is expected


def test_unsafe_shelter_is_a_false_safe_place_report():
    assert g('in_safe_place', 'บ้านไม่ปลอดภัยแล้ว', value=False) is False
    assert g('in_safe_place', 'ตรงนี้ไม่ปลอดภัย', value=False) is False


@pytest.mark.parametrize('text', ['มีเด็ก 3 คน', 'มีผู้สูงอายุ คนท้อง', 'ลูกอายุ 5 ปี'])
def test_vulnerable_groups_alone_do_not_escalate(text):
    ex = ground(Extraction(risk_facts={n: True for n in RiskFacts.model_fields},
                           risk_fact_evidence={n: text for n in RiskFacts.model_fields}), text)
    assert evaluate_priority(ex.risk_facts, ex.risk_fact_evidence).rule_id == 'P1'


# ---------------------------------------------------------------------------
# life_threat negation per person / symptom / time
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('text,expected', [
    ('ไม่มีคนจมน้ำ แต่แม่หมดสติ', True),
    ('พ่อไม่ได้หมดสติ แต่แม่หมดสติ', True),
    ('เมื่อกี้แม่หมดสติ ตอนนี้ยังไม่ฟื้น', True),
    ('แม่หมดสติ ลูกไม่เป็นไร', True),
    ('ไม่มีใครบาดเจ็บสาหัส แต่ลูกหายใจไม่ออก', True),
    ('เมื่อกี้หมดสติ ตอนนี้ไม่ได้หมดสติแล้ว', None),
    ('แม่หมดสติ ตอนนี้ฟื้นแล้ว', None),
    ('แม่ไม่ได้หมดสติ', None),
    ('ไม่มีคนจมน้ำ', None),
])
def test_life_threat_negation_is_scoped_by_person_symptom_and_time(text, expected):
    assert g('life_threat', text) is expected


@pytest.mark.parametrize('text', ['ไม่มีคนจมน้ำ แต่แม่หมดสติ', 'พ่อไม่ได้หมดสติ แต่แม่หมดสติ'])
def test_life_threat_cannot_be_reported_false_while_another_person_is_in_danger(text):
    assert g('life_threat', text, value=False) is None


def test_multi_person_message_keeps_every_reported_fact():
    text = 'แม่ติดเตียง อพยพเองไม่ได้ ลูกอายุ 6 ขวบอยู่บ้านคนเดียว ยายหายไปตั้งแต่เมื่อคืน'
    ex = ground(Extraction(risk_facts={'cannot_self_evacuate': True, 'unaccompanied_child': True, 'missing_person': True},
                           risk_fact_evidence={'cannot_self_evacuate': 'แม่ติดเตียง อพยพเองไม่ได้',
                                               'unaccompanied_child': 'ลูกอายุ 6 ขวบอยู่บ้านคนเดียว',
                                               'missing_person': 'ยายหายไปตั้งแต่เมื่อคืน'}), text)
    assert (ex.risk_facts.cannot_self_evacuate, ex.risk_facts.unaccompanied_child, ex.risk_facts.missing_person) == (True, True, True)
    assert evaluate_priority(ex.risk_facts, ex.risk_fact_evidence).rule_id == 'H2'


# ---------------------------------------------------------------------------
# Downgrades: unknown never lowers; evidence lowers; medical waits for confirmation
# ---------------------------------------------------------------------------

def merged(current, evidence, update_facts, update_evidence, text):
    return merge_facts_with_holds(RiskFacts(**current), evidence,
                                  Extraction(risk_facts=update_facts, risk_fact_evidence=update_evidence), text)


def test_unknown_answer_never_lowers():
    facts, ev, held = merged({'trapped': True}, {'trapped': 'ติดอยู่ในบ้าน'}, {}, {}, 'ไม่ทราบ')
    assert facts.trapped is True and not held


def test_evidence_of_resolved_non_medical_risk_lowers():
    facts, ev, held = merged({'trapped': True}, {'trapped': 'ติดอยู่ในบ้าน'},
                             {'trapped': False}, {'trapped': 'ออกมาได้แล้ว'}, 'ออกมาได้แล้ว')
    assert facts.trapped is False and not held


@pytest.mark.parametrize('name,quote,text', [
    ('life_threat', 'แม่ฟื้นแล้ว', 'แม่ฟื้นแล้ว'),
    ('essential_medication_risk', 'ไม่ใช่ยาที่ขาดไม่ได้', 'ไม่ใช่ยาที่ขาดไม่ได้'),
])
def test_medical_downgrade_is_held_for_confirmation(name, quote, text):
    facts, ev, held = merged({name: True}, {name: 'เดิม'}, {name: False}, {name: quote}, text)
    assert getattr(facts, name) is True and ev[name] == 'เดิม'
    assert held == {name: quote}
    facts2, _ = merge_facts(RiskFacts(**{name: True}), {name: 'เดิม'},
                            Extraction(risk_facts={name: False}, risk_fact_evidence={name: quote}), text)
    assert getattr(facts2, name) is True


# ---------------------------------------------------------------------------
# Flow
# ---------------------------------------------------------------------------

def agent_with(extractor):
    s = Store('sqlite:///:memory:')
    a = Agent1(s, KnowledgeBase(ROOT / 'app/knowledge_th.csv', allow_unreviewed=True),
               extractor=extractor, generator=ResponseGenerator(use_llm=False))
    a.handle('u', postback='consent=yes')
    return a


def one_fact(name, value=True):
    def extract(text, *args):
        return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                          risk_facts={name: value}, risk_fact_evidence={name: text})
    return extract


@pytest.mark.parametrize('name,text', [
    ('missing_in_danger', 'ลูกถูกน้ำพัดหายไป'),
    ('life_threat', 'ลูกโดนไฟดูด'),
])
def test_new_critical_rules_ask_for_location_first(name, text):
    a = agent_with(one_fact(name))
    out = a.handle('u', text=text)
    case = a.store.load_case(out.case_id)
    assert case.priority.level.value == 'critical'
    assert out.pending_question == 'location'
    assert '• สายด่วน' not in out.output_text


def test_critical_followups_continue_intake_without_repeating_emergency_notice():
    a = agent_with(one_fact('life_threat'))
    first = a.handle('u', text='แม่หมดสติ')
    assert 'มีภาวะคุกคามชีวิตที่ต้องขอความช่วยเหลือฉุกเฉินทันที' not in first.output_text
    assert '• สายด่วน' not in first.output_text
    assert first.pending_question == 'location'

    unable = a.handle('u', text='ส่งหมุดไม่ได้')
    a.extract = one_fact('life_threat')
    followup = a.handle('u', text='แม่ยังหมดสติ')
    for out in (unable, followup):
        assert out.case_id == first.case_id
        assert '• สายด่วน' not in out.output_text
        assert '1669' not in out.output_text and '1784' not in out.output_text
    assert a.store.load_case(first.case_id).priority.rule_id == 'C1'


@pytest.mark.parametrize("extractor_available", [True, False])
def test_seizure_and_two_grandparents_survive_location_and_help_turns(extractor_available):
    def extract(text, *_):
        if not extractor_available:
            raise ConnectionError("Gemini unavailable")
        if 'ชัก' in text:
            return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                              context_question='ต้องการให้ช่วยเหลือในด้านใดบ้างคะ')
        return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                          context_complete=True)

    a = agent_with(extract)
    first = a.handle('u', text='ตาชัก ยายติดเตียง ออกจากบ้านไม่ได้')
    case = a.store.load_case(first.case_id)
    assert case.priority.rule_id == 'C1'
    # Owner 2026-12-05 18:10: Critical also gets the 1669/1784 lines at once, then the first aid.
    assert first.kb_doc_ids == ['emergency_1669_how_to_call', 'emergency_1784_flood_report', 'medical_seizure_first_aid']
    assert first.pending_question == 'location'
    assert case.pending_people_confirmation.elderly == 2
    assert case.incident.affected_people.elderly is None

    located = a.handle('u', location=(14.8936, 100.3967))
    option = next(q.data for q in located.quick_replies if (q.data or '').startswith('request_help=food:'))
    helped = a.handle('u', postback=option)
    assert helped.pending_question == 'affected_people_confirmation'
    assert 'ผู้สูงอายุ 2 คน ใช่ไหมคะ?' in helped.output_text
    assert 'มีใครเพิ่มเติมไหมคะ?' in helped.output_text

    repeated = a.handle('u', text='ตา ยาย')
    assert repeated.pending_question == 'affected_people_confirmation'
    assert a.store.load_case(first.case_id).pending_contact_name is None
    accepted = a.handle('u', text='ไม่มีเพิ่มเติมค่ะ')
    assert 'ต้องการให้ช่วยเหลือในด้านใดบ้างคะ' not in accepted.output_text
    assert a.store.load_case(first.case_id).incident.affected_people.elderly == 2


def test_medical_downgrade_requires_reporter_confirmation():
    a = agent_with(one_fact('life_threat'))
    out = a.handle('u', text='แม่หมดสติ')
    case_id = out.case_id
    a.extract = one_fact('life_threat', False)
    out = a.handle('u', text='แม่ฟื้นแล้ว')
    case = a.store.load_case(case_id)
    assert case.priority.rule_id == 'C1'
    assert out.pending_question == 'downgrade_confirm'
    assert a.store.events(case_id, 'priority_downgrade_requested')
    out = a.handle('u', text='ใช่')
    case = a.store.load_case(case_id)
    assert case.priority_facts.life_threat is False and case.priority.rule_id != 'C1'


def test_count_breakdown_inside_incident_survives_uncertain_extractor_and_repeat():
    def extract(text, *_):
        return Extraction(intents=[MessageIntent.INCIDENT], problem=text, problem_evidence=text,
                          context_complete=True, count_unclear=True)

    a = agent_with(extract)
    text = 'น้ำท่วมบ้าน มีผู้ใหญ่ 2 คน เด็ก 1 คน ทุกคนอยู่ชั้นสอง ต้องการอาหาร'
    for _ in range(2):
        out = a.handle('u', text=text)
        case = a.store.load_case(out.case_id)
        assert out.pending_question == 'location'
        assert (case.incident.affected_people.other, case.incident.affected_people.children) == (2, 1)
        assert 'ต้องการอาหาร' in case.incident.problem

    located = a.handle('u', location=(14.8936, 100.3967))
    assert located.pending_question == 'first_name'
    out = a.handle('u', text='มีผู้สูงอายุเพิ่มอีก 1 คนค่ะ')
    people = a.store.load_case(out.case_id).incident.affected_people
    assert (people.other, people.children, people.elderly) == (2, 1, 1)
    assert out.output_text.startswith('เพิ่มผู้สูงอายุ 1 คนแล้วค่ะ ตอนนี้บันทึกผู้ประสบภัยรวม 4 คน')
    assert out.pending_question == 'first_name'


@pytest.mark.parametrize('text', [
    'น้ำท่วมบ้าน มีเด็ก 2 ขวบ ต้องการอาหาร',
    'บ้านผมมีผู้ใหญ่ 2 คน บ้านแม่มีเด็ก 1 คน',
    'น้ำท่วมบ้าน มีเด็ก 1 คนหรือ 2 คน ไม่แน่ใจ',
])
def test_incident_breakdown_does_not_infer_ages_separate_houses_or_estimates(text):
    assert not ground(Extraction(), text).affected_people.has_anyone()


def test_medical_downgrade_declined_keeps_level():
    a = agent_with(one_fact('life_threat'))
    case_id = a.handle('u', text='แม่หมดสติ').case_id
    a.extract = one_fact('life_threat', False)
    a.handle('u', text='แม่ฟื้นแล้ว')
    a.handle('u', text='ไม่ใช่')
    case = a.store.load_case(case_id)
    assert case.priority.rule_id == 'C1' and not case.pending_downgrade


def ready_case():
    a = agent_with(lambda *args: Extraction())
    u = a.store.user('u'); c = a._open_case(u); a.store.save_user(u)
    c.incident.problem = 'น้ำท่วม'; c.incident.affected_people.other = 1
    c.context_complete = True; c.help_status = 'known'
    c.personal = PersonalData(first_name='ก', last_name='ข', phone_number='0812345678',
                              location=Location(latitude=14.9, longitude=100.4))
    refresh_slots(c); a.store.save_case(c)
    return a, c


def test_assessment_questions_never_ask_water_depth():
    depth = re.compile(r"ระดับน้ำ|สูงแค่ไหน|ลึก|ถึงเอว|ถึงคอ|ท่วมถึง|กี่เมตร|กี่เซน|น้ำสูง")
    a, c = ready_case()
    c.priority_facts = RiskFacts(trapped=True, in_safe_place=False, needs_evacuation=True)
    asked = []
    for _ in range(20):
        r = Reply(); a._ask_assessment(c, r); asked.extend(r.parts)
    a2, c2 = ready_case()
    c2.priority_facts = RiskFacts(no_escape_route=True); c2.risk_fact_evidence = {'no_escape_route': 'หนีไม่ได้'}
    a2._refresh_priority(c2)
    r = Reply(); a2._continue(c2, r); asked.extend(r.parts)
    assert asked and not [q for q in asked if depth.search(q)]


def test_h8_asks_about_imminent_danger_and_short_yes_escalates_to_c2():
    a, c = ready_case()
    c.priority_facts = RiskFacts(no_escape_route=True); c.risk_fact_evidence = {'no_escape_route': 'หนีไม่ได้'}
    a._refresh_priority(c); a.store.save_case(c)
    u = a.store.user('u'); u['current_case_id'] = c.case_id; a.store.save_user(u)
    r = Reply(); a._continue(c, r); a.store.save_case(c)
    assert c.priority.rule_id == 'H8' and c.pending_question == 'assessment:imminent_danger'
    a.extract = lambda *args: Extraction(intents=[MessageIntent.INCIDENT])
    out = a.handle('u', text='มีค่ะ')
    c = a.store.load_case(c.case_id)
    assert c.priority.rule_id == 'C2'
    assert any((q.data or '').startswith('confirm=') for q in out.quick_replies)
    assert '• สายด่วน' not in out.output_text


# ---------------------------------------------------------------------------
# Regression on saved Gemini outputs (no live call)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('report', ['live-extraction-results.json', 'live-extraction-firstpass.json'])
def test_saved_live_extractions_are_never_rated_lower(report):
    path = REPORTS / report
    if not path.exists():
        pytest.skip('saved live results not present')
    for r in json.loads(path.read_text(encoding='utf-8'))['results']:
        ex = ground(Extraction.model_validate(r['raw']), r['input'])
        got = evaluate_priority(ex.risk_facts, ex.risk_fact_evidence)
        expected_level = LEVEL.get(r['expected'], 'P1')
        assert RANK[LEVEL[got.rule_id]] >= RANK[expected_level], (r['input'], r['expected'], got.rule_id)
