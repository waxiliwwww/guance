"""Real secondary-page jobs with isolated data, ledger and headless Chrome."""
import json
import sys
import tempfile
import threading
import time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from etfmonitor.research_jobs import ResearchJobs
from etfmonitor.service import Monitor
from etfmonitor.server import make_server
from etfmonitor.storage import Store
from etfmonitor import research_workflow as workflow
from test_research import Silent
from test_research_jobs import build_snapshot,real_fixture_update,interrupted_runner


def wait(page,expression,timeout=90):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        if page.evaluate(expression):return
        page.wait_for_timeout(100)
    raise AssertionError(expression)


def main():
    app=Path(__file__).resolve().parents[1];out=app/'data/jobs-verification';out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder);request=build_snapshot(root/'snapshot')
        monitor=Monitor(Store(root/'data'),None,Silent())
        monitor.research.jobs=ResearchJobs(root/'jobs',root/'snapshot',root/'ledger.sqlite')
        monitor.research.jobs.updater=lambda *args,**kwargs:dict(status='needs_action_review',issues=[dict(code='512690',detail='新行动尚未核验')],snapshot_path=None)
        server=make_server(monitor,0);worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        base='http://127.0.0.1:'+str(server.server_port);errors=[]
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel='chrome',headless=True)
                page=browser.new_page(viewport={'width':1440,'height':1000})
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('console',lambda m:errors.append(m.text) if m.type=='error' else None)
                page.route('**/*',lambda route:route.continue_() if route.request.url.startswith(base) else route.abort())
                page.goto(base+'/research');page.locator('#job-strategy option').last.wait_for(state='attached')
                assert not page.locator('#research-jobs').evaluate('(el)=>el.open')
                page.locator('#jobs-title').click()
                assert '合成数据软件验证' in page.locator('#job-dataset').inner_text()
                page.locator('#job-mode').select_option('applicability');page.locator('#job-strategy').select_option('rsi14_rebound')
                assert page.locator('#job-selection-label').is_hidden()
                page.locator('#job-mode').select_option('confirmation')
                assert page.locator('#job-strategy-label').is_hidden()
                assert page.locator('#job-selection-label').is_visible()
                page.locator('#job-mode').select_option('applicability')
                assert page.locator('#job-strategy option').count()==30
                page.locator('#job-plan').click();wait(page,"document.querySelector('#job-feedback').textContent.includes('数据检查通过')")
                assert not (root/'ledger.sqlite').exists()
                page.screenshot(path=str(out/'01-data-plan.png'),full_page=True)
                page.locator('#job-refresh-data').click();wait(page,"document.querySelector('#job-data-state').textContent.includes('公司行动需要核验')")
                assert '新行动尚未核验' in page.locator('#job-data-error').inner_text()
                assert not (root/'jobs/active_snapshot.json').exists()
                page.screenshot(path=str(out/'01b-action-review.png'),full_page=True)
                monitor.research.jobs.updater=lambda *args,**kwargs:dict(status='no_completed_bars',issues=[],snapshot_path=None)
                page.locator('#job-refresh-data').click();wait(page,"document.querySelector('#job-data-state').textContent.includes('没有新增已完成日线')")
                assert not (root/'ledger.sqlite').exists()
                page.locator('#job-submit').click();wait(page,'!!currentResearchJob')
                page.screenshot(path=str(out/'02-running.png'),full_page=True)
                wait(page,"document.querySelector('#job-state').textContent.includes('已完成')||!!document.querySelector('#job-error').textContent")
                assert '已完成' in page.locator('#job-state').inner_text(),page.locator('#job-error').inner_text()
                assert page.locator('#job-summary-body tr').count()==5
                assert '不代表真实回测结论' in page.locator('#job-summary-note').inner_text()
                assert '自然交易' in page.locator('#job-summary-results thead').inner_text()
                job_id=page.evaluate('currentResearchJob');job=root/'jobs/jobs'/job_id
                before=(workflow.sha(job/'result.json'),(job/'result.json').stat().st_mtime_ns)
                page.screenshot(path=str(out/'03-completed-summary.png'),full_page=True)
                with page.expect_download() as info:page.locator('#job-export').click()
                export_path=out/'exported-job.json';info.value.save_as(export_path)
                exported=json.loads(export_path.read_text(encoding='utf-8'))
                assert exported==monitor.research.jobs.export(job_id)
                assert exported['execution_allowed'] is False
                page.locator('#job-submit').click();wait(page,"document.querySelector('#job-feedback').textContent.includes('未重复计算')")
                assert before==(workflow.sha(job/'result.json'),(job/'result.json').stat().st_mtime_ns)
                page.screenshot(path=str(out/'04-idempotent-submit.png'),full_page=True)
                resume_request=dict(page.evaluate('jobRequest()'),capital_per_pair=16000)
                process,resume_plan,resume_job=interrupted_runner(monitor.research.jobs,resume_request)
                process.terminate();process.wait(10);process.communicate()
                cached_file=next((resume_job/'cells').glob('*.json'))
                cached_before=(workflow.sha(cached_file),cached_file.stat().st_mtime_ns)
                monitor.research.jobs.updater=real_fixture_update
                old_root=monitor.research.jobs.snapshot_root;old_cutoff=monitor.research.jobs.capabilities()['cutoff']
                page.locator('#job-refresh-data').click();wait(page,"document.querySelector('#job-data-state').textContent.includes('完整新版本已保存')")
                wait(page,"document.querySelector('#job-dataset').textContent.includes('2025-07-14')")
                assert monitor.research.jobs.snapshot_root!=old_root
                assert monitor.research.jobs.capabilities()['cutoff']>old_cutoff
                assert monitor.research.jobs.export(job_id)['source']['snapshot_root']==str(old_root)
                page.screenshot(path=str(out/'04b-new-snapshot.png'),full_page=True)
                previous_manager=monitor.research.jobs
                if previous_manager.refresh_thread:previous_manager.refresh_thread.join(5)
                monitor.research.jobs=ResearchJobs(previous_manager.directory,old_root,previous_manager.ledger)
                page.locator('#job-refresh').click()
                page.get_by_text('任务记录',exact=True).click()
                page.locator('[data-research-job="'+resume_plan['id']+'"]').click()
                page.locator('#job-resume').wait_for(state='visible')
                assert '已中断' in page.locator('#job-state').inner_text()
                page.screenshot(path=str(out/'04c-interrupted.png'),full_page=True)
                page.locator('#job-resume').click()
                wait(page,"document.querySelector('#job-state').textContent.includes('已完成')")
                resumed=monitor.research.jobs.get(resume_plan['id'])
                assert resumed['progress']['cached']==1
                assert (workflow.sha(cached_file),cached_file.stat().st_mtime_ns)==cached_before
                assert monitor.research.jobs.export(resume_plan['id'])['source']['snapshot_root']==str(old_root)
                page.screenshot(path=str(out/'04d-resumed.png'),full_page=True)
                page.locator('#job-end').fill('2099-01-01');page.locator('#job-plan').click()
                wait(page,"document.querySelector('#job-feedback').className==='error'")
                assert '区间' in page.locator('#job-feedback').inner_text()
                page.screenshot(path=str(out/'05-real-error.png'),full_page=True)
                page.reload();page.locator('#job-summary-body tr').first.wait_for(state='attached')
                assert page.locator('#job-strategy').input_value()=='rsi14_rebound'
                assert page.locator('#job-mode').input_value()=='applicability'
                page.locator('#jobs-title').click();assert page.locator('#job-summary-body tr').count()==5
                page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(200)
                assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
                page.locator('#job-refresh').click();page.locator('#job-export').wait_for()
                page.screenshot(path=str(out/'06-mobile-reload.png'),full_page=True)
                assert monitor.research.subscriptions()=={}
                assert monitor.store.events()==[]
                assert errors==[],errors
                browser.close()
            (out/'result.json').write_text(json.dumps(dict(checks=['collapsed secondary entry','all29 options','data-only planning','action-review explicitly blocked','no completed bars preserves old snapshot','async browser submit','real progress','completed summary with natural trades','exact export','repeat no recomputation','complete real updater switches new snapshot','old job retains frozen source','real process interruption','new manager reads old frozen job','resume button reuses cached cell after active snapshot update','real cutoff error','reload restores request','390px no overflow','mobile refresh','no subscriptions or events'],errors=errors,job_id=job_id,resumed_job_id=resume_plan['id'],resumed_cached_cells=1,result_sha256=before[0],execution_allowed=False),ensure_ascii=False,indent=2),encoding='utf-8')
        finally:
            for thread in list(monitor.research.jobs.threads.values()):thread.join(90)
            server.shutdown();server.server_close();worker.join();monitor.close()
    print('PASS: isolated browser job submit/status/summary/export/idempotence/mobile')


if __name__=='__main__':main()
