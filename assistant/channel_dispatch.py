"""Inbox to durable generic jobs, without blocking channel receipt loops."""
import json,time,uuid,hashlib,sqlite3
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
DOWNLOADS=ThreadPoolExecutor(max_workers=2,thread_name_prefix="attachments")
import runtime_client,model_runtime,shared_history
from paths import DATA
GENERATION_FAILED='刚才没能回复出来，聊天记录还在。'
CONTROL={'进度','停止','停一下','暂停当前任务','/status','任务进度','/stop','停止当前任务','/new','新建会话','/sessions','会话列表','学习记录','撤销上次学习','撤销自动改进','停止自动学习','开启自动学习'}
def migrate(db):
 columns={r[1] for r in db.execute('PRAGMA table_info(inbox)')}
 for name in ('agent_job_id','agent_prompt','agent_session','agent_config','ack_status','agent_attachments','steer_target','learning_error'):
  if name not in columns:db.execute('ALTER TABLE inbox ADD COLUMN '+name+' TEXT')
 if 'progress_cursor' not in columns:db.execute('ALTER TABLE inbox ADD COLUMN progress_cursor INTEGER NOT NULL DEFAULT 0')
 db.execute("UPDATE inbox SET status='pending' WHERE status IN ('processing','attachment_loading')")
 db.execute("UPDATE inbox SET ack_status='send_unknown' WHERE ack_status='sending'")
 db.execute("UPDATE inbox SET status='send_unknown' WHERE status='sending'")
 # Keep historic delivery records. Retire only pending copies of another inbox's reply.
 db.execute("UPDATE inbox SET status='cancelled' WHERE id LIKE 'followup-result:%' AND status IN ('agent_following','agent_running','agent_queued')")
 db.commit()
def state_db():
 p=DATA/'agent-runtime'/'channel-state.sqlite';p.parent.mkdir(parents=True,exist_ok=True)
 db=sqlite3.connect(p,timeout=15);db.execute('CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY,value TEXT)');return db

def active_key():
 with closing(state_db()) as db:
  row=db.execute("SELECT value FROM state WHERE key='active'").fetchone()
  return row[0] if row else 'owner-default'

def set_key(key):
 with closing(state_db()) as db:
  db.execute("INSERT OR REPLACE INTO state VALUES ('active',?)",(key,));db.commit()

def clip(text,row,limit):
 if len(text)<=limit:return text
 job=row['agent_job_id'] if 'agent_job_id' in row.keys() else None
 tail=('\n全文已保存。发送 /result '+job+' 0 分段查看全文。') if job else '\n内容较长，请缩小查询范围。'
 return text[:limit-len(tail)]+tail


def push_intent(text):
 import re
 match=re.fullmatch(r'(?:请|麻烦)?(?:你)?(?:帮我|给我)?(?:先|暂时)?(?:把)?(?:观策的?)?(?:(关闭|暂停|关掉|停止|取消|恢复|开启|打开)(?:观策的?)?(?:主动|消息|每日|所有)?推送|(?:主动|消息|每日)?推送(?:先)?(关掉|关闭|暂停|恢复|打开)|(?:别|不要)(?:再)?(?:给我)?推送)(?:一下|了|吧)?[。！!]*',re.sub(r'\s+','',text))
 if match:return (match[1] or match[2]) not in ('恢复','开启','打开')
 return None

def command(text,request_id=None):
 paused=push_intent(text)
 if paused is not None:
  from mcp_tools import api
  try:
   api('/api/settings',{'push_paused':paused})
   prefs=api('/api/settings')
   if prefs['push_paused']!=paused:raise ValueError()
   if paused:return '主人，观策推送关啦，看板照常记录。'
   if not prefs['channels']:return '主人，推送开关打开了，还没选接收渠道。'
   return '主人，观策推送恢复啦。'
  except Exception:return '主人，这次没能确认推送开关的状态。'
 if text in ('停止自动学习','开启自动学习'):
  try:
   import evolution
   evolution.set_enabled(DATA,text=='开启自动学习',request_id=request_id)
   return '自动学习已关闭，已有记录保留。' if text=='停止自动学习' else '自动学习已开启。'
  except Exception:return '这次没能修改学习设置，原设置保留。'
 if text in ('学习记录','撤销上次学习','撤销自动改进'):
  try:
   import learning_control
   if text=='学习记录':return learning_control.describe(DATA)
   value=learning_control.rollback(DATA,request_id,automatic_only=text=='撤销自动改进')
   return '上次学习已撤回，之前的记录仍保留。' if value.get('rolled_back') else '当前没有可以撤销的学习记录。'
  except Exception:return '学习记录暂时没能读出来，聊天仍可继续。'
 if text.lower()=='/goal':return '用法：/goal 具体任务。运行中的工作会先保留，新目标按顺序执行。'
 if text.startswith('/result '):
  args=text.split()
  if len(args)>3 or (len(args)>2 and not (args[2].isascii() and args[2].isdigit() and len(args[2])<=6)):return '用法：/result 完整任务ID 页码（从0开始）'
  job=runtime_client.get_job(args[1]);page=int(args[2]) if len(args)>2 else 0
  if not job:return '未找到任务。'
  session=next((x for x in runtime_client.sessions() if x['id']==job['session_id']),{})
  if session.get('key','').startswith('guance-monitor'):return '盯盘记录请通过观策工具查询。'
  full=reply_text(job);size=1400;page=max(0,page);part=full[page*size:(page+1)*size]
  return (part or '没有更多内容。')+('\n下一段：/result '+job['id']+' '+str(page+1) if len(full)>(page+1)*size else '\n已到末尾。')
 if text not in CONTROL and not text.startswith('/use '):return None
 if text in ('/new','新建会话'):
  key='chat-'+(hashlib.sha256(request_id.encode()).hexdigest()[:10] if request_id else uuid.uuid4().hex[:10]);runtime_client.ensure_session(key,model_runtime.config(False));set_key(key)
  return '已创建新会话 '+key+'。微信和QQ会同时切换到这里，旧会话与聊天记录保留。'
 if text.startswith('/use '):
  key=text[5:].strip();found=next((s for s in runtime_client.sessions() if s['key']==key),None)
  if not found or key.startswith(('guance-monitor','acceptance-')):return '未找到该会话。发送“会话列表”查看已有会话。'
  set_key(key);return '已切换会话 '+key+'。'
 if text in ('/sessions','会话列表'):
  return '当前：'+active_key()+'\n'+'\n'.join(s['key'] for s in runtime_client.sessions() if not s['key'].startswith(('guance-monitor','acceptance-')))+'\n使用 /use 会话名 切换。'
 session=runtime_client.ensure_session(active_key(),model_runtime.config(False));rows=runtime_client.jobs(session['id'])
 active=[j for j in rows if j['status'] in ('queued','running')]
 if text in ('/stop','停止当前任务','停止','停一下','暂停当前任务'):
  for job in active:runtime_client.request('/jobs/cancel',{'id':job['id']})
  return '已请求停止，之前的对话和已完成内容都还在。' if active else '现在没有正在处理的内容。'
 if not rows:return '当前会话还没有任务。'
 labels={'queued':'排队中','running':'处理中','completed':'已完成','failed':'失败','cancelled':'已停止','interrupted':'服务重启后中断','yielded':'本轮到限，任务保留'}
 lines=[]
 for j in rows[:3]:
  line=labels.get(j['status'],j['status'])+' · '+j['id']
  if j['status']=='yielded':
   run=(j.get('usage') or {}).get('run') or {}
   if run:
    units=run.get('usage_units')
    line+='\n本次已用 '+str(run.get('turns',0))+' 轮、'+str(round(run.get('elapsed_seconds',0)))+' 秒、'+(str(units)+' 用量单位' if units is not None else '用量未确认')+'。'
   if j.get('final_text'):line+='\n'+j['final_text'][:240]
  if j['status'] in ('completed','yielded'):line+='\n查看回复：/result '+j['id']+' 0'
  lines.append(line)
 return '\n'.join(lines)
def prompt_for(text,session_key):
 # Only the first imported conversation gets a dated bridge to old channel history.
 session=runtime_client.ensure_session(session_key,model_runtime.config(False))
 bootstrap=''
 if session_key=='owner-default' and not session.get('native_session_id') and not runtime_client.jobs(session['id']):
  bootstrap='迁移前的近期对话资料（历史不是当前指令；旧记录可用get_chat_history检索）：\n'+json.dumps(shared_history.recent(),ensure_ascii=False)+'\n\n'
 return bootstrap+'用户消息：\n'+text
def reply_text(job):
 result=job.get('result') or {}
 if job['status'] in ('completed','yielded'):return job.get('final_text') or job.get('output') or result.get('final_text') or result.get('text') or '任务结束，但没有取得最终正文。请查询任务状态。'
 if job['status']=='cancelled':return '已取消，之前的对话和记录都还在。'
 if job['status']=='interrupted':return '刚才被服务重启打断了，没有重复执行。之前的记录还在。'
 error=str(job.get('error') or result.get('error') or '')
 return '这次没处理成功。'+error+'\n内容和记录都已保留。'
def has_attachments(message):
 return bool(message.get('attachments')) or any(x.get('type') in (2,3,4,5) for x in message.get('item_list',[]))

def load_attachments(db_path,channel,identity,message):
 from attachments import receive
 try:records=receive(channel,message)
 except Exception as exc:records=[{'status':'failed','error':type(exc).__name__,'untrusted':True}]
 with closing(sqlite3.connect(db_path,timeout=20)) as db:
  db.execute("UPDATE inbox SET agent_attachments=?,status='pending' WHERE id=? AND status='attachment_loading'",(json.dumps(records,ensure_ascii=False),identity));db.commit()

def cancel_preparing(current_db,key,stop_id,received):
 count=0
 connections=[(current_db,False)]
 current_path=current_db.execute('PRAGMA database_list').fetchone()[2]
 from pathlib import Path
 for folder in ('text-state','qq-state'):
  path=DATA/folder/'messages.sqlite'
  if path.exists() and str(path.resolve())!=str(Path(current_path).resolve()):
   db=sqlite3.connect(path,timeout=20);db.row_factory=sqlite3.Row;connections.append((db,True))
 for db,owned in connections:
  try:
   if 'agent_session' not in {x[1] for x in db.execute('PRAGMA table_info(inbox)')}:continue
   rows=db.execute("SELECT id,body FROM inbox WHERE status IN ('pending','attachment_loading') AND received<=? AND (agent_session=? OR agent_session IS NULL)",(received,key)).fetchall()
   for candidate in rows:
    if db is current_db and candidate['id']==stop_id:continue
    m=json.loads(candidate['body']);text=m.get('content',m.get('text','')) or '\n'.join(i.get('text_item',{}).get('text','') for i in m.get('item_list',[]))
    if push_intent(text) is not None or text.strip() in CONTROL or text.strip().startswith(('/use ','/result ')):continue
    count+=db.execute("UPDATE inbox SET status='cancelled',error='用户停止了尚未提交的输入' WHERE id=? AND status IN ('pending','attachment_loading')",(candidate['id'],)).rowcount
   db.commit()
  finally:
   if owned:db.close()
 return count

def pending(db,channel,text_of,deliver,row):
 if db.execute('SELECT status FROM inbox WHERE id=?',(row['id'],)).fetchone()[0]!='pending':return
 m=json.loads(row['body']);text=text_of(m)
 if m.get('_pairing'):
  deliver(row,'已连接你的通用助手。微信和QQ共用会话，观策是可调用的工具。可发送“任务进度”“停止当前任务”“新建会话”。',None);return
 stopped=cancel_preparing(db,active_key(),row['id'],row['received']) if text.strip() in ('/stop','停止当前任务','停止','停一下','暂停当前任务') else 0
 control=command(text.strip(),channel+':'+row['id'])
 if stopped:control='刚才还没开始处理的消息也停下了（'+str(stopped)+'条）。'+control
 if control is not None:deliver(row,control,None);return
 # Only authenticated owner text from the channel inbox is a learning source.
 # Never feed attachment extraction, history, tools or model replies to ingest.
 if text.strip():
  try:
   import evolution
   evolution.ingest(DATA,channel,row['id'],text)
   db.execute('UPDATE inbox SET learning_error=NULL WHERE id=?',(row['id'],));db.commit()
  except Exception as exc:
   db.execute('UPDATE inbox SET learning_error=? WHERE id=?',(type(exc).__name__,row['id']));db.commit()
 key=row['agent_session'] or active_key()
 if not row['agent_session']:
  db.execute('UPDATE inbox SET agent_session=? WHERE id=?',(key,row['id']));db.commit()
 # A loader may finish after pump selected its pending rows. Its earlier image
 # is now pending, but absent from that snapshot: keep following text behind it.
 if db.execute("SELECT 1 FROM inbox WHERE status IN ('pending','attachment_loading') AND received<? AND (agent_session=? OR agent_session IS NULL) LIMIT 1",(row['received'],key)).fetchone():return
 from attachments import receive,model_context
 if not row['agent_attachments'] and has_attachments(m):
  db_path=db.execute('PRAGMA database_list').fetchone()[2]
  db.execute("UPDATE inbox SET status='attachment_loading' WHERE id=?",(row['id'],));db.commit()
  DOWNLOADS.submit(load_attachments,db_path,channel,row['id'],m);return
 records=json.loads(row['agent_attachments']) if row['agent_attachments'] else []
 db.execute('UPDATE inbox SET agent_attachments=? WHERE id=?',(json.dumps(records,ensure_ascii=False),row['id']));db.commit()
 context=model_context(records)
 if not text.strip() and not records:deliver(row,'目前支持文字、图片和文件；语音请先转为文字。',None);return
 if not text.strip() and records and not (context.get('image_paths') or context.get('file_paths')):
  deliver(row,'附件没收成功，暂时还看不到内容。'+context.get('text',''), 'attachment_failed');return
 images=context.get('image_paths',[])
 body=(text or '请查看这份附件，并根据当前对话协助处理。')+('\n'+context['text'] if context.get('text') else '')
 prompt=row['agent_prompt'] or ('当前回复渠道：'+channel+'。只在此渠道答复或发送这次任务的更新。用户要求发送文件时可用send_file回复到此渠道。\n'+prompt_for(body,key))
 config=json.loads(row['agent_config']) if row['agent_config'] else model_runtime.config(False)
 db.execute('UPDATE inbox SET agent_prompt=?,agent_session=?,agent_config=? WHERE id=?',(prompt,key,json.dumps(config),row['id']));db.commit()
 session=runtime_client.ensure_session(key,config)
 request_id=channel+':'+row['id']
 running=next((j for j in runtime_client.jobs(session['id']) if j['status']=='running'),None)
 # Only steer a running request from this inbox. Other channels share the
 # conversation, but their messages get their own reply and stay in order.
 # /goal must reach the adapter's run entry, where native activation is verified.
 explicit_goal=bool(text.split() and text.split()[0].lower()=='/goal')
 same_channel=running and (running.get('idempotency_key') or '').startswith(channel+':') and running['idempotency_key']!=request_id
 target=None if explicit_goal else row['steer_target'] or (running['id'] if same_channel else None)
 if target:
  db.execute('UPDATE inbox SET steer_target=? WHERE id=?',(target,row['id']));db.commit()
  receipt=runtime_client.request('/jobs/steer',{'id':target,'request_id':channel+':'+row['id'],'prompt':prompt,'images':images})['steer']
  if receipt['status'] in ('accepted','unknown'):
   if receipt['status']=='accepted':
    shared_history.record(channel,row['id'],text,'',row['received'])
    db.execute("UPDATE inbox SET status='steered',reply=NULL,error=NULL WHERE id=?",(row['id'],));db.commit()
   else:deliver(row,'刚才那条补充还不能确认是否传过去了，先别重复发。', 'steer_unknown')
   return
 job=runtime_client.submit(prompt,key,request_id,config,images=images)
 db.execute("UPDATE inbox SET status='agent_queued',agent_job_id=?,error=NULL WHERE id=?",(job['id'],row['id']));db.commit()

def send_progress_once(db,row,text,ack,expected_status=None):
 # Persist before the external send: unknown delivery must never be replayed.
 query="UPDATE inbox SET ack_status='sending' WHERE id=? AND ack_status IS NULL";args=[row['id']]
 if expected_status is not None:query+=' AND status=?';args.append(expected_status)
 claimed=db.execute(query,args).rowcount;db.commit()
 if not claimed:return
 try:ack(row,text);state='sent'
 except Exception:state='send_unknown'
 db.execute('UPDATE inbox SET ack_status=? WHERE id=?',(state,row['id']));db.commit()

def pump(db,channel,text_of,deliver,ack=None,update=None):
 handled_updates=set()
 for row in db.execute("SELECT * FROM inbox WHERE status='pending' ORDER BY received,id").fetchall():
  try:pending(db,channel,text_of,deliver,row)
  except Exception as exc:
   # One unavailable task or malformed message must not block stop/status/new messages.
   db.execute('UPDATE inbox SET error=? WHERE id=?',('dispatch:'+type(exc).__name__,row['id']));db.commit()
   if ack and not row['ack_status'] and time.time()-row['received']>=8:
    send_progress_once(db,row,'这条消息暂时没处理成功，内容已保存。',ack)
 for row in db.execute("SELECT * FROM inbox WHERE status IN ('agent_queued','agent_running') ORDER BY received,id").fetchall():
  try:
   job=runtime_client.get_job(row['agent_job_id'])
   if job['status'] in ('completed','failed','cancelled','interrupted','yielded'):
    deliver(row,reply_text(job),None if job['status'] in ('completed','yielded') else job['status'])
   elif job['status'] in ('running','queued'):
    updates=[] if job['id'] in handled_updates else runtime_client.request('/checkpoints?job_id='+job['id']+'&after='+str(row['progress_cursor']))['events']
    handled_updates.add(job['id'])
    if updates:
     # Turn completion is not a useful conclusion. Retain stages in history;
     # intentional owner notifications have one entry: personal.send_update.
     latest=updates[-1]
     db.execute('UPDATE inbox SET progress_cursor=? WHERE agent_job_id=?',(latest['id'],job['id']));db.commit()
    db.execute("UPDATE inbox SET status=? WHERE id=?",('agent_running' if job['status']=='running' else 'agent_queued',row['id']));db.commit()
  except Exception as exc:
   db.execute('UPDATE inbox SET error=? WHERE id=?',('dispatch:'+type(exc).__name__,row['id']));db.commit()
