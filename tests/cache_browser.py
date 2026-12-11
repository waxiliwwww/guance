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
  b=pw.chromium.launch(channel='chrome',headless=True);p=b.new_page(viewport={'width':1440,'height':1000});errors=[];p.on('pageerror',lambda e:errors.append(str(e)));p.goto(base);wait(p,'deskCharts.size===1&&document.querySelectorAll(".market-card").length===4');wait(p,'[...sparkCache.values()].some(e=>e.data)');before=p.evaluate('deskCharts.get(selected).data.bars.filter(b=>!b.placeholder&&!b.auction).map(b=>b.close)');p.screenshot(path=str(out/'fresh.png'),full_page=True)
  stop();start('offline');p.reload();wait(p,'deskCharts.size===1&&deskCharts.get(selected).data.stale===true');wait(p,'document.querySelectorAll(".market-card").length===4&&document.querySelector("#market-cache-state")?.hidden===false');wait(p,'[...sparkCache.values()].some(e=>e.data?.stale)');after=p.evaluate('deskCharts.get(selected).data.bars.filter(b=>!b.placeholder&&!b.auction).map(b=>b.close)');assert before==after;assert '更新失败' in p.locator('.chart-meta').inner_text();assert p.locator('.spark-state').inner_text().find('缓存')>=0;p.screenshot(path=str(out/'offline-restart.png'),full_page=True)
  stop();start('recovered');p.reload();wait(p,'deskCharts.size===1&&deskCharts.get(selected).data.stale===false');wait(p,'deskCharts.get(selected).data.bars.filter(b=>!b.placeholder&&!b.auction).length===3');assert '更新失败' not in p.locator('.chart-meta').inner_text();p.screenshot(path=str(out/'recovered.png'),full_page=True);assert not errors,errors;b.close()
 (out/'result.json').write_text(json.dumps(dict(errors=errors,restart_preserved=True,cards_preserved=True,spark_preserved=True,recovery=True)),encoding='utf-8');print('cache outage/restart/recovery browser PASS')
finally:
 if child and child.poll() is None:stop()
