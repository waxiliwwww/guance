from playwright.sync_api import sync_playwright
from pathlib import Path
import os,json
out=Path('data/sidebar-check');out.mkdir(exist_ok=True)
def wait(page,expr):
 for _ in range(400):
  if page.evaluate(expr):return
  page.wait_for_timeout(100)
 raise AssertionError(expr)
with sync_playwright() as p:
 b=p.chromium.launch(channel='chrome',headless=True);page=b.new_page(viewport={'width':1440,'height':1050});errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto(os.environ.get('ETF_TEST_URL','http://127.0.0.1:18766'));wait(page,'typeof deskCharts!=="undefined"&&deskCharts.size===1')
 for width in [1440,820,701]:
  page.set_viewport_size({'width':width,'height':1050});page.wait_for_timeout(500)
  left=page.locator('.list-panel').bounding_box();right=page.locator('.detail-panel').bounding_box()
  assert left['x']+left['width']<=right['x'] and abs(left['y']-right['y'])<5,(width,left,right)
  assert page.locator('#zoom-in').evaluate("e=>!!e.closest('.live-chart')")
  assert not page.locator('.desk-controls .zoom-buttons').count()
  assert page.evaluate("[...deskCharts.values()].every(r=>{const p=r.c.getDom('candle_pane').getBoundingClientRect(),z=r.el.closest('.chart-stage').querySelector('.chart-zoom').getBoundingClientRect();return z.top>p.top && z.bottom<p.bottom && z.right<p.right})")
 page.set_viewport_size({'width':1440,'height':1050});page.locator('[data-period-shortcut="day"]').click();wait(page,"deskCharts.get(selected)?.data.period==='day'")
 before=page.evaluate('deskCharts.get(selected).c.getBarSpace()');page.locator('#zoom-in').click();page.wait_for_timeout(150);assert page.evaluate('deskCharts.get(selected).c.getBarSpace()')>before
 page.locator('#compare-view').click();wait(page,'deskCharts.size===3');page.wait_for_timeout(500)
 before=page.evaluate('Object.fromEntries([...deskCharts].map(([code,r])=>[code,r.c.getBarSpace()]))');target=page.locator('[data-chart-zoom="1.25"]').nth(1);code=target.get_attribute('data-code');target.click();page.wait_for_timeout(200);after=page.evaluate('Object.fromEntries([...deskCharts].map(([code,r])=>[code,r.c.getBarSpace()]))');assert after[code]>before[code] and all(after[k]==before[k] for k in before if k!=code),(before,after)
 assert page.evaluate("[...deskCharts.values()].every(r=>{const p=r.c.getDom('candle_pane').getBoundingClientRect(),z=r.el.closest('.chart-stage').querySelector('.chart-zoom').getBoundingClientRect();return z.top>p.top && z.bottom<p.bottom})")
 page.screenshot(path=str(out/'compare.png'),full_page=True)
 page.locator('#compare-view').click();wait(page,'deskCharts.size===1');page.locator('[data-period-shortcut="intraday"]').click();wait(page,"deskCharts.get(selected)?.data.period==='intraday'");page.wait_for_timeout(400);page.screenshot(path=str(out/'desktop.png'),full_page=True)
 page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(500)
 assert not page.locator('.list-panel').is_visible();assert page.locator('.detail-panel').bounding_box()['y']<150
 page.locator('#watchlist-toggle').click();page.wait_for_timeout(220);assert page.locator('.list-panel').is_visible();page.screenshot(path=str(out/'mobile-open.png'),full_page=True)
 page.locator('#watchlist .watch').nth(1).click();wait(page,"selected==='518880'");page.wait_for_timeout(220);assert not page.locator('.list-panel').is_visible();page.wait_for_timeout(400)
 assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.screenshot(path=str(out/'mobile.png'),full_page=True)
 page.locator('#watchlist-toggle').click();page.keyboard.press('Escape');page.wait_for_timeout(220);assert not page.locator('.list-panel').is_visible()
 assert not errors,errors
 (out/'result.json').write_text(json.dumps({'errors':errors,'checks':['left watchlist at 1440/820/701','mobile left drawer and selection','chart-local zoom buttons','independent comparison zoom']},indent=2),encoding='utf-8');b.close()
print('PASS left watchlist and chart zoom')
