"""Private QQ C2C adapter. Wire contract checked against official QQBot plugin.
No group processing, owner requires a local one-use pairing phrase.
"""
import sys,json,time,threading,socket,secrets,re
from pathlib import Path
from paths import DATA
ROOT=DATA
import websocket
import text_bridge as base
import shared_history
import channel_dispatch
from urllib.request import Request,urlopen
from urllib.parse import urlparse,quote
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
STATE=ROOT/'qq-state';STATE.mkdir(parents=True,exist_ok=True)
base.STATE=STATE;base.DB=STATE/'messages.sqlite'
CREDENTIALS=STATE/'credentials.json'
STATUS=STATE/'status.json'
state_lock=threading.Lock()
def status(**values):
 with state_lock:
  old=json.loads(STATUS.read_text()) if STATUS.exists() else {}
  old.update(values,updated=time.time(),pid=__import__('os').getpid())
  base.save(STATUS,old)
def http(url,body=None,token=None):
 headers={'Content-Type':'application/json'}
 if token:headers['Authorization']='QQBot '+token
 with urlopen(Request(url,data=None if body is None else json.dumps(body).encode(),headers=headers),timeout=25) as r:result=json.load(r)
 if result.get('code',0):raise ValueError('QQ API code '+str(result['code']))
 return result
token_lock=threading.Lock();token_value='';token_expiry=0
def token():
 global token_value,token_expiry
 with token_lock:
  if time.time()<token_expiry:return token_value
  c=json.loads(CREDENTIALS.read_text())
  r=http('https://bots.qq.com/app/getAppAccessToken',{'appId':c['appId'],'clientSecret':c['appSecret']})
  token_value=r['access_token'];token_expiry=time.time()+int(r['expires_in'])-60
  return token_value
def pair_phrase():
 p=STATE/'pairing.json'
 if not p.exists():base.save(p,{'phrase':'连接 '+secrets.token_hex(4)})
 return json.loads(p.read_text())['phrase']
def ingest(db,event):
 if event.get('t')!='C2C_MESSAGE_CREATE':return False
 m=event['d'];owner=m.get('author',{}).get('user_openid');identity=m.get('id');content=m.get('content','').strip()
 if not owner or not identity:return False
 bound=db.execute("SELECT value FROM meta WHERE key='owner'").fetchone()
 if not bound:
  if not secrets.compare_digest(content.encode(),pair_phrase().encode()):return False
  db.execute("INSERT INTO meta VALUES ('owner',?)",(owner,))
  m['_pairing']=True
 elif bound['value']!=owner:return False
 db.execute('INSERT OR IGNORE INTO inbox(id,body,status,received) VALUES (?,?,?,?)',(identity,json.dumps(m,ensure_ascii=False),'pending',time.time()))
 db.commit();return True
def send(m,reply):
 owner=m['author']['user_openid']
 return http('https://api.sgroup.qq.com/v2/users/'+quote(owner,safe='')+'/messages',dict(content=reply,msg_type=0,**({} if m.get('_proactive') else {'msg_id':m['id'],'msg_seq':m.get('_reply_seq',1)})),token())
def process(db,row,prepared_reply=None,prepared_error=None):
 identity=row['id'];m=json.loads(row['body']);text=m.get('content','').strip();err=prepared_error
 db.execute("UPDATE inbox SET status='processing' WHERE id=?",(identity,));db.commit();status(model='thinking')
 try:
  if prepared_reply is not None:reply=prepared_reply
  elif row['reply']:reply=row['reply']
  elif m.get('_pairing'):reply='已连接你的通用助手。QQ和微信共用会话，观策作为工具使用。'
  else:reply=base.generate(db,{'item_list':[{'type':1,'text_item':{'text':text}}]})
 except Exception as e:err=type(e).__name__;reply=channel_dispatch.GENERATION_FAILED
 reply=channel_dispatch.clip(reply,row,1800)
 db.execute("UPDATE inbox SET status='sending',reply=?,error=? WHERE id=?",(reply,err,identity));db.commit()
 if 'ack_status' in row.keys() and row['ack_status']:m['_reply_seq']=2
 if 'agent_job_id' in row.keys() and row['agent_job_id'] and time.time()-row['received']>240:m['_proactive']=True
 try:receipt=send(m,reply)
 except Exception as e:
  db.execute("UPDATE inbox SET status='send_unknown',error=? WHERE id=?",(type(e).__name__,identity));db.commit();status(model='idle',delivery='send_unknown');return
 db.execute("UPDATE inbox SET status='sent' WHERE id=?",(identity,));db.commit()
 shared_history.record('qq',identity,text,reply)
 status(model='idle',delivery='sent',last_reply_at=time.time(),model_succeeded=(err is None and not m.get('_pairing')) if prepared_reply is None or ('agent_job_id' in row.keys() and row['agent_job_id']) else None,paired=True)
def worker():
 db=base.connect();channel_dispatch.migrate(db)
 while True:
  try:channel_dispatch.pump(db,'qq',lambda m:m.get('content','').strip(),lambda row,reply,error:process(db,row,reply,error),lambda row,text:send(json.loads(row['body']),text))
  except Exception as e:status(worker_error=type(e).__name__)
  time.sleep(.5)

def gateway():
 db=base.connect();session=None;seq=None
 while True:
  ws=None
  try:
   access=token();url=http('https://api.sgroup.qq.com/gateway',token=access)['url']
   u=urlparse(url)
   if u.scheme!='wss' or not (u.hostname.endswith('.qq.com') or u.hostname.endswith('.sgruppen.com')):raise ValueError('Unexpected gateway')
   ws=websocket.create_connection(url,timeout=1)
   heartbeat=time.monotonic()+30;interval=30;awaiting_ack=False
   while True:
    if time.monotonic()>=heartbeat:
     if awaiting_ack:raise TimeoutError('Heartbeat ACK missing')
     ws.send(json.dumps({'op':1,'d':seq}));awaiting_ack=True;heartbeat=time.monotonic()+interval
    try:raw=ws.recv()
    except websocket.WebSocketTimeoutException:continue
    if not raw:raise ConnectionError('Gateway closed')
    event=json.loads(raw);op=event['op']
    if op==10:
     interval=event['d']['heartbeat_interval']/1000;heartbeat=time.monotonic()+interval
     payload={'token':'QQBot '+access,'session_id':session,'seq':seq} if session else {'token':'QQBot '+access,'intents':1<<25,'shard':[0,1]}
     ws.send(json.dumps({'op':6 if session else 2,'d':payload}))
    elif op==11:awaiting_ack=False;status(channel='connected',heartbeat_at=time.time())
    elif op==0:
     ingest(db,event)
     if event.get('t')=='READY':session=event['d']['session_id'];status(channel='connected',connected_at=time.time())
     if event.get('t')=='RESUMED':status(channel='connected')
     if event.get('s') is not None:seq=event['s']
    elif op==9:session=None;seq=None;raise ConnectionError('Session invalid')
    elif op==7:raise ConnectionError('Reconnect requested')
    elif op==1:ws.send(json.dumps({'op':1,'d':seq}))
  except Exception as e:status(channel='reconnecting',error_type=type(e).__name__);time.sleep(5)
  finally:
   if ws:ws.close()
class Page(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_GET(self):
  if self.path=='/status':data=STATUS.read_bytes() if STATUS.exists() else b'{}';mime='application/json'
  elif self.path.startswith('/qr.png'):
   p=STATE/'qr.png';data=p.read_bytes() if p.exists() else b'';mime='image/png'
  elif self.path=='/':
   phrase=pair_phrase()
   data=('''<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>连接观策 QQ 助手</title><style>body{background:#111b28;color:#e8eef6;font:18px system-ui;max-width:650px;margin:40px auto;padding:20px}img{width:300px;max-width:100%}code{display:block;padding:16px;background:#283951;user-select:all}p{line-height:1.7}</style><h1>连接观策 QQ 助手</h1><p>1. 用手机 QQ 扫码，按官方页面创建或绑定机器人。</p><img id="qr" src="/qr.png"><p>2. 打开机器人聊天，发送下面这句话，确认只有你能访问个人资料：</p><code>'''+phrase+'''</code><p>3. 收到“已连接”后即可直接聊天。微信继续保留。</p><p id="status">等待扫码</p><script>setInterval(async()=>{let s=await(await fetch('/status')).json();document.getElementById('status').textContent=s.paired?'已配对，可以聊天':s.channel==='connected'?'QQ已连接，请发送上面的配对文字':s.channel==='waiting_scan'?'等待扫码':s.channel||'正在连接';document.getElementById('qr').src='/qr.png?t='+Date.now()},4000)</script>''').encode();mime='text/html; charset=utf-8'
  else:self.send_error(404);return
  self.send_response(200);self.send_header('Content-Type',mime);self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
def run():
 lock=socket.socket();lock.bind(('127.0.0.1',18878));lock.listen(1)
 db=base.connect()
 paired=db.execute("SELECT value FROM meta WHERE key='owner'").fetchone() is not None
 db.close()
 pair_phrase();status(channel='starting',model='idle',paired=paired)
 server=ThreadingHTTPServer(('127.0.0.1',18879),Page)
 threading.Thread(target=server.serve_forever,daemon=True).start()
 while not CREDENTIALS.exists():status(channel='waiting_scan');time.sleep(2)
 threading.Thread(target=worker,daemon=True).start();gateway()
if __name__=='__main__':run()
