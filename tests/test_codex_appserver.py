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
lock=threading.Lock();native='01a2652e-c6c0-7b91-85bc-0f017d846621';turn='turn-native-1';active=False
scenario=sys.argv[1];archived=True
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
 elif method=='turn/start':
  active=True;send({'id':identity,'result':{'turn':{'id':turn,'status':'inProgress','items':[]}}})
  send({'method':'turn/started','params':{'threadId':native,'turn':{'id':turn,'status':'inProgress','items':[]}}})
  send({'method':'fixture/active','params':{'threadId':native,'turnId':turn,'input':p['input']}})
  if scenario in ('complete','archived'):finish()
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
 def start(self,scenario='wait',native=NATIVE):
  adapter=CodexAppServerAdapter('fixture',rpc_timeout=.5);cancel=threading.Event();result=[]
  def work():
   with patch.object(adapter,'command',return_value=[sys.executable,str(self.fixture),scenario]):result.append(adapter.run(RunRequest('initial',self.root,'test',native),self.events.append,cancel))
  thread=threading.Thread(target=work);thread.start()
  for _ in range(200):
   if any(e.get('native_type')=='fixture/active' for e in self.events) or result:break
   time.sleep(.01)
  return adapter,cancel,result,thread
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

 def test_scoped_base_refreshes_existing_native_session_without_private_argv(self):
  base=self.root/'base.md';base.write_text('PRIVATE_BASE_SENTINEL',encoding='utf8')
  request=RunRequest('hello',self.root,'test',NATIVE,{'provider_options':{'model_instructions_file':str(base)}})
  adapter=CodexAppServerAdapter('fixture');self.assertNotIn('PRIVATE_BASE_SENTINEL',' '.join(adapter.command(request)))
  with patch.object(adapter,'command',return_value=[sys.executable,str(self.fixture),'complete']):
   result=adapter.run(request,self.events.append,threading.Event())
  self.assertEqual(result.status,'completed');self.assertEqual(result.native_session_id,NATIVE)
  start=next(e['data']['params'] for e in self.events if e.get('native_type')=='fixture/request')
  self.assertEqual(start['baseInstructions'],'PRIVATE_BASE_SENTINEL')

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
