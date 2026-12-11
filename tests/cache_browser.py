from pathlib import Path
import subprocess,os,time,json
from urllib.request import urlopen,Request
from playwright.sync_api import sync_playwright
out=Path('data/cache-browser-check');out.mkdir(exist_ok=True);mode=out/'mode.txt';base='http://127.0.0.1:18767';python=str(Path('../../outputs/ETFMonitor/.venv/Scripts/python.exe').resolve());child=None

def start(value):
 global child
 mode.write_text(value);child=subprocess.Popen([python,'tests/cache_fixture_server.py','--data',str(out/'database'),'--mode',str(mode)],stdout=subprocess.DEVNULL,stderr=open(out/'server.log','a'),creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
 for _ in range(100):
  try:return json.load(urlopen(base+'/api/state',timeout=1))
  except OSError:time.sleep(.1)
 raise AssertionError('server start')
def stop():
 s=json.load(urlopen(base+'/api/state'));urlopen(Request(base+'/api/shutdown',data=b'{}',headers={'X-App-Token':s['csrf'],'Content-Type':'application/json'})).read();child.wait(15)
def wait(p,expr):
 for _ in range(300):
  if p.evaluate(expr):return
  p.wait_for_timeout(100)
 raise AssertionError(expr)
try:
 start('healthy')
 with sync_playwright() as pw:
  b=pw.chromium.launch(channel='chrome',headless=True);p=b.new_page(viewport={'width':1440,'height':1000});requests=[];p.on('request',lambda r:requests.append(r.url) if '/api/intraday?' in r.url else None);errors=[];p.on('pageerror',lambda e:errors.append(str(e)));p.goto(base);wait(p,'deskCharts.size===1&&document.querySelectorAll(".market-card").length===4');wait(p,'[...sparkCache.values()].some(e=>e.data)');before=p.evaluate('deskCharts.get(selected).data.bars.filter(b=>!b.placeholder&&!b.auction).map(b=>b.close)');p.screenshot(path=str(out/'fresh.png'),full_page=True)
  wait(p,'document.querySelectorAll(".market-card svg path").length===8');index_paths=p.locator('.market-card svg').evaluate_all('els=>els.map(e=>e.innerHTML)')
  # The same instrument mounted twice must reuse its request and exact rendering.
  p.evaluate("document.querySelector('#watchlist').append(document.querySelector('.watch').cloneNode(true));renderSparks()")
  assert p.locator('.watch svg').evaluate_all('els=>els[0].innerHTML===els[1].innerHTML');p.wait_for_timeout(150);assert len(requests)==5,requests
  p.screenshot(path=str(out/'fresh.png'),full_page=True)
  p.evaluate("const svg=document.querySelector('.market-card svg'),d=sparkCache.get(svg.dataset.spark).data;d.points[d.points.length-1].price=99;paintSpark(svg)");assert p.locator('.market-card svg path').nth(1).get_attribute('stroke')=='#3bb994';p.evaluate('sparkCache.clear();renderSparks()');wait(p,'sparkPending.size===0&&sparkCache.size===5')
  stop();start('offline');p.reload();wait(p,'deskCharts.size===1&&deskCharts.get(selected).data.stale===true');wait(p,'document.querySelectorAll(".market-card").length===4&&document.querySelector("#market-cache-state")?.hidden===false');wait(p,'document.querySelectorAll(".market-card .spark-state").length===4&&[...document.querySelectorAll(".market-card .spark-state")].every(e=>e.textContent.includes("缓存"))');after=p.evaluate('deskCharts.get(selected).data.bars.filter(b=>!b.placeholder&&!b.auction).map(b=>b.close)');assert before==after;assert '更新失败' in p.locator('.chart-meta').inner_text();assert p.locator('.watch .spark-state').inner_text().find('缓存')>=0;assert p.locator('.market-card svg path').count()==8;p.screenshot(path=str(out/'offline-restart.png'),full_page=True)
  stop();start('recovered');p.reload();wait(p,'deskCharts.size===1&&deskCharts.get(selected).data.stale===false');wait(p,'deskCharts.get(selected).data.bars.filter(b=>!b.placeholder&&!b.auction).length===3');wait(p,'document.querySelectorAll(".market-card svg path").length===8');assert '更新失败' not in p.locator('.chart-meta').inner_text();assert p.locator('.market-card svg').first.inner_html()!=index_paths[0];p.screenshot(path=str(out/'recovered.png'),full_page=True)
  p.set_viewport_size({'width':390,'height':844});p.wait_for_timeout(400);assert p.evaluate('document.documentElement.scrollWidth<=innerWidth');assert p.locator('.market-card svg').count()==4;p.screenshot(path=str(out/'mobile.png'),full_page=True);assert not errors,errors;b.close()
 (out/'result.json').write_text(json.dumps(dict(errors=errors,restart_preserved=True,cards_preserved=True,spark_preserved=True,recovery=True,index_sparks=4,shared_request=True,down_color=True,mobile=True)),encoding='utf-8');print('cache outage/restart/recovery browser PASS')
finally:
 if child and child.poll() is None:stop()
