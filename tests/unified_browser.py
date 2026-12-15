"""Actual same-page UI, public quotes, real frozen backtests, isolated personal store."""
import json,sys,tempfile,threading,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from etfmonitor.storage import Store
from etfmonitor.service import Monitor
from etfmonitor.market import TencentMarket
from etfmonitor.server import make_server
from etfmonitor.research_jobs import ResearchJobs
from test_research import Silent

def wait(page,expression,seconds=90):
 end=time.monotonic()+seconds
 while time.monotonic()<end:
  if page.evaluate(expression):return
  page.wait_for_timeout(100)
 raise AssertionError(expression+'\n'+page.locator('body').inner_text()[-2000:])

def main():
 app=Path(__file__).resolve().parents[1];out=app/'data/unified-verification';out.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory() as folder:
  root=Path(folder);m=Monitor(Store(root/'data'),TencentMarket(),Silent());m.research.jobs=ResearchJobs(root/'jobs',app/'datasets/research_v2',root/'ledger.sqlite')
  m.store.edit_group('成长');m.store.edit_group('防守');m.add('159516',group='成长');m.add('513120',group='成长')
  server=make_server(m,0);threading.Thread(target=server.serve_forever,daemon=True).start();base='http://127.0.0.1:'+str(server.server_port)
  errors=[];jobs=[]
  try:
   with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome',headless=True);page=browser.new_page(viewport={'width':1440,'height':1050},accept_downloads=True)
    page.on('pageerror',lambda e:errors.append(str(e)));page.on('console',lambda e:errors.append(e.text) if e.type=='error' else None)
    page.goto(base);wait(page,"typeof state!=='undefined'&&state?.watches.length===2&&deskCharts.size===1")
    assert page.locator('header #search-open').is_visible();assert page.locator('#benchmarks-open').count()==0 and page.locator('#tracking-open').count()==0
    assert page.locator('#watch-group').bounding_box()['y']<page.locator('.list-head h2').first.bounding_box()['y']
    for period in ['day','week','month','intraday']:
     page.locator('[data-period-shortcut="'+period+'"]').click();wait(page,"deskCharts.get(selected)?.data.period==='"+period+"'")
    for width in [1440,820,701,390]:
     page.set_viewport_size({'width':width,'height':1050});page.wait_for_timeout(150)
     for period in ['intraday','day','week','month']:assert page.locator('[data-period-shortcut="'+period+'"]').is_visible()
     assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
     if width>700:assert page.locator('.list-panel').bounding_box()['x']<page.locator('.detail-panel').bounding_box()['x']
    page.set_viewport_size({'width':1440,'height':1050})
    page.locator('#search-open').click();page.locator('#search').fill('518850');page.locator('[data-add="518850"]').wait_for();page.locator('[data-add-group="518850"]').select_option('防守');page.locator('[data-add="518850"]').click();wait(page,"state.watches.some(w=>w.code==='518850')")
    assert m.store.metadata()['518850']['group_name']=='防守';assert not next(w for w in m.store.watches() if w['code']=='518850')['enabled']
    page.locator('[data-close="search-dialog"]').click();page.locator('#watch-group').select_option('防守');assert page.locator('#watchlist .watch').count()==1
    page.locator('#watchlist [data-code="518850"]').click();wait(page,"selected==='518850'&&deskCharts.get(selected)?.data.bars.length>0");page.evaluate('scrollTo(0,0)');page.screenshot(path=str(out/'quote-desktop.png'),full_page=True)
    page.locator('[data-workspace="backtest"]').click();wait(page,"typeof inlineBacktestReady!=='undefined'&&inlineBacktestReady");assert page.locator('#job-codes').input_value()=='518850';assert page.url==base+'/'
    for code,strategy in [('518850','squeeze_break'),('159516','ema10_40')]:
     page.locator('#job-codes').fill(code);page.locator('#job-strategy').select_option(strategy);page.locator('#job-plan').click();wait(page,"document.querySelector('#job-feedback').textContent.includes('数据检查通过')")
     page.locator('#job-submit').click();wait(page,"document.querySelector('#job-state').textContent.includes('历史研究已完成')&&document.querySelector('#job-summary-body').textContent.includes('"+('收缩后突破' if strategy=='squeeze_break' else '双均线趋势')+"')")
     job=page.evaluate('currentResearchJob');record=m.research.jobs.export(job);assert record['plan']['codes']==[code] and record['plan']['strategies']==[strategy];assert record['result']['execution_allowed'] is False;jobs.append(job)
     page.locator('#job-submit').click();wait(page,"document.querySelector('#job-feedback').textContent.includes('未重复计算')")
     with page.expect_download() as download:page.locator('#job-export').click()
     exported=json.loads(Path(download.value.path()).read_text(encoding='utf8'));assert exported==record
    assert jobs[0]!=jobs[1];page.evaluate('scrollTo(0,0)');page.screenshot(path=str(out/'backtest-desktop.png'),full_page=True)
    before=len(m.research.jobs.list()['jobs']);page.locator('#job-codes').fill('600487');page.locator('#job-plan').click();wait(page,"document.querySelector('#job-feedback').textContent.includes('可用的ETF')");assert len(m.research.jobs.list()['jobs'])==before
    page.locator('.review-tools summary').click();page.locator('[data-workspace="tracking"]').click();page.locator('#plan-create').click()
    assert page.locator('#wb-scope').input_value()=='watchlist' and not page.is_visible('#wb-group') and not page.is_visible('#wb-codes')
    page.select_option('#wb-scope','codes');assert page.is_visible('#wb-codes')
    page.select_option('#wb-scope','group');assert page.is_visible('#wb-group') and not page.is_visible('#wb-codes')
    page.keyboard.press('Escape')
    page.locator('#note-create').click();assert page.is_visible('#wb-codes');page.locator('#wb-title').fill('同页讨论验收');page.locator('#wb-body').fill('记录研究结论，不启用交易');page.locator('#wb-save').click();wait(page,"document.querySelector('#workbench-list').textContent.includes('同页讨论验收')");assert page.url==base+'/'
    page.locator('[data-workspace="quote"]').click();assert page.evaluate('selected')=='518850';wait(page,'deskCharts.size===1')
    page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(200);assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.screenshot(path=str(out/'quote-mobile.png'),full_page=True)
    page.locator('[data-workspace="backtest"]').click();page.locator('#job-codes').fill('518850');page.wait_for_timeout(100);assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.screenshot(path=str(out/'backtest-mobile.png'),full_page=True)
    page.locator('.app-menu summary').click();page.locator('a[href="/monitor"]').click();page.locator('#settings').wait_for(state='visible');assert page.url==base+'/';assert page.is_visible('#auto-analysis') and not page.locator('#token').count()
    page.locator('#rule-params summary').click();assert page.is_visible('#interval')
    page.locator('#settings [data-close]').click();assert not errors,errors;browser.close()
   (out/'result.json').write_text(json.dumps(dict(same_page=True,search_group_persisted=True,frequent_periods_visible=True,desktop_widths=[1440,820,701],mobile_width=390,real_backtest_jobs=jobs,repeat_reused=True,exports_exact=True,unsupported_stock_rejected=True,discussion_saved=True,console_errors=errors),indent=2),encoding='utf8')
   print('PASS unified same-page search/group/periods/selected backtests/discussion/desktop/mobile')
  finally:m.close();server.shutdown();server.server_close()
if __name__=='__main__':main()

