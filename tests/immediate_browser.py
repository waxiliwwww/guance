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
     wait(p,"typeof immediateInitialized!=='undefined'&&immediateInitialized&&deskCharts.size===1")
     assert p.locator('#immediate-alert').is_hidden()
     store.event('159516','策略条件',now_cn().isoformat(),'更早同批提醒','older-live','仅记录')
     long='受控提醒：价格变化待研判。'+'附加依据'*100
     event=store.event('159516','策略条件',now_cn().isoformat(),long,'new-live','仅记录')
     p.evaluate('refresh()');p.locator('#immediate-alert').wait_for(state='visible')
     assert p.locator('#immediate-body').inner_text()=='受控提醒：价格变化待研判。'
     p.locator('#immediate-dismiss').click();p.evaluate('refresh()');assert p.locator('#immediate-alert').is_hidden()
     store.event('159516','策略条件',now_cn().isoformat(),long,'second-live','仅记录')
     p.evaluate('refresh()');p.locator('#immediate-view').click()
     p.locator('#immediate-detail').wait_for(state='visible')
     assert p.locator('#immediate-detail-body').is_hidden()
     p.locator('#immediate-detail-evidence summary').click()
     assert p.locator('#immediate-detail-body').inner_text()==long
     assert '尚未找到关联智能体研判' in p.locator('#immediate-detail-status').inner_text()
     p.locator('#immediate-detail-close').click();assert p.locator('#immediate-alert').is_hidden()
     p.evaluate("deskPeriod='day';$('desk-period').value='day';plot()")
     wait(p,"deskCharts.get(selected)?.data.period==='day'")
     wait(p,f"!!deskCharts.get(selected).c.getOverlayById('immediate-event-{event}')")
     # Observe an actual below-to-above transition, independent of today's real prices.
     start=now_cn().replace(hour=9,minute=32,second=0,microsecond=0);hit=start+timedelta(seconds=30)
     store.set_setting('assistant:monitor',{'enabled':True,'updated':start.isoformat()})
     probe=dict(price=1.01,previous=1,high=1.01,low=1,timestamp=start.isoformat())
     mover=Movements(store);mover.track_crossings('159516',probe,start)
     mover.track_crossings('159516',{**probe,'price':1.03,'high':1.03,'timestamp':hit.isoformat()},hit)
     signal=next(e for e in store.events('159516') if e['kind']=='观察条件' and e['body'].startswith('今日走强'))
     p.evaluate('refresh()')
     wait(p,f"deskCharts.get(selected)?.c.getOverlayById('immediate-event-{signal['id']}')?.extendData.title==='今日走强'")
     assert p.evaluate(f"deskCharts.get(selected).c.getOverlayById('immediate-event-{signal['id']}').extendData.slot>0")
     assert '信号跟踪' in p.locator('#signal-tracking').inner_text()
     preview=p.locator('#signal-followup')
     preview.wait_for(state='visible')
     latest=next(e for e in store.events('159516') if e['kind']=='观察条件')
     assert preview.locator('dt').all_text_contents()==['为什么看','接下来等','停止跟踪']
     assert preview.locator('dd').all_text_contents()==[line.split('：',1)[1] for line in latest['body'].splitlines()[1:]]
     assert p.locator('#history-dialog').is_hidden()
     p.locator('summary[aria-label="更多看盘操作"]').click()
     p.locator('#history-open').click()
     p.locator('#live-events article').filter(has_text='今日走强').first.wait_for()
     p.locator('#history-dialog button').first.click()
     p.screenshot(path=str(out/'desktop.png'),full_page=True)
     assert p.locator('#immediate-alert').is_hidden()
     stale=store.event('159516','条件触发','2020-01-02T10:00:00+08:00','历史不弹窗','stale','仅记录');p.evaluate('refresh()');assert p.locator('#immediate-alert').is_hidden()
     p.reload();wait(p,"typeof immediateInitialized!=='undefined'&&immediateInitialized");assert p.locator('#immediate-alert').is_hidden()
     p.clock.install()
     store.event('159516','跟踪方案',now_cn().isoformat(),'受控手机提醒','mobile','仅记录');p.evaluate('refresh()');p.locator('#immediate-alert').wait_for(state='visible')
     p.set_viewport_size({'width':390,'height':844});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth');p.screenshot(path=str(out/'mobile.png'),full_page=True)
     p.clock.fast_forward(12100);assert p.locator('#immediate-alert').is_hidden()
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
    result=dict(new_event_popup=True,chart_marker=True,click_to_chart=True,old_event_suppressed=True,reload_dedup=True,mobile=True,batch_dismiss=True,auto_hide=True,history_on_demand=True,remove_persists=True,real_wechat_delivery=False,automatic_agent=False,errors=errors)
    (out/'result.json').write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result))
   finally:
    try:
     state=json.load(urlopen(base+'/api/state'));urlopen(Request(base+'/api/shutdown',data=b'{}',headers={'Content-Type':'application/json','X-App-Token':state['csrf']}));child.wait(10)
    except Exception:child.terminate();child.wait(10)
if __name__=='__main__':main()
