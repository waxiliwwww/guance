from playwright.sync_api import sync_playwright
from pathlib import Path
import json,os
out=Path('data/context-check');out.mkdir(exist_ok=True)
def wait(p,expr):
 for _ in range(600):
  if p.evaluate(expr):return
  p.wait_for_timeout(100)
 raise AssertionError(expr)
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome',headless=True);p=b.new_page(viewport={'width':1440,'height':1050});errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 p.goto(os.environ.get('ETF_TEST_URL','http://127.0.0.1:18766'));wait(p,'typeof deskCharts!=="undefined" && deskCharts.size>0 && marketSnapshot!==null');p.locator('#market-context-open').click();wait(p,"document.querySelectorAll('.sector-columns section').length===2");p.screenshot(path=str(out/'market.png'),full_page=True);assert p.locator('.context-indices strong').count()==3;p.get_by_role('button',name='关闭市场概览').click()
 p.locator('#filter').select_option('auto:strong');p.reload();wait(p,"document.querySelector('#filter').value==='auto:strong'")
 p.get_by_label('自选管理').click();p.locator('#movement-config-open').click();assert p.locator('#movement-strong').input_value()=='2';
 if os.environ.get('ETF_TEST_URL','').endswith('18765'):p.locator('#movement-dialog').get_by_role('button',name='关闭',exact=True).click()
 else:
  p.locator('#movement-strong').fill('3');p.locator('#movement-save').click();wait(p,"state.movements.config.strong===3");p.locator('#dynamic-condition').click();p.locator('#movement-strong').fill('2');p.locator('#movement-save').click();wait(p,"state.movements.config.strong===2")
 p.locator('#filter').select_option('all');p.screenshot(path=str(out/'desktop.png'),full_page=True)
 if not os.environ.get('ETF_TEST_URL','').endswith('18765'):
  marker=p.evaluate("""()=>{const row=deskCharts.get(selected);const bar=row.data.bars.find(b=>!b.placeholder&&!b.auction&&b.date.slice(11,16)>='10:00');const e={id:'browser-proof',code:selected,rule:'strong',title:'测试观察',first_time:bar.date,time:bar.date,first_price:bar.close,price:bar.close,value:2,threshold:2,source:'隔离浏览器测试'};state.movements.events=[e];renderLiveTimeline();drawMovements();const t=Math.floor(new Date(bar.date).getTime()/60000)*60000;const o=row.c.getOverlayById('movement-'+selected+'-'+t);if(!o)throw Error('missing marker');const point=row.c.convertToPixel({timestamp:t,value:bar.close},{paneId:'candle_pane'});const rect=row.el.getBoundingClientRect();return {x:rect.x+point.x,y:rect.y+point.y}}""")
  p.mouse.click(marker['x'],marker['y']);p.wait_for_timeout(700);p.screenshot(path=str(out/'marker-click.png'),full_page=True);print('marker',marker,'scroll',p.evaluate('scrollY'));assert p.locator('[data-key="movement-browser-proof"]').evaluate('e=>{const r=e.getBoundingClientRect();return r.top>=0 && r.bottom<=innerHeight}');p.screenshot(path=str(out/'marker.png'),full_page=True);p.reload();wait(p,'typeof deskCharts!=="undefined" && deskCharts.size>0 && marketSnapshot!==null')
 p.set_viewport_size({'width':390,'height':844});p.locator('#market-context-open').click();assert p.locator('#market-context-dialog').bounding_box()['width']<=390;p.screenshot(path=str(out/'mobile-market.png'),full_page=True);p.get_by_role('button',name='关闭市场概览').click();assert p.evaluate('document.documentElement.scrollWidth<=innerWidth');p.screenshot(path=str(out/'mobile.png'),full_page=True)
 assert not errors,errors;(out/'result.json').write_text(json.dumps({'errors':errors,'market':True,'filter_restore':True,'mobile':True}),encoding='utf-8');b.close()
