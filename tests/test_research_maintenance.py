"""Real persistent day receipts; only external HTTP/notification edges replaced."""
import sys,json,tempfile,unittest,sqlite3
from pathlib import Path
from datetime import datetime
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import research_maintenance as rm
class MaintenanceTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);rm.write(self.root/'settings.json',{'enabled':True});self.posts=[];self.phase='running';self.live=True;self.inspections=0;self.messages=[]
 def tearDown(self):self.tmp.cleanup()
 def api(self,path,body=None):
  if body is not None:self.posts.append(path);return {'refresh_id':'fixed-id','status':'running'}
  return {'refresh_id':'fixed-id','status':self.phase,'current_process_worker':self.live,'active_snapshot_changed':self.phase=='updated'}
 def inspect(self):self.inspections+=1;return {'plan_id':'sealed','status':'awaiting_future_data','observed_through':'2026-12-14','required_through':'2027-12-31','result':None}
 def tick(self,date='2026-12-14T16:11:00+08:00',**kw):return rm.tick(datetime.fromisoformat(date),root=self.root,api=kw.pop('api',self.api),inspect=kw.pop('inspect',self.inspect),notify=lambda *x:self.messages.append(x),**kw)
 def test_closed_windows_do_not_call_or_claim(self):
  self.assertEqual(self.tick('2026-12-12T17:00:00+08:00')['phase'],'outside_collection_window')
  self.assertEqual(self.tick('2026-12-14T15:59:00+08:00')['phase'],'outside_collection_window');self.assertEqual(self.posts,[])
 def test_day_reserved_before_post_and_reused_after_restart(self):
  self.tick();self.tick();self.assertEqual(len(self.posts),1)
  self.phase='updated';value=self.tick();self.assertEqual(value['forward']['status'],'awaiting_future_data');self.assertEqual(self.inspections,1)
  # A fresh tick reopens the actual SQLite file, with no in-memory scheduler.
  self.assertEqual(self.tick()['phase'],'already_attempted');self.assertEqual(len(self.posts),1);self.assertEqual(self.messages,[])
 def test_ambiguous_post_is_not_replayed_and_next_day_is_distinct(self):
  def unknown(path,body=None):self.posts.append(path);raise TimeoutError()
  self.assertEqual(self.tick(api=unknown)['phase'],'request_unknown');self.assertEqual(self.tick(api=unknown)['phase'],'already_attempted');self.assertEqual(len(self.posts),1)
  self.tick('2026-12-15T16:11:00+08:00');self.assertEqual(len(self.posts),2)
 def test_missing_worker_or_invalid_inputs_never_evaluate(self):
  self.tick();self.live=False;self.assertEqual(self.tick()['phase'],'input_needs_review');self.assertEqual(self.inspections,0)
  self.tick('2026-12-15T16:11:00+08:00');self.phase='history_revision';self.tick('2026-12-15T16:12:00+08:00');self.assertEqual(self.inspections,0);self.assertEqual(self.messages,[])
 def test_only_completed_horizon_can_notify(self):
  self.tick();self.phase='updated'
  result=self.tick(inspect=lambda:{'plan_id':'sealed','status':'ready','result':{'per_asset':[{'statistical_pass':False}]}})
  self.assertEqual(len(self.messages),1);self.assertIn('保持未启用',self.messages[0][1]);self.assertEqual(result['execution_allowed'],False)
 def test_same_failure_repairs_once_across_days_without_another_model_job(self):
  rm.write(self.root/'settings.json',{'enabled':True,'auto_repair':True});repairs=[]
  def submit(identity,evidence):repairs.append(identity);return {'id':'repair-job'}
  self.tick();self.phase='source_unavailable';self.tick(repair=submit)
  self.tick('2026-12-15T16:11:00+08:00');self.tick('2026-12-15T16:12:00+08:00',repair=submit)
  self.assertEqual(len(repairs),1);self.assertEqual(self.messages,[])
if __name__=='__main__':unittest.main()
