import sys,json,time,hashlib,threading,subprocess,os,argparse
from pathlib import Path
from dataclasses import asdict
parser=argparse.ArgumentParser(description='Explicit bounded native dialogue acceptance; private cases stay outside Git')
parser.add_argument('--cases',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--run',action='store_true')
args=parser.parse_args()
if not args.run:raise SystemExit('No model started; pass --run explicitly after reviewing private cases and scope')
ROOT=args.output.resolve();ROOT.mkdir(parents=True,exist_ok=True)
REPO=Path(__file__).resolve().parents[1]
cases=json.loads(args.cases.read_text(encoding='utf-8-sig'))
sys.path.insert(0,str(REPO/'assistant'))
import runtime_client
from agent_runtime.codex_appserver import CodexAppServerAdapter
from agent_runtime.contracts import RunRequest
from agent_runtime.dialogue_probe import ensure_archived
from agent_runtime.run_limits import RunMeter
record=ROOT/'record.json'
if record.exists():raise SystemExit('Existing receipt retained; no replay')
c=runtime_client.request('/context');base=ROOT/'frozen-base.md';base.write_text(c['base_instructions'],encoding='utf8')
config={'instructions':c['instructions'],'skills':[],'tool_servers':{},'web_search':False,'continue_goals':False,'provider_options':{'model_instructions_file':str(base)}}
prompts=cases['prompts']
if not isinstance(prompts,list) or len(prompts)!=3 or any(not isinstance(x,str) for x in prompts):raise ValueError('Exactly three reviewed prompts required')
output_file=(ROOT/cases['output_file']).resolve()
if not output_file.is_relative_to(ROOT):raise ValueError('Output file must stay in trial directory')
plan={'id':cases['id'],'max_turns':4,'max_seconds':600,'max_usage_units':100000,'prompts':prompts,'frozen_config':config,'base_sha256':hashlib.sha256(base.read_bytes()).hexdigest(),'source_prompt_sha256':hashlib.sha256(c['instructions'].encode('utf8')).hexdigest(),'native':None,'turns':[],'state':'reserved','owner_history_touched':False,'phone_messages':0}
def save():record.write_text(json.dumps(plan,ensure_ascii=False,indent=2),encoding='utf8')
save();native=None;meter=RunMeter({'max_turns':4,'max_seconds':600,'max_usage_units':100000});cancel=threading.Event();timer=threading.Timer(600,cancel.set);timer.start()
try:
 for i,prompt in enumerate(prompts):
  if cancel.is_set() or meter.known and meter.units>=100000:plan['state']='bounded_stop';break
  a=CodexAppServerAdapter();ev=[];result=[];error=[];steer=None
  def on_event(e):
   if e['type']=='usage':meter.observe(e.get('usage',{}))
   if e['type'] in ('message','session','usage','context','continuation'):ev.append(e)
  def worker():
   try:result.append(a.run(RunRequest(prompt,ROOT,'gpt-6.2-sol',native,config),on_event,cancel))
   except Exception as e:error.append(type(e).__name__+': '+str(e))
  t=threading.Thread(target=worker);t.start()
  if i==2:
   end=time.monotonic()+180
   while t.is_alive() and time.monotonic()<end and not output_file.exists():time.sleep(.1)
   if t.is_alive():steer=a.steer(cases['steer_prompt'])
  t.join(max(1,600-(time.monotonic()-meter.started)))
  if t.is_alive():cancel.set();t.join(10)
  if not result:raise RuntimeError(str(error) or 'No result')
  r=result[0];native=r.native_session_id;meter.turns+=1
  plan['native']=native;plan['turns'].append({'number':i+1,'result':asdict(r),'steer':steer,'public_events':ev});plan['meter']=meter.snapshot();plan['state']='running';save()
  if r.status!='completed':plan['state']='failed';break
 else:plan['state']='completed'
 if output_file.exists():plan['file']={'text':output_file.read_text(encoding='utf-8-sig'),'sha256':hashlib.sha256(output_file.read_bytes()).hexdigest()}
except Exception as e:plan['state']='failed';plan['error']=type(e).__name__+': '+str(e)
finally:
 timer.cancel()
 if native:
  a=CodexAppServerAdapter();a._child=subprocess.Popen([a.executable,'app-server','--listen','stdio://'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf8',creationflags=subprocess.CREATE_NO_WINDOW,env={k:v for k,v in os.environ.items() if not k.startswith('CODEX_') or k=='CODEX_HOME'})
  try:
   for stream,kind in ((a._child.stdout,'stdout'),(a._child.stderr,'stderr')):threading.Thread(target=a._read,args=(stream,kind),daemon=True).start()
   a._rpc('initialize',{'clientInfo':{'name':'dialogue_acceptance_cleanup','version':'1.0'}});a._write({'method':'initialized'});ensure_archived(a._rpc,native);plan['archived']=True
  except Exception as e:plan['archive_error']=type(e).__name__+': '+str(e)
  finally:a._child.terminate();a._child.wait(10)
 plan['meter']=meter.snapshot();save()
print(json.dumps({'state':plan['state'],'turns':len(plan['turns']),'native':native,'archived':plan.get('archived'),'meter':plan['meter']},ensure_ascii=False))
