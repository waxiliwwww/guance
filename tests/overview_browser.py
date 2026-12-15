from playwright.sync_api import sync_playwright
from pathlib import Path
import os,json
out=Path('data/overview-check');out.mkdir(exist_ok=True)
def wait(page,expr):
 for _ in range(450):
  if page.evaluate(expr):return
  page.wait_for_timeout(100)
 raise AssertionError(expr)
with sync_playwright() as p:
 b=p.chromium.launch(channel='chrome',headless=True);page=b.new_page(viewport={'width':1440,'height':1050});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.goto(os.environ.get('ETF_TEST_URL','http://127.0.0.1:18766'))
 wait(page,"document.querySelector('#market-summary').dataset.ready===selected&&deskCharts.size===1")
 assert page.locator('#market-summary').inner_text().count('近5日')==1
 assert not page.locator('.quote-facts').is_visible() and not page.locator('#desk-facts').is_visible()
 assert page.locator('#period-returns').inner_text()==''
 initial=page.locator('#market-summary').inner_text()
 page.get_by_role('button',name='行情详情 ›').click();assert page.locator('#book-dialog').is_visible();assert '昨收' in page.locator('.quote-detail').inner_text();page.locator('[data-close="book-dialog"]').click()
 page.screenshot(path=str(out/'desktop.png'),full_page=True)
 page.locator('[data-period-shortcut="week"]').click();wait(page,"deskCharts.get(selected)?.data.period==='week'");assert page.locator('#market-summary').inner_text()==initial
 page.locator('[data-period-shortcut="intraday"]').click();wait(page,"deskCharts.get(selected)?.data.period==='intraday'")
 page.locator('#compare-view').click();wait(page,'deskCharts.size===3');assert not page.locator('#compare-picks').is_visible()
 page.locator('#compare-selection summary').click();assert page.locator('#compare-picks').is_visible();page.locator('#compare-selection summary').click()
 page.screenshot(path=str(out/'compare.png'),full_page=True)
 page.locator('#compare-view').click();wait(page,'deskCharts.size===1');page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(800)
 assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
 page.get_by_role('button',name='行情详情 ›').click();assert page.locator('#book-dialog').is_visible();page.locator('[data-close="book-dialog"]').click();page.screenshot(path=str(out/'mobile.png'),full_page=True)
 # Missing comparisons cannot look like zero turnover change or leave another symbol's data.
 page.route('**/api/overview?*',lambda r:r.fulfill(content_type='application/json',body='{"code":"518880","date":"2026-12-10","returns":{},"activity":null,"errors":{"activity":"缺少昨日同刻数据"}}'))
 page.locator('.watch[data-code="518880"]').click();wait(page,"document.querySelector('#market-summary').dataset.ready==='518880'")
 assert '—' in page.locator('#market-summary').inner_text();assert '+0.00%' not in page.locator('#market-summary').inner_text()
 assert not errors,errors
 (out/'result.json').write_text(json.dumps({'errors':errors,'checks':['raw quotes accessed by clicking price','fixed 5/20 trading day horizons across periods','compare selection in menu','mobile no overflow','missing comparison not zero','real screenshot']},ensure_ascii=False,indent=2),encoding='utf-8');b.close()
print('PASS overview and page density')
