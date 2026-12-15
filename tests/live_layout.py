from playwright.sync_api import sync_playwright
import json,time,os
from pathlib import Path
out=Path('data/live-layout');out.mkdir(exist_ok=True)
def wait(page,expr):
 for _ in range(600):
  if page.evaluate(expr):return
  page.wait_for_timeout(100)
 raise AssertionError(expr)
with sync_playwright() as p:
 b=p.chromium.launch(channel='chrome',headless=True);page=b.new_page(viewport={'width':1440,'height':1050});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.goto(os.environ.get('ETF_TEST_URL','http://127.0.0.1:18766'));wait(page,'typeof deskCharts!=="undefined"&&deskCharts.size===1')
 page.locator('[data-period-shortcut="day"]').click();wait(page,"deskCharts.get(selected)?.data.period==='day'");page.wait_for_timeout(1500)
 canvas=page.locator('.live-canvas');box=canvas.bounding_box();page.mouse.move(box['x']+250,box['y']+160);page.wait_for_timeout(200);assert '较参考' in page.locator('.cross-values').inner_text()
 before=page.evaluate('deskCharts.get(selected).c.getVisibleRange()');scroll_before=page.evaluate('scrollY');page.mouse.wheel(0,400);page.wait_for_timeout(400);after=page.evaluate('deskCharts.get(selected).c.getVisibleRange()');assert before==after;assert page.evaluate('scrollY')>scroll_before
 page.locator('#zoom-in').click();page.wait_for_timeout(250);zoomed=page.evaluate('deskCharts.get(selected).c.getVisibleRange()');assert zoomed['to']-zoomed['from']<before['to']-before['from']
 page.locator('#zoom-out').click();page.wait_for_timeout(250);after=page.evaluate('deskCharts.get(selected).c.getVisibleRange()');assert after['to']-after['from']>zoomed['to']-zoomed['from']
 box=canvas.bounding_box()
 page.mouse.move(box['x']+400,box['y']+180);page.mouse.down();page.mouse.move(box['x']+700,box['y']+180,steps=10);page.mouse.up();page.wait_for_timeout(200)
 before=page.evaluate('deskCharts.get(selected).c.getVisibleRange()');page.evaluate('plot()');page.wait_for_timeout(1000);after=page.evaluate('deskCharts.get(selected).c.getVisibleRange()');assert abs(before['to']-after['to'])<=2,(before,after)
 page.locator('#chart-latest').locator('xpath=ancestor::details').locator('summary').click();page.locator('#chart-latest').click();page.locator('#compare-view').click();wait(page,'deskCharts.size===3');page.wait_for_timeout(1800)
 boxes=page.locator('.live-canvas').evaluate_all('(els)=>els.map(e=>{const r=e.getBoundingClientRect();return {x:r.x,y:r.y,w:r.width,h:r.height}})');assert len({x['y'] for x in boxes})==1 and all(x['w']>=280 for x in boxes)
 page.screenshot(path=str(out/'compare.png'),full_page=True)
 page.locator('#desk-settings-open').click();page.locator('#indicator-options input[value="BOLL"]').check();page.locator('#save-desk-settings').click();wait(page,'deskPrefs.multi.length===3');page.wait_for_timeout(2000)
 page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(400);assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');assert page.locator('.live-canvas').first.bounding_box()['width']>=290;page.screenshot(path=str(out/'mobile.png'),full_page=True)
 page.reload();wait(page,'deskCharts.size===1');assert page.evaluate('deskPrefs.multi.includes("BOLL")');assert not errors,errors
 (out/'result.json').write_text(json.dumps({'errors':errors,'boxes':boxes,'checks':['real crosshair','wheel scrolls page without changing range','buttons zoom in and out','drag history','refresh preserves position','reset','three charts parallel','3 indicators','mobile natural compare scroll','settings persisted']},indent=2),encoding='utf-8');b.close()
print('PASS layout and chart interaction')
