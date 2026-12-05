from datetime import timedelta
import pytest
from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.schemas import Extraction,now_bkk,IntakeStatus,CaseStatus
from app.store import Store


def fixture():
 s=Store('sqlite:///:memory:');a=Agent1(s,KnowledgeBase(),extractor=lambda *args:Extraction(),generator=ResponseGenerator(use_llm=False))
 a.handle('u',postback='consent=yes');u=s.user('u');c=a._open_case(u);s.save_user(u)
 return s,a,c


def test_draft_reminder_after_30_minutes_only_once():
 s,a,c=fixture();now=now_bkk();c.last_user_at=now-timedelta(minutes=31);s.save_case(c)
 assert len(a.due_reminders(now))==1
 assert a.due_reminders(now+timedelta(hours=1))==[]
 assert s.load_case(c.case_id).reminder_sent
 s.close()


def test_no_reminder_before_timeout():
 s,a,c=fixture();now=now_bkk();c.last_user_at=now-timedelta(minutes=29);s.save_case(c)
 assert a.due_reminders(now)==[]
 s.close()


@pytest.mark.parametrize('closed',[True,False])
def test_closed_or_confirmed_cases_are_not_reminded(closed):
 s,a,c=fixture();now=now_bkk();c.last_user_at=now-timedelta(hours=1)
 if closed:c.case_status=CaseStatus.INACTIVE
 else:c.intake_status=IntakeStatus.CONFIRMED;c.current_version=1
 s.save_case(c)
 assert a.due_reminders(now)==[]
 s.close()
