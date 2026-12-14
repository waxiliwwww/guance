"""Settings for the existing local queue and opt-in digest delivery."""
import re
from datetime import datetime

KEY='assistant:policy'
DEFAULTS=dict(checkpoints=['10:00','14:30'],event_kinds=['确认','失效','条件触发'],
              max_events=2,max_jobs=4,cooldown=0,push_types=[],closing=False)
BRIEFS={'morning':('09:15','盘前日报'),'close':('15:10','收盘复盘')}

def read(store):
    return {**DEFAULTS,**store.setting(KEY,{})}

def validate(data):
    if not isinstance(data,dict) or set(data)!=set(DEFAULTS):
        raise ValueError('研判设置字段不完整')
    p=data.copy()
    if type(p['closing'])!=bool:raise ValueError('盘后事件开关无效')
    for k,choices in [('checkpoints',None),('event_kinds',DEFAULTS['event_kinds']),
                      ('push_types',[*BRIEFS,'event','observation'])]:
        items=p[k]
        if not isinstance(items,list) or any(type(x)!=str or (choices and x not in choices) for x in items):
            raise ValueError('未知时间或触发选项')
        if len(items)!=len(set(items)):raise ValueError('请去掉重复的时间或选项')
    times=sorted(p['checkpoints'])
    if len(times)>12:raise ValueError('最多设置 12 个时间点')
    prev=-10
    for t in times:
        if not re.fullmatch('[0-2][0-9]:[0-5][0-9]',t) or not ('09:30'<=t<='11:30' or '13:00'<=t<'15:00'):
            raise ValueError('时间请用 09:30–11:30 或 13:00–14:59，多个时间用逗号分开')
        minute=int(t[:2])*60+int(t[3:])
        if minute-prev<3:raise ValueError('两个时间点至少间隔 3 分钟')
        prev=minute
    p['checkpoints']=times
    for k,lo,hi in [('max_jobs',1,24),('max_events',0,24),('cooldown',0,240)]:
        if type(p[k])!=int or not lo<=p[k]<=hi:raise ValueError('次数或冷却时间超出范围')
    return p

def today(db,now):
    return db.execute("SELECT kind,created,json_extract(payload,'$.event.code') code,"
                      "json_extract(payload,'$.event.kind') trigger_kind FROM assistant_jobs "
                      "WHERE kind IN ('observation','event') AND created>=? AND created<?",
                      (now.date().isoformat(),now.date().isoformat()+'T24')).fetchall()

def bulletins(store,now,jobs):
    types=read(store)['push_types']
    if not types or now.weekday()>=5 or not store.setting('assistant:channels',['weixin','qq']):return []
    since=store.setting('assistant:push_since','')
    day=now.date().isoformat()
    out=[]
    def fresh(stamp):
        return bool(stamp and stamp>=since and stamp[:10]==day and
                    0<=(now-datetime.fromisoformat(stamp)).total_seconds()<600)
    for key,(at,title) in BRIEFS.items():
        if key not in types:continue
        r=store.setting(f'node_brief:{day}:{at}')
        if not r or not fresh(r['created']) or not r['available']:continue
        dates='、'.join(r['quote_dates'])
        names='、'.join(x['name'] for x in r['focus'][:2])
        text=f"{title} · 行情 {dates}\n自选 {r['available']}/{r['total']} 只 · {r['up']} 涨 {r['down']} 跌 {r['flat']} 平"
        if names:text+='\n关注 '+names
        if key=='close':text+=f"\n观察结果已确认 {sum(x['status']=='确认' for x in r.get('review',[]))} 项"
        out.append(dict(id=f'brief-{day}-{key}',type=key,text=text))
    if not store.setting('assistant:monitor',{}).get('enabled'):return out
    for j in jobs:
        k=j['kind']
        if k not in types or j['status']!='complete' or not fresh(j['finished']) or j['created']<since or j['expires']<=now.isoformat():continue
        result=j['result'] or {}
        line=(result.get('analysis') or '').strip().split('。')[0].split('\n')[0].strip('* ')
        if not line or any(s in line for s in ('stale=', 'get_quote','冻结','PushPlus','timestamp=',
                  '买入','卖出','补仓','减仓','加仓','建仓','清仓','止损','仓位','满仓','下单')):continue
        title='定时研判' if k=='observation' else '事件研判 '+(j['source_event'] or {}).get('code','')
        out.append(dict(id='digest-'+j['id'],type=k,text=j['created'][11:16]+' '+title+'\n'+line[:90]+('…' if len(line)>90 else '')))
    return out
