"""Compatibility facade: callers use the session API, not a vendor CLI."""
import runtime_client
from presets import config

def run(prompt,schema=None,read_only=False,request_id=None):
 key='guance-monitor' if read_only else 'owner-default'
 isolated=read_only and (request_id or '').startswith(('monitor-report:','monitor-event:'))
 if isolated:key+='-'+request_id.split(':',1)[1]
 job=None
 if request_id:
  session=next((s for s in runtime_client.sessions() if s['key']==key),None)
  if session:job=next((row for row in runtime_client.jobs(session['id']) if row['idempotency_key']==request_id),None)
 if job is None:
  options=config(read_only)
  if isolated:options=dict(options,tool_servers={},web_search=False)
  job=runtime_client.submit(prompt,key,request_id=request_id,config=options,schema=schema)
 result=runtime_client.wait(job['id'],timeout=240 if read_only else None)
 if result['status']!='completed':raise RuntimeError(result.get('error') or result['status'])
 value=result.get('result') or {}
 text=result.get('final_text') or result.get('output') or value.get('final_text')
 if not text:raise RuntimeError('Completed task has no final response')
 return text
