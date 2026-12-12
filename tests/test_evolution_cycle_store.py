import hashlib,json,sys,tempfile,unittest,types
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
import evolution_cycle_store as store

class CycleStoreTests(unittest.TestCase):
 def cycle(self,root,name='cycle'):
  digest=hashlib.sha256(name.encode()).hexdigest()
  return store.ensure_cycle(root,name,digest,[{'source':'owner','source_id':'1','text':'Your answer lost the result','reply':'old answer','sha256':digest}])
 def finish(self,root,identity,stage,result=None,status='completed',seconds=1,units=10):
  reservation=store.reserve_stage(root,identity,stage,identity+':'+stage)
  self.assertFalse(reservation['reused']);self.assertEqual(reservation['status'],'reserved')
  store.bind_job(root,identity,stage,'job:'+identity+':'+stage)
  return store.finish_stage(root,identity,stage,status,seconds,units,result)
 def test_persistent_dedupe_order_reservation_and_complete_budget(self):
  with tempfile.TemporaryDirectory() as root:
   first=self.cycle(root);self.assertTrue(self.cycle(root)['reused'])
   self.assertEqual(store.ensure_cycle(root,'different-id',first['source_digest'],first['evidence'])['id'],'cycle')
   with self.assertRaises(ValueError):store.ensure_cycle(root,'cycle','a'*64,first['evidence'])
   self.assertEqual(store.reserve_stage(root,'cycle','judge','bad-order')['reason'],'prerequisite_incomplete')
   for stage in store.STAGES:self.finish(root,'cycle',stage)
   state=store.status(Path(root));self.assertEqual(state['budget']['used'],{'calls':4,'seconds':4,'usage_units':40})
   replay=store.reserve_stage(root,'cycle','propose','cycle:propose');self.assertTrue(replay['reused']);self.assertEqual(replay['job_id'],'job:cycle:propose')
   self.cycle(root,'next');self.assertEqual(store.reserve_stage(root,'next','propose','next:propose')['reason'],'budget_exhausted')
 def test_failure_counts_unknown_freezes_restart_never_resubmits(self):
  with tempfile.TemporaryDirectory() as root:
   self.cycle(root);self.finish(root,'cycle','propose',status='failed',seconds=7,units=13)
   self.assertEqual(store.status(root)['budget']['used']['calls'],1)
   self.cycle(root,'next');reserved=store.reserve_stage(root,'next','propose','next:propose');self.assertFalse(reserved['reused'])
   recovered=store.recover(root);self.assertEqual(recovered['unknown_stages'],[{'cycle_id':'next','stage':'propose'}]);self.assertTrue(recovered['budget']['frozen'])
   self.assertTrue(store.reserve_stage(root,'next','propose','next:propose')['reused'])
   self.assertEqual(store.recover(root)['unknown_stages'],[])
   self.cycle(root,'third');self.assertEqual(store.reserve_stage(root,'third','propose','third:propose')['reason'],'unknown_usage_or_delivery')
   with self.assertRaises(ValueError):store.grant(root,'grant',{'calls':4,'seconds':600,'usage_units':100000},'owner approved')
 def test_grants_are_explicit_idempotent_and_do_not_reset_used(self):
  with tempfile.TemporaryDirectory() as root:
   self.cycle(root);self.finish(root,'cycle','propose',status='failed',seconds=7,units=13)
   delta={'calls':4,'seconds':600,'usage_units':100000}
   result=store.grant(root,'owner:1',delta,'Owner explicitly approved one new cycle')
   self.assertEqual(result['used']['calls'],1);self.assertEqual(result['limits']['calls'],8)
   self.assertTrue(store.grant(root,'owner:1',delta,'Owner explicitly approved one new cycle')['reused'])
   with self.assertRaises(ValueError):store.grant(root,'owner:1',{**delta,'calls':5},'Owner explicitly approved one new cycle')
   with self.assertRaises(ValueError):store.grant(root,'owner:2',delta,'')
 def test_cancel_pending_vetoes_submission_and_activation_without_losing_usage(self):
  with tempfile.TemporaryDirectory() as root:
   self.cycle(root);self.finish(root,'cycle','propose')
   reservation=store.reserve_stage(root,'cycle','baseline','cycle:baseline');store.bind_job(root,'cycle','baseline','actual-baseline-job')
   cancelled=store.request_cancel_pending(root,'owner:rollback');self.assertEqual(cancelled['cycles'],['cycle'])
   self.assertTrue(store.get_cycle(root,'cycle')['cancel_requested'])
   self.assertEqual(store.reserve_stage(root,'cycle','baseline','cycle:baseline')['reason'],'cancel_requested')
   store.finish_stage(root,'cycle','baseline','failed',9,17,{'cancelled_by_owner':True})
   self.assertEqual(store.status(root)['budget']['used'],{'calls':2,'seconds':10,'usage_units':27})
   self.assertTrue(store.request_cancel_pending(root,'owner:rollback')['reused'])
   self.assertEqual(store.reject(root,'cycle','Owner cancelled')['status'],'rejected')
   with self.assertRaisesRegex(ValueError,'cancelled'):store.activate(root,'cycle',{'scope':'dialogue','instruction':'short answer','reason':'feedback'},{'approved':True})
   self.cycle(root,'later');self.assertFalse(store.get_cycle(root,'later')['cancel_requested'])
   self.assertEqual(store.reserve_stage(root,'later','propose','later:propose')['status'],'reserved')
 def test_overlay_requires_retained_judge_proof_and_versions_rollback(self):
  # The semantic evaluator is independently tested by its module; this fixture
  # exercises the storage boundary and immutable activation/rollback transactions.
  fake=types.ModuleType('evolution_evaluation');fake.validate_activation=lambda c,r,v:v.get('proof')=='evaluated' and r.get('instruction')=='Finish the task and return the result'
  with tempfile.TemporaryDirectory() as root,patch.dict(sys.modules,{'evolution_evaluation':fake}):
   self.cycle(root);rules={'scope':'task_method','instruction':'Finish the task and return the result','reason':'owner feedback'};proof={'proof':'evaluated'}
   with self.assertRaises(ValueError):store.activate(root,'cycle',rules,proof)
   for stage in store.STAGES:self.finish(root,'cycle',stage,{'validation':proof} if stage=='judge' else {})
   with self.assertRaises(ValueError):store.activate(root,'cycle',rules,{'approved':True})
   applied=store.activate(root,'cycle',rules,proof);self.assertFalse(applied['reused']);self.assertIn(rules['instruction'],store.context(root))
   self.assertTrue(store.activate(root,'cycle',rules,proof)['reused'])
   reverted=store.rollback(root,'owner:undo-1');self.assertTrue(reverted['rolled_back']);self.assertEqual(store.context(root),'')
   self.assertTrue(store.rollback(root,'owner:undo-1')['reused']);self.assertEqual(store.status(root)['budget']['used']['calls'],4)
   self.assertTrue(store.activate(root,'cycle',rules,proof)['reused']);self.assertEqual(store.context(root),'')
if __name__=='__main__':unittest.main()
