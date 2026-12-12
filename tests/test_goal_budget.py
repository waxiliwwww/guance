import sys,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
from agent_runtime.store import RuntimeStore
from agent_runtime.goal_budget import prepare,deliver_pending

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
 def test_terminal_delivery_receipt_survives_restart(self):
  with tempfile.TemporaryDirectory() as t:
   store=RuntimeStore(t);s=store.create_session('owner','codex','model',t)
   j=store.submit(s['id'],'work','one',{'result_channels':['qq','weixin']});store.claim();store.finish(j['id'],'yielded','额度到了')
   with patch('notifications.deliver',return_value=[{'channel':'qq','status':'send_unknown'}]) as send:
    deliver_pending(store);deliver_pending(RuntimeStore(t))
    self.assertEqual(send.call_count,1);self.assertEqual(send.call_args.args[1],'额度到了')
if __name__=='__main__':unittest.main()
