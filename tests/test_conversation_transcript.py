"""Real SQLite transcripts retain accepted corrections across harness changes."""
import sys,tempfile,unittest,json,threading,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
from agent_runtime.store import RuntimeStore
from agent_runtime.service import RuntimeService,ProviderRegistry
from agent_runtime.contracts import RunResult
from agent_runtime.session_tools import bind_session
import presets

class TranscriptTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.store=RuntimeStore(self.root/'runtime')
  self.session=self.store.create_session('owner','one','test',str(self.root))
 def tearDown(self):self.tmp.cleanup()
 def task(self,prompt='original'):
  job=self.store.submit(self.session['id'],prompt);self.store.claim();return job
 def supplement(self,job,text,status='accepted'):
  r=self.store.reserve_steer(job['id'],'request-'+text[:30],text)
  if status!='sending':self.store.finish_steer(r['id'],{'status':status,'accepted':True if status=='accepted' else False if status=='not_accepted' else None})
  return r
 def test_public_history_and_handover_preserve_receipts_without_tool_traces(self):
  job=self.task();self.supplement(job,'ACCEPTED plain language');self.supplement(job,'UNKNOWN receipt','unknown');self.supplement(job,'REJECTED not sent','not_accepted');self.supplement(job,'SENDING uncertain','sending')
  self.store.append_event(job['id'],{'type':'progress','data':{'internal':'DO_NOT_EXPORT_TOOL_TRACE'}})
  self.store.finish(job['id'],'completed','done',native_session_id='one-native')
  transcript=self.store.transcript(self.session['id']);text=json.dumps(transcript)
  self.assertIn('ACCEPTED plain language',text);self.assertIn('UNKNOWN receipt',text);self.assertNotIn('DO_NOT_EXPORT_TOOL_TRACE',text)
  receipt={e['prompt']:e for e in transcript['entries'] if e['kind']=='supplement'}
  self.assertTrue(receipt['ACCEPTED plain language']['accepted']);self.assertIsNone(receipt['UNKNOWN receipt']['accepted']);self.assertFalse(receipt['REJECTED not sent']['accepted'])
  self.assertIsNone(transcript['unconfirmed_supplements'][0]['accepted'])
  self.assertEqual(len(self.store.history(self.session['id'])[0]['supplements']),4)
  self.store.bind(self.session['id'],'two','test',self.root)
  handoff=self.store.handover(self.session['id'],'two','next')
  self.assertIn('ACCEPTED plain language',handoff);self.assertNotIn('UNKNOWN receipt',handoff);self.assertNotIn('REJECTED not sent',handoff);self.assertNotIn('SENDING uncertain',handoff)

 def test_forward_cursor_does_not_lose_a_running_jobs_later_reply(self):
  first=self.task();seen=self.store.transcript(self.session['id']);self.assertEqual(len(seen['entries']),1)
  queued=self.store.submit(self.session['id'],'cancelled queued request');self.store.cancel(queued['id'])
  middle=self.store.transcript(self.session['id'],after=seen['cursor'])
  self.assertTrue(any(x['status']=='cancelled' for x in middle['entries']))
  self.store.finish(first['id'],'completed','late original reply')
  last=self.store.transcript(self.session['id'],after=middle['cursor'])
  self.assertEqual([x['output'] for x in last['entries']],['late original reply'])
  self.assertEqual(self.store.transcript(self.session['id'],after=last['cursor'])['entries'],[])

 def test_search_latest_paging_and_interrupted_results_are_scoped(self):
  for n in range(3):
   job=self.task('searchable '+str(n));self.supplement(job,'marker '+str(n));self.store.finish(job['id'],'completed','answer '+str(n))
  latest=self.store.transcript(self.session['id'],limit=2,query='marker',latest=True)
  self.assertEqual([x['prompt'] for x in latest['entries']],['marker 1','marker 2'])
  older=self.store.transcript(self.session['id'],limit=2,query='marker',latest=True,before=latest['before_cursor'])
  self.assertEqual([x['prompt'] for x in older['entries']],['marker 0'])
  broken=self.task('interrupted operation');self.store.recover_interrupted()
  history=self.store.transcript(self.session['id'],job_id=broken['id'])
  self.assertEqual(history['entries'][-1]['status'],'interrupted')
  self.assertIn('未自动重放',history['entries'][-1]['error'])
  with self.assertRaises(ValueError):self.store.transcript('missing')

 def test_long_handover_keeps_latest_correction_and_raw_text_remains_retrievable(self):
  job=self.task('large document '+('x'*90000));self.supplement(job,'latest correction: use plain words')
  self.store.finish(job['id'],'completed','large result '+('y'*90000));self.store.bind(self.session['id'],'two','test',self.root)
  handoff=self.store.handover(self.session['id'],'two','next')
  self.assertIn('latest correction: use plain words',handoff);self.assertIn('"truncated": true',handoff)
  payload=handoff.split('\n')[-1];self.assertLessEqual(len(payload),60000)
  raw=self.store.transcript(self.session['id'],job_id=job['id'])
  self.assertEqual(raw['entries'][0]['prompt'],'large document '+('x'*90000))

 def test_tool_context_binding_replaces_stale_ids_without_mutating_saved_config(self):
  original={'tool_servers':{'personal':{'command':'python','args':['tools.py','--session-id','old'],'logical_session_arg':'--session-id'},'other':{'args':['unrelated']}}}
  bound=bind_session(original,self.session['id'])
  self.assertEqual(bound['tool_servers']['personal']['args'],['tools.py','--session-id',self.session['id']])
  self.assertEqual(original['tool_servers']['personal']['args'][-1],'old')
  self.assertEqual(bound['tool_servers']['other'],original['tool_servers']['other'])

 def test_instance_defaults_and_legacy_owned_tools_are_scoped_but_explicit_toolsets_are_respected(self):
  session={'key':'owner'}
  default=presets.with_session_context(session,{'instructions':'properties'})
  self.assertEqual(set(default['tool_servers']),{'personal'})
  old={'tool_servers':{'personal':{'command':'python','args':[str(Path(presets.__file__).with_name('assistant_tools.py'))]}}}
  upgraded=presets.with_session_context(session,old)
  self.assertEqual(upgraded['tool_servers']['personal']['logical_session_arg'],'--session-id');self.assertNotIn('logical_session_arg',old['tool_servers']['personal'])
  self.assertEqual(presets.with_session_context(session,{'tool_servers':{}})['tool_servers'],{})
  monitor={'instructions':'readonly'};self.assertEqual(presets.with_session_context({'key':'guance-monitor'},monitor),monitor)

 def test_invalid_or_oversized_receipt_does_not_lose_text_or_claim_acceptance(self):
  job=self.task();r=self.store.reserve_steer(job['id'],'invalid-receipt','INVALID_RECEIPT_BODY')
  normalized=self.store.finish_steer(r['id'],{'status':'accepted','accepted':False})
  self.assertEqual(normalized['status'],'unknown')
  other=self.store.reserve_steer(job['id'],'large-receipt','LARGE_RECEIPT_BODY')
  self.store.finish_steer(other['id'],{'status':'accepted','accepted':True,'diagnostic':'private trace '*12000})
  data=self.store.transcript(self.session['id'])
  texts={e.get('prompt'):e for e in data['entries'] if e['kind']=='supplement'}
  self.assertIsNone(texts['INVALID_RECEIPT_BODY']['accepted']);self.assertTrue(texts['LARGE_RECEIPT_BODY']['accepted'])
  self.assertNotIn('private trace',json.dumps(data))

 def test_historical_images_remain_references_and_do_not_become_current_inputs(self):
  image=str(self.root/'old-image.png')
  job=self.store.submit(self.session['id'],'old screenshot',images=[image]);self.store.claim()
  st=self.store.reserve_steer(job['id'],'image-correction','image clarification',[image]);self.store.finish_steer(st['id'],{'status':'accepted','accepted':True})
  self.store.finish(job['id'],'completed','done');self.store.bind(self.session['id'],'two','test',self.root)
  history=self.store.history(self.session['id'])[0]
  self.assertEqual(history['images'],[image]);self.assertEqual(history['supplements'][0]['images'],[image])
  handoff=self.store.handover(self.session['id'],'two','next');self.assertIn('"historical_image_count": 1',handoff)
  self.assertNotIn(image,handoff)

 def test_service_harness_switch_actually_receives_accepted_mid_task_message(self):
  entered=threading.Event();done=threading.Event();seen=[]
  class First:
   capabilities={'steer':True}
   def run(self,req,event,cancel):
    event({'type':'session','native_session_id':'one-native'});entered.set();done.wait(3);return RunResult('one-native','completed without quoting correction','completed')
   def steer(self,prompt,images=None):return {'status':'accepted','accepted':True}
  class Second:
   capabilities={}
   def run(self,req,event,cancel):seen.append(req);return RunResult('two-native','answered','completed')
  registry=ProviderRegistry();registry.register('one',First);registry.register('two',Second)
  self.store.update_session(self.session['id'],config={'tool_servers':{'personal':{'command':'python','args':['tools.py'],'logical_session_arg':'--session-id'}}})
  service=RuntimeService(self.store,registry,context_loader=lambda:'current properties');service.start()
  try:
   job=service.submit({'session_id':self.session['id'],'prompt':'original task'});self.assertTrue(entered.wait(2))
   service.steer({'id':job['id'],'request_id':'qq:important','prompt':'MID_TASK_ONLY_NONCE'})
   done.set()
   for _ in range(200):
    if self.store.job(job['id'])['status']=='completed':break
    time.sleep(.01)
   other=service.chat({'key':'owner','provider':'two','prompt':'continue'})
   for _ in range(200):
    if self.store.job(other['id'])['status']=='completed':break
    time.sleep(.01)
   self.assertIn('MID_TASK_ONLY_NONCE',seen[0].config['instructions']);self.assertEqual(other['session_id'],self.session['id'])
   self.assertEqual(seen[0].config['tool_servers']['personal']['args'][-2:],['--session-id',self.session['id']])
  finally:done.set();service.close()
