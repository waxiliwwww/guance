from playwright.sync_api import sync_playwright
from pathlib import Path
import json,os
out=Path('data/auction-check');out.mkdir(exist_ok=True)
def wait(page,expr,timeout=45000):
 for _ in range(timeout//100):
  if page.evaluate(expr):return
  page.wait_for_timeout(100)
 raise AssertionError(expr)

with sync_playwright() as p:
 b=p.chromium.launch(channel='chrome',headless=True);page=b.new_page(viewport={'width':1440,'height':1050});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto(os.environ.get('ETF_TEST_URL','http://127.0.0.1:18766'))
 page.wait_for_selector('.auction-strip[data-date]',timeout=45000)
 page.locator('.auction-heading').click()
 assert page.locator('.auction-strip circle').count()>=10
 page.locator('[data-indicator="BOLL"]').click()
 page.wait_for_selector('.auction-strip[data-date]');page.wait_for_timeout(1000)
 assert page.evaluate("indicatorLine('BOLL','upper').style==='dashed' && indicatorLine('MA','ma5').color!==indicatorLine('MA','ma10').color")
 page.screenshot(path=str(out/'single.png'),full_page=True)
 page.locator('#compare-view').click()
 wait(page,"document.querySelectorAll('.auction-strip[data-date]').length===3",timeout=45000)
 dates=page.locator('.auction-strip').evaluate_all('(els)=>els.map(e=>({date:e.dataset.date,points:e.dataset.points}))')
 page.wait_for_timeout(800);page.screenshot(path=str(out/'compare.png'),full_page=True)
 page.locator('#compare-view').click();page.wait_for_selector('.auction-strip[data-date]')
 page.locator('.auction-content').evaluate('(e)=>e.open=true')
 page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(1200)
 width=page.locator('.auction-strip svg').evaluate('(e)=>({view:e.viewBox.baseVal.width,actual:e.getBoundingClientRect().width})')
 assert abs(width['view']-width['actual'])<4,width
 page.screenshot(path=str(out/'mobile.png'),full_page=True)
 page.locator('#desk-period').select_option('day');page.wait_for_timeout(1000);assert not page.locator('.auction-strip').is_visible()
 # A dedicated source failure must not remove the continuous-session chart.
 page.route('**/api/auction?*',lambda r:r.fulfill(status=502,content_type='application/json',body='{"error":"source unavailable"}'))
 page.locator('#desk-period').select_option('intraday');wait(page,"document.querySelector('.auction-strip').textContent.includes('暂不可用')")
 wait(page,'deskCharts.size===1');assert page.locator('.live-canvas canvas').count()>0
 page.unroute('**/api/auction?*');page.evaluate('plot()');page.wait_for_selector('.auction-strip[data-date]')
 assert not errors,errors
 (out/'result.json').write_text(json.dumps({'dates':dates,'errors':errors,'mobile_svg_width':width,'checks':['real auction for three ETFs','BOLL dashed and distinct MA palette','mobile readable labels','day hides auction','auction failure preserves price chart']},ensure_ascii=False,indent=2),encoding='utf-8');b.close()
print('PASS real auction and line styles')
