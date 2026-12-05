import base64,hashlib,hmac,json,threading
from types import SimpleNamespace
import httpx,pytest
from fastapi.testclient import TestClient
from app.main import app
from app.agent import Agent1
from app.knowledge import KnowledgeBase
from app.response import ResponseGenerator,Sentence,validate
from app.line_adapter import build_messages,parse_webhook,verify_signature
from app.schemas import TurnOutput,QuickReply,Extraction
from app.store import Store


@pytest.fixture
def api(monkeypatch):
 for key,value in {'APP_ENV':'development','LINE_CHANNEL_SECRET':'secret','LINE_CHANNEL_ACCESS_TOKEN':'test-token','LINE_USER_HMAC_SECRET':'salt','AGENT_ADMIN_TOKEN':'admin'}.items():monkeypatch.setenv(key,value)
 store=Store('sqlite:///:memory:')
 agent=Agent1(store,KnowledgeBase(),extractor=lambda *args:Extraction(),generator=ResponseGenerator(use_llm=False))
 # Run queued LINE events in the request thread so assertions see the reply (Blocker #4 made the webhook async).
 from app.main import UserQueues
 for k,v in dict(store=store,agent=agent,lock=threading.Lock(),model='test',local_inspector_token='inspector-cookie',line_queue=UserQueues(inline=True)).items():monkeypatch.setattr(app.state,k,v,raising=False)
 deliveries=[]
 def post(url,**kwargs):
  deliveries.append((url,kwargs));return httpx.Response(200,request=httpx.Request('POST',url))
 monkeypatch.setattr(httpx,'post',post)
 yield TestClient(app,client=('127.0.0.1',55000)),store,agent,deliveries
 store.close()


def signed(client,body):
 raw=body if isinstance(body,bytes) else json.dumps(body).encode()
 sig=base64.b64encode(hmac.new(b'secret',raw,hashlib.sha256).digest()).decode()
 return client.post('/line/webhook',content=raw,headers={'x-line-signature':sig,'content-type':'application/json'})


@pytest.mark.parametrize('payload',[
 {},{'user_id':'u'},{'user_id':'u','input_text':'','postback':''},
 {'user_id':'u','input_text':'a','postback':'b'},
 {'user_id':'u','location':{'latitude':91,'longitude':100}},
 {'user_id':'u','location':{'latitude':14,'longitude':181}},
])
def test_invalid_chat_requests(api,payload):assert api[0].post('/chat',json=payload).status_code==422


def test_inspector_cookie_and_user_boundary(api):
 client,store,agent,_=api
 store.new_case('victim')
 assert client.get('/dev/inspector?user_id=victim').status_code==403
 page=client.get('/dev/chat');assert page.status_code==200 and 'HttpOnly' in page.headers['set-cookie']
 assert client.get('/dev/inspector?user_id=attacker').json()['drafts']==[]
 assert client.get('/dev/inspector?user_id=victim').headers['cache-control']=='no-store'
 assert client.get('/dev/database?user_id=victim').status_code==403


def test_production_access(api,monkeypatch):
 client,_,_,_=api;monkeypatch.setenv('APP_ENV','production')
 assert client.get('/dev/chat').status_code==404
 assert client.get('/dev/inspector?user_id=u').status_code==404
 assert client.post('/chat',json={'user_id':'u','input_text':'hello'}).status_code==403
 assert client.post('/chat',json={'user_id':'u','input_text':'hello'},headers={'authorization':'Bearer admin'}).status_code==200
 assert client.post('/cases/unknown/close',json={'actor':'a','reason':'test'}).status_code==403


@pytest.mark.parametrize('body',[[],None,{'events':'bad'},{'events':[None]},{'events':[{'source':None}]}])
def test_malformed_signed_webhooks_are_400(api,body):assert signed(api[0],body).status_code==400


def test_bad_signature_does_not_process(api):
 client,store,_,sent=api
 assert client.post('/line/webhook',content=b'{}',headers={'x-line-signature':'bad'}).status_code==403
 assert sent==[]
 assert not verify_signature('secret',b'{}',None)


@pytest.mark.parametrize('kind',['message','follow','postback','location'])
def test_line_event_rendering_and_duplicate_delivery(api,kind):
 client,store,_,sent=api
 event={'type':'follow' if kind=='follow' else 'postback' if kind=='postback' else 'message',
        'source':{'type':'user','userId':'Utest'},'webhookEventId':'event-1','replyToken':'reply'}
 if kind=='postback':event['postback']={'data':'consent=yes'}
 elif kind=='location':event['message']={'type':'location','latitude':14.9,'longitude':100.4}
 elif kind=='message':event['message']={'type':'text','text':'สวัสดี'}
 assert signed(client,{'events':[event]}).status_code==200
 assert signed(client,{'events':[event]}).status_code==200
 assert len(sent)==1 and store.receipt('event-1')['delivered']
 assert sent[0][1]['json']['messages'][0]['type'] in {'flex','text'}


def test_line_reply_failure_can_retry_without_duplicate_turn(api,monkeypatch):
 client,store,agent,sent=api;calls=[]
 orig=agent.handle
 def spy(*args,**kwargs):calls.append(1);return orig(*args,**kwargs)
 monkeypatch.setattr(agent,'handle',spy)
 post=httpx.post
 def fail(*args,**kwargs):raise httpx.ConnectError('test')
 monkeypatch.setattr(httpx,'post',fail)
 body={'events':[{'type':'follow','source':{'type':'user','userId':'Utest'},'webhookEventId':'retry-1','replyToken':'r'}]}
 # Async webhook (Blocker #4): the event is stored and acknowledged with 200; the failed
 # reply leaves it queued, and the redelivery below retries it without a second turn.
 assert signed(client,body).status_code==200
 monkeypatch.setattr(httpx,'post',post)
 assert signed(client,body).status_code==200
 assert len(calls)==1 and len(sent)==1


def test_agent_timeout_gives_line_user_an_error_response(api,monkeypatch):
 client,store,agent,sent=api
 def fail(*args,**kwargs):raise TimeoutError('test')
 monkeypatch.setattr(agent,'handle',fail)
 body={'events':[{'type':'follow','source':{'type':'user','userId':'Utest'},'webhookEventId':'timeout','replyToken':'r'}]}
 assert signed(client,body).status_code==200
 assert 'ลองส่งข้อความอีกครั้ง' in sent[0][1]['json']['messages'][0]['text']


@pytest.mark.parametrize('data',['confirm=INC-1:3','edit=INC-1:3','consent=yes','consent=no','people_confirm=yes:INC-1:3','request_help=food:INC-1:3'])
def test_flex_postback_and_revision_unchanged(data):
 out=TurnOutput(output_text='ข้อมูลที่ให้ผู้ใช้ตรวจ',quick_replies=[QuickReply(label='เลือก',data=data)])
 msg=build_messages(out)[0]
 assert msg['type']=='flex'
 assert msg['contents']['body']['contents'][0]['text']==out.output_text
 assert msg['contents']['footer']['contents'][0]['action']['data']==data
 assert len(msg['quickReply']['items'][0]['action']['label'])<=20


def test_native_location_and_long_advice_not_truncated():
 loc=build_messages(TurnOutput(output_text='ส่งหมุด',quick_replies=[QuickReply(type='location',label='แชร์ตำแหน่ง')]))[0]
 assert loc['quickReply']['items'][0]['action']['type']=='location'
 assert 'footer' not in loc['contents']
 text='ก'*6001
 result=build_messages(TurnOutput(output_text=text,quick_replies=[QuickReply(label='ใช่',data='yes')]))
 assert ''.join(m['text'] for m in result)==text


@pytest.mark.parametrize('text',['เจ้าหน้าที่กำลังเดินทางไปค่ะ','ส่งทีมแล้วค่ะ','คุณปลอดภัยแล้วค่ะ','โทร 0891234567','อีก 99 นาทีค่ะ'])
def test_unsafe_or_private_generated_response_is_rejected(text):
 kept,ok=validate([Sentence(kind='empathy',text=text)],[],set())
 assert not ok and kept==[]


@pytest.mark.parametrize('attempt',range(3))
def test_concurrent_redelivery_is_sent_once(api,monkeypatch,attempt):
 from concurrent.futures import ThreadPoolExecutor
 client,store,agent,sent=api
 original=httpx.post
 def slow(*args,**kwargs):
  threading.Event().wait(.1)
  return original(*args,**kwargs)
 monkeypatch.setattr(httpx,'post',slow)
 body={'events':[{'type':'follow','source':{'type':'user','userId':'Utest'},'webhookEventId':f'parallel-{attempt}','replyToken':'r'}]}
 with ThreadPoolExecutor(max_workers=2) as pool:
  results=list(pool.map(lambda _:signed(client,body),range(2)))
 assert all(r.status_code==200 for r in results)
 assert len(sent)==1


@pytest.mark.parametrize('data',[
 'confirm={case}:0','edit={case}:0','case_select={case}','intake={case}',
 'people_confirm=yes:{case}:0','contact_name=yes:{case}:0','request_help=food:{case}:0',
 'case_intent=yes:{case}:0:made-up','reuse_contact=yes:{case}:0',
])
def test_spoofed_buttons_cannot_change_other_user_case(api,data):
 client,store,agent,_=api
 victim=store.new_case('victim');victim.incident.problem='PRIVATE_CASE_SENTINEL';store.save_case(victim)
 before=store.load_case(victim.case_id).model_dump(mode='json')
 agent.handle('attacker',postback='consent=yes')
 out=agent.handle('attacker',postback=data.format(case=victim.case_id))
 assert 'PRIVATE_CASE_SENTINEL' not in out.output_text
 assert store.load_case(victim.case_id).model_dump(mode='json')==before


def test_signature_uses_exact_raw_body():
 raw=b'{"events": []}'
 sig=base64.b64encode(hmac.new(b'secret',raw,hashlib.sha256).digest()).decode()
 assert verify_signature('secret',raw,sig)
 assert not verify_signature('secret',b'{"events":[]}',sig)


def test_oversized_line_output_never_silently_truncates_summary_with_confirm():
 original='ก'*25001
 result=build_messages(TurnOutput(output_text=original,quick_replies=[
  QuickReply(label='ยืนยัน',data='confirm=case:1'),QuickReply(label='แก้ไข',data='edit=case:1')]))
 assert len(result)<=5
 assert 'ยาวเกิน' in result[0].get('text','')
 serialized=json.dumps(result,ensure_ascii=False)
 assert 'confirm=case:1' not in serialized
 assert 'edit=case:1' in serialized
