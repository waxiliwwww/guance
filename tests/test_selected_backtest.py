import json,copy,tempfile,unittest
from pathlib import Path
from etfmonitor import research_workflow as w
from etfmonitor.research_jobs import ResearchJobs
from etfmonitor.storage import Store
from test_research_jobs import build_snapshot,await_job

class SelectedBacktestTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.request=build_snapshot(self.root/'snapshot');self.request.pop('profile');self.request['codes']=['512690'];self.m=ResearchJobs(self.root/'jobs',self.root/'snapshot',self.root/'ledger.sqlite')
 def tearDown(self):
  for thread in self.m.threads.values():thread.join(30)
  self.temp.cleanup()
 def test_change_code_and_strategy_keeps_pipeline_and_freezes_selection(self):
  root=self.root/'snapshot';m=w.read(root/'manifest.json');data=w.read(root/'data/512690.json');data['code']='512480';w.write(root/'data/512480.json',data);m['files']['data/512480.json']=w.sha(root/'data/512480.json');m['assets']['512480']={**m['assets']['512690'],'file':'data/512480.json'};actions=w.read(root/'actions.json');actions['512480']=copy.deepcopy(actions['512690']);w.write(root/'actions.json',actions);m['files']['actions.json']=w.sha(root/'actions.json');w.write(root/'manifest.json',m)
  first=self.m.plan(self.request);again=self.m.plan(self.request);second=self.m.plan({**self.request,'codes':['512480']});third=self.m.plan({**self.request,'strategies':['ema10_40']})
  self.assertEqual(first,again);self.assertEqual(first['codes'],['512690']);self.assertEqual(second['codes'],['512480']);self.assertNotEqual(first['job_id'],second['job_id']);self.assertNotEqual(first['job_id'],third['job_id']);self.assertEqual(first['fingerprints']['execution'],second['fingerprints']['execution']);self.assertFalse((self.root/'ledger.sqlite').exists());self.assertEqual(w.read(root/'manifest.json'),m)
 def test_actual_selected_backtest_completes_and_repeat_reuses_results(self):
  job=self.m.submit(self.request,2);done=await_job(self.m,job['job_id']);self.assertEqual(done['status'],'completed',done['progress']);self.assertEqual(done['codes'],['512690']);export=self.m.export(job['job_id']);self.assertEqual(export['plan']['request']['profile'],'custom');self.assertTrue(self.m.submit(self.request)['reused']);self.assertEqual(export,self.m.export(job['job_id']))
 def test_unavailable_or_duplicate_code_is_not_replaced(self):
  for codes in [[],['600487'],['999999'],['511010'],['512690','512690']]:
   with self.assertRaises(ValueError):self.m.plan({**self.request,'codes':codes})
  self.assertFalse((self.root/'ledger.sqlite').exists())
 def test_add_to_group_is_atomic_and_duplicate_preserves_existing_settings(self):
  s=Store(self.root/'store');s.edit_group('行业');s.add('512690','ETF',group='行业');self.assertEqual(s.metadata()['512690']['group_name'],'行业');s.organize('512690','行业',True);s.add('512690','ETF',group='');self.assertEqual(s.metadata()['512690']['pinned'],1);self.assertEqual(s.metadata()['512690']['group_name'],'行业')
  with self.assertRaises(ValueError):s.add('512480','ETF',group='不存在')
  self.assertEqual([r['code'] for r in s.watches()],['512690'])
if __name__=='__main__':unittest.main()
