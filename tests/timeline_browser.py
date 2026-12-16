from playwright.sync_api import sync_playwright
from pathlib import Path
import json,os
out=Path('data/timeline-check');out.mkdir(exist_ok=True)
with sync_playwright() as p:
 b=p.chromium.launch(channel='chrome',headless=True);page=b.new_page(viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.goto(os.environ.get('ETF_TEST_URL','http://127.0.0.1:18766'))
 for _ in range(300):
  if page.evaluate('typeof state!=="undefined" && state?.watches.length'):break
  page.wait_for_timeout(100)
 page.evaluate('window.savedLiveState=structuredClone(state)')
 page.locator('#chart-timeline').wait_for(state='visible')
 # Controlled display records only; never written to the service.
 page.evaluate('''()=>{const code=selected;instrumentEvents.delete(code);const date=state.server_time.slice(0,10);const stamp=t=>date+'T'+t+':00+08:00';const lead={code,name:'测试ETF',change:-.01,timestamp:stamp('09:15')};state.brief={phase:'盘后',nodes:[]};state.briefs={'盘前':{created:stamp('09:15'),leaders:[lead]},'盘后':{created:stamp('15:10'),leaders:[{...lead,change:.02,timestamp:stamp('15:00')} ]}};state.workbench={annotations:[],plans:[]};state.watches.find(w=>w.code===code).data.quote=null;state.events=[{id:1,code,created:stamp('10:20'),kind:'涨跌幅条件',body:'涨跌幅达到 +2%',delivery:'仅记录'}];renderLiveTimeline()}''')
 assert page.locator('.live-timeline h2').inner_text()=='时间线'
 assert page.locator('.timeline-item time').count()==0
 page.evaluate("document.getElementById('toggle-observations').click()")
 assert page.locator('.timeline-item time').all_inner_texts()==['10:20']
 assert page.locator('.event-type').count()==0
 assert page.locator('.citation').count()==0
 page.evaluate('renderLiveTimeline()');assert page.locator('.source-note').count()==0
 page.evaluate("state.events.push({...state.events[0],id:2,created:state.events[0].created.replace('10:20','10:35'),body:'后续跟进'});renderLiveTimeline()")
 assert page.locator('.timeline-item time').all_inner_texts()==['10:35','10:20'];assert page.locator('.source-note').count()==0
 page.screenshot(path=str(out/'controlled-timeline.png'),full_page=True)
 page.set_viewport_size({'width':390,'height':844});page.emulate_media(reduced_motion='reduce');page.locator('.live-timeline').scroll_into_view_if_needed();assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.screenshot(path=str(out/'controlled-mobile.png'),full_page=True)
 page.evaluate('state=savedLiveState;renderLiveTimeline()');page.set_viewport_size({'width':1440,'height':1000});page.wait_for_timeout(900);page.screenshot(path=str(out/'live-timeline.png'),full_page=True)
 assert not errors,errors
 (out/'result.json').write_text(json.dumps({'errors':errors,'checks':['only actionable events; routine phase snapshots excluded','short observation without debug citation','refresh preserves observation','new record inserted in order without replacing history','mobile and reduced motion','live state restored']},ensure_ascii=False,indent=2),encoding='utf-8');b.close()
print('PASS timeline order, citations, refresh, mobile and actual live view')
