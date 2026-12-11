"""Real isolated HTTP service and headless browser; no production or network."""
import json
import sys
import tempfile
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from etfmonitor.server import make_server
from etfmonitor.service import Monitor
from etfmonitor.storage import Store
from test_research import Silent
from test_strategy_pool import fixture

root=Path(__file__).resolve().parents[1]
out=root/'data'/'pool-verification';out.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as folder:
    monitor=Monitor(Store(folder),None,Silent());server=make_server(monitor,0)
    worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
    base='http://127.0.0.1:'+str(server.server_port)
    record=fixture();record['stages']['B']=None
    record['stages']['A']['scenarios']['stress']['net_return']=-.1
    original=dict(enabled=True,config=dict(version='existing'),cursor='2026-12-10')
    monitor.store.set_setting('strategy:159516',original)
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='chrome',headless=True)
            page=browser.new_page(viewport={'width':1440,'height':1000});errors=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.on('console',lambda m:errors.append(m.text) if m.type=='error' else None)
            # Any unexpected remote resource request fails this offline workflow.
            page.route('**/*',lambda route:route.continue_() if route.request.url.startswith(base) else route.abort())
            page.goto(base+'/research');page.locator('#watches .watch-item').first.wait_for()
            assert not page.locator('#strategy-pool').evaluate('(el)=>el.open')
            page.locator('#pool-summary').click()
            page.get_by_text('尚无导入记录。空池不表示市场没有机会。').wait_for()
            page.screenshot(path=str(out/'01-empty.png'),full_page=True)
            page.locator('#pool-import').set_input_files(dict(name='machine-record.json',mimeType='application/json',buffer=json.dumps(record).encode()))
            page.get_by_text('记录已保存为只读，未启用监控。').wait_for()
            page.locator('.pool-record>summary').click()
            assert page.locator('.pool-record').count()==1
            assert 'B 段 · 未评估' in page.locator('#pool-records').inner_text()
            assert 'A 段 · 未通过' in page.locator('#pool-records').inner_text()
            assert '信号：尚未运行判断' in page.locator('#pool-records').inner_text()
            assert not page.locator('#pool-records [data-select],#pool-records [data-pool-activate]').count()
            page.locator('.pool-record td details').first.locator('summary').click()
            assert 'synthetic-fixture.json#base_return' in page.locator('#pool-records').inner_text()
            page.screenshot(path=str(out/'02-record-and-evidence.png'),full_page=True)
            before=monitor.research.pool.list()['records'][0]
            with page.expect_download() as info:page.locator('[data-pool-export]').click()
            saved=out/'exported-record.json';info.value.save_as(saved)
            exported=json.loads(saved.read_text(encoding='utf-8'))
            assert exported==before
            page.locator('#pool-import').set_input_files(saved)
            page.wait_for_function('document.querySelectorAll(".pool-record").length===1')
            assert monitor.research.pool.list()['records']==[before]
            page.screenshot(path=str(out/'03-reimport.png'),full_page=True)
            page.reload();page.locator('#pool-summary').filter(has_text='1 条只读记录').wait_for()
            page.locator('#pool-summary').click();page.locator('.pool-record>summary').click()
            assert 'B 段 · 未评估' in page.locator('#pool-records').inner_text()
            page.screenshot(path=str(out/'04-reload.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            page.wait_for_timeout(200)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.locator('#pool-refresh').click();page.locator('.pool-record>summary').wait_for()
            page.locator('.pool-record>summary').click()
            page.screenshot(path=str(out/'05-mobile.png'),full_page=True)
            assert monitor.store.setting('strategy:159516')==original
            assert monitor.store.events()==[]
            assert errors==[],errors
            browser.close()
        (out/'result.json').write_text(json.dumps(dict(checks=['collapsed secondary entry','empty pool','import','A failed','B unexamined','evidence expand','export exact readback','idempotent reimport','reload','390px no overflow','mobile refresh','existing subscription unchanged','no events'],errors=errors),ensure_ascii=False,indent=2),encoding='utf-8')
    finally:
        server.shutdown();server.server_close();worker.join();monitor.close()
print('PASS: isolated strategy pool browser import/readback/export/mobile')
