"""Single-owner text bridge: Tencent iLink protocol + native Codex CLI.

Wire fields follow Tencent openclaw-weixin 2.4.10 api.ts/types.ts/send.ts.
No OAuth copy; no account discovery; durable inbox/cursor and send-unknown state.
"""
import base64,hashlib,json,os,secrets,shutil,socket,sqlite3,subprocess,time,uuid
import ssl,threading
import channel_dispatch
from pathlib import Path
from urllib.request import Request,urlopen
from urllib.parse import urlparse
from urllib.error import HTTPError
import shared_history
import model_runtime
from paths import DATA, WORKSPACE
ROOT=DATA;STATE=ROOT/'text-state';STATE.mkdir(parents=True,exist_ok=True)
DB=STATE/'messages.sqlite';STATUS=STATE/'status.json'
STATUS_LOCK=threading.Lock()
POLL_HEALTH={'last_success_at':None,'consecutive_errors':0,'last_error':None}
def save(path,value):
 tmp=path.with_suffix('.new');tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8');tmp.replace(path)
def connect():
 db=sqlite3.connect(DB,timeout=20);db.row_factory=sqlite3.Row
 db.executescript('CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT); CREATE TABLE IF NOT EXISTS inbox(id TEXT PRIMARY KEY,body TEXT,status TEXT,received REAL,reply TEXT,client_id TEXT,error TEXT); CREATE TABLE IF NOT EXISTS conversation(id INTEGER PRIMARY KEY,role TEXT,text TEXT);')
 return db
def status(**extra):
 with STATUS_LOCK:
  value=dict(pid=os.getpid(),running=True,updated=time.time(),channel='weixin',role='chat_channel',poll_health=dict(POLL_HEALTH),**extra);save(STATUS,value)

def transport_failure(error,a):
 # urllib wraps connect/TLS/DNS failures in URLError.reason. Keep that cause,
 # without copying headers, account identifiers or request contents into logs.
 reason=getattr(error,'reason',error)
 kind='http' if isinstance(error,HTTPError) else 'tls' if isinstance(reason,ssl.SSLError) else 'dns' if isinstance(reason,socket.gaierror) else 'timeout' if isinstance(reason,TimeoutError) else 'tcp' if isinstance(reason,ConnectionError) else 'unknown'
 description=str(reason)
 for value in (a.get('token'),a.get('userId')):
  if value:description=description.replace(value,'[redacted]')
 detail=dict(at=time.time(),error_type=type(error).__name__,reason_type=type(reason).__name__,category=kind,reason=description[:500],errno=getattr(reason,'errno',None),winerror=getattr(reason,'winerror',None))
 if isinstance(error,HTTPError):detail['http_status']=error.code
 POLL_HEALTH['consecutive_errors']+=1;POLL_HEALTH['last_error']=detail
 with (STATE/'transport.log').open('a',encoding='utf8') as log:log.write(json.dumps(detail,ensure_ascii=False)+'\n')
 status(phase='channel_error',error_type=detail['error_type'],error_reason=detail['reason'],error_category=kind)
 return detail
def account():
 files=list((ROOT/'state/openclaw-weixin/accounts').glob('*.json'))
 if len(files)!=1:raise ValueError('Exactly one bound account required')
 a=json.loads(files[0].read_text(encoding='utf8'))
 if not a.get('token') or not a.get('userId'):raise ValueError('Bound account incomplete')
 u=urlparse(a['baseUrl'])
 if u.scheme!='https' or u.hostname!='ilinkai.weixin.qq.com':raise ValueError('Unexpected Weixin endpoint')
 return a
def request(a,endpoint,body,timeout=40):
 body=dict(body,base_info=dict(channel_version='2.4.10',bot_agent='GuanceTextBridge/0.1'))
 headers={'Content-Type':'application/json','AuthorizationType':'ilink_bot_token','Authorization':'Bearer '+a['token'],'X-WECHAT-UIN':base64.b64encode(str(secrets.randbits(32)).encode()).decode(),'iLink-App-Id':'bot','iLink-App-ClientVersion':str((2<<16)|(4<<8)|10)}
 req=Request(a['baseUrl'].rstrip('/')+'/ilink/bot/'+endpoint,data=json.dumps(body,ensure_ascii=False).encode(),headers=headers)
 with urlopen(req,timeout=timeout) as response:r=json.load(response)
 if r.get('ret',0)!=0 or r.get('errcode',0)!=0:raise ValueError('Weixin error '+str(r.get('ret') or r.get('errcode')))
 return r
def text_of(message):return '\n'.join(str(i.get('text_item',{}).get('text','')) for i in message.get('item_list',[]) if i.get('type')==1).strip()
def ingest(db,response,owner):
 # Commit cursor only together with the durable inbox. Unknown owners are ignored.
 for m in response.get('msgs',[]):
  if m.get('from_user_id')!=owner or m.get('message_type')!=1:continue
  identity=m.get('message_id') or m.get('client_id') or hashlib.sha256(json.dumps(m,sort_keys=True).encode()).hexdigest()
  db.execute('INSERT OR IGNORE INTO inbox(id,body,status,received) VALUES (?,?,?,?)',(str(identity),json.dumps(m,ensure_ascii=False),'pending',time.time()))
 if response.get('get_updates_buf'):db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',('cursor',response['get_updates_buf']))
 db.commit()
def generate(db,message):
 text=text_of(message)
 if not text:return '首版目前支持文字对话。请把问题转成文字发给我。'
 return model_runtime.run(channel_dispatch.prompt_for(text,channel_dispatch.active_key()))

def send(a,message,text,client_id):
 if not message.get('context_token'):raise ValueError('Missing reply context')
 return request(a,'sendmessage',dict(msg=dict(from_user_id='',to_user_id=a['userId'],client_id=client_id,message_type=2,message_state=2,item_list=[dict(type=1,text_item=dict(text=text))],context_token=message['context_token'])),20)
def process(db,a,row,prepared_reply=None,prepared_error=None):
 m=json.loads(row['body']);identity=row['id'];status(phase='thinking',current_message_id=identity)
 db.execute('UPDATE inbox SET status=? WHERE id=?',('processing',identity));db.commit()
 model_error=prepared_error
 try:reply=prepared_reply if prepared_reply is not None else row['reply'] or generate(db,m)
 except Exception as e:
  model_error=type(e).__name__
  db.execute('UPDATE inbox SET status=?,error=? WHERE id=?',('model_failed',model_error,identity));db.commit()
  reply=channel_dispatch.GENERATION_FAILED
 reply=channel_dispatch.clip(reply,row,3500)
 cid=row['client_id'] or 'guance-'+uuid.uuid4().hex
 # Persist the final text/client id before sending. Crash after this point is
 # unknown delivery, never a silent resend on restart.
 db.execute('UPDATE inbox SET reply=?,client_id=?,status=? WHERE id=?',(reply,cid,'sending',identity));db.commit()
 try:receipt=send(a,m,reply,cid)
 except Exception as e:
  db.execute('UPDATE inbox SET status=?,error=? WHERE id=?',('send_unknown',type(e).__name__,identity));db.commit();status(phase='send_unknown',current_message_id=identity);return
 db.execute('UPDATE inbox SET status=?,error=? WHERE id=?',('sent',model_error,identity))
 db.execute('INSERT INTO conversation(role,text) VALUES (?,?)',('user',text_of(m)))
 db.execute('INSERT INTO conversation(role,text) VALUES (?,?)',('assistant',reply));db.commit()
 shared_history.record('weixin',identity,text_of(m),reply)
 status(phase='listening',last_replied_message_id=identity,last_reply_at=time.time(),send_receipt_ok=True,model_succeeded=(model_error is None) if prepared_reply is None or ('agent_job_id' in row.keys() and row['agent_job_id']) else None)
def dispatch(a):
 db=connect();channel_dispatch.migrate(db)
 while True:
  try:channel_dispatch.pump(db,'weixin',text_of,lambda row,reply,error:process(db,a,row,reply,error),lambda row,text:send(a,json.loads(row['body']),text,'guance-ack-'+row['id']))
  except Exception as e:status(phase='dispatch_error',error_type=type(e).__name__)
  time.sleep(.5)

def run():
 # Loopback bind is an OS-owned single-instance lock, released after a crash.
 lock=socket.socket();lock.bind(('127.0.0.1',18877));lock.listen(1)
 a=account();db=connect()
 db.execute("UPDATE inbox SET status='send_unknown' WHERE status='sending'")
 db.execute("UPDATE inbox SET status='pending' WHERE status='processing'");db.commit()
 status(phase='starting')
 threading.Thread(target=dispatch,args=(a,),daemon=True).start()
 try:
  while True:
   row=db.execute("SELECT value FROM meta WHERE key='cursor'").fetchone()
   try:
    status(phase='listening');r=request(a,'getupdates',dict(get_updates_buf=row['value'] if row else ''));ingest(db,r,a['userId'])
    POLL_HEALTH['last_success_at']=time.time();POLL_HEALTH['consecutive_errors']=0
    status(phase='listening')
   except (TimeoutError,socket.timeout):continue
   except Exception as e:transport_failure(e,a);time.sleep(5)
 except KeyboardInterrupt:pass
 finally:
  save(STATUS,dict(running=False,pid=os.getpid(),updated=time.time()));db.close();lock.close()
if __name__=='__main__':run()
