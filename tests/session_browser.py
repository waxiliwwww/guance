"""User workflow: full-session blank future, K viewport memory, explicit details."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import os,json
out=Path('data/session-check');out.mkdir(exist_ok=True)
def wait(page,expr):
    for _ in range(450):
        if page.evaluate(expr):return
        page.wait_for_timeout(100)
    raise AssertionError(expr)
with sync_playwright() as p:
    browser=p.chromium.launch(channel='chrome',headless=True)
    page=browser.new_page(viewport={'width':1440,'height':1050});errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.goto(os.environ.get('ETF_TEST_URL','http://127.0.0.1:18766'))
    wait(page,"typeof deskCharts!=='undefined'&&deskCharts.get(selected)?.data.bars.length>0")
    wait(page,"deskCharts.get(selected)?.data.bars.some(b=>b.auction)")
    assert page.evaluate("(()=>{const r=deskCharts.get(selected),b=r.data.bars;return b[0].date.slice(11,16)==='09:15'&&b.at(-1).date.slice(11,16)==='15:00'&&b.filter(x=>x.placeholder).every(x=>x.close===undefined&&x.volume===undefined)})()")
    assert not page.locator('#freshness').is_visible()
    wait(page,"document.querySelector('#market-summary').dataset.ready===selected")
    page.screenshot(path=str(out/'desktop.png'),full_page=True)
    for period in ['day','week','month','year']:
        if period=='year':page.locator('.period-more summary').click()
        page.locator(f'[data-period-shortcut="{period}"]').click()
        wait(page,f"deskCharts.get(selected)?.data.period==='{period}'")
        page.wait_for_timeout(300)
        page.locator('#zoom-in').click();page.locator('#zoom-in').click()
        page.wait_for_timeout(200)
        before=page.evaluate('deskCharts.get(selected).c.getBarSpace()')
        page.reload();wait(page,f"typeof deskCharts!=='undefined'&&deskCharts.get(selected)?.data.period==='{period}'")
        page.wait_for_timeout(400)
        after=page.evaluate('deskCharts.get(selected).c.getBarSpace()')
        assert abs(after-before)<.01,(period,before,after)
        assert page.locator('#desk-period').input_value()==period
    page.locator('[data-period-shortcut="day"]').click();wait(page,"deskCharts.get(selected)?.data.period==='day'")
    page.evaluate('deskCharts.get(selected).c.scrollToDataIndex(300)');page.wait_for_timeout(500)
    before=page.evaluate('deskCharts.get(selected).c.getVisibleRange()')
    page.reload();wait(page,"typeof deskCharts!=='undefined'&&deskCharts.get(selected)?.data.period==='day'");page.wait_for_timeout(500)
    after=page.evaluate('deskCharts.get(selected).c.getVisibleRange()')
    assert abs(before['to']-after['to'])<=2,(before,after)
    page.locator('[data-period-shortcut="intraday"]').click();wait(page,"deskCharts.get(selected)?.data.period==='intraday'")
    page.locator('#compare-view').click();wait(page,'deskCharts.size===3');page.wait_for_timeout(700)
    assert page.evaluate("[...deskCharts.values()].every(r=>r.data.bars[0].date.slice(11,16)==='09:15'&&r.data.bars.at(-1).date.slice(11,16)==='15:00')")
    page.screenshot(path=str(out/'compare.png'),full_page=True)
    page.locator('#compare-view').click();wait(page,'deskCharts.size===1')
    page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(700)
    assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
    page.screenshot(path=str(out/'mobile.png'),full_page=True)
    page.get_by_role('button',name='行情详情 ›').click();assert page.locator('#book-dialog').is_visible()
    assert '全天' in page.locator('#book-body').inner_text()
    assert not errors,errors
    (out/'result.json').write_text(json.dumps({'errors':errors,'checks':['fixed 09:15–15:00 with blank future','day/week/month/year zoom survives reload','historical position survives reload','three full session charts','mobile and explicit details']},ensure_ascii=False,indent=2),encoding='utf-8')
    browser.close()
print('PASS session and viewport workflow')
