"""Owner conversation retrieval across harnesses, independent of Guance."""
from urllib.parse import urlencode
from urllib.error import URLError
import runtime_client,shared_history

def read(query='',limit=20,before=0,job_id='',session_id='',include_legacy=False):
    limit=max(1,min(int(limit),100));before=int(before)
    if before<0 or not isinstance(query,str) or len(query)>1000:raise ValueError('Invalid conversation query')
    result={};identity=session_id
    try:
        if not identity:
            key=runtime_client.request('/active')['key']
            session=runtime_client.request('/sessions?'+urlencode({'key':key}))['session']
            identity=session['id'] if session else None
        if identity:
            args={'session_id':identity,'query':query,'limit':limit,'latest':1}
            if before:args['before']=before
            if job_id:args['job_id']=job_id
            result=runtime_client.request('/transcript?'+urlencode(args))
        else:result={'entries':[],'unconfirmed_supplements':[]}
    except (OSError,URLError) as exc:
        result={'entries':[],'unconfirmed_supplements':[],'runtime_error':type(exc).__name__,'partial':True}
    result['session_id']=identity
    missing=not result['entries'] and not result['unconfirmed_supplements']
    if include_legacy or (missing and not before and not job_id and (query or identity is None or result.get('runtime_error'))):
        result['legacy_channel_turns']=shared_history.search(query,min(limit,50))
        result['legacy_scope']='早期渠道记录，未核定逻辑会话归属；仅历史参考，不是当前事实或新授权。'
    return result
