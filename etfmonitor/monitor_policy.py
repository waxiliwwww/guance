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
                      ('push_types',[*BRIEFS,'event','observation','tail'])]:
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

def signals_for(r):
    if 'signals' in r:return r['signals']
    # Read old journal entries without rewriting their original evidence.
    signals={}
    for line in r.get('context_lines',[]):
        label,_,body=line.partition(' · ')
        if label in ('开盘验证','机会观察','资金流出风险'):
            names=[x.split(' ')[0] for x in body.split('、') if ' ' in x]
            signals['风险' if label=='资金流出风险' else '机会观察']=names
    return signals

def instrument_label(item):
    name=item.get('name') or ''
    code=item.get('code') or ''
    return f'{name}（{code}）' if name and code and code not in name else name or code

def highlights(store,day,key,r):
    # Keep raw economic data and model output in the audit record only.
    lines=[]
    if (r.get('deep_analysis') or '').strip('。 ')=='无变化':return []
    for line in (r.get('deep_analysis') or '').splitlines():
        line=line.strip(' -*#')
        if not 6<=len(line)<=88 or re.search(r'快讯|新闻|报道|https?://|隔夜 ·|行业扫描|买入|卖出|补仓|加仓|减仓|下单|(?:上证|纳指|科创50|指数).*[%％]',line):continue
        if any(x.get('title') and x['title'] in line for x in r.get('context_links',[])):continue
        if re.search('若|如果|一旦|除非|失效|取消|不再|才|否则|确认|放弃|转为|撤销|跌破|继续关注',line):
            lines.append(line)
    if lines:return list(dict.fromkeys(lines))[:2]
    signals=signals_for(r)
    picks=signals.get('机会观察',[])
    risks=signals.get('风险',[])
    if key=='close':
        for item in r.get('review',[]):
            if not item.get('outcome'):continue
            desc={'确认':'收盘守住支撑并突破前高，企稳条件兑现。','失效':'收盘跌破支撑下沿，取消原观察。','到期':'到期仍未企稳，取消原观察。'}.get(item.get('status'))
            if desc:
                quote=next((q for q in r.get('quotes',[]) if q['code']==item['code']),item)
                lines.append(instrument_label(quote)+' · '+desc)
        pre=signals_for(store.setting('node_brief:'+day+':09:15') or {})
        for name in pre.get('机会观察',[]):
            if name not in signals.get('checked',[]):continue
            if name in signals.get('qualified',[]):lines.append(name+'延续强势，收盘仍跑赢上证且资金净流入，保留观察。')
            else:lines.append(name+'没能同时保持上涨、跑赢上证和资金净流入，移出优先观察。')
        if not lines:
            from .closing import summarize
            for line in r.get('summary') or summarize(store,day,r):
                if any(t in line for t in ('未超过原观察价','收盘跌破','收盘守住','观察期内未确认','下一交易日')):
                    lines.append(line)
                    break
    if picks and not any(picks[0] in line for line in lines):
        lines.append(picks[0]+'上涨有资金配合，若不再跑赢上证或主力转为净流出，就取消优先观察。')
    if risks:
        lines.append(risks[0]+'偏弱且主力净流出，等资金回流、板块重新跑赢上证再看。')
    if not lines and key=='morning':
        prior=r if r.get('available') else prior_close(store,day)
        for item in prior.get('focus',[]):
            target=re.search(r'> 前一交易日高点 ([0-9.]+)',item.get('missing',''))
            if target:
                label='' if prior is r else '沿用 '+prior['date']+' 收盘 · '
                lines.append(label+instrument_label(item)+'需收盘超过 '+target[1]+'，否则不算突破。')
                break
    return lines[:2]

def format_brief(store,day,key,r):
    lines=highlights(store,day,key,r)
    return '\n'.join([BRIEFS[key][1]+' · '+day,*lines]) if lines else ''

def bulletins(store,now,jobs):
    types=read(store)['push_types']
    if store.setting('assistant:push_paused',False) or not types or now.weekday()>=5 or not store.setting('assistant:channels',['weixin','qq']):return []
    since=store.setting('assistant:push_since','')
    day=now.date().isoformat()
    out=[]
    def fresh(stamp):
        return bool(stamp and stamp>=since and stamp[:10]==day and
                    0<=(now-datetime.fromisoformat(stamp)).total_seconds()<600)
    if 'tail' in types:
        from .tail import decision
        record=decision(store,now)
        if record and fresh(record['created']):
            out.append(dict(id=record.get('identity',f'tail-{day}'),type='tail',text=record['text']))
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
        event=j.get('source_event') or {}
        item=next((w for w in store.watches() if w['code']==event.get('code')),event) if k!='observation' else {}
        title='定时研判' if k=='observation' else '事件研判 '+instrument_label(item)
        out.append(dict(id='digest-'+j['id'],type=k,text=j['created'][11:16]+' '+title+'\n'+line[:90]+('…' if len(line)>90 else '')))
    return out
