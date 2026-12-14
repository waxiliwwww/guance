"""Persistent/authenticated context updates, with only the harness substituted."""
import json,os,shutil,subprocess,sys,tempfile,threading,time,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
from agent_runtime.store import RuntimeStore
from agent_runtime.service import RuntimeService,ProviderRegistry
from agent_runtime.server import make_server,load_token
from agent_runtime.contracts import RunResult

class ContextTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.data=self.root/'data';self.store=RuntimeStore(self.data/'agent-runtime');self.seen=[];self.native_text=[]
  outer=self
  class Harness:
   capabilities={'append_context':True,'provider':'context'}
   def run(self,req,emit,cancel):
    outer.seen.append(req)
    if req.context_only:
     outer.native_text.append(req.prompt);return RunResult(req.native_session_id or 'native-context','','completed')
    return RunResult(req.native_session_id or 'native-context','|'.join(outer.native_text),'completed')
  class Receiver:
   capabilities={'provider':'other'}
   def run(self,req,emit,cancel):
    outer.seen.append(req);return RunResult('native-other',req.config.get('instructions',''),'completed')
  registry=ProviderRegistry();registry.register('context',Harness);registry.register('other',Receiver)
  self.service=RuntimeService(self.store,registry,context_loader=lambda:'current canonical properties')
  self.session=self.store.create_session('owner-default','context','test',str(self.root))
  self.token=load_token(self.data/'agent-runtime');self.server=make_server(self.service,self.token,0)
  self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.service.start()
  self.url='http://127.0.0.1:'+str(self.server.server_port)
 def tearDown(self):
  self.service.close();self.server.shutdown();self.server.server_close();self.thread.join(2);self.temp.cleanup()
 def post(self,body):
  with urlopen(Request(self.url+'/chat',data=json.dumps(body).encode(),headers={'Authorization':'Bearer '+self.token,'Content-Type':'application/json'})) as r:return json.load(r)['job']
 def wait(self,job):
  for _ in range(300):
   current=self.store.job(job['id'])
   if current['status'] not in ('queued','running'):return current
   time.sleep(.01)
  self.fail('existing job did not finish')
 def test_context_is_once_no_reply_exported_and_handed_to_another_harness(self):
  body={'key':'owner-default','prompt':'real source: gentle but direct','context_only':True,'idempotency_key':'user-style-v1'}
  job=self.wait(self.post(body));self.assertEqual(job['status'],'completed',job.get('error'));self.assertEqual(job['final_text'],'');self.assertTrue(job['context_only'])
  self.assertEqual(self.post(body)['id'],job['id']);self.assertEqual(len(self.seen),1)
  with self.assertRaises(HTTPError) as changed:self.post({**body,'context_only':False})
  self.assertEqual(changed.exception.code,400)
  entries=self.store.transcript(self.session['id'])['entries'];self.assertEqual([x['kind'] for x in entries],['context','context_result'])
  self.assertEqual(entries[0]['prompt'],body['prompt']);self.assertEqual(entries[1]['status'],'completed')
  normal=self.wait(self.post({'key':'owner-default','prompt':'continue'}));self.assertIn('gentle but direct',normal['final_text']);self.assertFalse(self.seen[-1].context_only)
  switched=self.wait(self.post({'key':'owner-default','prompt':'continue elsewhere','provider':'other'}))
  self.assertEqual(switched['session_id'],job['session_id']);self.assertIn('gentle but direct',switched['final_text']);self.assertIn('context_only',switched['final_text'])
  refused=self.wait(self.post({**body,'idempotency_key':'unsupported'}));self.assertEqual(refused['status'],'failed');self.assertIn('does not support',refused['error']);self.assertEqual(len(self.seen),3)
  reopened=RuntimeStore(self.data/'agent-runtime');self.assertTrue(reopened.job(job['id'])['context_only'])
 def test_standalone_client_uses_same_instance_and_no_model_ack(self):
  client=self.root/'standalone';client.mkdir();source=Path(__file__).resolve().parents[1]/'assistant'
  for name in ('personal_agent.py','instance.py'):shutil.copy2(source/name,client/name)
  locator=self.root/'instance.json';locator.write_text(json.dumps({'schema_version':1,'instance_id':'test','data_root':str(self.data.resolve()),'runtime_url':self.url}),encoding='utf8')
  feedback=self.root/'feedback.txt';feedback.write_text('真实补充：说话自然些。',encoding='utf8')
  args=[sys.executable,'-X','utf8',str(client/'personal_agent.py'),'--context-file',str(feedback),'--source','本人配置会话','--request-id','style-v2']
  env={**os.environ,'PERSONAL_AGENT_INSTANCE':str(locator)}
  first=subprocess.run(args,cwd=client,env=env,capture_output=True,text=True,encoding='utf8',timeout=10);self.assertEqual(first.returncode,0,first.stderr)
  result=json.loads(first.stdout);self.assertTrue(result['accepted'],result);self.assertNotIn('reply',result);self.assertEqual(result['session_id'],self.session['id'])
  second=subprocess.run(args,cwd=self.root,env=env,capture_output=True,text=True,encoding='utf8',timeout=10);self.assertEqual(second.returncode,0,second.stderr)
  self.assertEqual(json.loads(second.stdout)['job_id'],result['job_id']);self.assertEqual(len(self.seen),1)
  self.assertIn('本人配置会话',self.native_text[0]);self.assertIn('说话自然些',self.native_text[0])
  missing=subprocess.run(args+['--key','nonexistent'],cwd=client,env=env,capture_output=True,text=True,encoding='utf8',timeout=10)
  self.assertNotEqual(missing.returncode,0);self.assertEqual(len(self.store.sessions()),1)
  self.assertNotIn('etfmonitor',sys.modules)
 def test_old_database_migrates_without_reclassifying_normal_messages(self):
  self.service.drain(True)
  normal=self.store.submit(self.session['id'],'normal','normal-v1');claimed=self.store.claim()
  self.store.finish(claimed['id'],'completed','normal answer',native_session_id='native-context')
  with self.store.connect() as db:db.execute('ALTER TABLE jobs DROP COLUMN context_only')
  migrated=RuntimeStore(self.data/'agent-runtime');self.assertFalse(migrated.job(normal['id'])['context_only']);self.assertEqual(migrated.history(self.session['id'])[0]['output'],'normal answer')
  empty=migrated.submit(self.session['id'],'normal request without final','empty-v1');migrated.claim()
  self.assertEqual(migrated.finish(empty['id'],'completed','')['status'],'failed')
 def test_context_requires_exact_type_id_and_text_only(self):
  for options in ({'context_only':1},{'context_only':'false'},{'context_only':True},{'context_only':True,'idempotency_key':'x','output_schema':'file'}):
   with self.subTest(options=options),self.assertRaises(ValueError):self.store.submit(self.session['id'],'correction',**options)
  self.assertEqual(self.store.jobs(self.session['id']),[])

if __name__=='__main__':unittest.main()
