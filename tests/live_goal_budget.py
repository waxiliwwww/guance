"""Explicit opt-in ONE native turn. Not a strategy backtest or persona benchmark."""
import sys,json,threading,subprocess,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
from paths import DATA
from agent_runtime.codex_appserver import CodexAppServerAdapter
from agent_runtime.contracts import RunRequest
from agent_runtime.dialogue_probe import ensure_archived
root=DATA/'verification/live-goal-budget';root.mkdir(parents=True,exist_ok=True);proof=root/'proof.json'
if proof.exists():raise SystemExit('Existing native receipt: inspect/reconcile it; do not replay the model')
config={'tool_servers':{},'web_search':False,'continue_goals':True,'goal_run_limits':{'max_turns':1,'max_seconds':120,'max_usage_units':50000}}
events=[];result=None
proof.write_text(json.dumps({'stage':'started','max_native_turns':1}),encoding='utf8')
try:
 result=CodexAppServerAdapter().run(RunRequest('这是本机隔离验收。请先建立一个需要两轮才能完成的原生目标：最终写出alpha.txt和beta.txt。本轮只写alpha.txt，精确ASCII内容alpha，不写beta.txt，不完成目标；然后只回复第一阶段完成。不要联网，不发送消息，不修改其他目录。',root,'gpt-6.2-sol',config=config),events.append,threading.Event())
 state={'status':result.status,'native':result.native_session_id,'reply':result.final_text,'usage':result.usage,'error':result.error,'goals':[e['goal'] for e in events if e['type']=='goal'],'yield_events':[e for e in events if e['type']=='run_yield'],'phone_messages':0}
 proof.write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf8')
 assert result.status=='yielded',state
 assert state['goals'][-1]['status']=='active' and state['yield_events']
 assert (root/'alpha.txt').read_bytes()==b'alpha' and not (root/'beta.txt').exists()
 assert result.usage['run']['turns']==1 and result.usage['run']['usage_units'] is not None
 print(json.dumps({'passed':True,'native_turns':1,'goal_still_active':True,'result_status':'yielded','usage_units':result.usage['run']['usage_units'],'phone_messages':0}))
finally:
 if result and result.native_session_id:
  a=CodexAppServerAdapter();a._child=subprocess.Popen([a.executable,'app-server','--listen','stdio://'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf8',creationflags=subprocess.CREATE_NO_WINDOW,env={k:v for k,v in os.environ.items() if not k.startswith('CODEX_') or k=='CODEX_HOME'})
  try:
   for stream,kind in ((a._child.stdout,'stdout'),(a._child.stderr,'stderr')):threading.Thread(target=a._read,args=(stream,kind),daemon=True).start()
   a._rpc('initialize',{'clientInfo':{'name':'bounded_verification_cleanup','version':'1.0'}});a._write({'method':'initialized'});ensure_archived(a._rpc,result.native_session_id)
  finally:a._child.terminate();a._child.wait(10)
