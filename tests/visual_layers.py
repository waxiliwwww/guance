from playwright.sync_api import sync_playwright
from pathlib import Path
import os,json
out=Path('data/layers-check');out.mkdir(exist_ok=True)
def wait(page,expr):
 for _ in range(450):
  if page.evaluate(expr):return
  page.wait_for_timeout(100)
 raise AssertionError(expr)
with sync_playwright() as p:
 b=p.chromium.launch(channel='chrome',headless=True);page=b.new_page(viewport={'width':1440,'height':1050});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.goto(os.environ.get('ETF_TEST_URL','http://127.0.0.1:18766'));wait(page,'typeof deskCharts!=="undefined"&&deskCharts.size===1');wait(page,"document.querySelector('#market-summary').dataset.ready===selected")
 name=page.locator('#name').bounding_box();price=page.locator('#price').bounding_box();assert abs(price['x']-name['x'])<5 and 0<=price['y']-(name['y']+name['height'])<35,(name,price)
 assert '亿' in page.locator('#market-summary').inner_text()
 for entry in ['搜索股票 / ETF','行情详情 ›','指标设置','对比']:
  assert page.get_by_role('button',name=entry,exact=True).is_visible(),entry
 page.get_by_role('button',name='行情详情 ›').click();assert page.locator('#book-dialog').is_visible();page.locator('[data-close="book-dialog"]').click()
 for label,inds in [('base',['VOL']),('ma',['MA','VOL']),('boll',['MA','BOLL','VOL'])]:
  page.get_by_role('button',name='指标设置',exact=True).click()
  for field in page.locator('#indicator-options input').all():field.set_checked(field.get_attribute('value') in inds)
  page.locator('#save-desk-settings').click();page.wait_for_timeout(900);page.screenshot(path=str(out/(label+'.png')),full_page=True)
 page.locator('[data-period-shortcut="day"]').click();wait(page,"deskCharts.get(selected)?.data.period==='day'");page.wait_for_timeout(500);page.screenshot(path=str(out/'day.png'),full_page=True)
 page.locator('#compare-view').click();wait(page,'deskCharts.size===3');assert page.locator('#compare-selection summary').is_visible();page.locator('#compare-selection summary').click();assert page.locator('#compare-picks').is_visible();page.locator('#compare-selection summary').click();page.screenshot(path=str(out/'compare.png'),full_page=True)
 page.locator('#compare-view').click();wait(page,'deskCharts.size===1');page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(600);assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.get_by_role('button',name='行情详情 ›').click();assert page.locator('#book-dialog').is_visible();page.locator('[data-close="book-dialog"]').click();page.screenshot(path=str(out/'mobile.png'),full_page=True)
 assert not errors,errors
 (out/'result.json').write_text(json.dumps({'errors':errors,'name_price_gap':price['x']-(name['x']+name['width']),'checks':['visible labeled entry points','name and current change grouped','absolute turnover','base MA BOLL layers','day K','compare selection discoverable','mobile details']},ensure_ascii=False,indent=2),encoding='utf-8');b.close()
print('PASS discoverability and visual layers')

