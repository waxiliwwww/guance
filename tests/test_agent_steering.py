"""Persisted in-flight corrections, without resubmitting the original job."""
import sys,tempfile,threading,time,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
from agent_runtime.store import RuntimeStore
from agent_runtime.service import RuntimeService,ProviderRegistry
from agent_runtime.contracts import RunResult

class LiveHarness:
 capabilities={'provider':'live','steer':True}
 def __init__(self):self.ready=threading.Event();self.done=threading.Event();self.requests=[];self.corrections=[];self.unknown=False
 def run(self,request,on_event,cancel):
  self.requests.append(request);on_event({'type':'session','native_session_id':'persistent-test-native'});self.ready.set()
  while not self.done.wait(.01):
   if cancel.is_set():return RunResult('persistent-test-native','','cancelled')
  return RunResult('persistent-test-native','最终按补充完成','completed')
 def steer(self,prompt,images=None):
  self.corrections.append((prompt,images))
  if self.unknown:raise TimeoutError('receipt lost')
  return {'status':'accepted','accepted':True}

class SteeringTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.store=RuntimeStore(self.root/'runtime');self.adapter=LiveHarness()
  registry=ProviderRegistry();registry.register('live',lambda:self.adapter);self.service=RuntimeService(self.store,registry)
  self.session=self.service.create_session({'key':'owner','provider':'live','model':'test','cwd':str(self.root)});self.service.start()
 def tearDown(self):self.adapter.done.set();self.service.close();self.tmp.cleanup()
 def submit(self,images=None):
  job=self.service.submit({'session_id':self.session['id'],'prompt':'原始要求','images':images});self.assertTrue(self.adapter.ready.wait(2));return job
 def test_correction_updates_running_job_once_and_keeps_images(self):
  image=str(self.root/'screenshot.png');Path(image).write_bytes(b'fixture')
  job=self.submit([image]);data={'id':job['id'],'request_id':'qq:correct','prompt':'改成新条件','images':[image]}
  self.assertTrue(self.service.steer(data)['accepted']);self.assertTrue(self.service.steer(data)['accepted'])
  self.assertEqual(self.adapter.corrections,[('改成新条件',[image])]);self.assertEqual(len(self.adapter.requests),1)
  self.assertEqual(self.store.job(job['id'])['images'],[image]);self.assertEqual(self.adapter.requests[0].images,(image,))
  self.assertEqual(self.store.job(job['id'])['status'],'running');self.assertEqual(self.store.session(self.session['id'])['native_session_id'],'persistent-test-native')
  self.assertTrue(any(e['type']=='steer_result' for e in self.store.events(job['id'])))
 def test_unknown_receipt_is_not_replayed_or_claimed_accepted(self):
  job=self.submit();self.adapter.unknown=True;data={'id':job['id'],'request_id':'wx:1','prompt':'修正'}
  first=self.service.steer(data);second=self.service.steer(data)
  self.assertEqual(first['status'],'unknown');self.assertIsNone(second['accepted']);self.assertEqual(len(self.adapter.corrections),1)
  with self.assertRaises(ValueError):self.service.steer({**data,'prompt':'不同指令'})
 def test_abandoned_steer_record_survives_recovery_without_replay(self):
  job=self.submit();self.store.reserve_steer(job['id'],'wx:lost','已开始发送的补充')
  self.store.recover_interrupted()
  result=self.service.steer({'id':job['id'],'request_id':'wx:lost','prompt':'已开始发送的补充'})
  self.assertEqual(result['status'],'unknown');self.assertEqual(self.adapter.corrections,[])
 def test_completed_job_rejects_late_correction_without_starting_new_turn(self):
  job=self.submit();self.adapter.done.set()
  for _ in range(200):
   if self.store.job(job['id'])['status']=='completed':break
   time.sleep(.01)
  result=self.service.steer({'id':job['id'],'request_id':'late','prompt':'后来补充'})
  self.assertFalse(result['accepted']);self.assertEqual(result['status'],'not_accepted');self.assertEqual(len(self.store.jobs()),1)
if __name__=='__main__':unittest.main()
