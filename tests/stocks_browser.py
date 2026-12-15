"""Real search → add → group → chart flow, using an isolated database."""
from playwright.sync_api import sync_playwright
from pathlib import Path
import json,os,socket,subprocess,tempfile,time,urllib.request
root=Path(__file__).resolve().parents[1];out=root/'data/stocks-check';out.mkdir(exist_ok=True)
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
base=f'http://127.0.0.1:{port}'
def read():return json.load(urllib.request.urlopen(base+'/api/state',timeout=10))
def wait(page,expr):
 for _ in range(600):
  if page.evaluate(expr):return
  page.wait_for_timeout(100)
 raise AssertionError(expr)
with tempfile.TemporaryDirectory(dir=out) as directory:
 log=open(out/'server.log','w',encoding='utf-8');env=dict(os.environ);env.pop('ETF_PUSHPLUS_TOKEN',None)
 proc=subprocess.Popen([str(root/'../../outputs/ETFMonitor/.venv/Scripts/python.exe'),'-m','etfmonitor.server','--port',str(port),'--data-dir',directory],cwd=root,env=env,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
 try:
  for _ in range(100):
   try:read();break
   except Exception:time.sleep(.1)
  with sync_playwright() as p:
   b=p.chromium.launch(channel='chrome',headless=True);page=b.new_page(viewport={'width':1440,'height':1050});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.goto(base)
   page.locator('#search-open').click()
   for query,code in [('亨通光电','600487'),('dsjm','002384'),('300750','300750'),('中芯国际','688981'),('半导体设备','159516')]:
    page.locator('#search').fill(query);page.locator('[data-add="'+code+'"]').click(timeout=30000)
    wait(page,f"state.watches.some(w=>w.code==='{code}')")
   assert all(not w['enabled'] for w in read()['watches'])
   page.locator('[data-close="search-dialog"]').click();wait(page,"deskCharts.get(selected)?.data.bars.length>0")
   wait(page,"document.querySelectorAll('.watch-spark path').length>=10")
   page.locator('#sort').select_option('desc');page.reload();wait(page,'typeof state!=="undefined"&&state?.watches.length===5');assert page.locator('#sort').input_value()=='desc'
   values=page.locator('#watchlist .value span').all_text_contents();nums=[float(x.replace('%','')) for x in values];assert nums==sorted(nums,reverse=True),nums
   page.locator('summary[aria-label="自选管理"]').click();page.locator('#groups-open').click();page.locator('#group-name').fill('行业观察');page.locator('#new-group button').click();wait(page,"state.groups.includes('行业观察')");page.locator('[data-close="group-dialog"]').click()
   page.locator('[data-code="600487"].watch').click();wait(page,"selected==='600487'&&deskCharts.get(selected)?.data.code==='600487'")
   page.locator('summary[aria-label="更多看盘操作"]').click();page.locator('#organize').click();page.locator('#move-group').select_option('行业观察');page.locator('#save-group').click();wait(page,"state.metadata['600487']?.group_name==='行业观察'")
   page.locator('[data-group="行业观察"]').click();assert page.locator('#watchlist .watch').count()==1
   page.reload();wait(page,"typeof state!=='undefined'&&state?.watches.length===5");assert page.locator('#watchlist .watch').count()==1
   page.locator('[data-group=""]').click();page.locator('[data-code="600487"].watch').click();page.locator('[data-period-shortcut="day"]').click();wait(page,"deskCharts.get(selected)?.data.period==='day'")
   page.locator('#quote-details-open').click();assert '沪深A股' in page.locator('#book-body').inner_text();assert '查看基金' not in page.locator('#book-body').inner_text();page.locator('[data-close="book-dialog"]').click()
   page.wait_for_timeout(500);page.screenshot(path=str(out/'desktop.png'),full_page=True)
   page.route('**/api/intraday?*',lambda r:r.fulfill(status=502,content_type='application/json',body='{"error":"offline"}'));page.evaluate('for(const r of sparkCache.values())r.at=0;renderSparks()');page.wait_for_timeout(500);assert page.locator('.watch-spark path').count()>0;assert page.evaluate('deskCharts.size===1')
   page.unroute('**/api/intraday?*');page.evaluate('sparkCache.clear();renderSparks()');wait(page,"document.querySelectorAll('.watch-spark path').length>=10")
   page.set_viewport_size({'width':390,'height':844});page.locator('#watchlist-toggle').click();page.wait_for_timeout(300);page.screenshot(path=str(out/'mobile.png'),full_page=True);assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
   assert not errors,errors
   (out/'result.json').write_text(json.dumps({'errors':errors,'codes':['600487','002384','300750','688981','159516'],'checks':['real name/code/pinyin search','stock/ETF add without reminders','real spark paths retained during outage','sorting/group persistence','stock chart and correct details','left mobile drawer']},ensure_ascii=False,indent=2),encoding='utf-8');b.close()
 finally:
  try:
   state=read();request=urllib.request.Request(base+'/api/shutdown',data=b'{}',headers={'Content-Type':'application/json','X-App-Token':state['csrf']});urllib.request.urlopen(request,timeout=5).close()
  except Exception:proc.terminate()
  proc.wait(timeout=30);log.close()
print('PASS real stocks and ETF workflow')
