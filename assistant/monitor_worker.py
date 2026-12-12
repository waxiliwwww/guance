"""Persistent event/observation consumer, native model, owner-only delivery."""
import json,time,os,socket,threading
from paths import DATA,REPO
from mcp_tools import api
import model_runtime,notifications
STATE=DATA/'monitor-state';STATE.mkdir(parents=True,exist_ok=True)
lock=threading.Lock()
def unexpired(job):
 from datetime import datetime
 value=job.get('expires')
 return not value or (datetime.fromisoformat(value).timestamp() if isinstance(value,str) else value)>time.time()
def allowed(job,snapshot=None):
 if not unexpired(job):return False
 if job['kind'] in ('manual','test'):return True
 return bool((snapshot or api('/api/assistant/monitor')).get('enabled'))
def immediate(job,event):
 if not allowed(job):return {}
 message='【观策事件提醒】'+str(event.get('name') or event.get('code') or '')+'\n'+str(event.get('body') or event.get('message') or event.get('title') or event.get('kind') or '监控事件')+'\n这是程序观察结果，正在补充研判。'
 return {r['channel']:r for r in notifications.deliver(job['id']+'-event',message)}
def status(**values):
 with lock:
  p=STATE/'status.json';s=json.loads(p.read_text()) if p.exists() else {}
  s.update(values,pid=os.getpid(),updated=time.time())
  tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(s,ensure_ascii=False),encoding='utf8');tmp.replace(p)
def analyse(job):
 prompt=('你是观策的主动监控助手。读取PROFILE和工具说明，按以下冻结任务证据研判。调用观策工具复核数据时间，必要时检索官方新闻并核对发布时间。'
 '区分程序信号/已核验事实/模型判断；不编造价位、不自动交易、不宣称策略合格。sources仅真实查到的来源。'
 '周期观察若没有新且重要的变化，notify=false，仍给简短记录；数据过期/失败不能产生交易建议。'
 'event任务已先发事实通知，此次只补充有价值的研判。test任务只验证工具及通道，明确是联通测试、不是市场信号，notify=true。'
 'manual按用户问题回答。actions写有依据的操作条件和失效条件，证据不足就明确下一步核查。输出指定JSON。\n'
 +json.dumps(job,ensure_ascii=False))
 return json.loads(model_runtime.run(prompt,schema=REPO/'assistant'/'analysis.schema.json',read_only=True))
def process(job):
 identity=job['id'];lease=job['lease'];status(phase='thinking',job_id=identity)
 immediate_receipts={}
 if job['kind']=='event':
  event=job.get('payload',{}).get('event',{})
  immediate_receipts=immediate(job,event)
 try:result=analyse(job)
 except Exception as e:
  api('/api/assistant/monitor/fail',{'id':identity,'lease':lease,'error':type(e).__name__})
  status(phase='error',last_error=type(e).__name__);return
 # Durable model result before outgoing messages. Completion is idempotent.
 result['event_delivery']=immediate_receipts
 result['delivery']={}
 try:api('/api/assistant/monitor/complete',{'id':identity,'lease':lease,'result':result})
 except Exception as e:
  try:api('/api/assistant/monitor/fail',{'id':identity,'lease':lease,'error':'发布研判失败：'+type(e).__name__})
  except Exception:pass # Complete may have committed, or a user cancelled the job.
  status(phase='error',last_error='complete_'+type(e).__name__);return
 if result.get('notify'):deliver_analysis(job,result)
 status(phase='listening',last_complete=identity,last_completed_at=time.time())
def deliver_analysis(job,result):
 if not allowed(job):
  api('/api/assistant/monitor/delivery',{'id':job['id'],'delivery':{c:{'status':'cancelled','error':'监控已暂停或消息已过期'} for c in ('weixin','qq')}});return
 title='【观策联通测试】' if job['kind']=='test' else '【观策研判】'
 text=title+'\n'+result['analysis']
 if result.get('actions'):text+='\n\n操作参考：\n'+'\n'.join(str(a) for a in result['actions'])
 if result.get('sources'):text+='\n\n依据：\n'+'\n'.join(str(s) for s in result['sources'])
 receipts={r['channel']:r for r in notifications.deliver(job['id']+'-analysis',text)}
 api('/api/assistant/monitor/delivery',{'id':job['id'],'delivery':receipts})
 status(last_delivery=receipts)
def recover_deliveries():
 snapshot=api('/api/assistant/monitor')
 for job in snapshot.get('jobs',[]):
  result=job.get('result') or {}
  if job.get('status')=='complete' and result.get('notify') and not result.get('delivery'):
   # The backend bounds results to recent jobs; do not send stale notifications.
   from datetime import datetime
   expires=job.get('expires')
   deadline=datetime.fromisoformat(expires).timestamp() if isinstance(expires,str) else expires
   if deadline and deadline>time.time():deliver_analysis(job,result)
def heartbeat():
 while True:status();time.sleep(10)
def immediate_loop():
 while True:
  try:
   snapshot=api('/api/assistant/monitor')
   for job in reversed(snapshot.get('jobs',[])):
    event=job.get('source_event')
    if job['kind']=='event' and job['status'] in ('pending','running') and event and allowed(job,snapshot):
     from datetime import datetime
     if time.time()-datetime.fromisoformat(event['created']).timestamp()<=180:immediate(job,event)
  except Exception as e:status(immediate_error=type(e).__name__)
  time.sleep(5)
def run():
 instance=socket.socket();instance.bind(('127.0.0.1',18880));instance.listen(1)
 notifications.recover_interrupted()
 status(phase='starting');threading.Thread(target=heartbeat,daemon=True).start()
 from research_maintenance import run as continue_research
 threading.Thread(target=continue_research,daemon=True,name='research-maintenance').start()
 threading.Thread(target=immediate_loop,daemon=True).start()
 while True:
  try:
   recover_deliveries()
   r=api('/api/assistant/monitor/claim',{'worker':'local-assistant'})
   if r.get('job'):process(r['job'])
   else:status(phase='listening')
  except Exception as e:status(phase='error',last_error=type(e).__name__)
  time.sleep(5)
if __name__=='__main__':run()
