from playwright.sync_api import sync_playwright
from pathlib import Path
import json,os
out=Path('data/compact-check');out.mkdir(exist_ok=True)
with sync_playwright() as p:
 b=p.chromium.launch(channel='chrome',headless=True);page=b.new_page(viewport={'width':1440,'height':1000});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.goto(os.environ.get('ETF_TEST_URL','http://127.0.0.1:18766'))
 for _ in range(300):
  if page.evaluate('typeof deskCharts!=="undefined" && deskCharts.size===1'):break
  page.wait_for_timeout(100)
 page.wait_for_timeout(1200)
 def chart_top():return page.locator('.live-canvas').first.bounding_box()['y']
 assert chart_top()<330,chart_top()
 # Verify the criterion rejects the previous type of explanatory blocks above charts.
 page.evaluate("()=>{const n=document.createElement('div');n.id='noise-regression';n.style.height='240px';document.querySelector('#live-charts').before(n)}")
 assert chart_top()>330
 page.evaluate("document.querySelector('#noise-regression').remove()")
 assert chart_top()<330
 desktop_top=chart_top()
 assert not page.locator('#remove').is_visible() and not page.locator('#groups-open').is_visible()
 page.screenshot(path=str(out/'desktop.png'),full_page=True)
 page.locator('#book-open').locator('xpath=ancestor::details').locator('summary').click();page.locator('#book-open').click();assert page.locator('#book-dialog').is_visible();page.locator('[data-close="book-dialog"]').click()
 page.locator('#price-rule-open').locator('xpath=ancestor::details').locator('summary').click();page.locator('#price-rule-open').click();assert page.locator('#price-rule-dialog').is_visible();page.locator('[data-close="price-rule-dialog"]').click()
 page.locator('#compare-view').click();page.wait_for_timeout(2000);assert page.locator('.live-chart').count()==3;page.screenshot(path=str(out/'compare.png'),full_page=True)
 page.locator('#compare-view').click();page.wait_for_timeout(600);assert page.locator('.live-chart').count()==1
 page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(500);assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.screenshot(path=str(out/'mobile.png'),full_page=True)
 assert not errors,errors
 (out/'result.json').write_text(json.dumps({'errors':errors,'desktop_chart_top':desktop_top,'checks':['chart priority regression detects explanatory clutter','secondary actions accessible in menus','reminder accessible','single compare toggle','mobile no overflow']},ensure_ascii=False,indent=2),encoding='utf-8');b.close()
print('PASS compact live interface')
