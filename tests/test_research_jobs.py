"""Real frozen engines, isolated data/ledger, shared HTTP/MCP job lifecycle."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime,timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from unittest.mock import patch
from etfmonitor.research_jobs import ResearchJobs,SUCCESS
from etfmonitor import research_workflow as workflow
from etfmonitor import research_single_adapter as single
from etfmonitor import research_snapshot
from etfmonitor.service import Monitor
from etfmonitor.server import make_server
from etfmonitor.storage import Store
from test_research import Silent
from test_research_single_adapter import raw_bars,write


def build_snapshot(root):
    root.mkdir(parents=True,exist_ok=True)
    files=single.install_runtime(root)
    bundled=Path(__file__).resolve().parents[1]/'datasets/research_v2/runtime'
    for name in ('engine.py','protocol.json'):
        target=root/'runtime'/name;shutil.copyfile(bundled/name,target)
        files['runtime/'+name]=workflow.sha(target)
    raw=raw_bars(660,begin=workflow.date(2023,1,2))
    for code in ('512690','511010'):
        name='data/'+code+'.json';write(root/name,dict(code=code,series=dict(raw=raw)))
        files[name]=workflow.sha(root/name)
    actions={c:dict(splits=[],dividends=[]) for c in ('512690','511010')}
    write(root/'actions.json',actions);files['actions.json']=workflow.sha(root/'actions.json')
    manifest=dict(version='isolated-test',synthetic=True,files=files,bond='511010',actions='actions.json',cutoff=raw[-1]['date'],
        assets={c:dict(type='ETF',file='data/'+c+'.json',verified_halts=[],
            exposure=dict(state='previously_exposed',start=raw[0]['date'],through=raw[-1]['date'])) for c in actions},
        profiles={name:['512690'] for name in ('holdings','representative','combined')})
    write(root/'manifest.json',manifest)
    return dict(mode='applicability',profile='holdings',strategies=['rsi14_rebound'],
        start='2024-01-01',end=raw[-1]['date'],capital_per_pair=100000)


def await_job(manager,job_id):
    until=time.monotonic()+90
    while time.monotonic()<until:
        value=manager.get(job_id)
        if value['status'] in SUCCESS|{'failed'}:return value
        time.sleep(.05)
    raise AssertionError('job did not complete: '+str(manager.get(job_id)))


def await_refresh(manager,refresh_id):
    until=time.monotonic()+30
    while time.monotonic()<until:
        value=manager.get_refresh(refresh_id)
        if value['status']!='running':
            manager.refresh_thread.join(5)
            return value
        time.sleep(.05)
    raise AssertionError('refresh did not complete')


def real_fixture_update(source,versions,*,dry_run=False):
    manifest=workflow.read(source/'manifest.json')
    old={c:workflow.read(source/a['file'])['series']['raw'] for c,a in manifest['assets'].items()}
    next_day=workflow.date.fromisoformat(manifest['cutoff'])+timedelta(days=1)
    while next_day.weekday()>4:next_day+=timedelta(days=1)
    def provider(code,**kwargs):return old[code][-2:]+[dict(old[code][-1],date=next_day.isoformat())]
    def actions(code,**kwargs):return dict(complete=True,source='synthetic://audited-no-actions',content='synthetic no event source',splits=[],dividends=[])
    return research_snapshot.update_snapshot(source,versions,now=datetime.combine(next_day,datetime.min.time(),research_snapshot.CN).replace(hour=17),
        provider=provider,action_provider=actions,dry_run=dry_run)


def interrupted_runner(manager,request):
    """Real core run, exposure reservation and first cell, then kill-safe pause.

    Use threads inside this disposable child so terminating it leaves no worker
    grandchildren. Numeric compute, cache writes and the kernel lock are real.
    """
    if manager.ledger is None:raise AssertionError('interruption tests require an isolated ledger')
    prepared=manager._prepare(request);plan=prepared['plan'];job=manager.directory/'jobs'/plan['id']
    script="""import concurrent.futures,json,sys,time
from pathlib import Path
from etfmonitor import research_workflow as w
root,store,request,ledger=Path(sys.argv[1]),Path(sys.argv[2]),json.loads(sys.argv[3]),sys.argv[4]
plan=w.make_plan(root,request,store);marker=store/'jobs'/plan['id']/'.interrupted-ready'
original=w.write
def checkpoint(path,value):
 original(path,value)
 if Path(path).parent.name=='cells' and not marker.exists():
  marker.write_text('first real cell persisted',encoding='utf-8')
  while True:time.sleep(.1)
w.write=checkpoint
w.concurrent.futures.ProcessPoolExecutor=concurrent.futures.ThreadPoolExecutor
w.run(root,plan,store,1,ledger)
"""
    app=Path(__file__).resolve().parents[1]
    process=subprocess.Popen([sys.executable,'-X','utf8','-B','-c',script,prepared['snapshot_root'],str(manager.directory),
        json.dumps(plan['request']),str(manager.ledger)],cwd=app,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
        text=True,encoding='utf-8',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    until=time.monotonic()+30
    while time.monotonic()<until:
        if (job/'.interrupted-ready').exists():return process,plan,job
        if process.poll() is not None:raise AssertionError(process.communicate())
        time.sleep(.05)
    process.terminate();process.wait(10)
    raise AssertionError('real child did not reach first-cell checkpoint')


class ResearchJobTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.request=build_snapshot(self.root/'snapshot')
        self.manager=ResearchJobs(self.root/'jobs',self.root/'snapshot',self.root/'global-ledger.sqlite')
    def tearDown(self):
        for thread in list(self.manager.threads.values()):thread.join(90)
        if self.manager.refresh_thread:self.manager.refresh_thread.join(30)
        self.tmp.cleanup()

    def test_plan_has_no_strategy_or_exposure_side_effect_and_all_29_registered(self):
        caps=self.manager.capabilities();self.assertTrue(caps['available'])
        self.assertEqual(len(caps['strategies']),29);self.assertEqual(len(caps['controls']),4)
        planned=self.manager.plan(self.request)
        self.assertEqual(planned['quality']['strategy_evaluations'],0)
        self.assertFalse((self.root/'global-ledger.sqlite').exists())
        self.assertFalse((self.root/'jobs').exists())
        self.assertEqual(planned['strategy_count'],1)
        self.assertNotIn('plan',planned)
        self.assertLess(len(json.dumps(planned)),2000)
        self.assertEqual(caps['defaults']['profile'],'representative')

    def test_submit_complete_export_idempotent_and_restart_readback(self):
        first=self.manager.submit(self.request,2);self.assertFalse(first['reused'])
        complete=await_job(self.manager,first['job_id'])
        self.assertEqual(complete['status'],'completed',complete['progress'])
        self.assertEqual(len(complete['summary']['rows']),5)
        result=self.manager.directory/'jobs'/first['job_id']/'result.json'
        before=(workflow.sha(result),result.stat().st_mtime_ns)
        duplicate=self.manager.submit(self.request,2);self.assertTrue(duplicate['reused'])
        self.assertEqual((workflow.sha(result),result.stat().st_mtime_ns),before)
        exported=self.manager.export(first['job_id']);self.assertFalse(exported['execution_allowed'])
        self.assertEqual(exported['result']['plan_id'],first['job_id'])
        self.assertEqual(exported['summary'],complete['summary'])
        reopened=ResearchJobs(self.manager.directory,self.manager.snapshot_root,self.manager.ledger)
        self.assertEqual(reopened.get(first['job_id'])['summary'],complete['summary'])
        result.write_text('{}',encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'结果哈希'):reopened.export(first['job_id'])

    def test_real_quality_errors_reach_caller_and_paths_are_not_accepted(self):
        with self.assertRaisesRegex(ValueError,'截止日|区间'):self.manager.plan(dict(self.request,end='2099-01-01'))
        with self.assertRaisesRegex(ValueError,'未知配置'):self.manager.plan(dict(self.request,ledger='elsewhere'))
        with self.assertRaisesRegex(ValueError,'编号无效'):self.manager.get('../outside')
        with self.assertRaisesRegex(ValueError,'封存'):self.manager.plan(dict(self.request,mode='confirmation'))
        path=self.manager.snapshot_root/'data/512690.json'
        data=workflow.read(path);del data['series']['raw'][400];write(path,data)
        m=workflow.read(self.manager.snapshot_root/'manifest.json');m['files']['data/512690.json']=workflow.sha(path)
        write(self.manager.snapshot_root/'manifest.json',m)
        with self.assertRaisesRegex(ValueError,'未核实的缺失日线'):self.manager.plan(self.request)
        self.assertFalse(self.manager.ledger.exists())

    def test_real_process_death_new_manager_resumes_original_snapshot_and_cached_cell(self):
        process,plan,job=interrupted_runner(self.manager,self.request)
        try:
            saved=workflow.sha(job/'status.json')
            busy=self.manager.submit(self.request)
            self.assertTrue(busy['reused']);self.assertTrue(busy['external_worker'])
            self.assertFalse(busy['can_resume']);self.assertFalse(self.manager.threads)
            # A contender losing the core lock must not poison the owner's status.
            self.manager._run(plan,1,str(self.manager.snapshot_root))
            self.assertEqual(workflow.sha(job/'status.json'),saved)
            cell=next((job/'cells').glob('*.json'));cached=(cell.name,workflow.sha(cell),cell.stat().st_mtime_ns)
        finally:process.terminate();process.wait(10);process.communicate()
        self.assertTrue(self.manager.get(plan['id'])['can_resume'])
        old_root=self.manager.snapshot_root;self.manager.updater=real_fixture_update
        update=await_refresh(self.manager,self.manager.refresh_data()['refresh_id'])
        self.assertEqual(update['status'],'updated',update)
        reopened=ResearchJobs(self.manager.directory,old_root,self.manager.ledger)
        self.assertNotEqual(reopened.snapshot_root,old_root)
        resumed=reopened.resume(plan['id'],2);self.assertTrue(resumed['resumed'])
        complete=await_job(reopened,plan['id'])
        self.assertEqual(complete['status'],'completed',complete['progress'])
        self.assertEqual(complete['progress']['cached'],1)
        self.assertEqual(complete['progress']['computed'],len(plan['cells'])-1)
        self.assertEqual((cell.name,workflow.sha(cell),cell.stat().st_mtime_ns),cached)
        self.assertEqual(reopened.export(plan['id'])['source']['snapshot_root'],str(old_root))
        self.manager=reopened

    def test_resume_rejects_changed_original_input_without_changing_saved_status(self):
        prepared=self.manager._prepare(self.request);plan=prepared['plan'];job=self.manager.directory/'jobs'/plan['id']
        workflow.write(job/'plan.json',plan)
        workflow.write(job/'source.json',dict(snapshot_root=prepared['snapshot_root'],snapshot_sha256=plan['snapshot_sha256']))
        workflow.write(job/'status.json',dict(status='running',completed=0,total=len(plan['cells'])))
        before=workflow.sha(job/'status.json')
        path=self.manager.snapshot_root/'runtime/engine.py';path.write_bytes(path.read_bytes()+b'\n')
        with self.assertRaisesRegex(ValueError,'哈希|变化'):self.manager.resume(plan['id'])
        self.assertEqual(workflow.sha(job/'status.json'),before);self.assertFalse(self.manager.threads)

    def test_submit_automatically_continues_stale_active_when_kernel_lock_is_free(self):
        prepared=self.manager._prepare(self.request);plan=prepared['plan'];job=self.manager.directory/'jobs'/plan['id']
        workflow.write(job/'plan.json',plan)
        workflow.write(job/'source.json',dict(snapshot_root=prepared['snapshot_root'],snapshot_sha256=plan['snapshot_sha256']))
        workflow.write(job/'status.json',dict(status='running',completed=0,total=len(plan['cells'])))
        result=self.manager.submit(self.request,2)
        self.assertTrue(result['resumed']);self.assertFalse(result['reused'])
        complete=await_job(self.manager,plan['id'])
        self.assertEqual(complete['status'],'completed',complete['progress'])

    def test_complete_real_update_switches_next_plan_but_inflight_job_stays_frozen(self):
        old_root=self.manager.snapshot_root;old_hash=workflow.sha(old_root/'manifest.json')
        self.manager.updater=real_fixture_update
        original_run=workflow.run;entered=threading.Event();release=threading.Event();used=[]
        def delayed(root,*args,**kwargs):
            used.append(Path(root));entered.set()
            if not release.wait(30):raise AssertionError('test did not release original runner')
            return original_run(root,*args,**kwargs)
        with patch.object(workflow,'run',side_effect=delayed):
            first=self.manager.submit(self.request,2);self.assertTrue(entered.wait(10))
            try:
                refreshed=await_refresh(self.manager,self.manager.refresh_data()['refresh_id'])
                self.assertEqual(refreshed['status'],'updated',refreshed)
                self.assertTrue(refreshed['active_snapshot_changed'])
                self.assertNotEqual(self.manager.snapshot_root,old_root)
                self.assertEqual(workflow.sha(old_root/'manifest.json'),old_hash)
                self.assertEqual(self.manager.capabilities()['cutoff'],refreshed['target_cutoff'])
                next_plan=self.manager.plan(self.request)
                self.assertEqual(next_plan['fingerprints']['snapshot'],workflow.digest(workflow.read(self.manager.snapshot_root/'manifest.json')))
                reopened=ResearchJobs(self.manager.directory,old_root,self.manager.ledger)
                self.assertEqual(reopened.snapshot_root,self.manager.snapshot_root)
            finally:release.set()
            complete=await_job(self.manager,first['job_id'])
            self.assertEqual(complete['status'],'completed',complete['progress'])
        self.assertEqual(used,[old_root])
        self.assertEqual(self.manager.export(first['job_id'])['source']['snapshot_root'],str(old_root))

    def test_non_updated_states_and_partial_success_never_switch_active_snapshot(self):
        old_root=self.manager.snapshot_root
        for status in ('needs_action_review','source_unavailable','history_revision','no_completed_bars','staged'):
            with self.subTest(status=status):
                self.manager.updater=lambda *args,_status=status,**kwargs:dict(status=_status,issues=[dict(code='512690',detail='synthetic boundary')],snapshot_path=None)
                result=await_refresh(self.manager,self.manager.refresh_data()['refresh_id'])
                self.assertEqual(result['status'],status);self.assertFalse(result['active_snapshot_changed'])
                self.assertEqual(self.manager.snapshot_root,old_root)
        self.manager.updater=lambda *args,**kwargs:dict(status='updated',full_asset_update=False,codes=['512690'])
        result=await_refresh(self.manager,self.manager.refresh_data()['refresh_id'])
        self.assertEqual(result['status'],'failed');self.assertIn('整池资产',result['error'])
        self.assertFalse((self.manager.directory/'active_snapshot.json').exists())
        self.assertFalse(self.manager.ledger.exists())

    def test_updated_claim_without_actual_new_master_data_is_rejected(self):
        def invalid(source,versions,**kwargs):
            target=versions/'invalid-claim';shutil.copytree(source,target)
            manifest=workflow.read(target/'manifest.json');old_sha=workflow.sha(source/'manifest.json')
            manifest['cutoff']='2025-07-14';manifest['snapshot_update']=dict(parent_manifest_sha256=old_sha)
            write(target/'manifest.json',manifest)
            return dict(status='updated',full_asset_update=True,codes=list(manifest['assets']),
                snapshot_path=str(target),source_manifest_sha256=old_sha,target_cutoff=manifest['cutoff'])
        self.manager.updater=invalid
        result=await_refresh(self.manager,self.manager.refresh_data()['refresh_id'])
        self.assertEqual(result['status'],'failed');self.assertIn('新主日历',result['error'])
        self.assertFalse((self.manager.directory/'active_snapshot.json').exists())


class ResearchJobAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.request_config=build_snapshot(self.root/'snapshot')
        self.monitor=Monitor(Store(self.root/'data'),None,Silent())
        self.monitor.research.jobs=ResearchJobs(self.root/'job-store',self.root/'snapshot',self.root/'ledger.sqlite')
        self.server=make_server(self.monitor,0);self.worker=threading.Thread(target=self.server.serve_forever,daemon=True);self.worker.start()
        self.base='http://127.0.0.1:'+str(self.server.server_port)
    def tearDown(self):
        for thread in list(self.monitor.research.jobs.threads.values()):thread.join(90)
        if self.monitor.research.jobs.refresh_thread:self.monitor.research.jobs.refresh_thread.join(30)
        self.server.shutdown();self.server.server_close();self.worker.join();self.monitor.close();self.tmp.cleanup()
    def call(self,path,payload=None):
        headers={}
        if payload is not None:headers={'X-App-Token':self.call('/api/state')['csrf'],'Content-Type':'application/json'}
        with urlopen(Request(self.base+path,data=json.dumps(payload).encode() if payload is not None else None,headers=headers)) as response:return json.load(response)

    def test_http_plan_real_stdio_submit_and_http_export_use_same_job(self):
        caps=self.call('/api/research/jobs/capabilities');self.assertEqual(len(caps['strategies']),29)
        planned=self.call('/api/research/jobs/plan',dict(request=self.request_config))
        self.assertEqual(planned['quality']['strategy_evaluations'],0)
        root=Path(__file__).resolve().parents[1]
        calls=[['submit_research_job',dict(request_config=self.request_config,workers=2)]]
        process=subprocess.run([sys.executable,'tests/workbench_mcp_driver.py',json.dumps(calls)],cwd=root,
            env={**os.environ,'ETF_BACKEND_PORT':str(self.server.server_port),'PYTHONUTF8':'1'},
            capture_output=True,text=True,encoding='utf-8',timeout=60)
        self.assertEqual(process.returncode,0,process.stderr)
        submitted=json.loads(process.stdout)[0];self.assertEqual(submitted['job_id'],planned['job_id'])
        complete=await_job(self.monitor.research.jobs,submitted['job_id'])
        self.assertEqual(complete['status'],'completed',complete['progress'])
        exported=self.call('/api/research/jobs/export?id='+complete['job_id'])
        self.assertEqual(exported['summary'],complete['summary'])
        duplicate=self.call('/api/research/jobs/submit',dict(request=self.request_config))
        self.assertTrue(duplicate['reused']);self.assertFalse(self.monitor.store.events())
        self.assertEqual(self.monitor.research.subscriptions(),{})
        with self.assertRaises(HTTPError) as error:self.call('/api/research/jobs/submit',dict(request=self.request_config,ledger='elsewhere'))
        self.assertEqual(error.exception.code,400)

    def test_real_stdio_refresh_receipt_and_http_override_rejection(self):
        manager=self.monitor.research.jobs
        manager.updater=lambda *args,**kwargs:dict(status='needs_action_review',issues=[dict(code='512690',detail='新行动尚未核验')],snapshot_path=None)
        root=Path(__file__).resolve().parents[1]
        calls=[['refresh_research_data',{}]]
        process=subprocess.run([sys.executable,'tests/workbench_mcp_driver.py',json.dumps(calls)],cwd=root,
            env={**os.environ,'ETF_BACKEND_PORT':str(self.server.server_port),'PYTHONUTF8':'1'},capture_output=True,text=True,encoding='utf-8',timeout=60)
        self.assertEqual(process.returncode,0,process.stderr)
        refresh_id=json.loads(process.stdout)[0]['refresh_id']
        result=await_refresh(manager,refresh_id)
        self.assertEqual(self.call('/api/research/jobs/refresh?id='+refresh_id)['status'],'needs_action_review')
        self.assertFalse(result['active_snapshot_changed']);self.assertFalse(self.root.joinpath('ledger.sqlite').exists())
        with self.assertRaises(HTTPError) as error:self.call('/api/research/jobs/refresh',dict(codes=['512690']))
        self.assertEqual(error.exception.code,400)

    def test_real_interrupted_job_resumes_through_stdio_after_active_data_update(self):
        manager=self.monitor.research.jobs;old_root=manager.snapshot_root
        process,plan,job=interrupted_runner(manager,self.request_config)
        try:
            busy=self.call('/api/research/jobs/resume',dict(job_id=plan['id'],workers=2))
            self.assertTrue(busy['reused']);self.assertTrue(busy['external_worker'])
        finally:process.terminate();process.wait(10);process.communicate()
        manager.updater=real_fixture_update
        self.assertEqual(await_refresh(manager,manager.refresh_data()['refresh_id'])['status'],'updated')
        reopened=ResearchJobs(manager.directory,old_root,manager.ledger);self.monitor.research.jobs=reopened
        root=Path(__file__).resolve().parents[1]
        calls=[['resume_research_job',dict(job_id=plan['id'],workers=2)]]
        process=subprocess.run([sys.executable,'tests/workbench_mcp_driver.py',json.dumps(calls)],cwd=root,
            env={**os.environ,'ETF_BACKEND_PORT':str(self.server.server_port),'PYTHONUTF8':'1'},capture_output=True,text=True,encoding='utf-8',timeout=60)
        self.assertEqual(process.returncode,0,process.stderr)
        resumed=json.loads(process.stdout)[0];self.assertTrue(resumed['resumed'])
        complete=await_job(reopened,plan['id'])
        self.assertEqual(complete['status'],'completed',complete['progress'])
        self.assertEqual(complete['progress']['cached'],1)
        self.assertNotEqual(reopened.snapshot_root,old_root)
        self.assertEqual(self.call('/api/research/jobs/export?id='+plan['id'])['source']['snapshot_root'],str(old_root))
        with self.assertRaises(HTTPError) as error:self.call('/api/research/jobs/resume',dict(job_id=plan['id'],snapshot='different'))
        self.assertEqual(error.exception.code,400)
        with self.assertRaises(HTTPError) as error:self.call('/api/research/jobs/plan',dict(request=dict(self.request_config,end='2099-01-01')))
        self.assertEqual(error.exception.code,400)


if __name__=='__main__':unittest.main()
