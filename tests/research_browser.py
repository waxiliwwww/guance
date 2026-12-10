"""Real service + live public history + background Chrome; no real WeChat sends."""
import json,os,socket,subprocess,sys,tempfile,time,urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright

app=Path(__file__).resolve().parents[1];out=app/'data'/'research-verification';out.mkdir(parents=True,exist_ok=True)
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
base=f'http://127.0.0.1:{port}'
def wait(page,expression,timeout=120):
    until=time.monotonic()+timeout
    while time.monotonic()<until:
        if page.evaluate(expression):return
        page.wait_for_timeout(100)
    raise AssertionError(expression)
def call(path,data=None):
    headers={}
    if data is not None:
        with urllib.request.urlopen(base+'/api/state') as r:token=json.load(r)['csrf']
        headers={'X-App-Token':token,'Content-Type':'application/json'}
    req=urllib.request.Request(base+path,data=json.dumps(data).encode() if data is not None else None,headers=headers)
    with urllib.request.urlopen(req,timeout=120) as r:return json.load(r)
with tempfile.TemporaryDirectory(dir=out) as folder:
    env=dict(os.environ);env.pop('ETF_PUSHPLUS_TOKEN',None)
    log=open(out/'server.log','w',encoding='utf-8')
    proc=subprocess.Popen([sys.executable,'-m','etfmonitor.server','--port',str(port),'--data-dir',folder],cwd=app,env=env,stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:
        for _ in range(100):
            try:call('/api/state');break
            except Exception:time.sleep(.1)
        for code in ('159516','518880','513120'):
            call('/api/watch/add',{'code':code})
            call('/api/watch/update',{'code':code,'enabled':True,'mode':'both'})
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            page=browser.new_page(viewport={'width':1500,'height':1050});errors=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(base+'/research');page.locator('#watches .watch-item').first.wait_for()
            page.locator('#compare').click();page.locator('.result-card').first.wait_for(timeout=120000)
            assert page.locator('#chart canvas').count()>0
            page.wait_for_timeout(1600)
            page.screenshot(path=str(out/'desktop.png'),full_page=True)
            page.locator('[data-period=development]').click();assert page.locator('#trades tr[data-trade]').count()>0
            page.locator('#trades tr[data-trade]').first.click()
            page.locator('[data-select=confirmed]').click();page.locator('#activate').click()
            wait(page,"document.querySelector('#status').textContent.includes('已订阅')")
            assert call('/api/state')['subscriptions']['159516']['enabled']
            page.reload();page.locator('#pause').wait_for();page.locator('#pause').click()
            wait(page,"document.querySelector('#status').textContent.includes('尚未启用')")
            assert not call('/api/state')['subscriptions']['159516']['enabled']
            page.locator('#history button').first.click();page.locator('.result-card').first.wait_for()
            with page.expect_download() as info:page.locator('#export').click()
            download=info.value;dest=out/'download.json';download.save_as(dest)
            saved=json.loads(dest.read_text(encoding='utf-8'));assert len(saved['bars'])>=120
            page.set_viewport_size({'width':390,'height':844});page.wait_for_timeout(500)
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            page.screenshot(path=str(out/'mobile.png'),full_page=True)
            page.locator('#mode').select_option('both');page.locator('#compare').click()
            wait(page,"!document.querySelector('#compare').disabled")
            assert len(call('/api/state')['research_runs'])==2
            assert errors==[],errors
            (out/'result.json').write_text(json.dumps(dict(errors=errors,checks=['live history compare','real chart','trade locate','activate','reload persist','pause','reopen snapshot','JSON export','390px no overflow','mobile compare'],run_id=saved['id']),ensure_ascii=False,indent=2),encoding='utf-8')
            browser.close()
    finally:
        try:call('/api/shutdown',{})
        except Exception:proc.terminate()
        proc.wait(timeout=60);log.close()
print('PASS: real research browser workflow')
