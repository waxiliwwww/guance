from playwright.sync_api import sync_playwright
from pathlib import Path
import json,subprocess,time
out=Path('data/workbench-check');out.mkdir(exist_ok=True)
python=str(Path('../../outputs/ETFMonitor/.venv/Scripts/python.exe').resolve())
def mcp(*calls):
 r=subprocess.run([python,'tests/workbench_mcp_driver.py',json.dumps(calls)],capture_output=True,text=True,timeout=120)
 assert r.returncode==0,r.stderr;return json.loads(r.stdout)
def wait(p,expr):
 for _ in range(600):
  if p.evaluate(expr):return
  p.wait_for_timeout(100)
 raise AssertionError(expr)
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome',headless=True);p=b.new_page(viewport={'width':1440,'height':1050});errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 wb=mcp(('get_workbench',{}))[0];cleanup=[('reset_dashboard_view',{})]+[('control_tracking_plan',dict(id=x['id'],action='archive')) for x in wb['plans'] if x['status']!='archived']+[('save_analysis',dict(title='',body='',id=x['id'],delete=True)) for x in wb['notes']]
 mcp(*cleanup)
 p.goto('http://127.0.0.1:18766');wait(p,'!!state?.workbench');date=p.evaluate('state.server_time.slice(0,10)')
 mcp(('manage_watchlist',dict(action='add',code='600487')),('manage_group',dict(name='智能体测试')),('manage_watchlist',dict(action='organize',code='600487',group='智能体测试',pinned=True)),('manage_price_alert',dict(code='600487',value=5,direction='above',expires=date)))
 wait(p,"state.watches.some(w=>w.code==='600487')");assert p.get_by_role('button',name='智能体测试',exact=False).count()>0
 result=mcp(('set_dashboard_view',dict(codes=['600487','300750'],mode='compare',period='day',indicators=['BOLL','VOL'],list_sort='desc')),('save_analysis',dict(title='回踩讨论',body='先观察成交额与回踩条件。\n<script>window.bad=true</script>',codes=['600487'],kind='discussion')),('save_tracking_plan',dict(title='盘中条件跟踪',thesis='成交额符合约定后记录，供复盘',scope='codes',codes=['600487'],conditions=[dict(field='amount',op='>=',value=0)],expires=date,activate=True,notify=False)))
 plan=result[2]['id'];note=result[1]['id'];wait(p,"deskMode==='compare'&&deskPeriod==='day'&&deskCharts.has('300750')&&deskCharts.has('600487')");assert '300750' not in p.evaluate("state.watches.filter(w=>!w.ephemeral).map(w=>w.code)");assert not p.evaluate('!!window.bad');assert p.locator('#workbench-related').inner_text().find('回踩讨论')>=0;assert p.locator('.live-chart').first.bounding_box()['width']>500
 p.wait_for_timeout(16000);assert p.evaluate("selected==='600487'&&deskCharts.has('300750')");p.screenshot(path=str(out/'linked-compare.png'),full_page=True)
 p.locator('#tracking-open').click();wait(p,"document.querySelector('#workbench-list').textContent.includes('检查完成')");assert p.locator('.wb-plan').inner_text().find('命中 1')>=0;p.screenshot(path=str(out/'tracking.png'),full_page=True)
 p.locator('[data-plan-action="pause"]').click();wait(p,"state.workbench.plans[0].status==='paused'")
 p.locator('[data-plan-edit]').first.click();p.locator('#wb-title').fill('盘中条件跟踪修订');p.locator('#wb-save').click();wait(p,"state.workbench.plans[0].title==='盘中条件跟踪修订'");p.locator('#note-create').click();p.locator('#wb-title').fill('用户补充');p.locator('#wb-body').fill('等待下一次讨论');p.locator('#wb-save').click();wait(p,"state.workbench.notes.some(n=>n.title==='用户补充')");p.locator('#workbench-close').click()
 p.set_viewport_size({'width':390,'height':844});p.locator('#watchlist-toggle').click();p.locator('#tracking-open').click();assert p.locator('#workbench-dialog').bounding_box()['width']<=390;p.screenshot(path=str(out/'mobile-tracking.png'),full_page=True);p.locator('#workbench-close').click();p.locator('#watchlist-close').click();assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
 mcp(('set_dashboard_view',dict(codes=['300750'],period='week',indicators=['MA','VOL'])))
 wait(p,"selected==='300750'&&deskPeriod==='week'&&deskCharts.has('300750')");assert p.locator('#wb-favorite').is_visible();p.reload();wait(p,"selected==='300750'&&deskPeriod==='week'&&deskCharts.has('300750')");p.screenshot(path=str(out/'view-only.png'),full_page=True)
 assert not errors,errors;(out/'result.json').write_text(json.dumps(dict(errors=errors,mcp_actions=True,view_only=True,tracking=True,notes=True,mobile=True)),encoding='utf-8')
 mcp(('reset_dashboard_view',{}),('control_tracking_plan',dict(id=plan,action='archive')),('save_analysis',dict(title='',body='',id=note,delete=True)),('manage_watchlist',dict(action='remove',code='600487')),('manage_group',dict(name='智能体测试',remove=True)))
 p.set_viewport_size({'width':1440,'height':1050});p.reload();wait(p,'!!state?.workbench');p.locator('[data-period-shortcut="intraday"]').click();p.locator('#benchmarks-open').click();p.locator('.benchmark-row').first.wait_for();assert p.locator('.benchmark-row').count()==4;p.locator('[data-benchmark="bj899050"]').click();wait(p,"selected==='bj899050'&&deskCharts.has('bj899050')&&deskPeriod==='intraday'");assert p.locator('#wb-favorite').is_hidden();assert not p.locator('.auction-strip:not([hidden])').count();p.locator('#quote-details-open').click();assert p.locator('#book-body').inner_text().find('市场指数')>=0;assert p.locator('#book-dialog a').count()==0;p.keyboard.press('Escape');p.screenshot(path=str(out/'index.png'),full_page=True)
 p.locator('#benchmarks-open').click()
 for code in ['sh000001','sz399006','sh000688']:p.locator('#benchmark-list input[value="'+code+'"]').check()
 p.locator('#benchmark-compare').click();wait(p,"deskMode==='compare'&&deskCharts.size===3&&deskCharts.has('sh000001')&&deskCharts.has('sz399006')");p.screenshot(path=str(out/'indices-compare.png'),full_page=True);assert not errors,errors;mcp(('reset_dashboard_view',{}))
 b.close()
