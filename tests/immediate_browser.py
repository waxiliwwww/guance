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
    store=Store(db);stamp=now_cn().replace(hour=9,minute=30,second=0,microsecond=0).isoformat();old=store.event('159516','条件触发',stamp,'此前已有提醒','baseline','仅记录')
    with sync_playwright() as pw:
     browser=pw.chromium.launch(channel='chrome',headless=True);p=browser.new_page(viewport={'width':1440,'height':1050});errors=[];p.on('pageerror',lambda e:errors.append(str(e)));p.goto(base)
     wait(p,"!!state && deskCharts.size===1")
     assert p.locator('#chart-timeline').is_visible()
     assert p.locator('#immediate-alert').count()==0
     trigger=now_cn().replace(hour=14,minute=15,second=36,microsecond=0)
     episode,event=store.open_observation('159516',trigger.date().isoformat(),
      dict(price=.561,value=.545,width=.016972962745303112),trigger.isoformat(),
      '测试标的\n接近支撑\n现价 0.561；支撑 0.545 ± 0.017\n依据：原始行情隐去\n冻结事件：隐去')
     start=now_cn().replace(hour=9,minute=32,second=0,microsecond=0)
     store.set_setting('assistant:monitor',{'enabled':True,'updated':start.isoformat()})
     probe=dict(price=1.01,previous=1,high=1.01,low=1,timestamp=start.isoformat())
     mover=Movements(store);mover.track_crossings('159516',probe,start)
     hit=start+timedelta(seconds=30)
     mover.track_crossings('159516',{**probe,'price':1.03,'high':1.03,'timestamp':hit.isoformat()},hit)
     # The fixture has only 09:30, 10:00 and 15:00 ticks. Use its daily bar
     # for historical events at 09:32 and 14:15, not placeholder minutes.
     p.locator('[data-period-shortcut="day"]').click()
     wait(p,"deskCharts.get(selected)?.data.period==='day'")
     p.evaluate('refresh()')
     row=p.locator('#live-events article').filter(has_text='进入观察区')
     assert row.count()==0 and not p.locator('#live-events article').filter(has_text='今日走强').count()
     p.evaluate("document.getElementById('toggle-observations').click()")
     row.wait_for(timeout=5000);assert '报价 0.561 · 距支撑 0.016' in row.inner_text()
     assert '0.528–0.562' not in row.inner_text()
     no_overlay="""()=>{
      const c=deskCharts.get(selected)?.c;
      return !!c&&!c.getOverlayById('current-support')&&!c.getIndicatorByPaneId('candle_pane','support_observation_bounds');
     }"""
     assert p.evaluate(no_overlay)
     assert not p.locator('#collapse-support').is_visible()
     detail=p.locator('#support-detail')
     row.get_by_role('button',name='进入观察区').click()
     detail.wait_for(state='visible')
     assert '14:15:36' in detail.inner_text() and '0.528–0.562' in detail.inner_text()
     assert p.evaluate(no_overlay)
     detail.get_by_role('button',name='在图上看区间').click()
     assert not detail.is_visible()
     assert p.locator('#collapse-support').is_visible()
     assert row.locator('.citation').count()==0
     assert '冻结事件' not in row.inner_text()
     assert '依据' not in row.inner_text()
     p.locator('#live-events article').filter(has_text='今日走强').wait_for()
     assert p.evaluate("deskCharts.get(selected).c.getOverlayById('current-support').extendData.triggerLabel==='14:15 报价 0.561'")
     assert p.evaluate("deskCharts.get(selected).c.getOverlayById('current-support').points[0].value===0.545")
     assert '进入观察区' in p.locator('#live-events article').first.inner_text()
     assert p.evaluate("$('chart-timeline').getBoundingClientRect().left >= $('live-charts').getBoundingClientRect().right")
     p.locator('#quick-indicators [data-indicator="BOLL"]').click()
     wait(p,"deskCharts.get(selected)?.settingsKey.includes('BOLL')")
     assert p.evaluate("new Set(['ma5','ma10','ma20','ma60'].map(k=>indicatorLine('MA',k).color)).size===4")
     assert p.evaluate("chartStyle(true).candle.area.lineSize===1.8 && chartStyle(true).candle.area.lineColor==='#daefff' && indicatorLine('BOLL','upper').style==='dashed'")
     assert p.evaluate("""()=>{
      const overlay=deskCharts.get(selected).c.getOverlayById('current-support');
      const circles=overlay.createPointFigures({
       coordinates:[{x:170,y:145},{x:170,y:170},{x:170,y:84},{x:170,y:90}],bounding:{width:400,height:300},overlay
      }).filter(mark=>mark.type==='circle');
      return circles.length===3 && circles[0].attrs.r>circles[1].attrs.r
          && circles[1].attrs.r>circles[2].attrs.r
          && circles[0].ignoreEvent && circles[1].ignoreEvent && !circles[2].ignoreEvent;
     }""")
     aligned="""()=>{
      const box=id=>$(id).getBoundingClientRect(),chart=box('live-charts'),timeline=box('chart-timeline'),
            watch=box('watch-sidebar'),workspace=document.querySelector('.detail-panel').getBoundingClientRect();
      return Math.abs(chart.top-timeline.top)<2 && Math.abs(($('decision-focus').hidden?chart:box('decision-focus')).bottom-timeline.bottom)<2
          && Math.abs(watch.top-workspace.top)<2 && Math.abs(watch.bottom-workspace.bottom)<2
          && getComputedStyle($('live-events')).overflowY==='auto';
     }"""
     wait(p,aligned,seconds=6)
     before=p.locator('#chart-timeline').bounding_box()['height']
     p.locator('#desk-settings-open').click()
     p.locator('#indicator-options input[value="KDJ"]').check()
     p.locator('#save-desk-settings').click()
     wait(p,"deskCharts.get(selected)?.settingsKey.includes('KDJ')")
     wait(p,aligned,seconds=6)
     assert p.locator('#chart-timeline').bounding_box()['height']>before+100
     wait(p,"""()=>{
      const c=deskCharts.get(selected).c, pane=c.getDom('candle_pane');
      const bounds=c.getIndicatorByPaneId('candle_pane','support_observation_bounds');
      const y=c.convertToPixel({value:.5280270372546969},{paneId:'candle_pane'}).y;
      return bounds?.result.some(r=>Math.abs(r.low-.5280270372546969)<1e-8&&Math.abs(r.high-.5619729627453032)<1e-8)
          &&y>0&&y<pane.getBoundingClientRect().height;
     }""")
     p.locator('#live-charts').evaluate("el=>el.scrollIntoView({block:'start'})")
     p.evaluate("()=>{const c=deskCharts.get(selected).c;c.setOffsetRightDistance(185);c.scrollToRealTime(0)}")
     p.wait_for_timeout(200)
     point=p.evaluate("""()=>{
      const c=deskCharts.get(selected).c, rect=c.getDom('candle_pane').getBoundingClientRect();
      const overlay=c.getOverlayById('current-support');
      const quote=c.convertToPixel(overlay.points[3],{paneId:'candle_pane'});
      const support=c.convertToPixel(overlay.points[0],{paneId:'candle_pane'});
      if(Math.abs(quote.x-support.x)>1||quote.y>=support.y)throw Error('报价和支撑坐标不匹配');
      const marks=overlay.createPointFigures({coordinates:overlay.points.map(p=>c.convertToPixel(p,{paneId:'candle_pane'})),
       bounding:{width:rect.width,height:rect.height},overlay});
      const label=marks.find(mark=>mark.type==='text'&&mark.attrs.text==='支撑中线 0.545');
      const observed=marks.find(mark=>mark.type==='text'&&mark.attrs.text==='14:15 报价 0.561');
      if(!label||!observed||label.attrs.y!==support.y||observed.attrs.y!==quote.y)throw Error('标签不在各自的价格线上');
      return {x:rect.left+quote.x,y:rect.top+quote.y};
     }""")
     p.mouse.click(point['x'],point['y'])
     detail=p.locator('#support-detail')
     detail.wait_for(state='visible',timeout=4000)
     assert '14:15:36' in detail.inner_text()
     assert '0.528–0.562' in detail.inner_text() and '支撑中线' in detail.inner_text()
     assert '0.561' in detail.inner_text()
     assert '依据' not in detail.inner_text() and '冻结' not in detail.inner_text()
     detail.get_by_role('button',name='关闭').click()
     p.locator('#collapse-support').click()
     wait(p,no_overlay)
     assert not p.locator('#collapse-support').is_visible()
     p.screenshot(path=str(out/'desktop.png'),full_page=True)
     p.set_viewport_size({'width':390,'height':844});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
     assert p.evaluate("getComputedStyle($('live-events')).maxHeight==='240px'")
     p.screenshot(path=str(out/'mobile.png'),full_page=True)
     assert p.locator('#chart-timeline').is_visible()
     assert p.evaluate("$('chart-timeline').getBoundingClientRect().top >= $('live-charts').getBoundingClientRect().bottom")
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
    result=dict(progressive_disclosure=True,support_axis_coordinates=True,support_dot_glow=True,aligned_panels=True,indicator_contrast=True,support_chart_label=True,brief_support_dialog=True,persistent_timeline=True,newest_first=True,no_market_popup=True,short_observation=True,remove_persists=True,mobile=True,errors=errors)
    (out/'result.json').write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result))
   finally:
    try:
     state=json.load(urlopen(base+'/api/state'));urlopen(Request(base+'/api/shutdown',data=b'{}',headers={'Content-Type':'application/json','X-App-Token':state['csrf']}));child.wait(10)
    except Exception:child.terminate();child.wait(10)
if __name__=='__main__':main()
