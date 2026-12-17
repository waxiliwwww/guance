"""Small, evidence-based watchlist briefs. No market-wide or AI conclusions."""
from datetime import date as calendar_date, datetime
import json
from .market import now_cn

NODES=[('09:15','盘前检查'),('09:30','开盘'),('10:00','早盘观察'),('11:30','午间回看'),
       ('13:00','午后开盘'),('14:30','尾盘观察'),('15:00','收盘'),('15:10','收盘核对')]

def phase_at(now):
    if now.weekday()>=5:return '休市回看'
    hm=now.strftime('%H:%M')
    if hm<'09:30':return '盘前'
    if hm<'15:00':return '盘中'
    return '盘后'

def focus_plan(monitor, rows, issues, now):
    """Observation priority, never a return forecast or a trade recommendation."""
    from .rules import resolve_episode
    blocked={x['code'] for x in issues};cards=[];deferred=[]
    for w in rows:
        code=w['code'];d=monitor.store.cache(code);q=d.get('quote');a=d.get('analysis')
        base=dict(code=code,name=w['name'],alert_enabled=bool(w['enabled']))
        if code in blocked:continue
        if not a or d.get('health')=='数据异常':
            deferred.append(dict(**base,reason='形态数据不足，等完整日线核对后再判断'));continue
        prior=[b for b in d.get('bars',[]) if b['date']<q['date']]
        if not prior or a.get('basis_date')!=prior[-1]['date'] or abs(prior[-1]['close']-q['previous'])>max(.003,q['previous']*.001):
            deferred.append(dict(**base,reason='报价与日线基准尚未同步，暂不判断位置'));continue
        ep=next((e for e in monitor.store.episodes() if e['code']==code and e['status']=='观察中' and w['enabled']),None)
        supports=a.get('supports',[])
        if not ep and not supports:
            deferred.append(dict(**base,reason='尚无合格支撑结构；等上升回踩或震荡区间形成后再看'));continue
        support=ep['payload'] if ep else min(supports,key=lambda x:abs(q['price']-x['value']))
        v,width=support['value'],support['width'];low,high=v-width,v+width
        label='、'.join(support.get('labels',[])) or support.get('label','支撑')
        distance=abs(q['price']-v)/width
        if not ep and distance>1:
            deferred.append(dict(**base,reason=f'尚未进入 {label} 支撑带 {low:.3f}–{high:.3f}；等价格进入后再核对企稳条件'));continue
        previous_high=prior[-1]['high']
        missing=f'还需日线收盘 ≥ {v:.3f}，且 > 前一交易日高点 {previous_high:.3f}'
        wait='盘中触及不算确认；等收盘数据完整后核对，收盘前不必反复判断'
        status='等待企稳';rank=1 if ep else 2
        why=f'{label} 支撑带 {low:.3f}–{high:.3f}；现价 {q["price"]:.3f}'
        if ep:
            why=f'{ep["date"]} 已进入观察，沿用当时冻结的'+why
            complete=prior
            if q['date']<now.date().isoformat():complete=d.get('bars',prior)
            elif now.strftime('%H:%M')>='15:10' and q['timestamp'][11:16]>='15:00':
                complete=prior+[dict(date=q['date'],close=q['price'],high=q['high'])]
            try:result=resolve_episode(support,complete,support.get('confirm_days',3))
            except ValueError:
                deferred.append(dict(**base,reason='原观察日线不完整，等数据补齐再核对'));continue
            if result:
                status='观察'+result[0];rank=0
                missing='原观察已结束：'+result[2]
                wait=f'结果对应 {result[1]}；先查看图上条件变化，再决定是否继续关注'
            else:
                wait+=f'；本次最多观察 {support.get("confirm_days",3)} 个交易日（含触及日）'
        if q['price']<low and not status.startswith('观察'):
            status='支撑待核对';rank=0;missing=f'现价已低于下沿 {low:.3f}，仍需收盘核对是否失效'
        cards.append(dict(**base,status=status,rank=rank,why=why,missing=missing,wait=wait,
            center=v,floor=low,prior_high=previous_high,observed_on=ep['date'] if ep else None,
            invalidation=f'收盘 < {low:.3f} 则该支撑观察失效，不再等原企稳条件',
            basis=support.get('basis_date',a['basis_date']),quote_time=q['timestamp']))
    return sorted(cards,key=lambda x:(x['rank'],x['code'])),deferred

def overview(monitor,now=None):
    now=now or now_cn();date=now.date().isoformat();phase=phase_at(now)
    rows=monitor.store.watches();known=[];issues=[];up=down=flat=0
    for w in rows:
        d=monitor.store.cache(w['code']);q=d.get('quote');problem=d.get('quote_error')
        if not q:
            issues.append(dict(code=w['code'],name=w['name'],reason=problem or '行情尚未取得'));continue
        stamp=datetime.fromisoformat(q['timestamp'])
        if problem or (stamp-now).total_seconds()>60 or (phase in ('盘中','盘后') and q['date']!=date) or (phase=='盘后' and stamp.strftime('%H:%M')<'15:00') or (phase=='盘中' and not '11:30'<=now.strftime('%H:%M')<'13:00' and (now-stamp).total_seconds()>180):
            issues.append(dict(code=w['code'],name=w['name'],reason=problem or '行情尚未更新，暂不计入当前涨跌'));continue
        change=q['price']/q['previous']-1
        up+=change>0;down+=change<0;flat+=change==0
        known.append(dict(code=w['code'],name=w['name'],price=q['price'],high=q.get('high'),low=q.get('low'),change=change,date=q['date'],timestamp=q['timestamp']))
        if w['enabled'] and monitor.store.setting('enabled',True) and d.get('health')=='数据异常':
            issues.append(dict(code=w['code'],name=w['name'],reason='价格可用，但形态判断失败：'+d.get('message','等待完整数据')))
    events=[e for e in monitor.store.events() if e['created'][:10]==date and e['kind'] not in ('测试','数据异常')]
    pending=[e for e in monitor.store.episodes() if e['status']=='观察中' and any(w['code']==e['code'] and w['enabled'] for w in rows)]
    next_node=next(({'time':t,'label':label} for t,label in NODES if t>now.strftime('%H:%M')),None) if now.weekday()<5 else None
    if not rows:headline='先加入你想关注的 ETF，摘要会围绕自选生成。'
    elif issues:headline=f'{len(issues)} 只行情需要核对，当前信息不完整。'
    elif monitor.busy:headline='行情已取得，正在核对条件；暂不下“未触发”的结论。'
    elif phase=='盘前':headline=f'自选有 {len(pending)} 个待确认条件；开盘后优先核对这些位置。' if pending else '暂无遗留待确认条件，开盘后先看自选变化。'
    elif phase=='盘后':headline=f'收盘回看：{up}涨、{down}跌，今天 {len(events)} 条条件记录，{len(pending)} 个条件继续观察。'
    elif events:headline=f'今天有 {len(events)} 条条件记录，先看最新变化。'
    elif not any(w['enabled'] for w in rows):headline='自选行情持续更新；当前未开启条件提醒。'
    elif not monitor.store.setting('enabled',True):headline='行情仍在更新，条件提醒总开关已暂停。'
    else:headline='当前没有新的条件提醒，可在下个时间节点再看。'
    focus,deferred=focus_plan(monitor,rows,issues,now)
    if focus:
        headline='优先看 '+ '、'.join(c['name'] for c in focus[:3])+'；先核对条件，再决定是否行动。'
        if issues:headline+=' 部分数据不完整。'
    elif rows and not issues and not monitor.busy:
        headline='当前没有可确认的重点观察项；先看下方等待条件，无需逐只重新分析。'
        if not any(w['enabled'] for w in rows):headline+=' 条件提醒未开启。'
    title={'盘前':'开盘前，看什么','盘中':'现在，关注什么','盘后':'收盘后，留下什么','休市回看':'休市，整理观察清单'}[phase]
    return dict(phase=phase,title=title,headline=headline,created=now.isoformat(),date=date,
        scope='仅你的自选；基于行情和规则记录整理，不是全市场资讯总结',up=up,down=down,flat=flat,
        quotes=known,quote_dates=sorted({r['date'] for r in known}),available=len(known),total=len(rows),
        focus=focus,deferred=deferred,issues=issues,leaders=sorted(known,key=lambda r:abs(r['change']),reverse=True)[:3],
        events=events[:5],pending=[dict(code=e['code'],support=e['payload']['value'],since=e['date']) for e in pending[:5]],
        monitored=sum(bool(w['enabled']) for w in rows),master_enabled=monitor.store.setting('enabled',True),
        next_node=next_node,nodes=[dict(time=t,label=label,record=monitor.store.setting('node_brief:'+date+':'+t)) for t,label in NODES])

JOURNAL_NODES={'09:15':'盘前日报','10:00':'早盘检查','14:30':'尾盘检查','15:10':'收盘复盘'}
EPISODE_OUTCOMES={'确认','失效','到期'}

def journal(store,day):
    # Validate before constructing persisted setting keys.
    if calendar_date.fromisoformat(day).isoformat()!=day:raise ValueError('日期须为 YYYY-MM-DD')
    with store.connect() as db:
        jobs=db.execute(
            "SELECT unique_key,kind,created,status,result,payload FROM assistant_jobs WHERE substr(created,1,10)=? "
            "AND (unique_key LIKE 'checkpoint:%' OR kind='event') ORDER BY created", (day,)
        ).fetchall()
    from .monitor_policy import read
    nodes=JOURNAL_NODES.copy()
    if day==now_cn().date().isoformat():
        for t in read(store)['checkpoints']:nodes.setdefault(t,'盘中研判')
    for job in jobs:
        if job['kind']=='observation':nodes.setdefault(job['unique_key'][-5:],'盘中研判')
    assessments=[]
    for row in jobs:
        event=json.loads(row['payload']).get('event') or {}
        assessments.append(dict(key=row['unique_key'],kind=row['kind'],created=row['created'],status=row['status'],
                                event_id=event.get('id'),code=event.get('code'),
                                analysis=(json.loads(row['result']).get('analysis') if row['result'] else None)))
    nodes=[dict(time=t,label=label,record=store.setting(f'node_brief:{day}:{t}'))
           for t,label in sorted(nodes.items())]
    for node in nodes:
        r=node['record']
        if r and node['time'] in ('09:15','15:10') and 'context_lines' not in r:
            from .market_brief import attach
            attach(store,day,'morning' if node['time']=='09:15' else 'close',r)
        if node['time']=='15:10' and r and 'summary' not in r:
            from .closing import summarize
            r['summary']=summarize(store,day,r)
        if r and node['time'] in ('09:15','15:10'):
            from .monitor_policy import highlights
            r['highlights']=highlights(store,day,'morning' if node['time']=='09:15' else 'close',r)
    tail=store.setting('tail:v1:'+day)
    if tail:
        tail['clarification']=store.setting('tail:clarify:'+day)
        close=store.setting('node_brief:'+day+':15:10') or {}
        final={q['code']:q for q in close.get('quotes',[]) if q.get('date')==day and q.get('timestamp','')[11:16]>='15:00'}
        tail['review']=[dict(code=q['code'],name=q['name'],price=q['price'],close=final[q['code']]['price'])
                        for q in tail['quotes'] if q['code'] in final and q['price']>0]
    with store.connect() as db:
        alerts=[json.loads(row[0]) for row in db.execute(
            "SELECT value FROM settings WHERE key LIKE ? ORDER BY json_extract(value,'$.created') DESC",
            ('intraday:trade-alert-'+day+'-%',))]
    return dict(date=day,news=store.setting('bulletins:'+day),nodes=nodes,assessments=assessments,tail=tail,alerts=alerts)

def journal_review(store,day):
    with store.connect() as db:
        rows=db.execute(
            "SELECT id,code,kind,created,body,unique_key FROM events WHERE created>=? AND created<? "
            "AND unique_key LIKE 'episode:%' ORDER BY id",(day+'T00',day+'T24')
        ).fetchall()
    previous=store.setting(f'node_brief:{day}:09:15') or {}
    observed={e['id']:e for e in previous.get('observations',[])}
    outcomes={}
    for row in rows:
        _,episode,_=row['unique_key'].split(':',2)
        identity=int(episode)
        if row['kind'] in EPISODE_OUTCOMES:
            outcomes[identity]={k:row[k] for k in ('id','kind','created','body')}
        observed.setdefault(identity,dict(id=identity,code=row['code']))
    episodes={e['id']:e for e in store.episodes()}
    return [dict(episode_id=i,code=e['code'],observed_at=episodes.get(i,{}).get('date'),
                 was_in_brief='payload' in e,outcome=outcomes.get(i),
                 status=outcomes[i]['kind'] if i in outcomes else episodes.get(i,{}).get('status','待核对'))
            for i,e in observed.items()]

def save_brief(monitor,now=None):
    clock=now or now_cn()
    from . import verdicts
    try:
        verdicts.capture(monitor,clock)
        if monitor.store.setting('verdict_error'):monitor.store.set_setting('verdict_error',None)
    except Exception as exc:
        monitor.store.set_setting('verdict_error',dict(at=clock.isoformat(),error=type(exc).__name__))
    value=overview(monitor,clock)
    # Overwrite within a phase, retain the last actually observed snapshot on transition.
    monitor.store.set_setting('brief:'+value['date']+':'+value['phase'],value)
    if clock.weekday()<5:
        from .monitor_policy import read
        for t in sorted(set(dict(NODES))|set(read(monitor.store)['checkpoints'])):
            h,m=map(int,t.split(':'));age=clock.hour*60+clock.minute-h*60-m
            key='node_brief:'+value['date']+':'+t
            if 0<=age<3 and not monitor.store.setting(key):
                record={k:value[k] for k in ('created','headline','up','down','flat','available','total','focus','deferred','issues','quote_dates','quotes')}
                if t in ('09:15','15:10'):
                    from .market_brief import attach
                    from .monitor_policy import freeze_report
                    phase='morning' if t=='09:15' else 'close'
                    attach(monitor.store,value['date'],phase,record)
                    freeze_report(monitor.store,value['date'],phase,record)
                if t=='09:15':
                    record['observations']=[e for e in monitor.store.episodes() if e['status']=='观察中']
                if t=='15:10':
                    if value['date'] not in value['quote_dates']:continue
                    from .closing import summarize
                    record['review']=journal_review(monitor.store,value['date'])
                    record['summary']=summarize(monitor.store,value['date'],record)
                with monitor.store.connect() as db:
                    db.execute('INSERT OR IGNORE INTO settings(key,value) VALUES (?,?)',
                               (key,json.dumps(record,ensure_ascii=False,allow_nan=False)))
    return value
