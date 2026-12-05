import pytest
from app.privacy import normalize_phone,filter_text
from app.extraction import explicit_count_list,proposed_people,reported_total,ground
from app.schemas import Extraction
from app.agent import Agent1


@pytest.mark.parametrize('raw,want',[
 ('0891234567','0891234567'),('+66 89-123-4567','0891234567'),('089123456',None),
 ('021234567','021234567'),('1669',None),('12345',None),('08912345678',None),
])
def test_phone_normalization(raw,want):assert normalize_phone(raw)==want


@pytest.mark.parametrize('message',[
 'เบอร์ 0891234567','เบอร์ ๐๘๙๑๒๓๔๕๖๗','โทร +66 89 123 4567',
 'ชื่อสมชาย นามสกุลใจดี เบอร์ 0891234567 บ้านเลขที่ 123/4 หมู่ 5',
])
def test_privacy_masks_explicit_pii(message):
 f=filter_text(message)
 assert '0891234567' not in f.text
 if 'สมชาย' in message:
  assert 'สมชาย' not in f.text and 'ใจดี' not in f.text and '123/4' not in f.text


@pytest.mark.parametrize('text,expected',[
 ('พ่อ แม่ ลูกอายุ 5 ปี',{'other':2,'children':1}),('ตายาย',{'elderly':2}),
 ('คนท้อง',{'pregnant_women':1}),('พ่อ แม่ ลูกอายุ 25 ปี',{'other':3}),
 ('ลูกอายุ 5 ปี มีไข้',None),('พ่อแม่ ปู้ย่า',{'other':2,'elderly':2}),
])
def test_role_proposals(text,expected):assert proposed_people(text)==expected


@pytest.mark.parametrize('text,count',[
 ('มี 2 คน',2),('มีคนติดอยู่ 5 คน',5),('จริง ๆ มี 3 คน',3),('อยู่บ้านคนเดียวครับ',1),
 ('ลูกอายุ 5 ปี',None),('มีคนอยู่ด้วย 4 คน',None),('มี 2 คน และมี 3 คน',None),
])
def test_total_evidence(text,count):assert reported_total(text)==count


@pytest.mark.parametrize('text',['เดี๋ยวนะ','โอเค','ไม่ทราบ','มีแผล','อยากตาย','งูกัด'])
def test_not_names(text):assert Agent1._name_parts(text) is None


@pytest.mark.parametrize('number,text',[(2,'สิบสองคน'),(99,'สองคน'),(5,'ลูกอายุ 5 ปี')])
def test_counts_do_not_match_substrings_or_ages(number,text):
 ex=ground(Extraction(affected_people={'other':number},affected_people_evidence={'other':text}),text)
 assert ex.affected_people.other is None


def test_volunteered_name_never_sent_to_llm_or_merged_as_problem():
 from app.agent import Agent1
 from app.knowledge import KnowledgeBase
 from app.response import ResponseGenerator
 from app.store import Store
 s=Store('sqlite:///:memory:')
 def forbidden(*args):pytest.fail('Volunteered PII must not enter LLM')
 a=Agent1(s,KnowledgeBase(),extractor=forbidden,generator=ResponseGenerator(use_llm=False))
 a.handle('u',postback='consent=yes');u=s.user('u');c=a._open_case(u);s.save_user(u)
 c.incident.problem='น้ำท่วม ต้องการอาหาร';c.help_status='known';c.context_complete=True;c.pending_question='location';s.save_case(c)
 out=a.handle('u',text='สมชาย ใจดี')
 assert out.pending_question=='contact_name_confirmation'
 c=s.load_case(c.case_id)
 assert c.personal.first_name is None
 assert 'สมชาย' not in c.incident.problem
 a.handle('u',postback=out.quick_replies[0].data)
 assert s.load_case(c.case_id).personal.first_name=='สมชาย'
 s.close()


@pytest.mark.parametrize('text,count',[
 ('เมื่อเช้าอยู่บ้านคนเดียว ตอนนี้มี 3 คน',3),
 ('ตอนแรกมี 5 คน ตอนนี้เหลือ 3 คน',3),
 ('มี 5 คน ขอแก้ครับ จริง ๆ มี 2 คน',2),
])
def test_latest_total_in_same_message_wins(text,count):assert reported_total(text)==count
