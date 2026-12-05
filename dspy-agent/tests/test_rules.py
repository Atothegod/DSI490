import itertools
import pytest
from pydantic import ValidationError
from app.priority import evaluate_priority
from app.extraction import ground
from app.schemas import RiskFacts,Extraction,AffectedPeople


def assessed(**facts):
 return evaluate_priority(RiskFacts(**facts),{key:'รายงาน '+key for key in facts})


@pytest.mark.parametrize('facts,rule,level',[
 ({'life_threat':True},'C1','critical'),
 ({'trapped':True,'water_rising':True},'H1','high'),
 ({'cannot_self_evacuate':True},'H2','high'),
 ({'cannot_self_evacuate':True,'in_safe_place':True},'P1','medium'),
 ({'water_rising':True,'in_safe_place':False},'H3','high'),
 ({'water_rising':True},'P1','medium'),
 ({'essential_medication_risk':True},'H4','high'),
 ({'trapped':True,'unsafe_to_evacuate':True},'H5','high'),
 ({'unsafe_to_evacuate':True},'P1','medium'),
 ({'basic_needs_unmet':True},'M1','medium'),
 ({'trapped':True},'M2','medium'),
 ({},'P1','medium'),
])
def test_rules(facts,rule,level):
 p=assessed(**facts)
 assert p.rule_id==rule and p.level.value==level
 if rule=='P1':
  with pytest.raises(ValueError):p.pipeline_payload()
 else:assert set(p.pipeline_payload())=={'level','reason'}


def test_exhaustive_6561_tri_state_combinations():
 names=list(RiskFacts.model_fields)
 for vals in itertools.product([None,False,True],repeat=8):
  f=dict(zip(names,vals))
  expected=('C1' if f['life_threat'] is True else 'H1' if f['trapped'] is True and f['water_rising'] is True else 'H2' if f['cannot_self_evacuate'] is True and f['in_safe_place'] is not True else 'H3' if f['water_rising'] is True and f['in_safe_place'] is False else 'H4' if f['essential_medication_risk'] is True else 'H5' if f['trapped'] is True and f['unsafe_to_evacuate'] is True else 'M1' if f['basic_needs_unmet'] is True else 'M2' if f['trapped'] is True else 'P1')
  got=assessed(**f).rule_id
  # Ruleset 1.2.0 widened H3 to in_safe_place=false alone (approved 2026-12-05):
  # a lower-ranked 1.1.x rule may become H3; nothing else may differ.
  widened=f['in_safe_place'] is False and expected in {'H4','H5','M1','M2','P1'} and got=='H3'
  assert got==expected or widened


def test_no_evidence_cannot_activate_rules():
 assert evaluate_priority(RiskFacts(**{n:True for n in RiskFacts.model_fields}),{}).rule_id=='P1'


@pytest.mark.parametrize('field,text,expected',[
 ('life_threat','พ่อหมดสติ',True),('life_threat','หายใจไม่ออก',True),
 ('life_threat','แม่ขาพลิก',None),('life_threat','ขอปรึกษาหมอ',None),
 ('life_threat','ถ้ามีคนหมดสติควรทำไง',None),('life_threat','ไม่ได้หมดสติ',None),
 ('life_threat','บ้านจมน้ำ',None),
 ('trapped','ออกไม่ได้',True),('trapped','ไม่มีคนติด',None),
 ('trapped','ออกมาได้แล้ว',None),('water_rising','น้ำกำลังสูงขึ้น',True),
 ('water_rising','น้ำคงที่แล้ว',None),('water_rising','น้ำไม่เพิ่มแล้ว',None),
 ('unsafe_to_evacuate','น้ำสูงถึงเอว',True),('unsafe_to_evacuate','น้ำยังไม่ถึงเอว',None),
 ('cannot_self_evacuate','ลูกอายุ 5 ปี',None),('cannot_self_evacuate','ผู้สูงอายุ คนท้อง',None),
 ('cannot_self_evacuate','พ่อติดเตียง',True),('in_safe_place','ทุกคนยังไม่ปลอดภัย',None),
 ('in_safe_place','ทุกคนอยู่ในจุดที่น้ำไม่ถึง',True),('basic_needs_unmet','ขาดอาหาร',True),
 ('basic_needs_unmet','ไม่ขาดอาหาร',None),('essential_medication_risk','ขาดยาอินซูลิน',None),
 ('essential_medication_risk','ยานี้ขาดไม่ได้',True),
 ('essential_medication_risk','ยานี้ไม่ใช่ยาที่ขาดไม่ได้',None),
])
def test_grounding_resists_inferences_and_negations(field,text,expected):
 ex=ground(Extraction(risk_facts={field:True},risk_fact_evidence={field:text}),text)
 assert getattr(ex.risk_facts,field) is expected


@pytest.mark.parametrize('field',list(RiskFacts.model_fields))
def test_fabricated_evidence_is_removed(field):
 ex=ground(Extraction(risk_facts={field:True},risk_fact_evidence={field:'คำที่ไม่ได้พิมพ์'}),'ทดสอบ')
 assert getattr(ex.risk_facts,field) is None


@pytest.mark.parametrize('value',[True,False,0,-1,1.5,'abc'])
def test_invalid_count_types_and_values(value):
 with pytest.raises(ValidationError):AffectedPeople(children=value)


@pytest.mark.parametrize('value',['unknown','false',0,1])
def test_tri_state_does_not_coerce_strings_or_numbers(value):
 with pytest.raises(ValidationError):RiskFacts(life_threat=value)


@pytest.mark.parametrize('text',[
 'ทุกคนอยู่ในจุดที่น้ำไม่ถึง ไม่ต้องการความช่วยเหลือ แจ้งให้ทราบ',
 'ไม่มีคนติดอยู่ ทุกคนอยู่ในจุดที่น้ำไม่ถึง ไม่ต้องการความช่วยเหลือ',
 'แม่ติดเตียง แต่ทุกคนอยู่ในจุดที่น้ำไม่ถึง ไม่ต้องการความช่วยเหลือ',
])
def test_safe_no_need_does_not_depend_on_duplicate_llm_field(text):
 ex=ground(Extraction(risk_facts={'in_safe_place':True},risk_fact_evidence={'in_safe_place':'ทุกคนอยู่ในจุดที่น้ำไม่ถึง'}),text)
 p=evaluate_priority(ex.risk_facts,ex.risk_fact_evidence)
 assert p.rule_id=='L1'
 assert ex.risk_fact_evidence['needs_answer'] in text


def test_new_request_overrides_earlier_denial_in_same_message():
 ex=ground(Extraction(),'ไม่ต้องการความช่วยเหลือเรื่องอาหาร แต่ขอเรือ')
 assert 'needs_answer' not in ex.risk_fact_evidence


@pytest.mark.parametrize('field,text,value,expected',[
 ('trapped','ติดอยู่ในบ้าน ออกไม่ได้ น้ำกำลังสูงขึ้น ต้องการเรือ',True,True),
 ('water_rising','ติดอยู่ในบ้าน ออกไม่ได้ น้ำกำลังสูงขึ้น ต้องการเรือ',True,True),
 ('basic_needs_unmet','ขาดอาหารและน้ำดื่ม ต้องการความช่วยเหลือ',True,True),
 ('cannot_self_evacuate','มีเด็กอายุ 5 ปี',True,None),
 ('essential_medication_risk','ขาดยาอินซูลิน',True,None),
 ('life_threat','บ้านจมน้ำ',True,None),
 ('trapped','ไม่มีคนติดอยู่',True,None),
 ('in_safe_place','ไม่ทราบว่าปลอดภัยไหม',False,None),
])
def test_provider_missing_evidence_map_is_recovered_only_from_explicit_source(field,text,value,expected):
 ex=ground(Extraction(risk_facts={field:value}),text)
 assert getattr(ex.risk_facts,field) is expected
 if expected is not None:assert ex.risk_fact_evidence[field]==text


def test_short_reply_with_provider_omitting_evidence_still_requires_question():
 raw=Extraction(risk_facts={'in_safe_place':True})
 assert ground(raw,'ใช่').risk_facts.in_safe_place is None
 assert ground(raw,'ใช่',risk_question='ทุกคนอยู่ในจุดที่น้ำไม่ถึงไหมคะ').risk_facts.in_safe_place is True
 no_need=ground(Extraction(needs_answer='none'),'ไม่มี',risk_question='ต้องการความช่วยเหลืออะไรคะ')
 assert no_need.risk_fact_evidence['needs_answer']=='ไม่มี'
