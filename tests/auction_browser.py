from playwright.sync_api import sync_playwright
from pathlib import Path
import json,os
out=Path('data/auction-check');out.mkdir(exist_ok=True)
def wait(page,expr):
 for _ in range(450):
  if page.evaluate(expr):return
  page.wait_for_timeout(100)
 raise AssertionError(expr)
with sync_playwright() as p:
 b=p.chromium.launch(channel='chrome',headless=True);page=b.new_page(viewport={'width':1440,'height':1050});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.goto(os.environ.get('ETF_TEST_URL','http://127.0.0.1:18766'))
 wait(page,"typeof deskCharts!=='undefined'&&deskCharts.get(selected)?.data.bars[0].auction")
 wait(page,"document.querySelector('.amount-difference')?.textContent.includes('全天')")
 assert not page.locator('.auction-strip').is_visible()
 assert page.evaluate("(()=>{const r=deskCharts.get(selected),a=r.data.bars.filter(b=>b.auction),raw=r.data.bars.filter(b=>!b.auction&&!b.placeholder);return a.length>=10&&a.at(-1).timestamp<raw[0].timestamp&&a.every(b=>b.volume===undefined)})()")
 # Real indicator results remain blank for auction and equal backend results at regular timestamps.
 page.wait_for_timeout(600)
 assert page.evaluate("(()=>{const r=deskCharts.get(selected),i=r.c.getIndicatorByPaneId('candle_pane','live_'+selected+'_MA'),m=new Map(r.data.indicators.map(x=>[x.timestamp,x.values.MA]));return r.data.bars.every((b,k)=>JSON.stringify(i.result[k]||{})===JSON.stringify(m.get(b.timestamp)||{}))})()")
 page.screenshot(path=str(out/'single.png'),full_page=True)
 page.locator('summary[aria-label="更多看盘操作"]').click();page.locator('#range-open').click()
 with page.expect_download() as download:page.locator('#range-export').click()
 target=out/'regular-export.csv';download.value.save_as(target)
 lines=target.read_text(encoding='utf-8-sig').splitlines()[1:];assert all(line.split(',')[0][11:16]>='09:30' for line in lines)
 page.locator('[data-close="range-dialog"]').click()
 page.locator('#compare-view').click();wait(page,"deskCharts.size===3&&[...deskCharts.values()].every(r=>r.data.bars[0].auction)");page.wait_for_timeout(500);page.screenshot(path=str(out/'compare.png'),full_page=True)
 page.locator('#compare-view').click();wait(page,'deskCharts.size===1');page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(800);assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.screenshot(path=str(out/'mobile.png'),full_page=True)
 page.locator('[data-period-shortcut="day"]').click();wait(page,"deskCharts.get(selected)?.data.period==='day'");assert page.evaluate('deskCharts.get(selected).data.bars.some(b=>b.auction)')
 page.route('**/api/auction?*',lambda r:r.fulfill(status=502,content_type='application/json',body='{"error":"source unavailable"}'));page.locator('[data-period-shortcut="intraday"]').click();wait(page,"document.querySelector('.auction-strip').textContent.includes('更新失败')");wait(page,"deskCharts.get(selected)?.data.period==='intraday'");assert page.evaluate('deskCharts.get(selected).data.bars.some(b=>b.auction)')
 page.unroute('**/api/auction?*');page.evaluate('plot()');wait(page,'deskCharts.get(selected)?.data.bars[0].auction')
 assert not errors,errors
 (out/'result.json').write_text(json.dumps({'errors':errors,'checks':['auction prefix on same chart and scale','indicator values unchanged','no invented auction volume','three real ETF charts','mobile width','day excludes auction','source failure retains verified auction and regular chart']},ensure_ascii=False,indent=2),encoding='utf-8');b.close()
print('PASS joined auction and amount comparison')
