"""Durable, single-recipient outbound delivery; ambiguous sends never auto-repeat."""
import json,sqlite3,time,re,uuid
from contextlib import closing
from urllib.error import HTTPError
from paths import DATA
import text_bridge as weixin
import qq_bridge as qq
import shared_history
DB=DATA/'monitor-state'/'delivery.sqlite'
def connect():
 DB.parent.mkdir(parents=True,exist_ok=True)
 db=sqlite3.connect(DB,timeout=20);db.row_factory=sqlite3.Row
 db.execute('CREATE TABLE IF NOT EXISTS delivery(id TEXT,channel TEXT,status TEXT,body TEXT,error TEXT,updated REAL,PRIMARY KEY(id,channel))')
 db.commit();return db
def recent():
 with closing(connect()) as db:return [dict(r) for r in db.execute('SELECT id,channel,status,error,updated FROM delivery ORDER BY updated DESC LIMIT 12')]
def saved_text(identity):
 with closing(connect()) as db:
  row=db.execute('SELECT body FROM delivery WHERE id=? ORDER BY updated LIMIT 1',(identity,)).fetchone()
 return row['body'] if row else None

def recover_interrupted():
 with closing(connect()) as db:
  db.execute("UPDATE delivery SET status='send_unknown',error='worker_restarted_during_send',updated=? WHERE status='sending'",(time.time(),));db.commit()
def send_weixin(identity,text):
 a=weixin.account()
 with closing(sqlite3.connect(DATA/'text-state'/'messages.sqlite')) as db:
  rows=db.execute('SELECT body FROM inbox ORDER BY received DESC').fetchall()
 m=next((json.loads(r[0]) for r in rows if json.loads(r[0]).get('context_token') and json.loads(r[0]).get('from_user_id')==a['userId']),None)
 if m is None:raise ValueError('weixin_missing_conversation_context')
 return weixin.send(a,m,text,'guance-notify-'+identity)
def send_qq(identity,text):
 with closing(sqlite3.connect(DATA/'qq-state'/'messages.sqlite')) as db:row=db.execute("SELECT value FROM meta WHERE key='owner'").fetchone()
 if not row:raise ValueError('qq_not_paired')
 # This is genuinely proactive: never reuse a user's message ID to bypass quotas.
 from urllib.parse import quote
 content=re.sub(r'https?://[^\s)）]+','[来源链接见观策看板]',text)
 return qq.http('https://api.sgroup.qq.com/v2/users/'+quote(row[0],safe='')+'/messages',{'content':content[:1800],'msg_type':0},qq.token())
def monitor_channels(prefs=None):
 from mcp_tools import api
 settings=prefs if prefs is not None else api('/api/settings')
 selected=settings['channels']
 if not isinstance(selected,list) or any(c not in ('weixin','qq') for c in selected):
  raise ValueError('Invalid monitor channels')
 if settings.get('push_paused') or not selected:return ()
 if len(selected)==1:return tuple(selected)
 # Only authenticated inbound messages advance the route, never outbound replies.
 latest=[]
 for channel,folder in [('weixin','text-state'),('qq','qq-state')]:
  path=DATA/folder/'messages.sqlite'
  if not path.exists():continue
  with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as inbox:
   stamp=inbox.execute("SELECT MAX(received) FROM inbox WHERE id NOT LIKE 'followup-result:%'").fetchone()[0]
   if stamp is not None:latest.append((stamp,channel))
 return (max(latest)[1],) if latest else ()

def deliver(identity,text,channels=None,history_channel='monitor',prefs=None):
 routed=channels is None
 if routed:
  channels=monitor_channels(prefs)
  if not channels:return [dict(channel=c,status='disabled') for c in ('weixin','qq')]
 result=[]
 for channel in channels:
  if channel not in ('weixin','qq'):raise ValueError('Unsupported channel')
  with closing(connect()) as db:
   db.execute('BEGIN IMMEDIATE')
   if routed:
    previous=db.execute('SELECT * FROM delivery WHERE id=? LIMIT 1',(identity,)).fetchone()
    if previous:channel=previous['channel']
   else:previous=db.execute('SELECT * FROM delivery WHERE id=? AND channel=?',(identity,channel)).fetchone()
   if previous:
    if previous['body']!=text:raise ValueError('同一通知ID对应不同内容，请核对发送记录，不要盲目重发')
    state=previous['status']
    result.append(dict(channel=channel,status=state,reused=True,error=previous['error']));db.commit();continue
   db.execute('INSERT INTO delivery VALUES (?,?,?,?,?,?)',(identity,channel,'sending',text,None,time.time()));db.commit()
  error=''
  try:
   (send_weixin if channel=='weixin' else send_qq)(identity,text);state='sent'
  except HTTPError as e:
   state='rejected'
   try:
    body=json.loads(e.read());error='HTTP '+str(e.code)+' code='+str(body.get('code',body.get('errcode','unknown')))
   except Exception:error='HTTP '+str(e.code)
  except (FileNotFoundError,ValueError) as e:state='rejected';error=str(e)[:160]
  except Exception as e:state='send_unknown';error=type(e).__name__
  with closing(connect()) as db:
   db.execute('UPDATE delivery SET status=?,error=?,updated=? WHERE id=? AND channel=?',(state,error,time.time(),identity,channel));db.commit()
  result.append(dict(channel=channel,status=state,error=error))
 if any(x['status']=='sent' and not x.get('reused') for x in result):
  shared_history.record(history_channel,identity,'[后台主动通知]',text)
 return result
