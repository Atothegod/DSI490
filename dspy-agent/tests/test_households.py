from pathlib import Path
from app.agent import Agent1,Reply
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction,CaseIntent
from app.extraction import reported_total,incident_clauses
from app.store import Store
from app.privacy import filter_text


def setup(extractor=None):
 s=Store('sqlite:///:memory:')
 a=Agent1(s,KnowledgeBase(Path(__file__).parents[1] / 'app/knowledge_th.csv'),extractor=extractor or (lambda *args:Extraction()),generator=ResponseGenerator(use_llm=False))
 a.handle('u',postback='consent=yes');u=s.user('u');c=a._open_case(u);s.save_user(u)
 c.incident.problem='น้ำท่วม ต้องการอาหาร';c.help_status='known';c.help_evidence='ต้องการอาหาร';c.context_complete=True
 c.incident.affected_people.children=1;c.incident.affected_people.elderly=1;c.incident.affected_people.other=3
 s.save_case(c);return a,c


def test_total_replaces_stale_breakdown():
 a,c=setup()
 for text,count in [('น้ำท่วมที่คลองสาม มี 2 คน',2),('มีคนติดอยู่ 5 คน',5),('ขอแก้ครับ จริง ๆ มี 3 คน',3),('อยู่บ้านคนเดียวครับ',1),('รวมทั้งหมด 5 คน',5)]:
  a._merge(c,Extraction(affected_people={'other':count},affected_people_evidence={'other':text}),filter_text(text))
  assert c.incident.affected_people.other==count
  assert c.incident.affected_people.children is None
  assert c.incident.affected_people.elderly is None


def test_multihome_message_is_not_merged():
 a,c=setup();before=c.incident.model_dump()
 out=a.handle('u',text='บ้านผมที่คลองสามน้ำท่วม มี 2 คน บ้านแม่ที่คลองหกก็ท่วม มี 3 คน')
 assert out.pending_question=='multiple_incidents'
 assert len(out.quick_replies)==2
 assert a.store.load_case(c.case_id).incident.model_dump()==before
 assert len(a.store.active_cases('u'))==1


def test_new_case_requires_confirmation_and_same_case_retains_help():
 text='วันนี้มีปัญหาอีกแล้ว'
 def ex(message,*args):return Extraction(case_intent=CaseIntent.NEW_CASE,intents=['incident'],problem=message,problem_evidence=message,context_complete=True)
 a,c=setup(ex)
 out=a.handle('u',text=text)
 assert out.pending_question=='case_intent_confirmation'
 assert len(a.store.active_cases('u'))==1
 out=a.handle('u',postback=out.quick_replies[1].data)
 assert len(a.store.active_cases('u'))==1
 assert a.store.load_case(c.case_id).help_status=='known'


def test_count_correction_cannot_open_case():
 a,c=setup(lambda text,*args:Extraction(case_intent=CaseIntent.NEW_CASE,intents=['incident'],problem=text,problem_evidence=text))
 a.handle('u',text='ขอแก้ครับ จริง ๆ มี 3 คน')
 assert len(a.store.active_cases('u'))==1
 assert a.store.load_case(c.case_id).incident.affected_people.other==3
 assert a.store.load_case(c.case_id).help_status=='known'


def test_companions_are_clarified_without_mutation():
 a,c=setup();before=c.incident.affected_people.model_dump()
 out=a.handle('u',text='มีคนอยู่ด้วย 4 คน')
 assert 'รวมตัวคุณ' in out.output_text
 assert a.store.load_case(c.case_id).incident.affected_people.model_dump()==before


def test_missing_help_offers_choices_after_two_asks():
 # 2026-12-05 owner decision: no endless repeats. The second ask already offers the choices;
 # a third ask without anything new from the user is paused (test_one_process.py).
 a,c=setup();c.help_status='missing';c.help_evidence=None
 for _ in range(2):
  r=Reply();a._continue(c,r)
 assert a.t['ask_requested_help'] not in r.parts
 assert len(r.quick_replies)==4
 assert reported_total('ลูกอายุ 5 ปี') is None


def test_new_house_selection_creates_separate_case_without_old_needs():
 a,c=setup(lambda text,*args:Extraction(intents=['incident'],problem=text,problem_evidence=text))
 out=a.handle('u',text='บ้านผมที่คลองสามน้ำท่วม มี 2 คน บ้านแม่ที่คลองหกก็ท่วม มี 3 คน')
 out=a.handle('u',postback=out.quick_replies[1].data)
 assert len(a.store.active_cases('u'))==2
 assert out.case_id!=c.case_id
 new=a.store.load_case(out.case_id)
 assert new.incident.affected_people.other==3
 assert new.help_status=='missing'
 assert a.store.load_case(c.case_id).help_status=='known'


def test_request_help_buttons_keep_current_case_and_persist_counter():
 a,c=setup(lambda text,*args:Extraction(intents=['incident'],problem=text,problem_evidence=text,help_status='known',help_evidence=text))
 c.incident.problem='น้ำท่วม';c.help_status='missing';c.help_evidence=None
 r=Reply();a._continue(c,r);a.store.save_case(c)
 out=a.handle('u',postback=r.quick_replies[0].data)
 assert out.case_id==c.case_id
 assert a.store.load_case(c.case_id).help_status=='known'
 assert a.store.load_case(c.case_id).help_ask_count==1


def test_nonmedical_flood_context_does_not_wait_for_counts_or_onset():
 text='ตอนนี้น้ำท่วมบ้าน ทุกคนอยู่ชั้นสองที่น้ำไม่ถึง แต่ออกจากบ้านไม่ได้ ต้องการอาหาร'
 a,c=setup()
 ex=Extraction(problem=text,problem_evidence=text,context_complete=False,context_missing=['จำนวนคน'],context_question='มีผู้อยู่ในบ้านกี่คนคะ',risk_facts={'basic_needs_unmet':True},risk_fact_evidence={'basic_needs_unmet':'ต้องการอาหาร'})
 a._merge(c,ex,filter_text(text))
 assert c.context_complete and c.context_question is None


def test_short_followup_uses_current_topic_kb_even_if_model_rephrases_badly():
 from app.response import Composed
 a,c=setup();c.consultation_active=True
 c.incident.problem='คุณพ่อล้มเมื่อเช้า เจ็บขา ขาบวม ไม่มีแผล ไม่มีเลือดออก ยังเดินได้แต่เจ็บ ต้องการปรึกษา'
 c.problem_display=c.incident.problem
 a.kb=KnowledgeBase(Path(__file__).parents[1]/'app/knowledge_th.csv',allow_unreviewed=True)
 selected=[]
 def generate(*args,**kwargs):
  selected.extend(d.kb_doc_id for d in kwargs['docs'])
  return Composed('รับทราบค่ะ',[],False)
 a.generate=generate
 a._support(Reply(),c,Extraction(intents=['question'],question='ขอรายละเอียดทั่วไปที่ไม่มีคำค้นตรง'),filter_text('ทำไงดี'))
 assert 'medical_bruise_sprain_minor_injury' in selected
