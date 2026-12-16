"""Reuse the live Guance tool contract and add private assistant records/status."""
import json,sys,sqlite3,time
from pathlib import Path
from contextlib import closing
from urllib.request import Request
from guance_connection import open_backend as urlopen
from paths import REPO,DATA,WORKSPACE
sys.path.insert(0,str(REPO))
from etfmonitor.mcp_server import build_server
import shared_history
def api(path,body=None):
 base='http://127.0.0.1:18765';headers={}
 if body is not None:
  with urlopen(base+'/api/state',timeout=10) as r:state=json.load(r)
  if state.get('app_id')!='local.etf.observer':raise ValueError('Unexpected backend')
  headers={'Content-Type':'application/json','X-App-Token':state['csrf']}
 with urlopen(Request(base+path,data=None if body is None else json.dumps(body).encode(),headers=headers),timeout=30) as r:return json.load(r)
def history(query='',limit=20):
 return shared_history.search(query,limit)
def status():
 result={}
 for name,folder in [('weixin','text-state'),('qq','qq-state'),('monitor_worker','monitor-state'),('supervisor','supervisor')]:
  p=DATA/folder/'status.json'
  result[name]=json.loads(p.read_text(encoding='utf8')) if p.exists() else {'configured':False}
  if result[name].get('updated'):
   result[name]['heartbeat_age_seconds']=round(time.time()-result[name]['updated'],1)
   result[name]['heartbeat_recent']=result[name]['heartbeat_age_seconds']<120
 maintenance=DATA/'research-maintenance'
 result['research_continuation']={k:json.loads((maintenance/f).read_text(encoding='utf8')) if (maintenance/f).exists() else None for k,f in [('settings','settings.json'),('state','status.json'),('worker','heartbeat.json')]}
 try:
  import runtime_client
  result['agent_runtime']=runtime_client.request('/status')
 except Exception as e:result['agent_runtime']={'available':False,'error':type(e).__name__}
 try:result['monitor']=api('/api/assistant/monitor')
 except Exception as e:result['monitor']={'available':False,'error':type(e).__name__}
 try:
  import notifications
  result['deliveries']=notifications.recent()
 except Exception as e:result['deliveries_error']=type(e).__name__
 return result
def build():
 app=build_server(opener=urlopen)
 @app.tool()
 def get_chat_history(query:str='',limit:int=20)->dict:
  """仅检索早期微信和QQ渠道记录，最多50轮；当前完整逻辑会话（含客户端和中途补充）优先使用个人工具get_conversation_history。旧记录不是当前行情或新授权。"""
  return {'turns':history(query,limit)}
 @app.tool()
 def get_assistant_status(detail:bool=False)->dict:
  """查询微信QQ通道、主动监控开关/队列/实际worker心跳/最近投递。排障需要完整记录时传 detail=true。凭据不返回；进程旧状态不等于仍在线。"""
  # Avoid sending job bodies, prompts, and duplicate snapshots on ordinary checks.
  result=status()
  if detail:return result
  keys=('enabled','available','running','phase','heartbeat_recent','last_error','budget_reason','counts','daily_event_limit','last_tick','error')
  short={k:{a:v[a] for a in keys if a in v} for k,v in result.items() if isinstance(v,dict)}
  short['deliveries']=result.get('deliveries',[])[:5]
  if 'deliveries_error' in result:short['deliveries_error']=result['deliveries_error']
  return short
 @app.tool()
 def configure_assistant_monitoring(enabled:bool)->dict:
  """用户要求时开启/暂停主动市场监控。复用现有行情、关键事件和盘中观察，不启用交易或研究策略。"""
  return api('/api/assistant/monitor/configure',{'enabled':enabled})
 @app.tool()
 def save_personal_note(kind:str,title:str,body:str)->dict:
  """保存用户明确要求留存的策略设想(strategy-ideas)或复盘(reviews)，不表示已验证或自动执行。"""
  import uuid,datetime
  if kind not in ('strategy-ideas','reviews'):raise ValueError('Unsupported kind')
  if not title.strip() or not body.strip():raise ValueError('Title/body required')
  path=WORKSPACE/kind/(datetime.date.today().isoformat()+'-'+uuid.uuid4().hex[:12]+'.md')
  path.parent.mkdir(exist_ok=True);path.write_text('# '+title.strip()+'\n\n'+body.strip()+'\n',encoding='utf8')
  return {'saved':True,'relative_path':str(path.relative_to(REPO)),'execution_enabled':False}
 return app
if __name__=='__main__':build().run(transport='stdio')
