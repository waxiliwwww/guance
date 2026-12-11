"""Compatibility facade: callers use the session API, not a vendor CLI."""
import runtime_client
from presets import config

def run(prompt,schema=None,read_only=False):
 key='guance-monitor' if read_only else 'owner-default'
 job=runtime_client.submit(prompt,key,config=config(read_only),schema=schema)
 result=runtime_client.wait(job['id'],timeout=240 if read_only else None)
 if result['status']!='completed':raise RuntimeError(result.get('error') or result['status'])
 value=result.get('result') or {}
 text=result.get('final_text') or result.get('output') or value.get('final_text')
 if not text:raise RuntimeError('Completed task has no final response')
 return text
