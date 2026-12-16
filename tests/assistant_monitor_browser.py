"""Real dashboard + persisted events; controlled monitor HTTP snapshot only."""
import json,sys,tempfile,subprocess,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from etfmonitor.storage import Store
from etfmonitor.market import now_cn
from playwright.sync_api import sync_playwright
from urllib.request import urlopen,Request
from unified_browser import wait

def main():
 app=Path(__file__).resolve().parents[1];out=app/'data/assistant-ui-verification';out.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory() as temp:
  root=Path(temp);mode=root/'mode';mode.write_text('recovered');base='http://127.0.0.1:18767';db=root/'db'
  with (root/'server.log').open('w') as log:
   child=subprocess.Popen([sys.executable,'tests/cache_fixture_server.py','--data',str(db),'--mode',str(mode)],cwd=app,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
   try:
    for _ in range(100):
     try:urlopen(base+'/api/state',timeout=1);break
     except OSError:time.sleep(.1)
    store=Store(db);stamp=now_cn().isoformat()
    snapshot=dict(enabled=True,phase='closing',periodic_seconds=1800,event_scan_seconds=5,lease_seconds=360,last_tick=stamp,worker={'poll':{'worker':'fixture','at':stamp}},counts={},jobs=[],external_news_collection=False)
    endpoint={'ok':True}
    with sync_playwright() as pw:
     browser=pw.chromium.launch(channel='chrome',headless=True);p=browser.new_page(viewport={'width':1440,'height':1050});errors=[];p.on('pageerror',lambda e:errors.append(e.stack or str(e)))
     p.route('**/api/assistant/monitor',lambda route:route.fulfill(status=200 if endpoint['ok'] else 503,content_type='application/json',body=json.dumps(snapshot if endpoint['ok'] else {'error':'受控接口失败'})))
     p.goto(base);wait(p,"!!state && deskCharts.size===1")
     assert p.locator('#assistant-monitor-open').inner_text()=='AI研判已开启'
     store.set_setting('node_brief:'+stamp[:10]+':15:10',dict(context_lines=['上证 +1.0%'],deep_analysis='设备若未守住前高就取消观察。',summary=['设备未守住前高'],headline='旧播报',up=2,down=1,flat=0,created=stamp))
     p.locator('.review-tools summary').click();p.get_by_role('button',name='看盘日志').click(timeout=4000)
     p.locator('#market-journal').get_by_text('设备若未守住前高就取消观察。').wait_for(timeout=4000)
     assert '上证 +1.0%' not in p.locator('#market-journal').inner_text()
     assert '旧播报' not in p.locator('#market-journal').inner_text()
     p.keyboard.press('Escape')
     p.locator('.review-tools summary').click();p.get_by_role("button",name="决策中心").click()
     for title,content in [('判断复盘','支撑观察'),('策略中心','正式前向验证'),('持仓模拟','纸面模拟'),('用量预算','每日自动研判预算')]:
      p.locator('#decision-center nav').get_by_text(title).click()
      p.locator('#decision-center section').get_by_text(content,exact=False).first.wait_for(timeout=4000)
     assert '聊天和长任务单独统计' in p.locator('#decision-center').inner_text()
     p.keyboard.press('Escape')
     event=store.event('159516','策略条件',now_cn().isoformat(),'受控程序事件，等待研判','pending-ui','仅记录')
     job=dict(id='job-ui',kind='event',source_event_id=event,created=stamp,status='pending',result=None)
     snapshot['jobs']=[job];snapshot['counts']={'pending':1}
     p.evaluate('refresh()')
     assert p.locator('#immediate-alert').count()==0
     store.set_setting('workbench:notes',[dict(id='note-ui',title='受控研判',body='模型判断：价格偏弱，继续观察。\n\n依据：冻结事件',kind='commentary',codes=['159516'],created=stamp,updated=stamp,revision=1,assistant_job_id='job-ui',source_event_id=event)])
     job.update(status='complete',result=dict(analysis='受控完成研判',note_id='note-ui',actions=['资料'],notify=False))
     p.evaluate('refresh()')
     assert p.locator('#immediate-alert').count()==0
     p.locator('#assistant-monitor-open').click();assert '研判进程在线' in p.locator('#assistant-monitor-worker').inner_text();assert '价格偏弱，继续观察。' in p.locator('#assistant-last-analysis').inner_text();assert '冻结事件' not in p.locator('#assistant-last-analysis').inner_text()
     p.screenshot(path=str(out/'desktop.png'),full_page=True);p.locator('#assistant-monitor-close').click()
     snapshot['worker']['poll']['at']='2000-01-01T10:00:00+08:00';p.evaluate('refresh()');assert '研判未在线' in p.locator('#assistant-monitor-open').inner_text()
     snapshot['enabled']=False;p.evaluate('refresh()');assert p.locator('#assistant-monitor-open').inner_text()=='AI研判已暂停'
     p.set_viewport_size({'width':390,'height':844});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth');p.locator('#assistant-monitor-open').click();p.screenshot(path=str(out/'mobile.png'),full_page=True);p.locator('#assistant-monitor-close').click()
     endpoint['ok']=False;p.evaluate('refreshAssistantMonitor()')
     # No cached monitor state produces the unavailable label. Both paths must explain the failure below.
     assert p.locator('#assistant-monitor-open').inner_text() in ('盯盘：状态不可用','盯盘：状态读取异常')
     p.locator('#assistant-monitor-open').click()
     assert '暂不能确认最新运行状态' in p.locator('#assistant-monitor-summary').inner_text()
     for width in [720,820,1024,1200,1440,390]:
      p.set_viewport_size({'width':width,'height':880})
      chart=p.locator('#live-charts').bounding_box()
      line=p.locator('#chart-timeline').bounding_box()
      assert p.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
      if width>=720:
       assert line['x']>=chart['x']+chart['width']-1 and abs(line['y']-chart['y'])<2
      else:assert line['y']>=chart['y']+chart['height']-1
     p.locator('#assistant-monitor-close').click();p.set_default_timeout(4000)
     p.unroute('**/api/assistant/monitor')
     p.locator('.app-menu summary').click();p.locator('a[href="/monitor"]').click()
     p.locator('#policy-times').fill('09:55，14:28')
     p.locator('#policy-max_jobs').fill('3')
     p.locator('#policy-money').fill('2.50')
     p.locator('#push-active').uncheck()
     p.locator('#policy-cooldown').fill('20')
     assert not p.locator('#policy-closing').is_checked()
     p.locator('#policy-closing').check()
     p.locator('#policy-deep').check()
     p.locator('input[value="morning"][name="digest"]').check()
     assert p.locator('#settings').evaluate('d=>d.scrollWidth<=d.clientWidth+1')
     p.locator('#rule-monitor').uncheck();p.locator('#auto-analysis').check();p.locator('#push-qq').uncheck()
     p.locator('#settings button[type=submit]').click();p.locator('#settings').wait_for(state='hidden',timeout=3000)
     prefs=json.load(urlopen(base+'/api/settings'))
     assert prefs['daily_limit_cny']==2.5 and prefs['policy']['push_types']==['morning'],prefs
     assert prefs['policy']['checkpoints']==['09:55','14:28'] and prefs['policy']['max_jobs']==3
     assert prefs['automatic'] and not prefs['enabled'] and prefs['channels']==['weixin'],prefs
     p.goto(base+'/monitor');wait(p,'!!state',seconds=6)
     p.locator('#settings-open').click();p.locator('#settings').wait_for()
     assert not p.locator('#push-active').is_checked()
     assert p.locator('#policy-closing').is_checked()
     assert p.locator('#policy-deep').is_checked()
     assert p.locator('#policy-cooldown').input_value()=='20' and p.locator('#policy-money').input_value()=='2.5'
     assert p.locator('#auto-analysis').is_checked() and not p.locator('#push-qq').is_checked()
     p.locator('#auto-analysis').uncheck();p.locator('#push-weixin').uncheck()
     p.locator('#settings button[type=submit]').click();p.locator('#settings').wait_for(state='hidden',timeout=3000)
     prefs=json.load(urlopen(base+'/api/settings'))
     assert not prefs['automatic'] and prefs['channels']==[]
     assert not errors,errors;browser.close()
    result=dict(monitor_status=True,heartbeat_expiry=True,pause=True,short_analysis=True,no_market_popup=True,no_phone_delivery_claim=True,api_failure_visible=True,mobile=True,errors=errors)
    (out/'result.json').write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result))
   finally:
    try:
     state=json.load(urlopen(base+'/api/state'));urlopen(Request(base+'/api/shutdown',data=b'{}',headers={'Content-Type':'application/json','X-App-Token':state['csrf']}));child.wait(10)
    except Exception:child.terminate();child.wait(10)
if __name__=='__main__':main()
