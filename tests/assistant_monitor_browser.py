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
     browser=pw.chromium.launch(channel='chrome',headless=True);p=browser.new_page(viewport={'width':1440,'height':1050});errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
     p.route('**/api/assistant/monitor',lambda route:route.fulfill(status=200 if endpoint['ok'] else 503,content_type='application/json',body=json.dumps(snapshot if endpoint['ok'] else {'error':'受控接口失败'})))
     p.goto(base);wait(p,"typeof immediateInitialized!=='undefined'&&immediateInitialized&&deskCharts.size===1")
     assert p.locator('#assistant-monitor-open').inner_text()=='盯盘已开启'
     event=store.event('159516','策略条件',now_cn().isoformat(),'受控程序事件，等待研判','pending-ui','仅记录')
     job=dict(id='job-ui',kind='event',source_event_id=event,created=stamp,status='pending',result=None)
     snapshot['jobs']=[job];snapshot['counts']={'pending':1}
     p.evaluate('refresh()');p.locator('#immediate-alert').wait_for(state='visible')
     p.locator('#immediate-view').click();p.locator('#immediate-detail-evidence summary').click()
     assert '已进入研判队列' in p.locator('#immediate-detail-status').inner_text()
     assert '研判已完成' not in p.locator('#immediate-detail-status').inner_text()
     p.locator('#immediate-detail-close').click()
     store.set_setting('workbench:notes',[dict(id='note-ui',title='受控研判',body='受控关联研判正文：等待确认，证据不足不加仓',kind='commentary',codes=['159516'],created=stamp,updated=stamp,revision=1,assistant_job_id='job-ui',source_event_id=event)])
     smart=store.event('159516','智能体研判',now_cn().isoformat(),'受控智能体判断，不是程序策略信号','assistant:job-ui:159516','仅记录')
     job.update(status='complete',finished=now_cn().isoformat(),result=dict(analysis='受控完成研判',note_id='note-ui',event_ids=[smart],actions=['等待确认，证据不足不加仓'],notify=True,delivery={'weixin':{'status':'sent'},'qq':{'status':'send_unknown'}}));snapshot['counts']={'complete':1}
     p.evaluate('refresh()');assert '智能体判断' in p.locator('#immediate-title').inner_text()
     p.locator('#immediate-view').click();p.locator('#immediate-detail-evidence summary').click()
     assert '关联研判已完成' in p.locator('#immediate-detail-status').inner_text()
     assert '手机显示未确认' in p.locator('#immediate-detail-status').inner_text()
     p.locator('#immediate-detail-close').click();assert p.locator('#immediate-alert').is_hidden()
     p.evaluate("deskPeriod='day';$('desk-period').value='day';plot()")
     wait(p,"deskCharts.get(selected)?.data.period==='day'");wait(p,f"!!deskCharts.get(selected).c.getOverlayById('immediate-event-{smart}')")
     assert p.evaluate(f"deskCharts.get(selected).c.getOverlayById('immediate-event-{smart}').extendData.title")=='智能体判断'
     broad=store.event('159516','智能体研判',now_cn().isoformat(),'模型判断：市场层面的观察。','assistant:broad:159516','仅记录')
     snapshot['jobs'].insert(0,dict(id='broad',kind='observation',status='complete',result=dict(notify=True,event_ids=[broad])))
     p.evaluate('refresh()')
     assert p.locator('#immediate-view').inner_text()=='查看详情'
     assert p.locator('#immediate-title').inner_text()=='智能体判断'
     assert not p.evaluate(f"!!deskCharts.get(selected).c.getOverlayById('immediate-event-{broad}')")
     p.locator('#immediate-dismiss').click()
     snapshot['jobs'].pop(0)
     p.locator('#assistant-monitor-open').click();assert '心跳有效' in p.locator('#assistant-monitor-worker').inner_text();assert '受控关联研判正文' in p.locator('#assistant-last-analysis').inner_text();assert '结果未知' in p.locator('#assistant-last-delivery').inner_text()
     p.screenshot(path=str(out/'desktop.png'),full_page=True);p.locator('#assistant-monitor-close').click()
     snapshot['worker']['poll']['at']='2000-01-01T10:00:00+08:00';p.evaluate('refresh()');assert '研判未在线' in p.locator('#assistant-monitor-open').inner_text()
     snapshot['enabled']=False;p.evaluate('refresh()');assert p.locator('#assistant-monitor-open').inner_text()=='盯盘已暂停'
     p.set_viewport_size({'width':390,'height':844});assert p.evaluate('document.documentElement.scrollWidth<=innerWidth');p.locator('#assistant-monitor-open').click();p.screenshot(path=str(out/'mobile.png'),full_page=True);p.locator('#assistant-monitor-close').click()
     endpoint['ok']=False;p.evaluate('refresh()')
     assert '状态读取异常' in p.locator('#assistant-monitor-open').inner_text()
     p.locator('#assistant-monitor-open').click()
     assert '暂不能确认最新运行状态' in p.locator('#assistant-monitor-summary').inner_text()
     assert not errors,errors;browser.close()
    result=dict(monitor_status=True,heartbeat_expiry=True,pause=True,pending_vs_completed=True,linked_note=True,agent_chart_label=True,channel_receipts=True,no_phone_delivery_claim=True,api_failure_visible=True,mobile=True,errors=errors)
    (out/'result.json').write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result))
   finally:
    try:
     state=json.load(urlopen(base+'/api/state'));urlopen(Request(base+'/api/shutdown',data=b'{}',headers={'Content-Type':'application/json','X-App-Token':state['csrf']}));child.wait(10)
    except Exception:child.terminate();child.wait(10)
if __name__=='__main__':main()
