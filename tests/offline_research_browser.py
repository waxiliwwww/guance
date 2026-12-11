import os,subprocess,time,json,shutil
from pathlib import Path
from urllib.request import urlopen,Request
from playwright.sync_api import sync_playwright
out=Path('data/offline-research-check');out.mkdir(exist_ok=True)
datasets=out/'portable';shutil.copytree('datasets',datasets,dirs_exist_ok=True)
python=str(Path('../../outputs/ETFMonitor/.venv/Scripts/python.exe').resolve());base='http://127.0.0.1:18767'
child=subprocess.Popen([python,'tests/offline_research_server.py','--data',str(out/'database'),'--datasets',str(datasets)],stdout=open(out/'server.log','w'),stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
def get(path):return json.load(urlopen(base+path,timeout=2))
def wait(p,expr):
 for _ in range(600):
  if p.evaluate(expr):return
  p.wait_for_timeout(100)
 raise AssertionError(expr)
try:
 for _ in range(100):
  try:get('/api/state');break
  except OSError:time.sleep(.1)
 calls=[['get_research_capabilities',{}],['compare_etf_strategies',dict(code='159516',data_mode='local')],['compare_etf_strategies',dict(code='518880',data_mode='auto')]]
 r=subprocess.run([python,'tests/workbench_mcp_driver.py',json.dumps(calls)],capture_output=True,text=True,env={**os.environ,'ETF_BACKEND_PORT':'18767'},timeout=120)
 assert r.returncode==0,r.stderr
 rows=json.loads(r.stdout);assert len(rows[0]['portable_datasets'])==4
 for run in rows[1:]:assert run['data']['mode']=='local' and run['data']['count']==640
 assert '禁止公网' in rows[2]['data']['online_error']
 (out/'mcp-results.json').write_text(json.dumps(rows,ensure_ascii=False),encoding='utf-8')
 before=len(get('/api/state')['research_runs'])
 with sync_playwright() as pw:
  b=pw.chromium.launch(channel='chrome',headless=True);p=b.new_page(viewport={'width':1440,'height':1000});errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
  p.goto(base+'/research');p.locator('.result-card').first.wait_for();p.locator('details').filter(has=p.locator('#data-mode')).locator('summary').click();p.locator('#data-mode').select_option('local');p.locator('#compare').click();wait(p,'!working&&run?.data?.mode==="local"');assert len(get('/api/state')['research_runs'])==before+1;assert '本地数据' in p.locator('#feedback').inner_text();p.screenshot(path=str(out/'desktop.png'),full_page=True)
  p.reload();p.locator('.result-card').first.wait_for();p.set_viewport_size({'width':390,'height':844});p.wait_for_timeout(300);assert p.evaluate('document.documentElement.scrollWidth<=innerWidth');p.screenshot(path=str(out/'mobile.png'),full_page=True);assert not errors,errors;b.close()
 (out/'result.json').write_text(json.dumps(dict(public_network_blocked=True,mcp_new_local_run=True,mcp_auto_fallback=True,browser_new_offline_run=True,reload=True,mobile=True,errors=errors)),encoding='utf-8');print('offline MCP/new browser backtest PASS')
finally:
 try:
  s=get('/api/state');urlopen(Request(base+'/api/shutdown',data=b'{}',headers={'X-App-Token':s['csrf'],'Content-Type':'application/json'})).read();child.wait(15)
 except OSError:child.terminate();child.wait(10)
