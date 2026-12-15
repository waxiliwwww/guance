"""Settings for the existing local queue and opt-in digest delivery."""
import re
from datetime import datetime

KEY='assistant:policy'
DEFAULTS=dict(checkpoints=['10:00','14:30'],event_kinds=['确认','失效','条件触发'],
              max_events=2,max_jobs=4,deep=False,cooldown=0,push_types=[],closing=False)
BRIEFS={'morning':('09:15','盘前日报'),'close':('15:10','收盘复盘')}

def read(store):
    return {**DEFAULTS,**store.setting(KEY,{})}

def validate(data):
    if not isinstance(data,dict) or set(data)!=set(DEFAULTS):
        raise ValueError('研判设置字段不完整')
    p=data.copy()
    if type(p['deep'])!=bool:raise ValueError('深度日报开关无效')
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
                      "WHERE kind IN ('observation','event','morning','close') AND created>=? AND created<?",
                      (now.date().isoformat(),now.date().isoformat()+'T24')).fetchall()

def prior_close(store,day):
    import json
    with store.connect() as db:
        rows=db.execute("SELECT value FROM settings WHERE key LIKE 'brief:____-__-__:盘后' AND key<? ORDER BY key DESC LIMIT 5",('brief:'+day+':盘后',)).fetchall()
    for row in rows:
        v=json.loads(row[0])
        if v.get('available') and v.get('created','')[:10]<day and v.get('quote_dates')==[v.get('date')]:
            return v
    return {}

def format_brief(store,day,key,r):
    """Render the frozen node only. On failure use dated, strictly older close data."""
    title=BRIEFS[key][1]
    if r.get('deep_analysis'):return title+' · '+day+'\n'+r['deep_analysis']
    context=r.get('context_lines',[])
    if context:
        headline=title+' · '+day
        if r.get('reconstructed'):headline+=' · 盘后补录'
        if key=='close':
            from .closing import summarize
            signals=r.get('summary') or summarize(store,day,r)
            for line in signals:
                if any(s in line for s in ('收盘跌破','收盘守住','观察期内未确认')):
                    context=[*context,line]
                    break
                if '下一交易日' in line:
                    context=[*context,line.split(' · ')[0]+' · 下一交易日'+line.split('下一交易日',1)[1]]
                    break
        return '\n'.join([headline,*context])
    if not r.get('available'):
        if key!='morning':return ''
        r=prior_close(store,day)
        if not r:return ''
        title+=' · 行情未更新，沿用 '+r['date']+' 收盘'
    else:
        dates=r.get('quote_dates') or ([day] if key=='close' else [])
        title+=' · '+('、'.join(dates) or '报价日期未记录')
    if key=='close':
        from .closing import summarize
        summary=r.get('summary') or summarize(store,day,r)
        tail=[f'另有 {len(summary)-3} 条，见看盘日志。'] if len(summary)>3 else []
        return '\n'.join([title,*summary[:3],*tail])
    count=f"自选 {r['available']} 只，{r['up']} 涨 {r['down']} 跌"
    if r['flat']:count+=f" {r['flat']} 平"
    if r['available']<r['total']:count+=f"（共 {r['total']} 只）"
    lines=[title,count]
    for item in r.get('focus',[])[:2]:
        line=item['name']+' '+item.get('status','')
        price=re.search(r'现价\s*([0-9.]+)',item.get('why',''))
        if price:line+='，收于 '+price[1] if '沿用' in title else '，报价 '+price[1]
        missing=item.get('missing','')
        match=re.search(r'≥ ([0-9.]+)，且 > 前一交易日高点 ([0-9.]+)',missing)
        if match and float(match[1])<=float(match[2]):
            line+=f'。按当时规则，需收盘超过前一交易日高点 {match[2]}'
        elif missing:line+='。'+missing[:56]
        lines.append(line)
    return '\n'.join(lines)

def bulletins(store,now,jobs):
    types=read(store)['push_types']
    if store.setting('assistant:push_paused',False) or not types or now.weekday()>=5 or not store.setting('assistant:channels',['weixin','qq']):return []
    since=store.setting('assistant:push_since','')
    day=now.date().isoformat()
    out=[]
    def fresh(stamp):
        return bool(stamp and stamp>=since and stamp[:10]==day and
                    0<=(now-datetime.fromisoformat(stamp)).total_seconds()<600)
    for key,(at,title) in BRIEFS.items():
        if key not in types:continue
        r=store.setting(f'node_brief:{day}:{at}')
        if not r or not fresh(r['created']):continue
        if read(store)['deep'] and store.setting('assistant:monitor',{}).get('enabled'):
            job=next((j for j in jobs if j['kind']==key and j['created'][:10]==day),None)
            if not job and (now-datetime.fromisoformat(r['created'])).total_seconds()<180:continue
            if job and job['status'] in ('pending','running'):continue
        text=format_brief(store,day,key,r)
        if not text:continue
        out.append(dict(id=f'brief-{day}-{key}',type=key,text=text))
    if not store.setting('assistant:monitor',{}).get('enabled'):return out
    for j in jobs:
        k=j['kind']
        if k in BRIEFS or k not in types or j['status']!='complete' or not fresh(j['finished']) or j['created']<since or j['expires']<=now.isoformat():continue
        result=j['result'] or {}
        line=(result.get('analysis') or '').strip().split('。')[0].split('\n')[0].strip('* ')
        if not line or any(s in line for s in ('stale=', 'get_quote','冻结','PushPlus','timestamp=',
                  '买入','卖出','补仓','减仓','加仓','建仓','清仓','止损','仓位','满仓','下单')):continue
        title='定时研判' if k=='observation' else '事件研判 '+(j['source_event'] or {}).get('code','')
        out.append(dict(id='digest-'+j['id'],type=k,text=j['created'][11:16]+' '+title+'\n'+line[:90]+('…' if len(line)>90 else '')))
    return out
