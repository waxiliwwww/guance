import sys,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
from agent_runtime.store import RuntimeStore
from agent_runtime.goal_budget import prepare,deliver_pending,grant

class GoalBudgetTests(unittest.TestCase):
 def test_restart_and_new_request_do_not_replenish_goal(self):
  with tempfile.TemporaryDirectory() as t:
   store=RuntimeStore(t);s=store.create_session('owner','codex','model',t)
   j=store.submit(s['id'],'/goal work','one')
   store.claim()
   store.append_event(j['id'],{'type':'goal','goal':{'createdAt':123,'status':'active'}})
   store.finish(j['id'],'yielded','limit',usage={'run':{'turns':3,'elapsed_seconds':90,'usage_units':500}})
   store=RuntimeStore(t);j=store.submit(s['id'],'/goal continue','two');j['prompt']='/goal continue'
   value=prepare(store,s,j,{'continue_goals':True})
   self.assertEqual(value['used']['turns'],3);self.assertEqual(value['remaining']['max_turns'],0)
   value=prepare(store,s,j,{'continue_goals':True,'goal_run_limits':{'max_turns':99}})
   self.assertEqual(value['limits']['max_turns'],3)
   self.assertEqual(prepare(store,s,j,{'continue_goals':False})['remaining']['max_turns'],0)
 def test_exhausted_goal_does_not_block_or_continue_ordinary_chat(self):
  with tempfile.TemporaryDirectory() as t:
   store=RuntimeStore(t);s=store.create_session('owner','codex','model',t)
   old=store.submit(s['id'],'/goal research','old');store.claim()
   store.append_event(old['id'],{'type':'goal','goal':{'createdAt':123,'status':'active'}})
   store.finish(old['id'],'yielded','limit',usage={'run':{'turns':3,'elapsed_seconds':90,'usage_units':500}})
   j=store.submit(s['id'],'当前回复渠道：qq。\n用户消息：\n今天累了','chat');j['prompt']='当前回复渠道：qq。\n用户消息：\n今天累了'
   config={'continue_goals':True,'instructions':'keep personal voice'}
   self.assertIsNone(prepare(store,s,j,config));self.assertFalse(config['continue_goals']);self.assertIn('keep personal voice',config['instructions'])
   config={'continue_goals':True};j['prompt']='当前回复渠道：qq。\n用户消息：\n/goal 继续研究'
   self.assertEqual(prepare(store,s,j,config)['remaining']['max_turns'],0)
 def test_unrelated_failed_job_and_other_goal_do_not_poison_budget(self):
  with tempfile.TemporaryDirectory() as t:
   store=RuntimeStore(t);s=store.create_session('owner','codex','model',t)
   first=store.submit(s['id'],'/goal first','first');store.claim()
   store.append_event(first['id'],{'type':'goal','goal':{'createdAt':123,'status':'complete'}})
   store.finish(first['id'],'completed','done',usage={'run':{'turns':10,'elapsed_seconds':50,'usage_units':600}})
   unrelated=store.submit(s['id'],'ordinary failed chat','chat');store.claim();store.finish(unrelated['id'],'failed',error='transport')
   second=store.submit(s['id'],'/goal second','second');store.claim()
   store.append_event(second['id'],{'type':'goal','goal':{'createdAt':456,'status':'active'}})
   store.finish(second['id'],'yielded','stage',usage={'run':{'turns':1,'elapsed_seconds':10,'usage_units':30}})
   j=store.submit(s['id'],'/goal continue','next');j['prompt']='/goal continue';config={'continue_goals':True}
   self.assertIsNone(prepare(store,s,j,config));self.assertEqual(config['goal_run_limits']['max_turns'],2)
 def test_grant_is_atomic_idempotent_and_preserves_consumed_usage(self):
  with tempfile.TemporaryDirectory() as t:
   store=RuntimeStore(t);s=store.create_session('owner','codex','model',t)
   old=store.submit(s['id'],'/goal research','old');store.claim()
   store.append_event(old['id'],{'type':'goal','goal':{'createdAt':123,'status':'active'}})
   store.finish(old['id'],'yielded','limit',usage={'run':{'turns':4,'elapsed_seconds':700,'usage_units':110000}})
   j=store.submit(s['id'],'/goal continue','next');j['prompt']='/goal continue'
   self.assertIsNotNone(prepare(store,s,j,{'continue_goals':True}))
   delta={'max_turns':3,'max_seconds':600,'max_usage_units':100000}
   actual=grant(store,s['id'],'owner-grant',delta,'Owner explicitly approved one batch')
   self.assertEqual(actual['limits']['max_turns'],7)
   self.assertTrue(grant(RuntimeStore(t),s['id'],'owner-grant',delta,'Owner explicitly approved one batch')['reused'])
   with self.assertRaises(ValueError):grant(store,s['id'],'owner-grant',{**delta,'max_turns':4},'Owner explicitly approved one batch')
   config={'continue_goals':True};self.assertIsNone(prepare(store,s,j,config));self.assertEqual(config['goal_run_limits']['max_turns'],3)
   with store.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM goal_allowance_grants').fetchone()[0],1)
 def test_terminal_delivery_receipt_survives_restart(self):
  with tempfile.TemporaryDirectory() as t:
   store=RuntimeStore(t);s=store.create_session('owner','codex','model',t)
   j=store.submit(s['id'],'work','one',{'result_channels':['qq','weixin']});store.claim();store.finish(j['id'],'yielded','额度到了')
   with patch('notifications.deliver',return_value=[{'channel':'qq','status':'send_unknown'}]) as send:
    deliver_pending(store);deliver_pending(RuntimeStore(t))
    self.assertEqual(send.call_count,1);self.assertEqual(send.call_args.args[1],'额度到了')
if __name__=='__main__':unittest.main()
