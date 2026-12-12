import json,sys,tempfile,sqlite3,unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import evolution,evolution_cycle_store as core,evolution_evaluation as e,evolution_loop as loop
from agent_runtime.store import RuntimeStore
from agent_runtime.service import RuntimeService,ProviderRegistry

class DummyHarness:
 capabilities={}

class LoopTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
  self.store=RuntimeStore(self.root/'agent-runtime');registry=ProviderRegistry();registry.register('test',DummyHarness)
  self.service=RuntimeService(self.store,registry);self.owner=self.service.create_session({'key':'owner-default','provider':'test','model':'existing-owner-model','cwd':str(self.root)})
  evidence=[{'source':'qq','source_id':'real-feedback-id','text':'你又在背我的资料。现在呢？','reply':'我是你的AI助手，记得你的投资目标。','sha256':'source-sha'}]
  self.cycle=core.ensure_cycle(self.root,e.digest(evidence),e.digest(evidence),evidence)
  self.notify=[];self.rules={'scope':'dialogue','instruction':'纠正后的短追问先承接当前话题，不重新介绍自己。','reason':'来自实际公开纠正'}
 def tearDown(self):self.temp.cleanup()
 def tick(self):
  with patch.object(loop,'current_context',return_value='same actual persona and defaults'):
   return loop.tick(self.root,self.service,notify=lambda *args:self.notify.append(args) or [])
 def complete(self,stage,missing_usage=False):
  cycle=core.get_cycle(self.root,self.cycle['id']);job=cycle['stages'][stage]['job_id'];self.store.claim()
  if stage=='propose':answer=self.rules
  else:
   plan=loop.read(self.root/'evolution/cycles'/cycle['id']/'plan.json')
   answer={c['id']:'先把眼前的条件说清楚。' for c in plan['cases']}
   if stage=='candidate':answer['source-0']='刚才说多了。现在就接着你那句话说。'
   if stage=='judge':
    base=loop.answers(cycle['stages']['baseline']['result']);cand=loop.answers(cycle['stages']['candidate']['result']);labels=e.mapping(plan,base,cand);label=next(k for k,v in labels.items() if v=='candidate')
    answer={c['id']:{'better':'tie','reason':'两份都遵守条件','violations':{'A':[],'B':[]}} for c in plan['cases']};answer['source-0']['better']=label
  if stage=='candidate' and self.rules['scope']=='task_method':
   cwd=Path(self.store.session(self.store.job(job)['session_id'])['cwd'])
   loop.save(cwd/'result.json',{'count':3,'sum':6,'source_sha256':__import__('hashlib').sha256(e.TASK_SOURCE).hexdigest()})
  usage={} if missing_usage else {'total':{'inputTokens':100,'cachedInputTokens':20,'outputTokens':30}}
  self.store.finish(job,'completed',json.dumps(answer,ensure_ascii=False),usage=usage)
 def test_four_actual_persistent_jobs_produce_verified_activation_once(self):
  for stage in loop.STAGES:
   self.assertEqual(self.tick()['phase'],stage+'_submitted');self.complete(stage)
   self.assertEqual(self.tick()['phase'],stage+'_recorded')
  self.assertEqual(self.tick()['phase'],'activated')
  self.assertIn(self.rules['instruction'],core.context(self.root));self.assertEqual(core.status(self.root)['budget']['used']['calls'],4)
  self.assertEqual(len(self.store.jobs()),4);self.assertEqual(len(self.notify),1)
  self.assertEqual(self.tick()['phase'],'no_evidence');self.assertEqual(len(self.notify),1)
  sessions=[s for s in self.store.sessions() if s['key'].startswith('evolution-')];self.assertEqual(len(sessions),4)
  for s in sessions:
   self.assertEqual(s['model'],'existing-owner-model');self.assertEqual(s['config']['tool_servers'],{});self.assertFalse(s['config']['web_search']);self.assertEqual(s['config']['skills'],[])
  self.assertNotEqual(sessions[0]['cwd'],self.owner['cwd'])
 def test_task_method_requires_real_artifact_and_retains_execution_scope(self):
  self.rules={'scope':'task_method','instruction':'授权主源为空时读取已提供的备源，计算后核验结果再给结论。','reason':'实际失败任务的备源可用'}
  for stage in loop.STAGES:
   self.assertEqual(self.tick()['phase'],stage+'_submitted');self.complete(stage);self.tick()
  self.assertEqual(self.tick()['phase'],'activated')
  c=core.get_cycle(self.root,self.cycle['id'])
  self.assertTrue(c['stages']['candidate']['result']['task_proof']['verified'])
  self.assertFalse(c['stages']['baseline']['result']['task_proof']['verified'])
  jobs=self.store.jobs()
  flags=[j['config'].get('evolution_task_fixture',False) for j in jobs]
  self.assertEqual(sum(flags),2)
 def test_restart_delivers_applied_result_after_crash_before_notification_once(self):
  for stage in loop.STAGES:self.tick();self.complete(stage);self.tick()
  with patch.object(loop,'_notify',side_effect=RuntimeError('crash before notification payload')):
   with self.assertRaises(RuntimeError):self.tick()
  self.assertEqual(core.get_cycle(self.root,self.cycle['id'])['status'],'applied')
  self.assertEqual(self.notify,[])
  self.assertEqual(self.tick()['phase'],'terminal_delivery_recovered')
  self.assertEqual(len(self.notify),1)
  self.assertEqual(self.tick()['phase'],'no_evidence')
  self.assertEqual(len(self.notify),1)
 def test_budget_and_final_delivery_have_distinct_durable_outbox_keys(self):
  import notifications
  with patch.object(notifications,'DB',self.root/'delivery.sqlite'),patch.object(notifications,'send_qq',return_value={}),patch.object(notifications.shared_history,'record'):
   a=loop._notify(self.root,self.cycle,'额度已到限',notifications.deliver,'budget:original')
   b=loop._notify(self.root,self.cycle,'改进已通过',notifications.deliver,'applied')
   c=loop._notify(self.root,self.cycle,'改进已通过',notifications.deliver,'applied')
   self.assertEqual(a[0]['status'],'sent');self.assertEqual(b[0]['status'],'sent');self.assertTrue(c[0]['reused'])
 def test_restart_reconciles_accepted_submission_without_new_call(self):
  self.tick();cycle=core.get_cycle(self.root,self.cycle['id']);job=cycle['stages']['propose']['job_id']
  with closing(sqlite3.connect(self.root/'evolution/cycles.sqlite')) as db:db.execute('UPDATE stages SET job_id=NULL WHERE cycle_id=?',(cycle['id'],));db.commit()
  self.assertEqual(self.tick()['phase'],'reconciled');self.assertEqual(core.get_cycle(self.root,cycle['id'])['stages']['propose']['job_id'],job)
  self.assertEqual(len(self.store.jobs()),1);self.assertEqual(core.status(self.root)['budget']['used']['calls'],1)
 def test_unknown_usage_freezes_and_disable_prevents_calls(self):
  evolution.set_enabled(self.root,False,'switch-off');self.assertEqual(self.tick()['phase'],'disabled');self.assertEqual(self.store.jobs(),[])
  evolution.set_enabled(self.root,True,'switch-on')
  self.assertEqual(core.get_cycle(self.root,self.cycle['id'])['status'],'rejected')
  evidence=[{**self.cycle['evidence'][0],'text':'新的真实纠正','sha256':'new-sha'}]
  self.cycle=core.ensure_cycle(self.root,e.digest(evidence),e.digest(evidence),evidence)
  self.tick();self.complete('propose',missing_usage=True)
  self.assertEqual(self.tick()['phase'],'unknown');self.assertTrue(core.status(self.root)['budget']['frozen'])
  self.assertEqual(len(self.store.jobs()),1)
if __name__=='__main__':unittest.main()
