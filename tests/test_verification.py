"""Real git, child commands and SQLite prove selective reuse and hard task bounds."""
import json,sys,tempfile,subprocess,unittest,threading,time
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import verification as v
from agent_runtime.run_limits import RunMeter
class VerificationTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.repo=self.root/'repo';self.repo.mkdir();self.ledger=self.root/'ledger'
  def check(name,fail=False,kind='unit'):
   return {'id':name,'kind':kind,'inputs':[name+'.py'],'command':['{python}','-c',"from pathlib import Path;import sys;p=Path('"+name+".txt');p.write_text(p.read_text()+'x' if p.exists() else 'x');sys.exit("+('2' if fail else '0')+")"]}
  self.check=check;self.spec={'version':1,'project_id':'test','non_executable':['*.md','*.txt','verification-map.json'],'checks':[check('a'),check('b')]}
  for n in ('a','b'):(self.repo/(n+'.py')).write_text('before')
  self.write();v.git(self.repo,'init','-q');v.git(self.repo,'add','.');v.git(self.repo,'-c','user.name=test','-c','user.email=test@example.invalid','commit','-qm','base');(self.repo/'a.py').write_text('after')
 def tearDown(self):self.temp.cleanup()
 def write(self):
  # The map is data, not executable: changing a check's command is in its key.
  (self.repo/'verification-map.json').write_text(json.dumps(self.spec),encoding='utf8')
 def plan(self):return v.plan(self.repo,'HEAD','task',self.ledger)
 def runplan(self,p,model=False):return v.run(p['id'],'task',model,self.ledger)
 def test_reuses_intact_evidence_and_only_runs_changed_dependency(self):
  p=self.plan();r=self.runplan(p);self.assertEqual([x['id'] for x in r['executed']],['a'])
  self.assertEqual([x['id'] for x in self.runplan(p)['reused']],['a'])
  (self.repo/'notes.md').write_text('docs');self.assertFalse(self.runplan(self.plan())['executed'])
  (self.repo/'b.py').write_text('changed');r=self.runplan(self.plan());self.assertEqual([x['id'] for x in r['executed']],['b']);self.assertEqual((self.repo/'a.txt').read_text(),'x')
 def test_failures_and_missing_evidence_are_not_automatically_retried(self):
  self.spec['checks'][0]=self.check('a',True);self.write();p=self.plan();self.assertEqual(self.runplan(p)['status'],'needs_changes');self.assertFalse(self.runplan(p)['executed']);self.assertEqual((self.repo/'a.txt').read_text(),'x')
  with v.connection(self.ledger) as db:artifact=self.ledger/db.execute('SELECT artifact FROM evidence').fetchone()[0]
  artifact.write_text('tampered');self.assertEqual(self.runplan(p)['reused'][0]['status'],'evidence_missing');self.assertEqual((self.repo/'a.txt').read_text(),'x')
 def test_stale_scope_and_budget_do_not_execute_extra_commands(self):
  with patch.dict(v.POLICY,{'max_commands':1}):p=self.plan()
  (self.repo/'a.py').write_text('newer');self.assertEqual(self.runplan(p)['status'],'stale_plan')
  with patch.dict(v.POLICY,{'max_commands':1}):p=self.plan()
  self.assertEqual(self.runplan(p)['status'],'passed');(self.repo/'b.py').write_text('after')
  with patch.dict(v.POLICY,{'max_commands':1}):p=self.plan()
  self.assertEqual(self.runplan(p)['status'],'budget_reached');self.assertFalse((self.repo/'b.txt').exists())
  (self.repo/'unknown.py').write_text('x');self.assertEqual(self.runplan(self.plan())['status'],'needs_scope_review')
 def test_model_checks_need_permission_and_cannot_reset_task_budget(self):
  self.spec['checks'][0]=self.check('a',kind='model');self.write();p=self.plan();self.assertEqual(self.runplan(p)['status'],'model_permission_required');self.assertFalse((self.repo/'a.txt').exists())
  self.assertEqual(self.runplan(p,True)['status'],'passed');(self.repo/'a.py').write_text('new')
  self.assertEqual(self.runplan(self.plan(),True)['status'],'budget_reached');self.assertEqual((self.repo/'a.txt').read_text(),'x')
 def test_concurrent_reservation_runs_once(self):
  self.spec['checks'][0]['command'][-1]='import time;time.sleep(.4);'+self.spec['checks'][0]['command'][-1];self.write();p=self.plan();results=[]
  t=threading.Thread(target=lambda:results.append(self.runplan(p)));t.start()
  for _ in range(100):
   with v.connection(self.ledger) as db:row=db.execute('SELECT status FROM evidence').fetchone()
   if row:break
   time.sleep(.01)
  second=self.runplan(p);t.join(5);self.assertFalse(second['executed']);self.assertEqual((self.repo/'a.txt').read_text(),'x')
 def test_meter_deduplicates_cumulative_usage_and_reports_unknown(self):
  m=RunMeter({'max_usage_units':30});self.assertIsNone(m.snapshot()['usage_units'])
  u={'total':{'inputTokens':100,'cachedInputTokens':90,'outputTokens':5},'last':{'inputTokens':100,'cachedInputTokens':90,'outputTokens':5}}
  m.observe(u);m.observe(u);self.assertEqual(m.units,15)
  m.observe({'total':{'inputTokens':200,'cachedInputTokens':170,'outputTokens':10},'last':{'inputTokens':100,'cachedInputTokens':80,'outputTokens':5}})
  self.assertEqual(m.units,40);self.assertIn('用量',m.boundary())
 def test_declared_installed_dependency_versions_affect_the_key(self):
  check={**self.spec['checks'][0],'packages':['example']}
  with patch.object(v.metadata,'version',return_value='1'):first=v.freeze(self.repo,self.spec,check)[0]
  with patch.object(v.metadata,'version',return_value='2'):second=v.freeze(self.repo,self.spec,check)[0]
  self.assertNotEqual(first,second)
if __name__=='__main__':unittest.main()
