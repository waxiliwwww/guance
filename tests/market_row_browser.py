from playwright.sync_api import sync_playwright
from pathlib import Path
import os,json,sys
from urllib.parse import urlparse,parse_qs
from datetime import datetime
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
out=Path('data/market-row-check');out.mkdir(exist_ok=True)
def wait(p,expr):
 for _ in range(500):
  if p.evaluate(expr):return
  p.wait_for_timeout(100)
 raise AssertionError(expr)
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome',headless=True);p=b.new_page(viewport={'width':1440,'height':1050});errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 if os.environ.get('ETF_RECORDED_CHARTS')=='1':
  from etfmonitor.storage import Store
  from etfmonitor.desk import indicators
  from etfmonitor.market import CN
  store=Store('data/live-test');recorded={}
  for w in store.watches():
   cached=store.cache(w['code']);bars=[{**r,'timestamp':int(datetime.fromisoformat(r['date'][:10]+'T15:00:00').replace(tzinfo=CN).timestamp()*1000)} for r in cached['bars']]
   recorded[w['code']]=dict(code=w['code'],period='day',adjust='qfq',source='腾讯公开日线：本机保存记录，仅隔离测试夹具',kind='已记录日K',bars=bars,indicators=indicators(bars),last_bar_may_be_incomplete=True)
  def chart_route(route):
   query=parse_qs(urlparse(route.request.url).query);code=query['code'][0]
   if code in recorded:route.fulfill(json=recorded[code])
   else:route.continue_()
  p.route('**/api/chart?**',chart_route);p.add_init_script("localStorage.setItem('etf-chart-period','day')")
 p.goto(os.environ.get('ETF_TEST_URL','http://127.0.0.1:18766'));wait(p,'document.querySelectorAll(".market-card").length===4&&deskCharts.size>0')
 cards=p.locator('.market-card');ys=[cards.nth(i).bounding_box()['y'] for i in range(4)];assert max(ys)-min(ys)<2;assert p.locator('.market-top').bounding_box()['y']+p.locator('.market-top').bounding_box()['height']<=p.locator('.detail-panel').bounding_box()['y']
 # Resize the main pane through the chart API; the same ResizeObserver handles user pane dragging.
 p.evaluate("deskCharts.get(selected).c.setPaneOptions({id:'candle_pane',height:460})");p.wait_for_timeout(600)
 assert p.evaluate("[...deskCharts.values()].every(r=>{const a=r.c.getDom('candle_pane').getBoundingClientRect(),z=r.el.closest('.chart-stage').querySelector('.chart-zoom').getBoundingClientRect();return z.bottom<a.bottom&&z.bottom>a.bottom-50})")
 p.screenshot(path=str(out/'desktop.png'),full_page=True)
 # Check each comparison chart independently using the recorded instrument's own OHLC.
 p.locator('#compare-view').click();wait(p,'deskCharts.size===3');p.wait_for_timeout(500)
 assert p.evaluate("[...deskCharts.values()].every(r=>{const a=r.c.getDom('candle_pane').getBoundingClientRect(),z=r.el.closest('.chart-stage').querySelector('.chart-zoom').getBoundingClientRect();return z.top>a.top&&z.bottom<a.bottom})")
 before=p.evaluate('Object.fromEntries([...deskCharts].map(([code,r])=>[code,r.c.getBarSpace()]))');button=p.locator('[data-chart-zoom="1.25"]').nth(1);code=button.get_attribute('data-code');button.click();p.wait_for_timeout(100);after=p.evaluate('Object.fromEntries([...deskCharts].map(([code,r])=>[code,r.c.getBarSpace()]))');assert after[code]>before[code] and all(after[k]==before[k] for k in before if k!=code)
 p.locator('#compare-view').click();cards.nth(3).click();wait(p,"selected==='sh000300'");p.screenshot(path=str(out/'index.png'),full_page=True)
 p.set_viewport_size({'width':390,'height':844});p.wait_for_timeout(500);assert p.evaluate('document.documentElement.scrollWidth<=innerWidth');assert p.locator('#market-cards').evaluate('e=>e.scrollWidth<=e.clientWidth');p.screenshot(path=str(out/'mobile.png'),full_page=True)
 p.evaluate("api('/api/workbench/view',{clear:true})");assert not errors,errors;(out/'result.json').write_text(json.dumps(dict(recorded_chart_fixture=os.environ.get('ETF_RECORDED_CHARTS')=='1',cards=4,main_pane_zoom=True,card_click=True,mobile=True,errors=errors)),encoding='utf-8');b.close()
