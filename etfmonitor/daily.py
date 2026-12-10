"""Small, evidence-based watchlist briefs. No market-wide or AI conclusions."""
from datetime import datetime
from .market import now_cn

NODES=[('09:15','盘前检查'),('09:30','开盘'),('10:00','早盘观察'),('11:30','午间回看'),
       ('13:00','午后开盘'),('14:30','尾盘观察'),('15:00','收盘'),('15:10','收盘核对')]

def phase_at(now):
    if now.weekday()>=5:return '休市回看'
    hm=now.strftime('%H:%M')
    if hm<'09:30':return '盘前'
    if hm<'15:00':return '盘中'
    return '盘后'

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
        known.append(dict(code=w['code'],name=w['name'],change=change,date=q['date'],timestamp=q['timestamp']))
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
    title={'盘前':'开盘前，看什么','盘中':'现在，关注什么','盘后':'收盘后，留下什么','休市回看':'休市，整理观察清单'}[phase]
    return dict(phase=phase,title=title,headline=headline,created=now.isoformat(),date=date,
        scope='仅你的自选；基于行情和规则记录整理，不是全市场资讯总结',up=up,down=down,flat=flat,
        quote_dates=sorted({r['date'] for r in known}),available=len(known),total=len(rows),
        issues=issues,leaders=sorted(known,key=lambda r:abs(r['change']),reverse=True)[:3],
        events=events[:5],pending=[dict(code=e['code'],support=e['payload']['value'],since=e['date']) for e in pending[:5]],
        monitored=sum(bool(w['enabled']) for w in rows),master_enabled=monitor.store.setting('enabled',True),
        next_node=next_node,nodes=[dict(time=t,label=label,record=monitor.store.setting('node_brief:'+date+':'+t)) for t,label in NODES])

def save_brief(monitor,now=None):
    value=overview(monitor,now)
    # Overwrite within a phase, retain the last actually observed snapshot on transition.
    monitor.store.set_setting('brief:'+value['date']+':'+value['phase'],value)
    clock=now or now_cn()
    if clock.weekday()<5:
        for t,label in NODES:
            h,m=map(int,t.split(':'));age=clock.hour*60+clock.minute-h*60-m
            key='node_brief:'+value['date']+':'+t
            if 0<=age<3 and not monitor.store.setting(key):
                monitor.store.set_setting(key,{k:value[k] for k in ('created','headline','up','down','flat','available','total')})
    return value
