"""Only the new alert flow; isolated persisted events, no notification sender."""
import os,json,sys,tempfile,subprocess,time
from pathlib import Path
from datetime import timedelta
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from etfmonitor.storage import Store
from etfmonitor.market import now_cn
from etfmonitor.movements import Movements
from playwright.sync_api import sync_playwright
from urllib.request import urlopen,Request
from unified_browser import wait

def main():
 app=Path(__file__).resolve().parents[1];out=app/'data/immediate-verification';out.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory() as temp:
  root=Path(temp);mode=root/'mode';mode.write_text('recovered');base='http://127.0.0.1:18767';db=root/'db'
  with (root/'server.log').open('w') as log:
   child=subprocess.Popen([sys.executable,'tests/cache_fixture_server.py','--data',str(db),'--mode',str(mode)],cwd=app,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
   try:
    for _ in range(100):
     try:urlopen(base+'/api/state',timeout=1);break
     except OSError:time.sleep(.1)
    store=Store(db);stamp=now_cn().isoformat();old=store.event('159516','条件触发',stamp,'此前已有提醒','baseline','仅记录')
    with sync_playwright() as pw:
     browser=pw.chromium.launch(channel='chrome',headless=True);p=browser.new_page(viewport={'width':1440,'height':1050});errors=[];p.on('pageerror',lambda e:errors.append(str(e)));p.goto(base)
     wait(p,"!!state && deskCharts.size===1")
     assert p.locator('#chart-timeline').is_visible()
     assert p.locator('#immediate-alert').count()==0
     event=store.event('159516','接近支撑',now_cn().isoformat(),'测试标的\n接近支撑\n现价 0.561；支撑 0.545 ± 0.017\n依据：原始行情隐去\n冻结事件：隐去','near','仅记录')
     start=now_cn().replace(hour=9,minute=32,second=0,microsecond=0)
     store.set_setting('assistant:monitor',{'enabled':True,'updated':start.isoformat()})
     probe=dict(price=1.01,previous=1,high=1.01,low=1,timestamp=start.isoformat())
     mover=Movements(store);mover.track_crossings('159516',probe,start)
     hit=start+timedelta(seconds=30)
     mover.track_crossings('159516',{**probe,'price':1.03,'high':1.03,'timestamp':hit.isoformat()},hit)
     p.evaluate('refresh()')
     row=p.locator('#live-events article').filter(has_text='接近支撑')
     row.wait_for();assert '现价 0.561' in row.inner_text()
     assert row.locator('.citation').count()==0
     assert '冻结事件' not in row.inner_text()
     assert '依据' not in row.inner_text()
     p.locator('#live-events article').filter(has_text='今日走强').wait_for()
     assert not p.evaluate(f"!!deskCharts.get(selected).c.getOverlayById('immediate-event-{event}')")
     assert '接近支撑' in p.locator('#live-events article').first.inner_text()
     assert p.evaluate("$('chart-timeline').getBoundingClientRect().left >= $('live-charts').getBoundingClientRect().right")
     assert p.evaluate("getComputedStyle($('live-events')).maxHeight==='510px'")
     p.screenshot(path=str(out/'desktop.png'),full_page=True)
     p.set_viewport_size({'width':390,'height':844});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
     assert p.evaluate("getComputedStyle($('live-events')).maxHeight==='170px'")
     p.screenshot(path=str(out/'mobile.png'),full_page=True)
     assert p.locator('#chart-timeline').is_visible()
     assert p.evaluate("$('chart-timeline').getBoundingClientRect().bottom <= $('live-charts').getBoundingClientRect().top")
     p.set_viewport_size({'width':1440,'height':1050})
     quote=store.cache('159516')['quote']
     store.set_setting('workbench:view',dict(id='saved-chart',codes=['159516'],mode='single',period='day',instruments=[quote],indicators=['MA'],adjust='qfq',axis='percent'))
     p.evaluate('refresh()')
     p.locator('#watch-remove').click()
     assert '159516' in p.locator('#remove-title').inner_text()
     p.locator('#confirm-remove').click()
     wait(p,"!watch()&&!state.workbench.view")
     assert p.locator('#watchlist [data-code="159516"]').count()==0
     assert not store.watches() and store.events('159516')
     p.reload();wait(p,"!!state&&!watch()")
     assert p.locator('#watchlist [data-code="159516"]').count()==0
     assert not errors,errors;browser.close()
    result=dict(persistent_timeline=True,newest_first=True,no_market_popup=True,short_observation=True,remove_persists=True,mobile=True,errors=errors)
    (out/'result.json').write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result))
   finally:
    try:
     state=json.load(urlopen(base+'/api/state'));urlopen(Request(base+'/api/shutdown',data=b'{}',headers={'Content-Type':'application/json','X-App-Token':state['csrf']}));child.wait(10)
    except Exception:child.terminate();child.wait(10)
if __name__=='__main__':main()
