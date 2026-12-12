"""Channel-neutral client of the replaceable session/job service."""
import json,time,uuid
from urllib.request import Request,urlopen
from paths import DATA,WORKSPACE
from agent_config import defaults
from instance import discover
_instance=discover()
BASE=(_instance or {}).get('runtime_url','http://127.0.0.1:18882')
def request(path,body=None):
 token=(DATA/'agent-runtime'/'token').read_text(encoding='utf8').strip()
 req=Request(BASE+path,data=None if body is None else json.dumps(body,ensure_ascii=False).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
 with urlopen(req,timeout=15) as r:return json.load(r)
def unwrap(value,key):return value.get(key,value)
def sessions():
 r=request('/sessions');return r if isinstance(r,list) else r.get('sessions',[])
def ensure_session(key,config):
 found=next((s for s in sessions() if s['key']==key),None)
 if found:return found
 return unwrap(request('/sessions',dict(key=key,config=config,**defaults())),'session')
def get_job(identity):return unwrap(request('/jobs?id='+identity),'job')
def jobs(session_id):
 r=request('/jobs?session_id='+session_id);return r if isinstance(r,list) else r.get('jobs',[])
def submit(prompt,key='owner-default',request_id=None,config=None,schema=None,images=None):
 session=ensure_session(key,config or {})
 body={'session_id':session['id'],'prompt':prompt,'idempotency_key':request_id or uuid.uuid4().hex,'config':config or {}}
 if schema:body['output_schema']=str(schema)
 if images:body['images']=list(images)
 return unwrap(request('/jobs',body),'job')
def wait(identity,timeout=None):
 start=time.monotonic()
 while True:
  job=get_job(identity)
  if job['status'] in ('completed','failed','cancelled','interrupted','yielded'):return job
  if timeout is not None and time.monotonic()-start>timeout:
   request('/jobs/cancel',{'id':identity});raise TimeoutError('Task cancelled after its explicit deadline')
  time.sleep(1)
