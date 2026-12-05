from pathlib import Path
import pytest
from app.agent import Agent1,Reply
from app.case import refresh_slots
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction,IntakeStatus,PersonalData,Location,RiskFacts
from app.store import Store
from app.extraction import ground
from app.priority import evaluate_priority


def ready():
 s=Store('sqlite:///:memory:')
 a=Agent1(s,KnowledgeBase(Path(__file__).parents[1] / 'app/knowledge_th.csv'),extractor=lambda *args:Extraction(),generator=ResponseGenerator(use_llm=False))
 a.handle('u',postback='consent=yes')
 u=s.user('u');c=a._open_case(u);s.save_user(u)
 c.incident.problem='น้ำท่วม แจ้งให้ทราบ';c.incident.affected_people.other=1
 c.context_complete=True;c.help_status='none'
 c.personal=PersonalData(first_name='สมชาย',last_name='ใจดี',phone_number='0812345678',location=Location(latitude=14.9,longitude=100.4))
 refresh_slots(c);c.intake_status=IntakeStatus.AWAITING_CONFIRMATION;s.save_case(c)
 return a,c


def test_p1_blocked_then_l1_confirmed():
 a,c=ready()
 out=a.handle('u',postback=f'confirm={c.case_id}:{c.draft_rev}')
 assert out.pending_question=='assessment:in_safe_place'
 assert not a.store.pipeline_rows()
 a.extract=lambda *args:Extraction(intents=['incident'],risk_facts={'in_safe_place':True},risk_fact_evidence={'in_safe_place':'ทุกคนอยู่ในจุดที่น้ำไม่ถึง','needs_answer':'ไม่ต้องการความช่วยเหลือ'},needs_answer='none')
 out=a.handle('u',text='ทุกคนอยู่ในจุดที่น้ำไม่ถึง ไม่ต้องการความช่วยเหลือ')
 assert out.intake_status==IntakeStatus.AWAITING_CONFIRMATION
 c=a.store.load_case(c.case_id)
 out=a.handle('u',postback=f'confirm={c.case_id}:{c.draft_rev}')
 assert out.intake_status==IntakeStatus.CONFIRMED
 assert a.store.pipeline_rows()[0]['incident_priority']['level']=='low'


def test_unknown_does_not_loop_or_export():
 a,c=ready();questions=[]
 for _ in range(10):
  r=Reply();a._ask_assessment(c,r);questions.extend(r.parts)
 actual=[q for q in questions if 'เคสยังไม่ถูกส่งต่อ' not in q]
 assert len(actual)==len(set(actual))
 assert c.intake_status==IntakeStatus.AWAITING_USER_INPUT
 assert c.priority_facts.in_safe_place is None
 assert not a.store.pipeline_rows()


@pytest.mark.parametrize('answer,value',[('ใช่',True),('ไม่มี',False),('ไม่ทราบ',None)])
def test_contextual_answers(answer,value):
 ex=Extraction(risk_facts={'in_safe_place':value},risk_fact_evidence={'in_safe_place':answer})
 out=ground(ex,answer,risk_question='ตอนนี้ทุกคนอยู่ในจุดที่น้ำไม่ถึงและปลอดภัยไหมคะ?')
 assert out.risk_facts.in_safe_place==value


def test_no_contextual_positive_without_question():
 ex=ground(Extraction(risk_facts={'in_safe_place':True},risk_fact_evidence={'in_safe_place':'ใช่'}),'ใช่')
 assert ex.risk_facts.in_safe_place is None


def test_all_rules_still_match():
 data=[({'life_threat':True},'C1'),({'trapped':True,'water_rising':True},'H1'),({'cannot_self_evacuate':True},'H2'),({'water_rising':True,'in_safe_place':False},'H3'),({'essential_medication_risk':True},'H4'),({'trapped':True,'unsafe_to_evacuate':True},'H5'),({'basic_needs_unmet':True},'M1'),({'trapped':True},'M2')]
 for facts,rule in data:
  result=evaluate_priority(RiskFacts(**facts),{k:k for k in facts})
  assert result.rule_id==rule
