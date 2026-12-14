"""Real SQLite/HTTP contract tests with replaceable, controlled harnesses."""
import json,sys,tempfile,threading,time,unittest
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.error import HTTPError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'assistant'))
from agent_runtime.store import RuntimeStore
from agent_runtime.service import RuntimeService,ProviderRegistry
from agent_runtime.server import make_server,load_token
from agent_runtime.contracts import RunResult

class FakeHarness:
    capabilities={'provider':'fake','resume':True,'interrupt':True}
    def __init__(self,seen=None,gate=None):self.seen=seen if seen is not None else [];self.gate=gate
    def run(self,request,on_event,cancel_event):
        self.seen.append(request)
        native=request.native_session_id or 'fake-native-'+Path(request.cwd).name
        on_event(dict(type='session',native_session_id=native))
        on_event(dict(type='progress',text='正在执行'))
        if self.gate:
            while not self.gate.wait(.01):
                if cancel_event.is_set():return RunResult(native,'','cancelled','cancelled')
        if request.prompt=='fail':return RunResult(native,'','failed','controlled failure')
        return RunResult(native,'答复：'+request.prompt,'completed',usage={'tokens':1})

class SecondHarness:
    capabilities={'provider':'second','resume':False,'interrupt':True}
    def run(self,request,on_event,cancel_event):
        if request.native_session_id:raise AssertionError('另一provider的native id泄漏')
        return RunResult('second-native','第二provider回复','completed')

class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.store=RuntimeStore(self.root/'runtime')
        self.registry=ProviderRegistry();self.seen=[];self.registry.register('fake',lambda:FakeHarness(self.seen))
        self.registry.register('second',SecondHarness);self.service=RuntimeService(self.store,self.registry,2)
    def tearDown(self):self.service.close();self.tmp.cleanup()
    def session(self,key='default',provider='fake'):return self.service.create_session(dict(key=key,provider=provider,model='model',cwd=str(self.root)))
    def wait(self,identity,status='completed'):
        for _ in range(300):
            job=self.store.job(identity)
            if job['status']==status:return job
            if job['status'] in ('failed','cancelled','interrupted') and job['status']!=status:self.fail(str(job))
            time.sleep(.01)
        self.fail('任务未达到'+status+': '+str(self.store.job(identity)))
    def test_session_context_replaces_stale_client_properties_without_resetting_tools(self):
        self.service.session_context_loader=lambda session:'current '+session['key']+' property index'
        session=self.session();self.service.start()
        job=self.service.submit(dict(session_id=session['id'],prompt='hello',config={'instructions':'stale private snapshot','tool_servers':{'tool':{'command':'existing'}}}))
        self.wait(job['id'])
        received=self.seen[0].config
        self.assertIn('current default property index',received['instructions'])
        self.assertNotIn('stale private snapshot',received['instructions'])
        self.assertEqual(received['tool_servers'],{'tool':{'command':'existing'}})

    def test_evaluation_lane_keeps_frozen_context_and_no_owner_tools(self):
        self.service.context_loader=lambda:'LIVE OWNER CONTEXT'
        self.service.config_transform=lambda session,config:{**config,'tool_servers':{'unsafe':{'command':'unused'}}}
        session=self.session('evolution-isolation-baseline');self.service.start()
        job=self.service.submit(dict(session_id=session['id'],prompt='evaluate',config={'evolution_evaluation':True,'instructions':'FROZEN EVIDENCE','goal_run_limits':{'max_turns':1,'max_seconds':30,'max_usage_units':1000}}))
        self.wait(job['id']);received=self.seen[0].config
        self.assertEqual(received['instructions'],'FROZEN EVIDENCE');self.assertEqual(received['tool_servers'],{})
        self.assertEqual(received['skills'],[]);self.assertFalse(received['continue_goals']);self.assertTrue(received['archive_on_completion'])
        self.assertFalse(received['provider_options']['features.shell_tool'])
        self.assertNotIn('evolution_evaluation',received)

    def test_evaluation_deadline_interrupts_a_single_long_turn(self):
        gate=threading.Event()
        self.registry.register('budget-fixture',lambda:FakeHarness(self.seen,gate))
        session=self.session('evolution-deadline',provider='budget-fixture');self.service.start()
        job=self.service.submit(dict(session_id=session['id'],prompt='wait',config={'evolution_evaluation':True,'instructions':'frozen','goal_run_limits':{'max_turns':1,'max_seconds':1,'max_usage_units':1000}}))
        result=self.wait(job['id'],'cancelled')
        self.assertEqual(result['status'],'cancelled');self.assertFalse(gate.is_set())

    def test_slow_delivery_does_not_block_single_worker_conversation(self):
        from unittest.mock import patch
        entered=threading.Event();release=threading.Event()
        def stalled(store):entered.set();release.wait(4)
        self.service.max_workers=1;session=self.session()
        with patch('agent_runtime.goal_budget.deliver_pending',side_effect=stalled):
            try:
                self.service.start();self.assertTrue(entered.wait(1))
                job=self.service.submit(dict(session_id=session['id'],prompt='hello while delivery stalled'))
                self.assertEqual(self.wait(job['id'])['status'],'completed')
                self.assertFalse(release.is_set())
            finally:release.set();self.service.close()

    def test_registry_replace_resume_and_idempotent_submit(self):
        session=self.session();self.service.start()
        one=self.service.submit(dict(session_id=session['id'],prompt='first',idempotency_key='wx:1'))
        self.assertEqual(self.service.submit(dict(session_id=session['id'],prompt='first',idempotency_key='wx:1'))['id'],one['id'])
        with self.assertRaises(ValueError):self.service.submit(dict(session_id=session['id'],prompt='first',idempotency_key='wx:1',config={'new_tools':True}))
        with self.assertRaises(ValueError):self.service.submit(dict(session_id=session['id'],prompt='first',idempotency_key='wx:1',output_schema='new-schema.json'))
        self.assertEqual(self.wait(one['id'])['final_text'],'答复：first')
        two=self.service.submit(dict(session_id=session['id'],prompt='second'));self.wait(two['id'])
        self.assertIsNone(self.seen[0].native_session_id);self.assertEqual(self.seen[1].native_session_id,self.store.session(session['id'])['native_session_id'])
        self.assertEqual([r.prompt for r in self.seen],['first','second']) # no conversation replay
        alternate=self.session('alternate','second');job=self.service.submit(dict(session_id=alternate['id'],prompt='hello'))
        self.assertEqual(self.wait(job['id'])['final_text'],'第二provider回复')
        self.assertEqual(self.store.session(alternate['id'])['provider'],'second')
    def test_same_session_serial_and_cross_session_parallel(self):
        gate=threading.Event();self.registry.factories['fake']=lambda:FakeHarness(self.seen,gate)
        a=self.session('a');b=self.session('b');self.service.start()
        first=self.service.submit(dict(session_id=a['id'],prompt='one'));second=self.service.submit(dict(session_id=a['id'],prompt='two'));third=self.service.submit(dict(session_id=b['id'],prompt='three'))
        self.wait(first['id'],'running');self.wait(third['id'],'running')
        self.assertEqual(self.store.job(second['id'])['status'],'queued')
        self.assertEqual(len(self.service.status()['active_job_ids']),2)
        for _ in range(200):
            if any(e['type']=='progress' for e in self.store.events(first['id'])):break
            time.sleep(.01)
        self.assertTrue(any(e['type']=='progress' for e in self.store.events(first['id'])))
        self.assertIsNotNone(self.store.session(a['id'])['native_session_id'])
        gate.set();self.wait(second['id']);self.wait(third['id'])
    def test_maintenance_drain_preserves_active_work_and_queues_new_inputs(self):
        gate=threading.Event();self.registry.factories['fake']=lambda:FakeHarness(self.seen,gate)
        session=self.session();self.service.start()
        first=self.service.submit(dict(session_id=session['id'],prompt='first'))
        self.wait(first['id'],'running');self.service.drain()
        second=self.service.submit(dict(session_id=session['id'],prompt='second'))
        gate.set();self.wait(first['id']);time.sleep(.1)
        self.assertEqual(self.store.job(second['id'])['status'],'queued')
        self.assertFalse(self.store.job(first['id'])['cancel_requested'])
        self.service.drain(False);self.wait(second['id'])
        self.assertEqual(len(self.seen),2)

    def test_cancel_queue_and_live_without_claiming_success(self):
        gate=threading.Event();self.registry.factories['fake']=lambda:FakeHarness(self.seen,gate)
        s=self.session();self.service.start();a=self.service.submit(dict(session_id=s['id'],prompt='long'));b=self.service.submit(dict(session_id=s['id'],prompt='queued'))
        self.wait(a['id'],'running');self.service.cancel(b['id']);self.service.cancel(a['id'])
        self.wait(a['id'],'cancelled');self.assertEqual(self.store.job(b['id'])['status'],'cancelled')
        self.assertEqual(self.store.job(a['id'])['final_text'],'')
    def test_restart_marks_interrupted_retains_native_and_does_not_replay(self):
        s=self.session();job=self.service.submit(dict(session_id=s['id'],prompt='may have side effects'))
        claimed=self.store.claim();self.store.append_event(job['id'],dict(type='session',native_session_id='original-native'))
        self.assertEqual(self.store.recover_interrupted(),1)
        self.assertEqual(self.store.job(job['id'])['status'],'interrupted');self.assertIsNone(self.store.claim())
        self.assertEqual(self.store.session(s['id'])['native_session_id'],'original-native')
        self.service.start();follow=self.service.submit(dict(session_id=s['id'],prompt='check previous outcome'))
        self.wait(follow['id']);self.assertEqual([x.prompt for x in self.seen],['check previous outcome'])
        self.assertEqual(self.seen[0].native_session_id,'original-native')
    def test_empty_output_or_failed_result_is_not_completed(self):
        s=self.session();self.service.start();j=self.service.submit(dict(session_id=s['id'],prompt='fail'))
        self.assertEqual(self.wait(j['id'],'failed')['error'],'controlled failure')
        queued=self.service.submit(dict(session_id=s['id'],prompt='complete'));self.wait(queued['id'])
        isolated=RuntimeStore(self.root/'empty-case');empty_session=isolated.create_session('empty','fake','model',str(self.root))
        raw=isolated.submit(empty_session['id'],'empty');isolated.claim();isolated.finish(raw['id'],'completed','')
        self.assertEqual(isolated.job(raw['id'])['status'],'failed')
    def test_session_config_explicit_update_without_native_migration(self):
        s=self.session();self.assertEqual(self.service.create_session(dict(key='default',provider='fake',model='model',cwd=str(self.root),config={'new_tool':True}))['id'],s['id'])
        with self.assertRaises(ValueError):self.session('default','second')
        self.store.update_session(s['id'],config={'tools':True},model='new-model')
        self.assertEqual(self.store.session(s['id'])['config'],{'tools':True})
        self.assertEqual(self.store.session(s['id'])['model'],'new-model')
    def test_authenticated_http_submit_event_and_result(self):
        secret=load_token(self.root/'runtime');server=make_server(self.service,secret,0);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();self.service.start()
        base='http://127.0.0.1:'+str(server.server_port)
        def req(path,data=None,auth=True):
            headers={'Authorization':'Bearer '+secret} if auth else {}
            if data is not None:headers['Content-Type']='application/json'
            request=Request(base+path,data=json.dumps(data).encode() if data is not None else None,headers=headers)
            with urlopen(request,timeout=5) as r:return json.load(r)
        try:
            self.assertTrue(req('/health',auth=False)['alive'])
            with self.assertRaises(HTTPError):req('/sessions',auth=False)
            s=req('/sessions',dict(key='http',provider='second',model='model',cwd=str(self.root)))['session']
            self.assertEqual(req('/sessions?key=http')['session']['id'],s['id'])
            j=req('/jobs',dict(session_id=s['id'],prompt='hi'))['job'];self.wait(j['id'])
            self.assertEqual(req('/jobs?id='+j['id'])['job']['final_text'],'第二provider回复')
            events=req('/events?job_id='+j['id']);self.assertGreater(events['cursor'],0)
            self.assertTrue(req('/status')['providers']['second'])
            self.assertNotIn('token',req('/status'))
        finally:server.shutdown();server.server_close();thread.join(2)

if __name__=='__main__':unittest.main()
