import sys,json,sqlite3,tempfile,unittest,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
from agent_runtime.store import RuntimeStore
import evolution_observations as obs

class ObservationTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.store=RuntimeStore(self.root/'agent-runtime')
  self.session=self.store.create_session('owner','test','test',str(self.root))
 def tearDown(self):self.tmp.cleanup()
 def finish(self,status='failed'):
  job=self.store.submit(self.session['id'],'private prompt','request-'+str(__import__('uuid').uuid4()))
  self.store.claim();self.store.append_event(job['id'],{'type':'progress','analysis':'PRIVATE_REASONING'})
  self.store.finish(job['id'],status,'public output','known error',{'run':{'turns':2,'usage_units':8},'raw':'PRIVATE_REASONING'})
  return job
 def test_first_tail_then_restart_incremental_bound_and_public_only(self):
  old=self.finish();first=obs.collector(self.root);self.assertEqual(first['state'],'initialized_at_tail');self.assertEqual(obs.read_recent(self.root),[])
  for i in range(52):self.finish('yielded' if i%2 else 'interrupted')
  self.finish('completed')
  one=obs.collector(self.root);self.assertEqual(one['scanned'],50);self.assertEqual(one['collected'],50)
  two=obs.collector(self.root);self.assertEqual(two['collected'],2)
  self.assertEqual(obs.collector(self.root)['collected'],0)
  rows=obs.read_recent(self.root,50);self.assertNotIn(old['id'],[r['job_id'] for r in rows]);self.assertNotIn('PRIVATE_REASONING',json.dumps(rows));self.assertTrue(all(x['verification_status']=='not_inferred' for x in rows))
 def test_explicit_evidence_and_candidate_are_deduped_not_promoted(self):
  job=self.finish('completed');p=self.root/'receipt.json';p.write_text('{"passed":true}')
  sha=hashlib.sha256(p.read_bytes()).hexdigest();self.assertFalse(obs.import_evidence(self.root,p,sha)['reused']);self.assertTrue(obs.import_evidence(self.root,p,sha)['reused'])
  with self.assertRaises(ValueError):obs.import_evidence(self.root,p,'wrong')
  item=obs.record_lesson(self.root,self.session['id'],job['id'],'Self-reported success needs external evidence',p)
  self.assertEqual(item['state'],'candidate');self.assertEqual(item['verification_status'],'not_inferred');self.assertTrue(obs.record_lesson(self.root,self.session['id'],job['id'],'Self-reported success needs external evidence',p)['reused'])
  state=obs.read_state(self.root)
  self.assertEqual(state['lessons'][0]['id'],item['id']);self.assertEqual(state['lessons'][0]['public_result'],'public output')
  self.assertEqual(state['evidence'][0]['sha256'],sha);self.assertEqual(state['promotion'],'none')
  for session in ('','wrong'):
   with self.assertRaises(ValueError):obs.record_lesson(self.root,session,job['id'],'x')
  pending=self.store.submit(self.session['id'],'pending','pending')
  with self.assertRaises(ValueError):obs.record_lesson(self.root,self.session['id'],pending['id'],'x')
  p.write_text('changed')
  with self.assertRaises(ValueError):obs.record_lesson(self.root,self.session['id'],job['id'],'Self-reported success needs external evidence',p)
if __name__=='__main__':unittest.main()
