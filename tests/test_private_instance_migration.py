from contextlib import closing
import json,sqlite3,sys,tempfile,unittest,zipfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
from private_instance_migration import export_instance,import_instance
from agent_runtime.store import RuntimeStore

class MigrationTests(unittest.TestCase):
 def fixture(self,base):
  repo=base/'old';root=repo/'data/assistant';(root/'workspace').mkdir(parents=True)
  for name in ('PROFILE.md','ASSISTANT_PROFILE.md','DEFAULTS.md'):(root/'workspace'/name).write_text(name+' private',encoding='utf8')
  (root/'agent-runtime').mkdir();(root/'agent-runtime/token').write_text('never-export-token')
  (root/'state').mkdir();(root/'state/login.json').write_text('never-export-binding')
  store=RuntimeStore(root/'agent-runtime');s=store.create_session('owner-default','codex','test-model',str(root/'workspace'),{'tool_servers':{'test':{'command':str(repo/'python'),'args':[str(repo/'assistant/test.py')]}}})
  job=store.submit(s['id'],'remember my strategy','one');store.claim();store.finish(job['id'],'completed','a verified public answer',native_session_id='old-native')
  ledger=repo/'data/research-ledger';ledger.mkdir();db=sqlite3.connect(ledger/'sample_usage.sqlite');db.execute('CREATE TABLE evidence (content TEXT)');db.execute("INSERT INTO evidence VALUES ('keep failed tests too')");db.commit();db.close()
  return repo,root,s
 def test_roundtrip_keeps_history_and_moves_runtime_paths_without_account_files(self):
  with tempfile.TemporaryDirectory() as t:
   b=Path(t);old,root,session=self.fixture(b);archive=b/'private.zip'
   exported=export_instance(root,old,archive)
   with zipfile.ZipFile(archive) as z:
    self.assertFalse(any('token' in x or '/state/' in x for x in z.namelist()))
   new=b/'clone';locator=b/'new-instance.json';value=import_instance(archive,new,locator)
   store=RuntimeStore(new/'data/assistant/agent-runtime');s=store.session(session['id'])
   self.assertEqual(s['cwd'],str(new/'data/assistant/workspace'));self.assertIsNone(s['native_session_id'])
   self.assertIn(str(new),s['config']['tool_servers']['test']['command'])
   self.assertEqual(store.history(session['id'])[0]['output'],'a verified public answer')
   bridge=store.handover(session['id'],'codex','next-job');self.assertIn('a verified public answer',bridge);self.assertIn('remember my strategy',bridge)
   self.assertEqual((new/'data/assistant/workspace/PROFILE.md').read_text(),'PROFILE.md private')
   with closing(sqlite3.connect(new/'data/research-ledger/sample_usage.sqlite')) as db:self.assertEqual(db.execute('SELECT content FROM evidence').fetchone()[0],'keep failed tests too')
   self.assertEqual(json.loads(locator.read_text())['data_root'],value['data_root'])
   with self.assertRaises(ValueError):import_instance(archive,new,locator)
   with self.assertRaises(ValueError):export_instance(root,old,archive)
 def test_active_export_refused_and_missing_or_tampered_files_rejected(self):
  with tempfile.TemporaryDirectory() as t:
   b=Path(t);repo,root,s=self.fixture(b);store=RuntimeStore(root/'agent-runtime');j=store.submit(s['id'],'waiting task','two')
   with self.assertRaisesRegex(ValueError,'Drain/stop'):export_instance(root,repo,b/'busy.zip')
   store.cancel(j['id']);archive=b/'safe.zip';export_instance(root,repo,archive)
   with zipfile.ZipFile(archive) as z:payload={i.filename:z.read(i) for i in z.infolist()}
   for mode in ('traversal','tamper','duplicate'):
    bad=b/(mode+'.zip')
    with zipfile.ZipFile(bad,'w') as z:
     for n,raw in payload.items():z.writestr(n,raw+b'bad' if mode=='tamper' and n.endswith('PROFILE.md') else raw)
     if mode=='traversal':z.writestr('../escape','bad')
     if mode=='duplicate':z.writestr('assistant/workspace/PROFILE.md','bad')
    with self.assertRaises(ValueError):import_instance(bad,b/mode,b/(mode+'-locator.json'))
    self.assertFalse((b/mode/'data/assistant').exists())
if __name__=='__main__':unittest.main()
