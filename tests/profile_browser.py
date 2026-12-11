"""Real same-page published result, selectors/pagination, HTTP and stdio MCP."""
import json,os,sys,tempfile,threading,subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from playwright.sync_api import sync_playwright
from etfmonitor.profile_research import publish
from etfmonitor.independent_research import publish as publish_independent
from etfmonitor.storage import Store
from etfmonitor.service import Monitor
from etfmonitor.market import TencentMarket
from etfmonitor.server import make_server
from test_research import Silent
from unified_browser import wait

def main():
 source=Path(os.environ['GUANCE_PROFILE_RESULT']);app=Path(__file__).resolve().parents[1];out=app/'data/profile-verification';out.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory() as folder:
  root=Path(folder);value=publish(root,source)
  if os.environ.get('GUANCE_CROSS_RESULT'):
   publish_independent(root,os.environ['GUANCE_CROSS_RESULT'],os.environ['GUANCE_FUTURE_RESULT'],os.environ['GUANCE_UNCERTAINTY'])
  m=Monitor(Store(root),TencentMarket(),Silent());m.add('159516')
  server=make_server(m,0);threading.Thread(target=server.serve_forever,daemon=True).start();base=f'http://127.0.0.1:{server.server_port}'
  errors=[]
  try:
   calls=[['get_profile_research',dict(code='515880')]]
   process=subprocess.run([sys.executable,'tests/workbench_mcp_driver.py',json.dumps(calls)],cwd=app,env={**os.environ,'ETF_BACKEND_PORT':str(server.server_port),'PYTHONUTF8':'1'},capture_output=True,text=True,encoding='utf8',timeout=45)
   assert process.returncode==0,process.stderr;receipt=json.loads(process.stdout)[0];assert len(receipt['rows'])==value['result']['total_strategies'] and receipt['execution_allowed'] is False
   with sync_playwright() as pw:
    browser=pw.chromium.launch(channel='chrome',headless=True);page=browser.new_page(viewport={'width':1440,'height':1050});page.on('pageerror',lambda e:errors.append(str(e)));page.on('console',lambda e:errors.append(e.text) if e.type=='error' else None)
    page.goto(base);wait(page,"typeof state!=='undefined'&&state?.watches.length===1")
    page.locator('[data-workspace=backtest]').click();wait(page,"typeof inlineBacktestReady!=='undefined'&&inlineBacktestReady")
    page.locator('#profile-results-open').click();wait(page,"typeof profileResearch!=='undefined'&&profileResearch?.available")
    assert page.locator('#profile-code').input_value()=='159516';assert page.locator('#profile-rows tr').count()==10
    first=page.locator('#profile-rows').inner_text();page.locator('#profile-next').click();assert page.locator('#profile-rows').inner_text()!=first
    page.locator('#profile-code').select_option('515880');assert '79.76%' in page.locator('#profile-walk').inner_text()
    page.locator('#profile-new').check();assert f"{value['result']['new_count']} 套" in page.locator('#profile-scope').inner_text();page.locator('#profile-next').click();assert page.locator('#profile-rows tr').count()==min(10,value['result']['new_count']-10)
    page.locator('#profile-code').select_option('representative');page.screenshot(path=str(out/'desktop.png'),full_page=True)
    if os.environ.get('GUANCE_CROSS_RESULT'):
     assert '1 / 10' in page.locator('#independent-evidence').inner_text()
     page.locator('#cross-validation-details summary').click();assert page.locator('#cross-validation-details tbody tr').count()==10
     fiveg=page.locator('#cross-validation-details tbody tr').filter(has_text='515050').inner_text();assert '29' in fiveg and '不足30笔' in fiveg
     assert '27.24%' in page.locator('#cross-validation-details').inner_text()
     assert receipt['independent']['future']['execution_allowed'] is False
     page.locator('#independent-evidence').screenshot(path=str(out/'independent.png'))
    page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(350);assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.screenshot(path=str(out/'mobile.png'),full_page=True)
    page.locator('#profile-code').select_option('518850');assert '32.58%' in page.locator('#profile-walk').inner_text();assert page.url==base+'/'
    assert not errors,errors;browser.close()
   (out/'result.json').write_text(json.dumps(dict(plan_id=value['plan']['id'],same_page=True,pagination=True,new_rule_filter=True,per_etf=True,mobile_no_overflow=True,mcp_rows=len(receipt['rows']),execution_allowed=False,errors=errors),indent=2),encoding='utf8');print('PASS actual same-page profile research and stdio MCP')
  finally:m.close();server.shutdown();server.server_close()

if __name__=='__main__':main()
