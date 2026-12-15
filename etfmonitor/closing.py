"""Reconcile the opening watch list with dated signals and closing prices."""
import re


def level(item):
    if item.get('prior_high') is not None:
        return item['prior_high']
    old=re.search(r'> 前一交易日高点 ([0-9]+\.[0-9]+)',item.get('missing',''))
    return float(old[1]) if old else None


def legacy_quotes(store,day,record):
    # Old nodes lack OHLC. Only use same-day post-close data for known members.
    for item in record.get('focus',[])+record.get('deferred',[]):
        q=store.cache(item['code']).get('quote') or {}
        if q.get('date')==day and q.get('timestamp','')[:16]>=day+'T15:00' and q['timestamp'][:10]==day and q.get('previous'):
            yield dict(q,code=item['code'],name=item['name'],change=q['price']/q['previous']-1)


def summarize(store,day,r):
    from .monitor_policy import prior_close
    morning=store.setting('node_brief:'+day+':09:15') or {}
    fallback=bool(morning and not morning.get('available'))
    if fallback:morning=prior_close(store,day)
    rows=r['quotes'] if 'quotes' in r else legacy_quotes(store,day,r)
    quotes={q['code']:q for q in rows if q.get('date',day)==day}
    focus={x['code']:x for x in r.get('focus',[])}
    start={x['code']:x for x in morning.get('focus',[])[:2]}
    with store.connect() as db:
        events=db.execute("SELECT code,created,unique_key FROM events WHERE created>=? AND created<=? "
                          "AND (unique_key LIKE 'episode:%:预警' OR unique_key LIKE 'movement-crossing:%') ORDER BY created",
                          (day+'T00',r.get('created',day+'T15:10:59'))).fetchall()
    signals={}
    for e in events:
        signals.setdefault(e['code'],{})[e['unique_key'].split(':')[-1]]=e['created'][11:16]
    results={x['code']:x['status'] for x in r.get('review',[]) if x.get('outcome')}
    lines=[]
    used=set()
    from .monitor_policy import instrument_label
    def name(c):return instrument_label(quotes.get(c,focus.get(c,start.get(c,{'code':c}))))
    for c,status in results.items():
        reason={'确认':'收盘守住支撑并突破前高','失效':'收盘跌破支撑带下沿','到期':'观察期内未确认'}.get(status,status)
        lines.append(f'{name(c)} · {reason}。')
        used.add(c)
    for c,x in focus.items():
        if c in used:continue
        if x.get('status','').startswith('观察'):
            lines.append(name(c)+' · '+x['status']+'。')
            used.add(c)
            continue
        q=quotes.get(c)
        if not q:continue
        price=q['price']
        high=level(x)
        at=signals.get(c,{}).get('预警')
        below=high is not None and price<=high
        if not at and not below:continue
        if not at and not x.get('observed_on') and c not in start:continue
        line=name(c)+' · '
        if at:line+=at+' 进入支撑观察区。'
        if below and (q.get('high') or 0)>high:
            line+=f"全天最高 {q['high']:.3f}，收盘回到 {price:.3f}，没守住前高 {high:.3f}。"
        elif below:line+=f"收盘 {price:.3f}，未突破前高 {high:.3f}。"
        else:line+='等待收盘条件核对。'
        if below and q.get('high') and (at or x.get('observed_on')) and x.get('status')=='等待企稳':
            line+=f"下一交易日看收盘能否超过 {q['high']:.3f}"
            if x.get('center',0)>q['high']:line+=f" 并守住 {x['center']:.3f}"
            if x.get('floor'):line+=f"，收盘低于 {x['floor']:.3f} 则观察失效"
            line+='。'
        lines.append(line)
        used.add(c)
    for c,x in start.items():
        if c in used or c not in quotes:continue
        q=quotes[c]
        target=level(x)
        if target is None:continue
        tags=signals.get(c,{})
        move='先冲高回落，午后又从低位回升' if tags.get('retreat','99')<tags.get('rebound','') and tags['rebound']>='13:00' else ('反弹' if q['change']>0 else '收弱' if q['change']<0 else '收平')
        result='超过' if q['price']>target else '未超过'
        lines.append(('上次关注' if fallback else '盘前关注')+f" · {name(c)}{move}，收于 {q['price']:.3f}，{result}原观察价 {target:.3f}。")
        used.add(c)
    for c,tags in signals.items():
        if c in used or c not in quotes:continue
        if 'rebound' in tags or 'retreat' in tags:
            t=max((k for k in tags if k in ('rebound','retreat')),key=tags.get)
            move='低位回升' if t=='rebound' else '冲高回落'
            lines.append(f"{name(c)} · {tags[t]} 出现{move}，收盘较昨收 {quotes[c]['change']:+.2%}。")
    if not lines:lines.append('有效记录中没有新的形态结果或异动。')
    if r.get('total',0)>r.get('available',0):lines.append('部分自选缺收盘价。')
    return lines
