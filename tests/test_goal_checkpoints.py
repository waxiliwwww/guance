"""Native stage completion is retained, without an unsolicited process report."""
import sys,unittest,inspect
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import channel_dispatch as d
import tests.test_channel_dispatch as channel_fixture
from agent_runtime.contracts import RunResult
class CheckpointTests(unittest.TestCase):
 def setUp(self):
  self.f=channel_fixture.DispatchTests();self.f.setUp();self.updates=[];self.fail_send=False;f=self.f;outer=self
  class Harness:
   capabilities={'provider':'fake'}
   def run(self,request,emit,cancel):
    emit({'type':'session','provider':'fake','native_session_id':'checkpoint-native'})
    emit({'type':'progress','text':'internal tool and thought output'})
    emit({'type':'checkpoint','text':'private marker','public':False})
    emit({'type':'checkpoint','text':'这一轮的结果已经核实，后面的对照还在继续。','public':True,'turn_id':'first'})
    while not f.gate.wait(.01):
     if cancel.is_set():return RunResult('checkpoint-native','','cancelled')
    return RunResult('checkpoint-native','本轮到了设定上限，结果保留，目标仍未完成。','yielded')
  f.service.registry.factories['fake']=Harness
  def update(channel,job,text):
   outer.updates.append((channel,job,text))
   if outer.fail_send:raise TimeoutError('ambiguous')
  def pump(ack=None):
   for channel,db in f.inboxes.items():d.pump(db,channel,lambda m:m['text'],lambda row,text,error,c=channel:f.deliver(c,row,text,error),ack,update)
  f.pump=pump
 def tearDown(self):self.f.tearDown()
 def test_stage_is_recorded_without_push_then_final_yield_keeps_history(self):
  f=self.f;message=f.add('qq','keep doing it');f.until(lambda:f.row('qq',message)['progress_cursor']>0)
  job=f.store.job(f.row('qq',message)['agent_job_id']);self.assertEqual(job['status'],'running');self.assertFalse(f.sent('qq',message))
  for _ in range(3):f.pump()
  self.assertEqual(self.updates,[])
  f.gate.set();f.until(lambda:f.sent('qq',message));job=f.store.job(job['id']);self.assertEqual(job['status'],'yielded');self.assertIsNone(f.row('qq',message)['error'])
  history=f.store.transcript(job['session_id'])['entries'];self.assertEqual(sum(e['kind']=='checkpoint' for e in history),1);self.assertNotIn('private marker',str(history))
  self.assertIn('仍未完成',d.reply_text(job))
 def test_old_automatic_stage_push_is_detected(self):
  # Reinsert the real old dispatch branch, then run the same behavioral check.
  source=inspect.getsource(d.pump).replace("latest=updates[-1]","latest=updates[-1]\n     if update:update(channel,job['id'],latest['payload']['text'])")
  namespace=dict(vars(d));exec(compile(source,'old-auto-stage-push','exec'),namespace)
  result=unittest.TestResult()
  with patch.object(d,'pump',namespace['pump']):
   CheckpointTests('test_stage_is_recorded_without_push_then_final_yield_keeps_history').run(result)
  self.assertEqual(len(result.failures),1);self.assertEqual(result.errors,[])
if __name__=='__main__':unittest.main()
