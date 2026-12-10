from pathlib import Path
import json,os,subprocess,time,tempfile,urllib.request,socket,sys
from playwright.sync_api import sync_playwright

app=Path(__file__).resolve().parents[1]
work=app/'data'/'verification';work.mkdir(parents=True,exist_ok=True)
shots=work/'etf-audit-browser';shots.mkdir(exist_ok=True)
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
url=f'http://127.0.0.1:{port}'
def wait_state(page,expression,timeout=60000):
    deadline=time.monotonic()+timeout/1000
    while time.monotonic()<deadline:
        if page.evaluate(expression):return
        page.wait_for_timeout(100)
    raise AssertionError('Timed out: '+expression)
def start(data):
    env=dict(os.environ);env.pop('ETF_PUSHPLUS_TOKEN',None)
    p=subprocess.Popen([sys.executable,'-m','etfmonitor.server','--port',str(port),'--data-dir',str(data)],cwd=app,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    for _ in range(100):
        try:
            urllib.request.urlopen(url+'/api/state',timeout=1);return p
        except Exception:time.sleep(.1)
    raise RuntimeError('server did not start: '+p.stderr.read().decode())

with tempfile.TemporaryDirectory(dir=work,prefix='etf-ui-') as folder:
    proc=start(folder)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='chrome',headless=True)
            ctx=browser.new_context(viewport={'width':1440,'height':1080})
            page=ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(url+'/monitor');page.get_by_text('先添加一只 ETF',exact=True).wait_for()
            page.screenshot(path=str(shots/'01-empty.png'),full_page=True)
            for code in ('159516','518880','513120'):
                page.locator(f'[data-add="{code}"]').click()
                page.locator(f'[data-code="{code}"]').wait_for(timeout=45000)
                wait_state(page,'state && !state.busy')
                page.screenshot(path=str(shots/f'02-added-{code}.png'),full_page=True)
            data=page.evaluate('state')
            for w in data['watches']:
                assert w['data'].get('quote'),w
                assert w['data'].get('analysis'),w
                assert len(w['data']['bars'])>=60,w
            page.locator('[data-code="518880"]').click()
            assert page.locator('#chart svg').count()==1
            page.locator('#watch-toggle').click();wait_state(page,'state.watches.find(w=>w.code==="518880").enabled===1')
            page.screenshot(path=str(shots/'03-paused.png'),full_page=True)
            page.locator('#watch-toggle').click()
            page.locator('#settings-open').click();page.locator('#band').locator('..')
            page.locator('#settings summary').click();page.locator('#band').fill('0.6');page.locator('#days').fill('4')
            page.get_by_role('button',name='保存设置',exact=True).click()
            wait_state(page,'state.parameters.band_atr===0.6 && state.parameters.confirm_days===4')
            page.locator('#settings-open').click()
            page.locator('#band').fill('1.2');page.locator('#token').fill('invalid token with spaces')
            page.get_by_role('button',name='保存设置',exact=True).click()
            page.locator('#toast').get_by_text('请输入有效 token',exact=False).wait_for()
            actual=page.evaluate('async()=>await (await fetch("/api/state")).json()')
            assert actual['parameters']['band_atr']==.6
            page.locator('#band').fill('0.6');page.locator('#token').fill('')
            page.locator('#test-notify').click()
            page.locator('#test-result').get_by_text('未配置',exact=False).wait_for()
            page.screenshot(path=str(shots/'04-settings.png'),full_page=True)
            page.locator('[data-close="settings"]').click()
            page.locator('[data-tab="events"]').click();page.locator('#events').get_by_text('未配置',exact=True).wait_for()
            page.screenshot(path=str(shots/'05-events.png'),full_page=True)
            page.locator('#events [data-event]').first.click()
            page.locator('#event-detail').wait_for(state='visible')
            assert '测试通知' in page.locator('#event-detail-body').inner_text()
            page.locator('[data-close="event-detail"]').click()
            sys.path.insert(0,str(app))
            from etfmonitor.storage import Store
            store=Store(folder)
            watch=next(w for w in data['watches'] if w['code']=='159516')
            basis=watch['data']['analysis'];q=watch['data']['quote']
            payload=dict(value=q['price'],width=.02,labels=['受控图表验证'],date=q['date'],basis_date=basis['basis_date'],basis_close=basis['basis_close'],confirm_days=3)
            episode,eid=store.open_observation('159516',q['date'],payload,q['timestamp'],'受控图表记录，不是真实行情提醒')
            store.finish(episode,'到期');store.delivery(eid,'仅记录','浏览器验证')
            page.evaluate('async()=>await refresh()')
            page.locator(f'#events [data-event="{eid}"]').click();page.locator('#event-go').click()
            assert '受控图表验证' in page.locator('#frozen-note').inner_text()
            assert page.locator('#chart svg').count()==1
            page.screenshot(path=str(shots/'05b-frozen-event.png'),full_page=True)
            page.locator('[data-tab="watch"]').click();page.locator('#demo-open').click()
            page.get_by_text('合成数据演示 · 不影响你的关注列表，不发送微信',exact=True).wait_for()
            assert page.locator('.demo-step').count()==3
            page.screenshot(path=str(shots/'06-demo.png'),full_page=True)
            page.locator('[data-close="demo"]').click()
            page.locator('[data-code="159516"]').click()
            page.locator('#toast').wait_for(state='hidden',timeout=10000)
            page.screenshot(path=str(shots/'overview.png'),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'), 'mobile overflow'
            page.screenshot(path=str(shots/'07-mobile.png'),full_page=True)
            page.set_viewport_size({'width':1440,'height':1080})
            page.locator('#toggle').click();wait_state(page,'state.enabled===false')
            # Stop through the actual user entry, restart the same storage, and read it again.
            page.locator('#settings-open').click();page.on('dialog',lambda d:d.accept());page.locator('#shutdown').click()
            proc.wait(timeout=10);proc=start(folder)
            page.reload();wait_state(page,'state && state.watches.length===3')
            restored=page.evaluate('state');assert restored['enabled'] is False
            assert restored['parameters']['band_atr']==.6
            assert next(e for e in restored['events'] if e['kind']=='测试')['delivery']=='未配置'
            page.screenshot(path=str(shots/'08-restored.png'),full_page=True)
            page.locator('[data-code="513120"]').click();page.locator('#remove').click()
            wait_state(page,'state.watches.length===2')
            assert '513120' not in [w['code'] for w in page.evaluate('state.watches')]
            assert not errors,errors
            result={'browser_errors':errors,'live_symbols':[{ 'code':w['code'],'name':w['name'],'bars':len(w['data']['bars']),'health':w['data']['health'],'quote_time':w['data']['quote']['timestamp']} for w in data['watches']],
                    'flows':['add 3 ETFs','live chart','pause/resume','save settings','unconfigured notification receipt','isolated demo','mobile layout','stop/restart persistence','invalid settings remain unchanged','event detail and frozen support chart','remove watch'],
                    'wechat_delivery_verified':False}
            (work/'etf-audit-browser-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(result,ensure_ascii=False))
            browser.close()
    finally:
        try:
            data=json.load(urllib.request.urlopen(url+'/api/state',timeout=2))
            urllib.request.urlopen(urllib.request.Request(url+'/api/shutdown',data=b'{}',headers={'X-App-Token':data['csrf'],'Content-Type':'application/json'}),timeout=3).close()
            proc.wait(timeout=30)
        except Exception:proc.terminate()
        try:proc.wait(timeout=5)
        except subprocess.TimeoutExpired:proc.kill();proc.wait()
