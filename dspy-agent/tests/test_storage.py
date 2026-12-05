from app.priority import RULESET_VERSION
import os,json,uuid
from concurrent.futures import ThreadPoolExecutor
import pytest
from app.agent import Agent1
from app.case import refresh_slots
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator
from app.priority import evaluate_priority
from app.schemas import Extraction,IntakeStatus,PersonalData,Location,RiskFacts
from app.store import Store


@pytest.fixture(params=['sqlite','postgres'])
def db(request):
 schema=None;admin=None
 if request.param=='postgres':
  url=os.getenv('VERIFICATION_POSTGRES_URL')
  if not url:pytest.skip('Set VERIFICATION_POSTGRES_URL for isolated PostgreSQL integration tests')
  import psycopg
  from psycopg import sql
  admin=psycopg.connect(url,autocommit=True)
  assert admin.info.dbname=='verification','Use a disposable verification DB only'
  schema='verify_'+uuid.uuid4().hex
  admin.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
  store=Store(url+'?options=-csearch_path%3D'+schema)
 else:store=Store('sqlite:///:memory:')
 yield store
 store.close()
 if admin:
  from psycopg import sql
  admin.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)));admin.close()


def ready(store):
 a=Agent1(store,KnowledgeBase(),extractor=lambda *args:Extraction(),generator=ResponseGenerator(use_llm=False))
 a.handle('user',postback='consent=yes');u=store.user('user');c=a._open_case(u);store.save_user(u)
 c.incident.problem='ติดอยู่ในบ้าน ออกไม่ได้ ต้องการอาหาร';c.incident.affected_people.other=2
 c.help_status='known';c.help_evidence='ต้องการอาหาร';c.context_complete=True
 c.personal=PersonalData(first_name='สมชาย',last_name='ใจดี',phone_number='0812345678',location=Location(latitude=14.9,longitude=100.4))
 c.priority_facts=RiskFacts(trapped=True);c.risk_fact_evidence={'trapped':'ออกไม่ได้'}
 a._refresh_priority(c);refresh_slots(c);c.intake_status=IntakeStatus.AWAITING_CONFIRMATION;store.save_case(c)
 return a,c


def test_only_confirmed_public_contract(db):
 a,c=ready(db)
 assert db.pipeline_rows()==[]
 out=a.handle('user',postback=f'confirm={c.case_id}:{c.draft_rev}')
 assert out.intake_status==IntakeStatus.CONFIRMED
 row=db.pipeline_rows()[0]
 assert row['incident_priority']['level']=='medium'
 assert set(row['incident_priority'])=={'level','reason'}
 assert row['confirmed_at']
 assert not any(k in json.dumps(row,ensure_ascii=False) for k in ('risk_fact_evidence','ruleset_version','evaluated_at','first_name','phone_number'))
 assert db.events(c.case_id,'priority_evaluated')[-1]['ruleset_version']==RULESET_VERSION
 # A draft edit cannot alter the last confirmed snapshot.
 loaded=db.load_case(c.case_id);loaded.incident.problem='แก้ไขใหม่';db.save_case(loaded)
 assert db.pipeline_rows()[0]==row


def test_stale_and_other_user_confirmation_blocked(db):
 a,c=ready(db)
 for user,data in [('user',f'confirm={c.case_id}:{c.draft_rev+1}'),('attacker',f'confirm={c.case_id}:{c.draft_rev}')]:
  if user=='attacker':a.handle(user,postback='consent=yes')
  a.handle(user,postback=data)
  assert db.pipeline_rows()==[]
  assert db.load_case(c.case_id).current_version==0


def test_transaction_rolls_back(db):
 with pytest.raises(RuntimeError):
  with db.transaction() as cursor:
   db._exec(cursor,"INSERT INTO users (user_ref,created_at) VALUES (?,?)",('rollback','test'))
   raise RuntimeError('abort')
 with db.transaction() as cursor:assert db._exec(cursor,'SELECT COUNT(*) FROM users WHERE user_ref=?',('rollback',)).fetchone()[0]==0


def test_single_store_concurrency_has_unique_case_ids(db):
 with ThreadPoolExecutor(max_workers=8) as pool:cases=list(pool.map(lambda n:db.new_case('u'+str(n)),range(24)))
 assert len({c.case_id for c in cases})==24
 assert all(db.load_case(c.case_id).user_ref==c.user_ref for c in cases)


def test_reload_retains_risk_evidence_and_personal_data(db):
 a,c=ready(db);loaded=db.load_case(c.case_id)
 assert loaded.risk_fact_evidence==c.risk_fact_evidence
 assert loaded.personal==c.personal
 assert loaded.priority.rule_id=='M2'
 assert loaded.help_status=='known'


def test_case_closing_is_authorized_action_and_does_not_publish_draft(db):
 a,c=ready(db)
 assert a.close_case(c.case_id,actor='staff-test',reason='test complete')
 assert not a.close_case(c.case_id,actor='staff-test',reason='duplicate')
 assert db.pipeline_rows()==[]
 assert db.user('user')['current_case_id'] is None


def test_confirm_button_is_idempotent(db):
 a,c=ready(db);button=f'confirm={c.case_id}:{c.draft_rev}'
 a.handle('user',postback=button);a.handle('user',postback=button)
 assert db.load_case(c.case_id).current_version==1
 assert len(db.pipeline_rows())==1


def test_old_sqlite_db_reopens_without_data_loss(tmp_path):
 path='sqlite:///'+str(tmp_path/'state.sqlite3')
 db=Store(path);a,c=ready(db);a.handle('user',postback=f'confirm={c.case_id}:{c.draft_rev}')
 before=db.pipeline_rows();db.close()
 db=Store(path);assert db.pipeline_rows()==before;assert db.load_case(c.case_id).personal.first_name=='สมชาย';db.close()
