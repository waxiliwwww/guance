from pathlib import Path
import os,subprocess,json,time,sys
from datetime import date,timedelta
from urllib.request import urlopen,Request
from playwright.sync_api import sync_playwright
out=Path('data/annotations-check');out.mkdir(exist_ok=True);mode=out/'mode.txt';mode.write_text('healthy');base='http://127.0.0.1:18767';python=str(Path('../../outputs/ETFMonitor/.venv/Scripts/python.exe').resolve());day=(date.today()-timedelta(days=1)).isoformat()
child=subprocess.Popen([python,'tests/cache_fixture_server.py','--data',str(out/'database'),'--mode',str(mode)],env={**os.environ,'ETF_TEST_DAY':day},stdout=subprocess.DEVNULL,stderr=open(out/'server.log','a'),creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
def wait(p,expr):
 for _ in range(300):
  if p.evaluate(expr):return
  p.wait_for_timeout(100)
 raise AssertionError(expr)
def mcp(calls):
 r=subprocess.run([python,'tests/workbench_mcp_driver.py',json.dumps(calls)],env={**os.environ,'ETF_BACKEND_PORT':'18767'},capture_output=True,text=True,timeout=60);assert r.returncode==0,r.stderr;return json.loads(r.stdout)
try:
 for _ in range(100):
  try:json.load(urlopen(base+'/api/state',timeout=1));break
  except OSError:time.sleep(.1)
 wb=mcp([('get_workbench',{})])[0];old=wb.get('annotations',[])
 if old:mcp([('save_chart_annotation',dict(code=a['code'],kind=a['kind'],title='',body='',id=a['id'],delete=True)) for a in old])
 with sync_playwright() as pw:
  b=pw.chromium.launch(channel='chrome',headless=True);p=b.new_page(viewport={'width':1440,'height':1050});errors=[];p.on('pageerror',lambda e:errors.append(str(e)));p.goto(base);wait(p,'deskCharts.size===1');p.evaluate("state.briefs={'盘后':{created:state.server_time,leaders:[{code:selected,change:.02,timestamp:state.server_time}]}};state.brief.phase='盘后';renderLiveTimeline()");assert p.locator('.live-timeline').is_hidden()
  calls=[]
  for kind,title,low,high in [('entry_zone','回踩买入关注',-1.5,-1.),('support','参考支撑',.3,.5),('exit_zone','退出参考',2.5,3.)]:calls.append(('save_chart_annotation',dict(code='159516',kind=kind,title=title,body='受控验收：到区间后仍需观察；标注本身不触发交易。',low=low,high=high,reference_date=day,expires=day)))
  calls.append(('save_chart_annotation',dict(code='159516',kind='news',title='受控公告样例',body='受控验收消息，按时间关联，不声称导致涨跌。',source='验收来源',source_url='https://example.com/disclosure',published_at=day+'T09:45:00+08:00')))
  result=mcp(calls);ids=[x['id'] for x in result];p.evaluate('refresh()');wait(p,'state.workbench.annotations.length>=4');wait(p,"state.workbench.annotations.every(a=>deskCharts.get(selected).c.getOverlayById('annotation-'+a.id))");assert p.locator('#live-events').inner_text().find('盘后复盘')<0;assert p.locator('#live-events').inner_text().find('关联消息')>=0;p.screenshot(path=str(out/'zones-news.png'),full_page=True)
  a=next(x for x in result if x['kind']=='news');point=p.evaluate("""id=>{const row=deskCharts.get(selected),a=state.workbench.annotations.find(a=>a.id===id),bars=row.data.bars.filter(b=>!b.placeholder&&!b.auction),bar=bars.find(b=>b.timestamp>=Date.parse(a.published_at)),xy=row.c.convertToPixel({timestamp:bar.timestamp,value:bar.close},{paneId:'candle_pane'}),rect=row.el.getBoundingClientRect();return {x:rect.x+Math.max(8,Math.min(row.el.clientWidth-120,xy.x))+25,y:rect.y+76}}""",a['id']);p.mouse.click(point['x'],point['y']);p.locator('#annotation-dialog').wait_for(state='visible');assert p.locator('#annotation-link').get_attribute('href')=='https://example.com/disclosure';p.screenshot(path=str(out/'news-detail.png'));p.locator('#annotation-close').click()
  p.set_viewport_size({'width':390,'height':844});p.wait_for_timeout(400);assert p.evaluate('document.documentElement.scrollWidth<=innerWidth');p.screenshot(path=str(out/'mobile.png'),full_page=True);assert not errors,errors;b.close()
 (out/'result.json').write_text(json.dumps(dict(errors=errors,mcp_annotations=True,drawn=4,news_click=True,timeline_filtered=True,mobile=True)),encoding='utf-8');print('annotation zones/news/timeline browser PASS')
finally:
 try:
  s=json.load(urlopen(base+'/api/state'));urlopen(Request(base+'/api/shutdown',data=b'{}',headers={'Content-Type':'application/json','X-App-Token':s['csrf']})).read();child.wait(15)
 except OSError:pass
