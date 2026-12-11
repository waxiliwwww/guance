"""Only the new alert flow; isolated persisted events, no notification sender."""
import os,json,sys,tempfile,subprocess,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from etfmonitor.storage import Store
from etfmonitor.market import now_cn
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
     wait(p,"typeof immediateInitialized!=='undefined'&&immediateInitialized&&deskCharts.size===1")
     assert p.locator('#immediate-alert').is_hidden()
     event=store.event('159516','策略条件',now_cn().isoformat(),'受控提醒：价格变化待研判；不是实盘信号','new-live','仅记录')
     p.evaluate('refresh()');p.locator('#immediate-alert').wait_for(state='visible');assert '尚未找到关联智能体研判' in p.locator('#immediate-status').inner_text()
     p.locator('#immediate-view').click();p.locator('#immediate-detail').wait_for(state='visible');assert '受控提醒' in p.locator('#immediate-detail-body').inner_text();p.locator('#immediate-detail-close').click()
     p.evaluate("deskPeriod='day';$('desk-period').value='day';plot()")
     wait(p,"deskCharts.get(selected)?.data.period==='day'")
     wait(p,f"!!deskCharts.get(selected).c.getOverlayById('immediate-event-{event}')")
     p.screenshot(path=str(out/'desktop.png'),full_page=True)
     p.locator('#immediate-dismiss').click();p.evaluate('refresh()');assert p.locator('#immediate-alert').is_hidden()
     stale=store.event('159516','条件触发','2020-01-02T10:00:00+08:00','历史不弹窗','stale','仅记录');p.evaluate('refresh()');assert p.locator('#immediate-alert').is_hidden()
     p.reload();wait(p,"typeof immediateInitialized!=='undefined'&&immediateInitialized");assert p.locator('#immediate-alert').is_hidden()
     store.event('159516','跟踪方案',now_cn().isoformat(),'受控手机提醒','mobile','仅记录');p.evaluate('refresh()');p.locator('#immediate-alert').wait_for(state='visible')
     p.set_viewport_size({'width':390,'height':844});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth');p.screenshot(path=str(out/'mobile.png'),full_page=True)
     assert not errors,errors;browser.close()
    result=dict(new_event_popup=True,chart_marker=True,click_to_chart=True,old_event_suppressed=True,reload_dedup=True,mobile=True,real_wechat_delivery=False,automatic_agent=False,errors=errors)
    (out/'result.json').write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result))
   finally:
    try:
     state=json.load(urlopen(base+'/api/state'));urlopen(Request(base+'/api/shutdown',data=b'{}',headers={'Content-Type':'application/json','X-App-Token':state['csrf']}));child.wait(10)
    except Exception:child.terminate();child.wait(10)
if __name__=='__main__':main()
