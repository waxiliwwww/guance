"""Exercise actual public data and view selection without modifying production data."""
import json
from pathlib import Path
import sys
import tempfile
import threading
from time import monotonic

from playwright.sync_api import sync_playwright

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from etfmonitor.market import TencentMarket
from etfmonitor.notify import PushPlus
from etfmonitor.server import make_server
from etfmonitor.service import Monitor
from etfmonitor.storage import Store

def wait_for(page,expression,arg=None,timeout=30):
    deadline=monotonic()+timeout
    while monotonic()<deadline:
        if page.evaluate(expression,arg):return
        page.wait_for_timeout(150)
    raise AssertionError(expression+' · '+page.locator('#market-summary').inner_text())

out=Path('data/instrument-detail-check')
out.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as directory:
    store=Store(directory)
    monitor=Monitor(store,TencentMarket(),PushPlus(directory))
    monitor.workbench.note(dict(title='北证50验收关联记录',body='独立验收数据',codes=['bj899050']))
    monitor.workbench.note(dict(title='非自选股票验收记录',body='按代码关联',codes=['600519']))
    with store.connect() as db:
        db.execute("INSERT INTO events(code,kind,created,body,delivery) VALUES (?,?,?,?,?)",('bj899050','条件触发','2026-12-10T15:00:00','历史事件按标的读取','仅记录'))
        db.executemany("INSERT INTO events(code,kind,created,body,delivery) VALUES (?,?,?,?,?)", [('159516','测试','2026-12-11T15:00:00','其他标的','仅记录')]*201)
    server=make_server(monitor,0)
    worker=threading.Thread(target=server.serve_forever,daemon=True)
    worker.start()
    try:
        url=f'http://127.0.0.1:{server.server_port}'
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',headless=True)
            page=browser.new_page(viewport={'width':1440,'height':1000})
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(url)
            wait_for(page,'!!state?.workbench')
            page.locator('[data-market-code="bj899050"]').click()
            wait_for(page,"selected==='bj899050' && !!watch()")
            result={}
            for period in ('day','week','month'):
                page.locator('[data-period-shortcut="'+period+'"]').click()
                wait_for(page,"period=>deskCharts.get('bj899050')?.data.period===period&&deskCharts.get('bj899050').data.bars.length>10",arg=period,timeout=45)
                result[period]=page.evaluate("deskCharts.get('bj899050').data.bars.length")
            page.locator('[data-period-shortcut=day]').click()
            assert page.locator('#history-dialog').is_hidden()
            page.locator('summary[aria-label="更多看盘操作"]').click()
            page.locator('#history-open').click()
            page.locator('#live-events article').filter(has_text='北证50验收关联记录').wait_for()
            page.get_by_text('历史事件按标的读取',exact=False).first.wait_for()
            citation=page.locator('#live-events article').filter(has_text='北证50验收关联记录').first
            citation.locator('.citation').click()
            assert citation.locator('.source-note').is_visible()
            page.evaluate('refresh()')
            assert citation.locator('.source-note').is_visible()
            wait_for(page,"document.querySelector('#market-summary')?.dataset.ready==='bj899050'")
            assert page.locator('#wb-favorite').is_hidden()
            assert '点' in page.locator('#change').inner_text()
            page.screenshot(path=str(out/'bse50.png'),full_page=True)
            page.locator('#history-dialog button').first.click()
            page.locator('#search-open').click()
            page.locator('#search').fill('600519')
            page.locator('[data-preview="600519"]').click()
            wait_for(page,"selected==='600519'&&watch().ephemeral&&deskCharts.get(selected)?.data.bars.length>10")
            page.locator('summary[aria-label="更多看盘操作"]').click()
            page.locator('#history-open').click()
            page.locator('#live-events article').filter(has_text='非自选股票验收记录').wait_for()
            wait_for(page,"document.querySelector('#market-summary')?.dataset.ready==='600519'")
            assert page.locator('#wb-favorite').is_visible()
            assert not page.locator('#live-events article').filter(has_text='北证50验收关联记录').count()
            page.screenshot(path=str(out/'non-favorite.png'),full_page=True)
            assert not store.watches()
            assert not errors,errors
            result['unstarred_stock_rows']=page.evaluate("deskCharts.get(selected).data.bars.length")
            (out/'result.json').write_text(json.dumps(result),encoding='utf8')
            print(result)
            browser.close()
    finally:
        server.shutdown();server.server_close();worker.join()
