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
            else:lines.append(name+'没能同时保持上涨、跑赢上证和资金净流入，停止跟踪。')
        if not lines:
            from .closing import summarize
            for line in r.get('summary') or summarize(store,day,r):
                if any(t in line for t in ('未超过原观察价','收盘跌破','收盘守住','观察期内未确认','下一交易日')):
                    lines.append(line)
                    break
    if picks and not any(picks[0] in line for line in lines):
        lines.append(picks[0]+'上涨有资金配合，若不再跑赢上证或主力转为净流出，就停止跟踪。')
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

def followup(store,day,key,r):
    """Keep two theses through close and next open, regardless of rank changes."""
    signals=signals_for(r)
    groups=r.get('sector_checks',{})
    checked=set(signals.get('checked',[]))
    qualified=set(signals.get('qualified',[]))
    morning=key=='morning'
    baseline=signals.get('date') or max((g.get('at','')[:10] for n,g in groups.items()
                     if n in checked and g.get('at','')[:10]<day),default='')
    if morning:
        prior=(store.setting(f'node_brief:{baseline}:15:10') or
               store.setting(f'node_brief:{baseline}:09:15')) if baseline else {}
        if prior and 'thread' not in prior and prior.get('signals') and prior.get('created','')[11:16]=='15:10':
            prior={'thread':followup(store,baseline,'close',prior)}
    else:
        prior=store.setting(f'node_brief:{day}:09:15') or {}
    if not prior and hasattr(store,'connect'):
        import json
        with store.connect() as db:
            row=db.execute("SELECT value FROM settings WHERE key LIKE 'node_brief:____-__-__:15:10' AND key<? ORDER BY key DESC LIMIT 1",
                           (f'node_brief:{day}:15:10',)).fetchone()
        if row:prior=json.loads(row[0])
    prior=prior or {}
    old=prior.get('thread',{}).get('focus',signals_for(prior).get('机会观察',[]))[:2]
    focus=[]
    lines=[]
    for name in old:
        if name not in checked:
            lines.append(name+'数据不全，暂不换掉')
            focus.append(name)
        elif name in qualified:
            focus.append(name)
        else:
            g=groups.get(name,{})
            reason=('主力净流出'+f"{-g['flow']:.2f}亿" if g.get('flow',0)<0 else
                    '资金净流入不足' if g.get('flow',0)<.01 else
                    '收盘没涨' if g.get('pct',0)<=0 else '没跑赢上证')
            lines.append(name+'因'+reason+'，结束跟踪')
    for name in signals.get('机会观察',[]):
        if len(focus)>=2:break
        if name not in focus and name in qualified and name in checked:
            focus.append(name)
    for name in focus:
        if name not in checked:continue
        g=groups.get(name,{})
        if morning and name in old:
            continue
        label='继续跟踪' if name in old else '新增'
        reason='上涨、跑赢上证'
        if g.get('flow',0)>0:
            reason+=f"，主力净流入{g['flow']:.2f}亿"
        lines.append(f'{label} · {name} {reason}')
    if checked and not focus:lines.append('没有板块同时上涨、跑赢上证且资金净流入')
    if focus:
        continued=[n for n in focus if n in checked and n in old]
        if morning and continued:
            lines.insert(0,'继续看'+'、'.join(continued)+'，上次上涨有资金配合。')
        if morning:lines.append('今天收盘仍要上涨、跑赢上证且资金净流入，缺一就移出。')
        elif any(n in checked for n in focus):lines.append('下一交易日收盘再查相对强弱和资金方向。')
    return dict(focus=focus,lines=lines,baseline=baseline if morning else day)


def freeze_report(store,day,key,r):
    r['thread']=followup(store,day,key,r)
    from .live_advice import decisions
    clock=datetime.fromisoformat(r['created'])
    watches=[w for w in store.watches() if w.get('enabled')]
    actions=decisions(store,watches,clock)
    if actions and all('未完成独立验证' in a['reason'] or a['reason']=='无已验证策略' for a in actions.values()):
        r['entry_note']='自选暂无通过验证的买点，不新开仓、不加仓。'


def format_brief(store,day,key,r):
    thread=r.get('thread')
    if thread and thread['lines']:
        lines=[BRIEFS[key][1]+' · '+day]
        if r.get('entry_note'):lines.append(r['entry_note'])
        if key=='morning' and thread['baseline'] not in ('','-'):
            lines[0]+='（依据 '+thread['baseline'][5:]+' 收盘）'
        lines.extend(thread['lines'])
        if key=='close':
            for item in r.get('review',[]):
                if item.get('outcome') and item.get('status') in ('确认','失效','到期'):
                    quote=next((q for q in r.get('quotes',[]) if q['code']==item['code']),item)
                    lines.append(instrument_label(quote)+' · 反弹条件'+item['status'])
                    break
        if r.get('deep_analysis'):
            for comment in highlights(store,day,key,r):
                if (any(name in comment for name in thread['focus']) and
                        not re.search('优先观察|移出|取消|结束跟踪|保留观察|停止跟踪|主力净流入|跑赢上证',comment)
                        and comment in r['deep_analysis'] and comment not in lines):
                    lines.append('短评 · '+comment)
                    break

        return '\n'.join(lines)
    lines=highlights(store,day,key,r)
    return '\n'.join([BRIEFS[key][1]+' · '+day,*lines]) if lines else ''

def opening_note(store,now):
    """Use the precomputed close review plus today's auction, never yesterday's open."""
    from .tail import action_lines
    from .live_advice import decisions

    import json
    day=now.date().isoformat()
    if not '09:25'<=now.strftime('%H:%M')<'09:30':return
    key='opening:v1:'+day
    saved=store.setting(key)
    if saved:return saved

    watches=[w for w in store.watches() if w['enabled']]
    if not watches:return
    pre=store.setting(f'node_brief:{day}:09:15') or {}
    actions=decisions(store,watches,now)
    rows=[]
    prices={}
    for w in watches:
        code=w['code']
        data=store.cache(code)
        q=data.get('quote') or {}
        a=actions[code]
        rows.append(dict(code=code,name=w['name'],live=a))
        try:
            stamp=datetime.fromisoformat(q['timestamp'])
            if (q.get('code',code)!=code or q['date']!=day or stamp.date()!=now.date()
                    or stamp.strftime('%H:%M')<'09:25' or not 0<=(now-stamp).total_seconds()<=120
                    or data.get('quote_error') or q.get('stale') or q.get('refresh_error')
                    or not (0<q['open']<float('inf') and 0<q['previous']<float('inf'))):continue
            prices[code]=dict(price=q['open'],previous=q['previous'],timestamp=q['timestamp'])
        except (KeyError,TypeError,ValueError):continue
    if len(prices)<len(rows) and now.strftime('%H:%M:%S')<'09:25:45':return
    if not prices and not any((store.cache(w['code']).get('quote') or {}).get('date')==day for w in watches):return
    lines=['09:25 开盘计划']
    if all('未完成独立验证' in a['reason'] or a['reason']=='无已验证策略' for a in actions.values()):
        lines+=action_lines(rows)
        lines.append('策略还在验证，开盘不追、不补。')
    else:
        lines.append('等 09:30 核对开盘价和可用仓位，未触发不买。')
        lines.extend(action_lines([r for r in rows if r['live'].get('sell_price')]))
    for row in rows:
        code=row['code']
        mark=prices.get(code)
        stop=row['live'].get('sell_price')
        if not mark or not stop:continue
        price=mark['price']
        distance=price/stop-1
        note='已到退出线，开盘复核可卖份额' if distance<=0 else f'高于退出线 {distance:.1%}'
        lines.append(f"{instrument_label(row)} 竞价 {price:.3f}，{note}。")
    if len(prices)<len(rows):lines.append('部分竞价未更新，等开盘报价。' if prices else '竞价未更新，等开盘报价。')
    focus=(pre.get('thread') or {}).get('focus',[])
    if pre.get('thread'):
        changes=[line for line in pre['thread'].get('lines',[]) if '结束跟踪' in line or line.startswith('新增')]
        lines.extend(changes[:2])
        for comment in (pre.get('deep_analysis') or '').splitlines():
            if (len(comment)<=65 and any(n in comment for n in focus) and re.search('跌破|突破|失效|若',comment)
                    and not re.search('观察|买|卖|加仓|减仓|清仓|胜率|建议|移出|撤销|取消',comment)):
                lines.append(comment)
                break
    record=dict(created=now.isoformat(),text='\n'.join(lines),prices=prices,focus=focus)
    with store.connect() as db:
        db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)',(key,json.dumps(record,ensure_ascii=False)))
    return store.setting(key)


def bulletins(store,now,jobs):
    types=read(store)['push_types']
    if store.setting('assistant:push_paused',False) or not types or now.weekday()>=5 or not store.setting('assistant:channels',['weixin','qq']):return []
    since=store.setting('assistant:push_since','')
    day=now.date().isoformat()
    out=[]
    def fresh(stamp):
        return bool(stamp and stamp>=since and stamp[:10]==day and
                    0<=(now-datetime.fromisoformat(stamp)).total_seconds()<600)
    if 'morning' in types:
        note=opening_note(store,now)
        if note and fresh(note['created']):
            out.append(dict(id=f'brief-{day}-morning',type='morning',text=note['text']))
    if 'tail' in types or 'close' in types:
        from .tail import decision
        record=decision(store,now,scheduled='close' in types,alerts='tail' in types)
        if record and fresh(record['created']):
            kind='tail' if record.get('identity') else 'close'
            out.append(dict(id=record.get('identity',f'brief-{day}-close'),type=kind,text=record['text']))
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
