"""The reported failure: public stage produced, job still running, phone saw nothing."""
import sys,unittest,time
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
 def test_stage_is_delivered_while_running_then_final_yield_keeps_history(self):
  f=self.f;message=f.add('qq','keep doing it');f.until(lambda:bool(self.updates))
  job=f.store.job(f.row('qq',message)['agent_job_id']);self.assertEqual(job['status'],'running');self.assertFalse(f.sent('qq',message))
  self.assertEqual(self.updates[0][2],'这一轮的结果已经核实，后面的对照还在继续。')
  for _ in range(3):f.pump()
  self.assertEqual(len(self.updates),1)
  f.gate.set();f.until(lambda:f.sent('qq',message));job=f.store.job(job['id']);self.assertEqual(job['status'],'yielded');self.assertIsNone(f.row('qq',message)['error'])
  history=f.store.transcript(job['session_id'])['entries'];self.assertEqual(sum(e['kind']=='checkpoint' for e in history),1);self.assertNotIn('private marker',str(history))
  self.assertIn('仍未完成',d.reply_text(job))
 def test_unknown_delivery_is_not_repeated(self):
  self.fail_send=True;f=self.f;message=f.add('weixin','continue');f.until(lambda:bool(self.updates))
  for _ in range(4):f.pump()
  self.assertEqual(len(self.updates),1);self.assertEqual(f.row('weixin',message)['error'],'stage_delivery_unknown')
 def test_original_stage_withholding_is_detected(self):
  # Reinsert the old effective behavior: running jobs expose no stage answers.
  original=d.runtime_client.request
  def old_behavior(path,*args,**kwargs):
   if path.startswith('/checkpoints?'):return {'events':[]}
   return original(path,*args,**kwargs)
  self.f.add('qq','continue')
  with patch.object(d.runtime_client,'request',side_effect=old_behavior):
   with self.assertRaises(AssertionError):self.f.until(lambda:bool(self.updates),timeout=.5)
  self.f.until(lambda:bool(self.updates))
  self.assertEqual(len(self.updates),1)
if __name__=='__main__':unittest.main()
