from pathlib import Path
import pytest
from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction,IntakeStatus,SlotName
from app.store import Store


@pytest.mark.parametrize('pending',['first_name','last_name',None])
@pytest.mark.parametrize('context_complete',[True,False])
def test_full_names_work_during_intake_and_resume(pending,context_complete):
 s=Store('sqlite:///:memory:')
 def forbidden(*args):pytest.fail('Contact must not enter LLM')
 a=Agent1(s,KnowledgeBase(),extractor=forbidden,generator=ResponseGenerator(use_llm=False))
 a.handle('u',postback='consent=yes');u=s.user('u');c=a._open_case(u);s.save_user(u)
 c.incident.problem='น้ำท่วม ต้องการอาหาร';c.help_status='known';c.help_evidence='ต้องการอาหาร'
 c.context_complete=context_complete;c.pending_question=pending;c.intake_status=IntakeStatus.AWAITING_USER_INPUT if pending is None else IntakeStatus.COLLECTING
 s.save_case(c)
 a.handle('u',text='จิดาภา มณีน้อย')
 c=s.load_case(c.case_id)
 assert c.personal.first_name=='จิดาภา' and c.personal.last_name=='มณีน้อย'
 s.close()


@pytest.mark.parametrize('text',['โอเค','เดี๋ยวนะ','รอแป๊บ','ขอบคุณค่ะ'])
def test_filler_does_not_become_contact_or_consume_attempt(text):
 s=Store('sqlite:///:memory:');a=Agent1(s,KnowledgeBase(),extractor=lambda *args:pytest.fail('No LLM'),generator=ResponseGenerator(use_llm=False))
 a.handle('u',postback='consent=yes');u=s.user('u');c=a._open_case(u);s.save_user(u)
 c.pending_question='first_name';s.save_case(c)
 a.handle('u',text=text);loaded=s.load_case(c.case_id)
 assert loaded.personal.first_name is None
 assert loaded.slots[SlotName.FIRST_NAME].ask_count==0
 s.close()


def test_declined_consent_never_creates_incident_or_calls_model():
 s=Store('sqlite:///:memory:');a=Agent1(s,KnowledgeBase(),extractor=lambda *args:pytest.fail('No LLM'),generator=ResponseGenerator(use_llm=False))
 a.handle('u',text='ชื่อสมชาย เบอร์0891234567 น้ำท่วม')
 assert s.active_cases('u')==[]
 a.handle('u',postback='consent=no')
 a.handle('u',text='เบอร์0891234567')
 assert s.active_cases('u')==[]
 s.close()
