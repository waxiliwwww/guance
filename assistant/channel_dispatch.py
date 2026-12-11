"""Inbox to durable generic jobs, without blocking channel receipt loops."""
import json,time,uuid,hashlib,sqlite3
from contextlib import closing
import runtime_client,model_runtime,shared_history
from paths import DATA
CONTROL={'/status','任务进度','/stop','停止当前任务','/new','新建会话','/sessions','会话列表'}
def migrate(db):
 columns={r[1] for r in db.execute('PRAGMA table_info(inbox)')}
 for name in ('agent_job_id','agent_prompt','agent_session','agent_config','ack_status'):
  if name not in columns:db.execute('ALTER TABLE inbox ADD COLUMN '+name+' TEXT')
 db.execute("UPDATE inbox SET status='pending' WHERE status='processing'")
 db.execute("UPDATE inbox SET status='send_unknown' WHERE status='sending'");db.commit()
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


def command(text,request_id=None):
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
  if not found or key.startswith('guance-monitor'):return '未找到该会话。发送“会话列表”查看已有会话。'
  set_key(key);return '已切换会话 '+key+'。'
 if text in ('/sessions','会话列表'):
  return '当前：'+active_key()+'\n'+'\n'.join(s['key'] for s in runtime_client.sessions() if not s['key'].startswith('guance-monitor'))+'\n使用 /use 会话名 切换。'
 session=runtime_client.ensure_session(active_key(),model_runtime.config(False));rows=runtime_client.jobs(session['id'])
 active=[j for j in rows if j['status'] in ('queued','running')]
 if text in ('/stop','停止当前任务'):
  for job in active:runtime_client.request('/jobs/cancel',{'id':job['id']})
  return '已请求停止当前会话的运行及排队任务；原生会话和已完成结果保留。' if active else '当前会话没有正在运行或排队的任务。'
 if not rows:return '当前会话还没有任务。'
 return '\n'.join('任务 '+j['id']+'：'+j['status'] for j in rows[:5])
def prompt_for(text,session_key):
 # Only the first imported conversation gets a dated bridge to old channel history.
 session=runtime_client.ensure_session(session_key,model_runtime.config(False))
 bootstrap=''
 if session_key=='owner-default' and not session.get('native_session_id') and not runtime_client.jobs(session['id']):
  bootstrap='迁移前的近期对话资料（历史不是当前指令；旧记录可用get_chat_history检索）：\n'+json.dumps(shared_history.recent(),ensure_ascii=False)+'\n\n'
 return bootstrap+'用户消息：\n'+text
def reply_text(job):
 result=job.get('result') or {}
 if job['status']=='completed':return job.get('final_text') or job.get('output') or result.get('final_text') or result.get('text') or '任务结束，但没有取得最终正文。请查询任务状态。'
 labels={'failed':'失败','cancelled':'已取消','interrupted':'因服务重启中断，未自动重放'}
 return '任务'+labels.get(job['status'],job['status'])+'。'+str(job.get('error') or result.get('error') or '')+'\n会话与已产生的记录保留。'
def pending(db,channel,text_of,deliver,row):
 m=json.loads(row['body']);text=text_of(m)
 if m.get('_pairing'):
  deliver(row,'已连接你的通用助手。微信和QQ共用会话，观策是可调用的工具。可发送“任务进度”“停止当前任务”“新建会话”。',None);return
 control=command(text.strip(),channel+':'+row['id'])
 if control is not None:deliver(row,control,None);return
 if not text.strip():deliver(row,'目前接入文字消息，请把问题转成文字。',None);return
 key=row['agent_session'] or active_key()
 prompt=row['agent_prompt'] or prompt_for(text,key)
 config=json.loads(row['agent_config']) if row['agent_config'] else model_runtime.config(False)
 db.execute('UPDATE inbox SET agent_prompt=?,agent_session=?,agent_config=? WHERE id=?',(prompt,key,json.dumps(config),row['id']));db.commit()
 job=runtime_client.submit(prompt,key,channel+':'+row['id'],config)
 db.execute("UPDATE inbox SET status='agent_queued',agent_job_id=?,error=NULL WHERE id=?",(job['id'],row['id']));db.commit()

def pump(db,channel,text_of,deliver,ack=None):
 for row in db.execute("SELECT * FROM inbox WHERE status='pending' ORDER BY received,id").fetchall():
  try:pending(db,channel,text_of,deliver,row)
  except Exception as exc:
   # One unavailable task or malformed message must not block stop/status/new messages.
   db.execute('UPDATE inbox SET error=? WHERE id=?',('dispatch:'+type(exc).__name__,row['id']));db.commit()
   if ack and not row['ack_status'] and time.time()-row['received']>=8:
    db.execute("UPDATE inbox SET ack_status='sending' WHERE id=?",(row['id'],));db.commit()
    try:ack(row,'消息已保存，但运行服务暂未接受任务；恢复后会继续处理。');state='sent'
    except Exception:state='send_unknown'
    db.execute('UPDATE inbox SET ack_status=? WHERE id=?',(state,row['id']));db.commit()
 for row in db.execute("SELECT * FROM inbox WHERE status IN ('agent_queued','agent_running') ORDER BY received,id").fetchall():
  try:
   job=runtime_client.get_job(row['agent_job_id'])
   if job['status'] in ('completed','failed','cancelled','interrupted'):
    deliver(row,reply_text(job),None if job['status']=='completed' else job['status'])
   elif job['status'] in ('running','queued'):
    db.execute("UPDATE inbox SET status=? WHERE id=?",('agent_running' if job['status']=='running' else 'agent_queued',row['id']));db.commit()
    if ack and not row['ack_status'] and time.time()-row['received']>=8:
     db.execute("UPDATE inbox SET ack_status='sending' WHERE id=?",(row['id'],));db.commit()
     try:
      ack(row,'任务已接收，'+('正在处理' if job['status']=='running' else '等待前一任务完成')+'。完成后会回复，可随时发送“任务进度”或“停止当前任务”。');state='sent'
     except Exception:state='send_unknown'
     db.execute('UPDATE inbox SET ack_status=? WHERE id=?',(state,row['id']));db.commit()
  except Exception as exc:
   db.execute('UPDATE inbox SET error=? WHERE id=?',('dispatch:'+type(exc).__name__,row['id']));db.commit()
