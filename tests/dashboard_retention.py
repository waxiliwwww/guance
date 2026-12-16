"""Controlled browser replay. No live settings, data feeds or messages."""
from pathlib import Path
import sys,tempfile,threading
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from etfmonitor.market import now_cn,TencentMarket
from etfmonitor.storage import Store
from etfmonitor.service import Monitor
from etfmonitor.notify import PushPlus
from etfmonitor.server import make_server
from etfmonitor.opportunities import save
from playwright.sync_api import sync_playwright

def wait(p,expr):
 for _ in range(70):
    if p.evaluate(expr):return
    p.wait_for_timeout(75)
 raise AssertionError((expr,p.locator('body').inner_text()[:500]))
with tempfile.TemporaryDirectory() as tmp,sync_playwright() as pw:
 store=Store(tmp)
 m=Monitor(store,TencentMarket(),PushPlus(tmp))
 now=now_cn()
 def quote(code):
    return dict(code=code,name='验证ETF'+code,kind='etf',price=1.02,previous=1.,high=1.04,low=.99,open=1.,
                date=str(now.date()),timestamp=now.isoformat(),volume=1500,source='fixture')
 m.market.quote=quote
 m.launch_check=lambda:False
 m.add('159516')
 save(m,dict(date=str(now.date()),slot='intraday',finished=now.isoformat(),picks=[dict(quote('159278'),relative5=.0523,relative20=.08321,invalidate_below=.99)]))
 server=make_server(m,0)
 t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
 base='http://127.0.0.1:'+str(server.server_port)
 browser=pw.chromium.launch(channel='chrome',headless=True)
 errors=[]
 def page():
    p=browser.new_page(viewport={'width':1440,'height':940})
    p.set_default_timeout(5000)
    p.on('pageerror',lambda e:errors.append(e.stack))
    def route(r):
        url=r.request.url
        if any(x in url for x in ['/api/benchmarks','/api/overview','/api/intraday','/api/auction']):
            return r.fulfill(status=503,json={'error':'fixture'})
        if '/api/fund-info?' in url:
            return r.fulfill(json=dict(info=dict(index='国证机器人产业指数',date='2026-09-30',
                stocks=[['002472','双环传动',5.36]]),candidates=[]))
        if '/api/chart?' in url:
            from urllib.parse import urlparse,parse_qs
            q=parse_qs(urlparse(url).query)
            bars=[dict(timestamp=1797210000000+i*86400000,date='2026-12-'+str(14+i)+'T15:00',open=1,high=1.05,low=.99,close=1+i*.02,volume=10) for i in range(2)]
            return r.fulfill(json=dict(code=q['code'][0],period=q['period'][0],adjust='qfq',kind='日K',source='fixture',bars=bars,indicators=[]))
        return r.continue_()
    p.route('**/api/**',route)
    p.goto(base)
    wait(p,'!!state && deskCharts.size===1')
    return p
 try:
    p=page()
    assert p.locator('#watchlist .watch').count()==1
    menu=p.locator('.period-more')
    menu.locator('summary').click()
    assert menu.locator('button').all_text_contents()==['1分钟','5分钟','15分钟','30分钟','60分钟','年线']
    assert not p.locator('#desk-period').is_visible()
    menu.get_by_text('15分钟',exact=True).click()
    wait(p,"deskCharts.get(selected)?.data.period==='15'")
    assert menu.locator('summary').inner_text()=='15分钟' and not menu.locator('.menu-body').is_visible()
    menu.locator('summary').click()
    p.keyboard.press('Escape')
    assert not menu.locator('.menu-body').is_visible()
    p.evaluate('''()=>{watch().live={buy:0,buy_text:'不买 · 0 份',sell_text:'未核实今日持仓',reason:'未完成独立验证'};watch().swing={date:'2026-12-15',stamp:'2026-12-15T14:40',price:.584,enter:.568,exit:.546,next_day:'2026-12-16',atr:.03316,next_levels:{enter:.567,exit:.546}};
     window.renderDecisionFocus()}''')
    plan=p.locator('#swing-plan')
    assert '不买 · 0 份' in plan.inner_text() and '演示' not in plan.inner_text()
    p.evaluate("delete watch().live;window.renderDecisionFocus()")
    assert all(x in plan.inner_text() for x in ['等收盘','0.568','0.546','均线波段 · 仅演示，不跟单'])
    assert '预估' not in plan.inner_text()
    assert p.evaluate('''()=>{
      const w=watch(),row=deskCharts.get(selected);
      const probe={...w,owner_exit:.554,data:{quote:{date:state.server_time.slice(0,10)}},swing:{...w.swing,date:state.server_time.slice(0,10)}};
      const stale=row.data.stale;row.data.stale=false;
      drawDecisionLevels(probe);
      const o=row.c.getOverlayById('decision-levels');
      if(!o||o.points.map(p=>p.value).join(',')!=='0.554,0.568,0.546')return false;
      const figures=o.createPointFigures({overlay:o,bounding:{width:600,height:300},coordinates:[135,130,320].map(y=>({x:510,y}))});
      const labels=figures.filter(f=>f.type==='text');
      row.data.stale=true;drawDecisionLevels(probe);row.data.stale=stale;
      return labels.length===3 && labels[2].attrs.text.startsWith('↓') &&
        labels[1].attrs.y-labels[0].attrs.y>=24 && !row.c.getOverlayById('decision-levels');
    }''')
    p.evaluate("watch().swing.final=true;window.renderDecisionFocus()")
    assert '假设空仓，按 12-16 开盘价试算买入' in plan.inner_text() and '预估' not in plan.inner_text()
    p.evaluate("watch().swing=null;window.renderDecisionFocus()")
    assert not plan.is_visible()
    p.locator('[data-period-shortcut="day"]').click()
    assert menu.locator('summary').inner_text()=='其他周期'
    p.locator('[data-open="159278"]').click()
    wait(p,"selected==='159278' && deskCharts.has('159278')")
    p.evaluate('()=>saveChain')
    assert store.setting('dashboard:preferences:1')['selected']=='159278'
    wait(p,"document.querySelector('#decision-focus').innerText.includes('双环传动')")
    note=p.locator('#decision-focus').inner_text()
    assert all(x in note for x in ('国证机器人','5.23','8.32','002472','5.36%','统计区间','没有买卖规则')),note
    assert '重新评估' not in note and '0.990' not in note
    assert p.evaluate('''()=>{const [a,b,c]=['live-charts','decision-focus','chart-timeline'].map(id=>document.getElementById(id).getBoundingClientRect());return b.top>=a.bottom && b.right<=c.left && Math.abs(c.bottom-b.bottom)<2}''')
    p.evaluate('''()=>{
      const code=selected,created='2026-12-14T10:20:00+08:00';
      const hit={id:71,code,created,kind:'观察条件',body:'冲高回落 · 机器人ETF鹏华 159278\\n为什么看：较日内高点回落 1.55%，达到 1.5% 的观察阈值。记录价 1.010，报价 10:20:00。'};
      state.events=[hit,{...hit,id:72}];
      state.workbench.notes=[{codes:[code],assistant_job_id:88,body:'弱势延续',updated:created}];
      renderLiveTimeline();
    }''')
    card=p.locator('#live-events article').filter(has_text='冲高回落')
    assert card.count()==0
    assert p.evaluate("!deskCharts.get(selected).c.getOverlayById('key-event-0')")
    p.evaluate("document.getElementById('toggle-observations').click()")
    assert card.count()==1 and '1.55%' in card.inner_text() and '弱势延续' not in p.locator('#live-events').inner_text()
    card.click()
    assert p.evaluate("deskCharts.get(selected).c.getOverlayById('key-event-0').extendData.active")
    p.evaluate("highlightTimeline(deskCharts.get(selected),0)")
    assert 'is-hit' in card.get_attribute('class')
    assert not p.locator('#decision-open').is_visible()
    p.locator('.review-tools summary').click()
    p.locator('#decision-open').click()
    assert p.locator('#decision-center').is_visible()
    p.locator('#decision-center .dialog-head button').click()
    assert not p.locator('#decision-open').is_visible()
    p.close()
    p=page()
    assert p.evaluate("[selected,deskPeriod]")==['159278','day']
    p.locator('[data-code="159516"].watch').click()
    wait(p,"deskCharts.has('159516')")
    p.evaluate('()=>saveChain')
    p.reload()
    wait(p,"deskCharts.has('159516')")
    assert p.evaluate("deskPeriod==='day'")
    p.evaluate("window.oldRow=document.querySelector('.watch');window.oldCanvas=document.querySelector('.live-canvas canvas')")
    p.evaluate("async()=>{await refresh();await plot()}")
    assert p.evaluate("oldRow===document.querySelector('.watch') && oldCanvas===document.querySelector('.live-canvas canvas')")
    assert p.evaluate("candleReadout({close:1.02},{close:1},null,false).value.text")=='+2.00%'
    p.evaluate('''() => {
        window.drawn=[];
        const raw=CanvasRenderingContext2D.prototype.fillText;
        CanvasRenderingContext2D.prototype.fillText=function(...args){drawn.push(args[0]);return raw.apply(this,args)};
    }''')
    p.locator('.live-canvas').scroll_into_view_if_needed()
    point=p.evaluate('''() => {
        const c=deskCharts.get(selected).c;
        const pixel=c.convertToPixel({dataIndex:1,value:1.02},{paneId:'candle_pane'});
        const rect=c.getDom('candle_pane').getBoundingClientRect();
        return [rect.left+pixel.x,rect.top+pixel.y]
    }''')
    p.mouse.move(*point)
    p.wait_for_timeout(300)
    assert p.evaluate("drawn.includes('+2.00%') && drawn.includes('涨跌幅：')"),p.evaluate('drawn.slice(-35)')
    p.locator('[data-fav="159278"]').click()
    wait(p,"document.querySelectorAll('#watchlist .watch').length===2")
    assert len(store.watches())==2
    assert not errors,errors
    print('PASS: tracking, preview, add, restore, stable DOM, change')
 finally:
    print(errors[:2])
    browser.close();server.shutdown();server.server_close();m.close()
