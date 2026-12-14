"""Real stdio RPC child: concurrent steering, receipts, images and cancellation."""
import json,sys,tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
from agent_runtime.codex_appserver import CodexAppServerAdapter
from agent_runtime.codex import CodexAdapter
from agent_runtime.contracts import RunRequest

NATIVE='01a2652e-c6c0-7b91-85bc-0f017d846621'
FIXTURE=r'''
import sys,json,threading,os
sys.stdin.reconfigure(encoding='utf8');sys.stdout.reconfigure(encoding='utf8')
lock=threading.Lock();native='01a2652e-c6c0-7b91-85bc-0f017d846621';turn='turn-native-1';active=False
scenario=sys.argv[1];archived=True;turn_count=0;goal=None
if scenario=='goal_reactivate':goal={'objective':'original owner research','status':'complete','tokensUsed':12345,'tokenBudget':80000}
def send(value):
 with lock:print(json.dumps(value),flush=True)
def finish(status='completed',text='final'):
 global active
 active=False;items=[{'id':'answer','type':'agentMessage','text':text}] if text else []
 if text:send({'method':'item/completed','params':{'threadId':native,'turnId':turn,'item':items[0]}})
 send({'method':'thread/tokenUsage/updated','params':{'threadId':native,'turnId':turn,'tokenUsage':{'total':{'totalTokens':12}}}})
 send({'method':'turn/completed','params':{'threadId':native,'turn':{'id':turn,'status':status,'items':items}}})
for raw in sys.stdin:
 value=json.loads(raw);method=value.get('method');p=value.get('params',{});identity=value.get('id')
 if len(sys.argv)>2:
  with open(sys.argv[2],'a',encoding='utf8') as trace:trace.write(json.dumps(value)+'\n')
 if not method:
  if 'error' in value:finish('interrupted','')
  continue
 if method=='initialize':send({'id':identity,'result':{}})
 elif method=='initialized':continue
 elif method in ('thread/start','thread/resume'):
  send({'method':'fixture/request','params':{'method':method,'params':p}})
  if scenario=='resume_denied':send({'id':identity,'error':{'code':-32602,'message':'Access denied'}});continue
  if scenario.startswith('archived') and archived:
   send({'id':identity,'error':{'code':-32602,'message':'session '+native+' is archived. Run codex unarchive first.'}});continue
  send({'id':identity,'result':{'thread':{'id':native}}})
 elif method=='thread/unarchive':
  send({'method':'fixture/unarchive','params':p})
  if scenario=='archived_failure':send({'id':identity,'error':{'code':-32602,'message':'Unarchive failed'}});continue
  archived=False;send({'id':identity,'result':{'thread':{'id':'different' if scenario=='archived_wrong' else native}}})
 elif method=='thread/archive':
  archived=True;send({'id':identity,'result':{}})
 elif method=='thread/inject_items':
  send({'method':'fixture/injected','params':p})
  if scenario=='inject_unknown':continue
  send({'id':identity,'result':{}})
 elif method=='thread/goal/get':send({'id':identity,'result':{'goal':goal}})
 elif method=='thread/goal/set':
  goal={**(goal or {}),**p};send({'id':identity,'result':{'goal':goal}})
  send({'method':'fixture/goal','params':{'goal':goal}})
 elif method=='turn/start':
  turn_count+=1;turn='turn-native-'+str(turn_count)
  active=True;send({'id':identity,'result':{'turn':{'id':turn,'status':'inProgress','items':[]}}})
  send({'method':'turn/started','params':{'threadId':native,'turn':{'id':turn,'status':'inProgress','items':[]}}})
  send({'method':'fixture/active','params':{'threadId':native,'turnId':turn,'input':p['input']}})
  if scenario in ('goal_continue','goal_reactivate'):
   goal={'objective':'finish both stages','status':'active' if turn_count==1 else 'complete'}
   finish(text='first phase only' if turn_count==1 else 'both stages finished')
  elif scenario=='goal_forever':goal={'objective':'owner work','status':'active'};finish(text='verified stage '+str(turn_count))
  elif scenario=='goal_wait':goal={'objective':'owner work','status':'active'}
  elif scenario=='goal_paused':goal={'objective':'owner work','status':'paused'};finish(text='need owner decision')
  elif scenario=='goal_budget':goal={'objective':'owner work','status':'budgetLimited'};finish(text='budget exhausted')
  elif scenario in ('complete','archived'):finish()
  elif scenario=='empty':finish(text='')
  elif scenario=='commentary':
   send({'method':'item/completed','params':{'threadId':native,'turnId':turn,'item':{'id':'commentary','type':'agentMessage','phase':'commentary','text':'working on it'}}});finish(text='')
  elif scenario=='approval':send({'id':'approval-one','method':'item/tool/requestUserInput','params':{'threadId':native,'turnId':turn}})
 elif method=='turn/steer':
  if scenario=='close':os._exit(9)
  if scenario=='unknown':continue
  if not active or p.get('expectedTurnId')!=turn or scenario=='reject':send({'id':identity,'error':{'code':-32602,'message':'Active turn precondition failed'}});continue
  send({'id':identity,'result':{'turnId':turn}})
  send({'method':'fixture/steered','params':p})
  finish(text='corrected: '+p['input'][0]['text'])
 elif method=='turn/interrupt':send({'id':identity,'result':{}});finish('interrupted','')
'''

class AppServerTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.fixture=self.root/'server.py';self.fixture.write_text(FIXTURE,encoding='utf8');self.events=[]
 def tearDown(self):self.tmp.cleanup()
 def test_explicit_owner_goal_activates_before_turn_without_resetting_budget(self):
  trace=self.root/'explicit.jsonl';adapter=CodexAppServerAdapter('fixture',rpc_timeout=.5)
  with patch.object(adapter,'command',return_value=[sys.executable,str(self.fixture),'goal_continue',str(trace)]):
   result=adapter.run(RunRequest('/goal finish owner research',self.root,'test',NATIVE),self.events.append,threading.Event())
  calls=[json.loads(line) for line in trace.read_text(encoding='utf8').splitlines()]
  mutation=next(c for c in calls if c.get('method')=='thread/goal/set')
  self.assertEqual(mutation['params'],{'threadId':NATIVE,'status':'active','origin':'user','objective':'finish owner research'})
  self.assertLess(calls.index(mutation),next(i for i,c in enumerate(calls) if c.get('method')=='turn/start'))
  self.assertEqual(sum(c.get('method')=='turn/start' for c in calls),2)
  self.assertEqual(result.final_text,'both stages finished')
  trace=self.root/'reactivate.jsonl';adapter=CodexAppServerAdapter('fixture',rpc_timeout=.5)
  with patch.object(adapter,'command',return_value=[sys.executable,str(self.fixture),'goal_reactivate',str(trace)]):
   result=adapter.run(RunRequest('当前回复渠道：qq。用户要求发送文件时可用send_file回复到此渠道。\n用户消息：\n/goal continue owner research',self.root,'test',NATIVE),self.events.append,threading.Event())
  calls=[json.loads(line) for line in trace.read_text(encoding='utf8').splitlines()]
  self.assertEqual(next(c['params'] for c in calls if c.get('method')=='thread/goal/set'),{'threadId':NATIVE,'status':'active','origin':'user'})
  activated=next(e['goal'] for e in self.events if e.get('native_type')=='thread/goal/set' and e['goal'].get('tokensUsed'))
  self.assertEqual(activated['tokensUsed'],12345);self.assertEqual(activated['tokenBudget'],80000)
 def start(self,scenario='wait',native=NATIVE):
  # Windows process startup may exceed 500 ms under parallel checks.
  adapter=CodexAppServerAdapter('fixture',rpc_timeout=3);cancel=threading.Event();result=[]
  def work():
   with patch.object(adapter,'command',return_value=[sys.executable,str(self.fixture),scenario]):result.append(adapter.run(RunRequest('initial',self.root,'test',native),self.events.append,cancel))
  thread=threading.Thread(target=work);thread.start()
  for _ in range(500):
   if any(e.get('native_type')=='fixture/active' for e in self.events) or result:break
   time.sleep(.01)
  return adapter,cancel,result,thread
 def test_context_append_has_no_model_turn_or_ack_and_unknown_is_not_replayed(self):
  for scenario,expected in (('archived','completed'),('inject_unknown','failed')):
   with self.subTest(scenario=scenario):
    events=[];adapter=CodexAppServerAdapter('fixture',rpc_timeout=1.5)
    trace=self.root/(scenario+'-context.jsonl')
    with patch.object(adapter,'command',return_value=[sys.executable,str(self.fixture),scenario,str(trace)]):
     result=adapter.run(RunRequest('authentic user correction',self.root,'test',NATIVE,config={'continue_goals':True},context_only=True),events.append,threading.Event())
    self.assertEqual(result.status,expected,result.error);self.assertEqual(result.final_text,'');self.assertEqual(result.usage,{})
    calls=[json.loads(line) for line in trace.read_text(encoding='utf8').splitlines()]
    self.assertEqual(sum(e.get('method')=='thread/inject_items' for e in calls),1)
    self.assertFalse(any(e.get('method') in ('turn/start','thread/goal/get','thread/goal/set') for e in calls))
    injected=next(e['params']['items'] for e in calls if e.get('method')=='thread/inject_items')
    self.assertEqual(injected,[{'type':'message','role':'user','content':[{'type':'input_text','text':'authentic user correction'}]}])
    if scenario=='archived':self.assertTrue(any(e.get('native_type')=='thread/archive' and e.get('restored') for e in events))
 def test_native_skill_and_private_identity_use_rpc_not_process_arguments(self):
  skill=self.root/'SKILL.md';skill.write_text('fixture skill',encoding='utf8')
  config={'instructions':'PRIVATE_IDENTITY_SENTINEL','skills':[{'name':'collaboration','path':str(skill)}]}
  request=RunRequest('hello',self.root,'test',config=config)
  adapter=CodexAppServerAdapter('fixture');self.assertNotIn('PRIVATE_IDENTITY_SENTINEL',' '.join(adapter.command(request)))
  self.assertNotIn('PRIVATE_IDENTITY_SENTINEL',' '.join(CodexAdapter('fixture').command(request)))
  with patch.object(adapter,'command',return_value=[sys.executable,str(self.fixture),'complete']):
   result=adapter.run(request,self.events.append,threading.Event())
  self.assertEqual(result.status,'completed')
  start=next(e['data']['params'] for e in self.events if e.get('native_type')=='fixture/request')
  self.assertEqual(start['developerInstructions'],'PRIVATE_IDENTITY_SENTINEL')
  inputs=next(e['data']['input'] for e in self.events if e.get('native_type')=='fixture/active')
  self.assertIn('PRIVATE_IDENTITY_SENTINEL',inputs[0]['text'])
  self.assertEqual(inputs[1],{'type':'text','text':'hello'})
  self.assertEqual(inputs[2],{'type':'skill','name':'collaboration','path':str(skill.resolve())})

 def test_active_native_goal_continues_in_one_job_but_ordinary_chat_does_not(self):
  for scenario,expected,turns in [('goal_continue','both stages finished',2),('complete','final',1),('goal_paused','need owner decision',1),('goal_budget','budget exhausted',1)]:
   with self.subTest(scenario=scenario):
    events=[];a=CodexAppServerAdapter('fixture')
    with patch.object(a,'command',return_value=[sys.executable,str(self.fixture),scenario]):
     r=a.run(RunRequest('owner delegated work',self.root,'test',NATIVE,{'continue_goals':True}),events.append,threading.Event())
    self.assertEqual(r.status,'completed');self.assertEqual(r.final_text,expected)
    self.assertEqual(sum(e.get('native_type')=='fixture/active' for e in events),turns)
    self.assertEqual(r.native_session_id,NATIVE)
    if turns==2:self.assertEqual([e['goal']['status'] for e in events if e['type']=='goal'],['active','complete'])

 def test_goal_stages_are_public_and_run_bounds_yield_without_forging_completion(self):
  events=[];a=CodexAppServerAdapter('fixture')
  with patch.object(a,'command',return_value=[sys.executable,str(self.fixture),'goal_forever']):
   r=a.run(RunRequest('bounded owner work',self.root,'test',NATIVE,{'continue_goals':True,'goal_run_limits':{'max_turns':2}}),events.append,threading.Event())
  self.assertEqual(r.status,'yielded');self.assertIn('任务还没完成',r.final_text);self.assertNotIn('verified stage',r.final_text)
  self.assertEqual([e['text'] for e in events if e['type']=='checkpoint'],['verified stage 1','verified stage 2'])
  self.assertEqual(sum(e.get('native_type')=='fixture/active' for e in events),2)
  self.assertTrue(all(e['goal']['status']=='active' for e in events if e['type']=='goal'))
  self.assertFalse(any(e.get('native_type')=='fixture/goal' for e in events))
 def test_named_permissions_reach_native_resume_without_legacy_sandbox_override(self):
  events=[];a=CodexAppServerAdapter('fixture')
  config={'provider_options':{'permission_profile':'personal-runtime','permissions.personal-runtime.extends':':workspace'}}
  with patch.object(a,'command',return_value=[sys.executable,str(self.fixture),'complete']):
   result=a.run(RunRequest('owner work',self.root,'test',NATIVE,config),events.append,threading.Event())
  self.assertEqual(result.status,'completed')
  params=next(e['data']['params'] for e in events if e.get('native_type')=='fixture/request')
  self.assertEqual(params['permissions'],'personal-runtime');self.assertNotIn('sandbox',params)
  self.assertNotIn('permission_profile',params['config'])
 def test_silence_requests_one_semantic_update_without_a_canned_phone_reply(self):
  events=[];a=CodexAppServerAdapter('fixture')
  config={'goal_run_limits':{'check_in_seconds':1},'tool_servers':{'personal':{'command':'unused','allowed_tools':['send_update']}}}
  with patch.object(a,'command',return_value=[sys.executable,str(self.fixture),'wait']):
   r=a.run(RunRequest('work',self.root,'test',NATIVE,config),events.append,threading.Event())
  self.assertEqual(r.status,'completed');self.assertEqual(sum(e['type']=='communication_check_in' for e in events),1)
  self.assertEqual(sum(e.get('native_type')=='fixture/steered' for e in events),1)
 def test_runtime_persists_goal_stages_and_final_then_restart_does_not_replay(self):
  from agent_runtime.store import RuntimeStore
  from agent_runtime.service import RuntimeService,ProviderRegistry
  fixture=self.fixture
  class Child(CodexAppServerAdapter):
   def command(self,request):return [sys.executable,str(fixture),'goal_continue']
  store=RuntimeStore(self.root/'runtime');registry=ProviderRegistry();registry.register('codex',Child)
  service=RuntimeService(store,registry)
  s=service.create_session({'key':'owner-default','provider':'codex','model':'test','cwd':str(self.root)})
  job=service.submit({'session_id':s['id'],'prompt':'do both stages','config':{'continue_goals':True}});service.start()
  try:
   for _ in range(300):
    value=store.job(job['id'])
    if value['status'] in ('completed','failed'):break
    time.sleep(.01)
   self.assertEqual(value['status'],'completed',value.get('error'));self.assertEqual(value['final_text'],'both stages finished')
   self.assertEqual(len(store.jobs()),1);self.assertEqual(store.goals()[0]['goal']['status'],'complete')
   self.assertEqual(len(store.history(s['id'])),1)
   self.assertEqual([e['payload']['text'] for e in store.events(job['id'],kind='checkpoint')],['first phase only'])
  finally:service.close()
  restored=RuntimeStore(self.root/'runtime');self.assertEqual(restored.goals()[0]['goal']['status'],'complete');self.assertIsNone(restored.claim())

 def test_explicit_stop_pauses_goal_but_process_shutdown_does_not_forge_user_intent(self):
  from agent_runtime.contracts import RunCancellation
  for owner_stop in (True,False):
   events=[];a=CodexAppServerAdapter('fixture');cancel=RunCancellation();results=[]
   def work():
    with patch.object(a,'command',return_value=[sys.executable,str(self.fixture),'goal_wait']):
     results.append(a.run(RunRequest('owner work',self.root,'test',NATIVE,{'continue_goals':True}),events.append,cancel))
   worker=threading.Thread(target=work);worker.start()
   for _ in range(200):
    if a._ready.is_set():break
    time.sleep(.01)
   if owner_stop:cancel.request_user_cancel()
   else:cancel.set()
   worker.join(5);self.assertFalse(worker.is_alive());self.assertEqual(results[0].status,'cancelled')
   mutations=[e['data']['goal'] for e in events if e.get('native_type')=='fixture/goal']
   self.assertEqual(len(mutations),int(owner_stop))
   if owner_stop:self.assertEqual((mutations[0]['status'],mutations[0]['origin']),('paused','user'))

 def test_scoped_base_refreshes_existing_native_session_without_private_argv(self):
  base=self.root/'base.md';base.write_text('PRIVATE_BASE_SENTINEL',encoding='utf8')
  request=RunRequest('hello',self.root,'test',NATIVE,{'provider_options':{'model_instructions_file':str(base)},'instructions':'CURRENT_PRIVATE_PROPERTY_SENTINEL'})
  adapter=CodexAppServerAdapter('fixture');self.assertNotIn('PRIVATE_BASE_SENTINEL',' '.join(adapter.command(request)))
  with patch.object(adapter,'command',return_value=[sys.executable,str(self.fixture),'complete']):
   result=adapter.run(request,self.events.append,threading.Event())
  self.assertEqual(result.status,'completed');self.assertEqual(result.native_session_id,NATIVE)
  start=next(e['data']['params'] for e in self.events if e.get('native_type')=='fixture/request')
  self.assertIn('PRIVATE_BASE_SENTINEL',start['baseInstructions']);self.assertIn('CURRENT_PRIVATE_PROPERTY_SENTINEL',start['baseInstructions'])
  self.assertNotIn('developerInstructions',start)
  inputs=next(e['data']['input'] for e in self.events if e.get('native_type')=='fixture/active')
  self.assertEqual(inputs,[{'type':'text','text':'hello'}])

 def test_existing_cli_session_resumes_and_active_turn_steers_without_restart(self):
  adapter,cancel,result,thread=self.start();image=self.root/'image.png';image.write_bytes(b'fixture-path-only')
  receipt=adapter.steer('new instruction',[str(image)]);thread.join(5)
  self.assertEqual(receipt['status'],'accepted');self.assertEqual(result[0].status,'completed');self.assertEqual(result[0].native_session_id,NATIVE)
  self.assertEqual(result[0].final_text,'corrected: new instruction')
  resume=next(e['data']['params'] for e in self.events if e.get('native_type')=='fixture/request')
  self.assertEqual(resume['threadId'],NATIVE);self.assertEqual(resume['sandbox'],'workspace-write');self.assertEqual(resume['approvalPolicy'],'never')
  steer=next(e['data'] for e in self.events if e.get('native_type')=='fixture/steered')
  self.assertEqual(steer['expectedTurnId'],receipt['turn_id']);self.assertEqual(steer['input'][1],{'type':'localImage','path':str(image.resolve())})
  self.assertEqual(result[0].usage['total']['totalTokens'],12)
  self.assertEqual(adapter.steer('late')['status'],'not_accepted')
 def test_cancel_uses_native_interrupt_and_waits_for_interrupted_completion(self):
  adapter,cancel,result,thread=self.start();cancel.set();thread.join(5)
  self.assertEqual(result[0].status,'cancelled');self.assertTrue(any(e.get('native_type')=='turn/interrupt' and e['receipt']['accepted'] for e in self.events))
  self.assertFalse(any(e.get('native_type')=='interrupt_process_fallback' for e in self.events))
 def test_evaluation_thread_is_archived_after_completion(self):
  adapter=CodexAppServerAdapter('fixture',rpc_timeout=.5);events=[]
  with patch.object(adapter,'command',return_value=[sys.executable,str(self.fixture),'complete']):
   result=adapter.run(RunRequest('evaluate',self.root,'test',config={'archive_on_completion':True}),events.append,threading.Event())
  self.assertEqual(result.status,'completed')
  self.assertTrue(any(e.get('native_type')=='thread/archive' for e in events))

 def test_archived_bound_session_is_restored_before_single_turn(self):
  adapter,cancel,result,thread=self.start('archived');thread.join(5)
  self.assertEqual(result[0].status,'completed');self.assertEqual(result[0].native_session_id,NATIVE)
  self.assertEqual(sum(e.get('native_type')=='fixture/unarchive' for e in self.events),1)
  self.assertEqual(sum(e.get('native_type')=='fixture/active' for e in self.events),1)
  self.assertEqual(sum(e.get('native_type')=='fixture/request' for e in self.events),2)
  self.assertTrue(any(e.get('native_type')=='thread/archive' and e.get('restored') for e in self.events))
 def test_cancelled_archived_conversation_restores_archive_without_new_session(self):
  adapter,cancel,result,thread=self.start('archived_wait');cancel.set();thread.join(5)
  self.assertEqual(result[0].status,'cancelled');self.assertEqual(result[0].native_session_id,NATIVE)
  self.assertTrue(any(e.get('native_type')=='thread/archive' and e.get('restored') for e in self.events))
 def test_unrelated_rejection_or_failed_restore_never_starts_turn(self):
  for scenario in ('resume_denied','archived_failure','archived_wrong'):
   with self.subTest(scenario=scenario):
    self.events=[];adapter,cancel,result,thread=self.start(scenario);thread.join(5)
    self.assertEqual(result[0].status,'failed')
    self.assertFalse(any(e.get('native_type')=='fixture/active' for e in self.events))
    if scenario=='resume_denied':self.assertFalse(any(e.get('native_type')=='fixture/unarchive' for e in self.events))
 def test_definite_rejection_is_different_from_unknown_rpc_receipt(self):
  for scenario,expected in [('reject','not_accepted'),('unknown','unknown'),('close','unknown')]:
   with self.subTest(scenario=scenario):
    self.events=[];adapter,cancel,result,thread=self.start(scenario)
    receipt=adapter.steer('correction');self.assertEqual(receipt['status'],expected)
    self.assertEqual(receipt['accepted'],False if expected=='not_accepted' else None)
    cancel.set();thread.join(5);self.assertFalse(thread.is_alive())
 def test_interactive_request_is_failed_explicitly_without_approval(self):
  adapter,cancel,result,thread=self.start('approval');thread.join(5)
  self.assertEqual(result[0].status,'failed');self.assertIn('Interactive native request is unsupported',result[0].error)
  self.assertTrue(any(e.get('blocked') for e in self.events))
 def test_empty_completed_turn_does_not_become_success(self):
  adapter,cancel,result,thread=self.start('empty',native=None);thread.join(5)
  self.assertEqual(result[0].status,'failed');self.assertIn('no final response',result[0].error)
 def test_commentary_cannot_be_used_as_final_response(self):
  adapter,cancel,result,thread=self.start('commentary');thread.join(5)
  self.assertEqual(result[0].status,'failed');self.assertEqual(result[0].final_text,'')
  self.assertTrue(any(e.get('text')=='working on it' and e['type']=='progress' for e in self.events))
 def test_input_images_are_validated_for_new_run_and_cli_compatibility(self):
  with self.assertRaisesRegex(ValueError,'image'):CodexAppServerAdapter.input('',[str(self.root/'missing.png')])
  image=self.root/'sample.png';image.write_bytes(b'test')
  command=CodexAdapter('codex').command(RunRequest('text',self.root,'model',NATIVE,images=(str(image),)))
  self.assertIn('--image',command);self.assertEqual(command[-3:],['resume',NATIVE,'-'])
 def test_command_rejects_sandbox_escalation(self):
  with self.assertRaises(ValueError):CodexAppServerAdapter('codex').command(RunRequest('text',self.root,'model',config={'provider_options':{'sandbox_mode':'danger-full-access'}}))

if __name__=='__main__':unittest.main()
