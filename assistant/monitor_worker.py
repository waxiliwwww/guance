"""Persistent event/observation consumer, native model, owner-only delivery."""
import json,time,os,socket,threading,re
from urllib.error import URLError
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
 body=str(event.get('body') or event.get('message') or event.get('title') or event.get('kind') or '监控事件')
 if event.get('kind')=='观察条件':
  message='主人，盘中有条观察信号。\n'+body
 else:
  message='【观策事件提醒】'+str(event.get('name') or event.get('code') or '')+'\n'+body+'\n这是程序观察结果，正在补充研判。'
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
 'manual按用户问题回答。analysis首句用不超过90字说明核心结论，随后再给依据。actions第一条写最重要的观察动作或失效条件，控制在70字内。输出指定JSON。\n'
 +json.dumps({key:job[key] for key in ('id','kind','created','expires','payload')},ensure_ascii=False))
 return json.loads(model_runtime.run(prompt,schema=REPO/'assistant'/'analysis.schema.json',read_only=True,request_id='monitor:'+job['id']))
def failure_reason(exc):
 text=str(exc)
 if 'launcher not found' in text or 'executable not found' in text:return '研判运行器未找到，程序信号仍保留。'
 if 'modelNotFound' in text or 'model is not supported' in text:return '当前研判模型不可用，程序信号仍保留。'
 if isinstance(exc,TimeoutError):return '研判已到时间上限，程序信号仍保留。'
 if 'interrupted' in text:return '研判进程中断，程序信号仍保留。'
 if isinstance(exc,json.JSONDecodeError):return '模型输出无法解析，程序信号仍保留。'
 return '研判未完成（'+type(exc).__name__+'），程序信号仍保留。'

def process(job):
 identity=job['id'];lease=job['lease'];status(phase='thinking',job_id=identity)
 immediate_receipts={}
 if job['kind']=='event':
  event=job.get('payload',{}).get('event',{})
  immediate_receipts=immediate(job,event)
 try:result=analyse(job)
 except URLError:
  # The lease can recover across a temporary transport failure. Do not submit
  # another model turn when the runtime may already have accepted this one.
  status(phase='error',last_error='研判连接暂不可用，等待恢复原任务');return
 except Exception as e:
  reason=failure_reason(e)
  api('/api/assistant/monitor/fail',{'id':identity,'lease':lease,'error':reason})
  status(phase='error',last_error=reason);return
 # Durable model result before outgoing messages. Completion is idempotent.
 result['event_delivery']=immediate_receipts
 result['delivery']={}
 try:api('/api/assistant/monitor/complete',{'id':identity,'lease':lease,'result':result})
 except URLError:
  status(phase='error',last_error='研判结果写回暂不可用，等待恢复同一任务');return
 except Exception as e:
  reason='发布研判失败（'+type(e).__name__+'），程序信号仍保留。'
  api('/api/assistant/monitor/fail',{'id':identity,'lease':lease,'error':reason})
  status(phase='error',last_error=reason);return
 if result.get('notify'):deliver_analysis(job,result)
 status(phase='listening',last_complete=identity,last_completed_at=time.time())
def concise_sentence(value,limit):
 if not isinstance(value,str):return ''
 line=re.split(r'(?<=[。！？])|[\r\n]+',value.strip().replace('**',''),maxsplit=1)[0].strip()
 return line if len(line)<=limit else ''

def analysis_message(job,result):
 title='【观策联通测试】' if job['kind']=='test' else '【观策研判】'
 analysis=result['analysis']
 if job['kind']=='test':return title+'\n'+analysis
 conclusion=concise_sentence(analysis,100) or '本次研判已更新。'
 actions=result.get('actions') or []
 action=concise_sentence(actions[0],70) if actions else ''
 lines=[title,conclusion]
 if action and action!=conclusion:lines.append(action)
 lines.append('详见观策看板。')
 return '\n'.join(lines)

def deliver_analysis(job,result):
 if not allowed(job):
  api('/api/assistant/monitor/delivery',{'id':job['id'],'delivery':{c:{'status':'cancelled','error':'监控已暂停或消息已过期'} for c in ('weixin','qq')}});return
 identity=job['id']+'-analysis'
 text=notifications.saved_text(identity) or analysis_message(job,result)
 receipts={r['channel']:r for r in notifications.deliver(identity,text)}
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
