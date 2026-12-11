"""Opt-in wall-clock long-job HTTP acceptance; no model calls or channel sends.

Run explicitly with --run and the adapter/service source root. Outputs stay private.
"""
import argparse,json,secrets,sys,threading,time
from pathlib import Path
from urllib.request import Request,urlopen

def main():
 parser=argparse.ArgumentParser();parser.add_argument('--run',action='store_true');parser.add_argument('--source-root',type=Path,default=Path(__file__).resolve().parents[1]);args=parser.parse_args()
 if not args.run:parser.error('This real 245-second acceptance requires explicit --run')
 sys.path.insert(0,str(args.source_root.resolve()/'assistant'))
 from agent_runtime.store import RuntimeStore
 from agent_runtime.service import RuntimeService,ProviderRegistry
 from agent_runtime.server import make_server
 from agent_runtime.contracts import RunResult
 root=Path(__file__).resolve().parents[1]/'data/runtime-audit/long-task';root.mkdir(parents=True,exist_ok=True)
 class LongHarness:
  capabilities={'provider':'acceptance-fake','resume':True,'interrupt':True}
  def run(self,request,on_event,cancel_event):
   native='acceptance-native';on_event(dict(type='session',native_session_id=native));started=time.monotonic();last=-1
   while time.monotonic()-started<245:
    elapsed=int(time.monotonic()-started)
    if elapsed//5!=last:last=elapsed//5;on_event(dict(type='progress',text='受控长任务执行中',elapsed_seconds=elapsed))
    if cancel_event.wait(.2):return RunResult(native,'','cancelled','cancelled')
   return RunResult(native,'LONG_JOB_245_SECONDS_OK','completed')
 store=RuntimeStore(root/'store');registry=ProviderRegistry();registry.register('acceptance-fake',LongHarness)
 service=RuntimeService(store,registry,1);token=secrets.token_urlsafe(32);server=make_server(service,token,port=0);base='http://127.0.0.1:'+str(server.server_port)
 def call(path,data=None):
  request=Request(base+path,data=None if data is None else json.dumps(data).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
  with urlopen(request,timeout=5) as response:return json.load(response)
 service.start();thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();started=time.monotonic();crossed=None
 try:
  session=call('/sessions',dict(key='acceptance-'+secrets.token_hex(6),provider='acceptance-fake',model='controlled',cwd=str(root)))['session']
  job=call('/jobs',dict(session_id=session['id'],prompt='受控245秒任务，不调用模型、工具或外部消息',idempotency_key='long-job'))['job'];identity=job['id']
  print(json.dumps({'phase':'started','job_id':identity,'duration_seconds':245,'external_model_calls':0}),flush=True)
  # No client request stays open while the worker executes.
  while time.monotonic()-started<265:
   elapsed=time.monotonic()-started
   if elapsed>=240 and crossed is None:
    current=call('/jobs?id='+identity)['job'];assert current['status']=='running',current
    events=call('/events?job_id='+identity)['events'];assert len(events)>5
    crossed={'elapsed_seconds':round(elapsed,2),'status':current['status'],'persisted_events':len(events)}
    print(json.dumps({'phase':'past_240_seconds',**crossed}),flush=True)
   current=call('/jobs?id='+identity)['job']
   if current['status']=='completed':break
   assert current['status'] not in ('failed','cancelled','interrupted'),current
   time.sleep(1)
  assert crossed is not None
  assert current['status']=='completed' and current['final_text']=='LONG_JOB_245_SECONDS_OK',current
  receipt={'passed':True,'duration_seconds':round(time.monotonic()-started,2),'past_240_seconds':crossed,'client_disconnected_between_polls':True,'final_status':current['status'],'final_text':current['final_text'],'provider':'acceptance-fake','external_model_calls':0,'external_messages':0}
  (root/'result.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(receipt,ensure_ascii=False),flush=True)
 finally:server.shutdown();server.server_close();service.close();thread.join(5)
if __name__=='__main__':main()
