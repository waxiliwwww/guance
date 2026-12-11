"""Daily workflow through live public search, quotes and intraday data."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright
app=Path(__file__).resolve().parents[1];out=app/'data'/'daily-verification';out.mkdir(parents=True,exist_ok=True)
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
base=f'http://127.0.0.1:{port}'
def wait(page,expr,seconds=60):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if page.evaluate(expr):return
        page.wait_for_timeout(100)
    raise AssertionError(expr)

def click_secondary(page,selector):
    target=page.locator(selector)
    menu=target.locator('xpath=ancestor::details[contains(@class,"menu")]')
    if menu.count() and menu.get_attribute('open') is None:menu.locator('summary').first.click()
    target.click()

def state():
    with urllib.request.urlopen(base+'/api/state',timeout=5) as r:return json.load(r)
with tempfile.TemporaryDirectory(dir=out) as folder:
    env=dict(os.environ);env.pop('ETF_PUSHPLUS_TOKEN',None)
    log=open(out/'server.log','w',encoding='utf-8')
    proc=subprocess.Popen([sys.executable,'-m','etfmonitor.server','--port',str(port),'--data-dir',folder],cwd=app,env=env,stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:
        for _ in range(100):
            try:state();break
            except Exception:time.sleep(.1)
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True);page=browser.new_page(viewport={'width':1440,'height':1050});errors=[]
            page.on('pageerror',lambda e:errors.append(str(e)));page.goto(base)
            page.locator('#search-open').click();page.locator('#search').fill('510300')
            page.locator('[data-add="510300"]').click(timeout=30000)
            wait(page,'state.watches.length===1');assert state()['watches'][0]['enabled']==0
            page.locator('[data-close="search-dialog"]').click()
            wait(page,'deskCharts.size===1');wait(page,'!state.busy')
            assert page.locator('#price-block').get_attribute('class') in ('up','down','flat')
            assert state()['events']==[]
            click_secondary(page,'#groups-open');page.locator('#group-name').fill('宽基观察');page.locator('#new-group button').click()
            wait(page,'state.groups.includes("宽基观察")');page.locator('[data-close="group-dialog"]').click()
            click_secondary(page,'#organize');page.locator('#move-group').select_option('宽基观察');page.locator('#save-group').click()
            wait(page,'state.metadata["510300"]?.group_name==="宽基观察"')
            click_secondary(page,'#pin');wait(page,'state.metadata["510300"]?.pinned===1')
            page.reload();wait(page,'state && state.metadata["510300"]?.pinned===1')
            page.locator('#watch-group').select_option('宽基观察');assert page.locator('#watchlist .watch').count()==1
            click_secondary(page,'#alert-open');page.locator('#alert-mode').select_option('pullback');page.locator('#enable-alert').click()
            wait(page,'state.watches[0].enabled===1 && state.watches[0].mode==="pullback"')
            click_secondary(page,'#alert-open');page.locator('#disable-alert').click();wait(page,'state.watches[0].enabled===0')
            for period in ['5','day','week','month','intraday']:
                if period in ['day','week','month','intraday']:page.locator(f'[data-period-shortcut="{period}"]').click()
                else:
                    page.locator('.period-more summary').click();page.locator('#desk-period').select_option(period);page.locator('.period-more summary').click()
                wait(page,f"deskCharts.get(selected)?.data.period==='{period}'",90)
            page.locator('#desk-settings-open').click()
            for box in page.locator('#indicator-options input').all():box.check()
            page.locator('#save-desk-settings').click()
            wait(page,"deskPrefs.single.length===10 && deskCharts.size===1");page.wait_for_timeout(2500)
            click_secondary(page,'#price-rule-open');page.locator('#price-threshold').fill('49')
            page.locator('#save-price-rule').click();wait(page,'state.price_alerts.length===1')
            assert state()['watches'][0]['enabled']==0
            page.locator('[data-delete-rule]').click();wait(page,'state.price_alerts.length===0')
            page.locator('[data-close="price-rule-dialog"]').click()
            click_secondary(page,'#range-open');page.locator('#range-visible').click()
            assert '涨跌' in page.locator('#range-result').inner_text()
            page.locator('[data-close="range-dialog"]').click()
            click_secondary(page,'#book-open');assert page.locator('.book-table td').count()==40
            page.locator('[data-close="book-dialog"]').click()
            page.screenshot(path=str(out/'desktop.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(500)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.screenshot(path=str(out/'mobile.png'),full_page=True)
            page.locator('#watchlist-toggle').click();page.wait_for_timeout(200)
            click_secondary(page,'#groups-open');page.locator('[data-delete="宽基观察"]').click();wait(page,'!state.groups.length')
            assert len(state()['watches'])==1;page.locator('[data-close="group-dialog"]').click();page.locator('#watchlist-close').click();page.wait_for_timeout(200)
            click_secondary(page,'#remove');page.locator('#confirm-remove').click();wait(page,'!state.watches.length')
            assert not errors,errors
            (out/'result.json').write_text(json.dumps({'errors':errors,'flows':['search outside presets','favorite without alerts','intraday real data','red green quote','create group','move','pin','reload','filter group','enable and disable alert','daily K','phase record missing truthfully','mobile no overflow','delete group preserves favorite','remove favorite']},ensure_ascii=False,indent=2),encoding='utf-8')
            browser.close()
    finally:
        try:
            s=state();req=urllib.request.Request(base+'/api/shutdown',data=b'{}',headers={'X-App-Token':s['csrf'],'Content-Type':'application/json'});urllib.request.urlopen(req).close()
        except Exception:proc.terminate()
        proc.wait(timeout=60);log.close()
print('PASS: daily workflow, live search and intraday, groups, reminders, mobile')
