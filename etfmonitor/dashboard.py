"""Personal dashboard preferences and the existing prospective tracking ledger."""
from .market import now_cn
from .fund_info import window
from .opportunities import calls,compact_scan
from .workbench import PERIODS,INDICATORS

KEY='dashboard:preferences:1'

def save(store,data):
    def strings(xs,limit,allowed=None):
        return isinstance(xs,list) and len(xs)<=limit and all(isinstance(x,str) and len(x)<=24 and
               (allowed is None or x in allowed) for x in xs)
    if (not all(isinstance(data.get(k),str) and len(data[k])<=100
                for k in ('selected','group','period','sort','filter','view','mode'))
        or data['period'] not in PERIODS or data['mode'] not in ('single','compare')
        or not strings(data.get('compare'),3) or not isinstance(data.get('prefs'),dict)):
        raise ValueError('无效看盘偏好')
    prefs=data['prefs']
    if (prefs.get('adjust') not in ('none','qfq','hfq') or prefs.get('axis') not in ('price','percent')
        or not all(strings(prefs.get(k),3 if k=='multi' else 10,INDICATORS) for k in ('single','multi','pinned'))):
        raise ValueError('无效图表偏好')
    store.set_setting(KEY,{k:data[k] for k in ('selected','group','period','sort','filter','view','mode','compare','prefs')})
    return {'ok':True}

def tracking(store,include_ended=False):
    scan=compact_scan(store,now_cn())
    names={w['code']:w['name'] for w in store.watches()}
    snapshots={}
    active={}
    ended={}
    for _,r in sorted(calls(store),key=lambda pair:pair[1]['created'],reverse=True):
        if r.get('outcome'):
            ended.setdefault(r['code'],r['outcome'])
            continue
        code=r['code']
        if code in active:continue
        name=names.get(code)
        if r['source'] in ('partial','screen'):
            ref=r['ref']
            if ref not in snapshots:snapshots[ref]=store.setting(ref) or {}
            pick=next((x for x in snapshots[ref].get('picks',[]) if x['code']==code),{})
            name=pick.get('name') or name
            evidence={k:pick[k] for k in ('relative5','relative20','invalidate_below','at') if k in pick}
        else:
            evidence={}
        active[code]=dict(code=code,name=name or (store.cache(code).get('quote') or {}).get('name') or 'ETF',
                          since=r['created'],source=r['source'],side=r['side'],evidence=evidence,sessions=window(r['created']))
        item=active[code]
        if 'relative5' in evidence and 'relative20' in evidence:
            item['reason']=f"站上20日线，近5日、20日分别跑赢沪深300ETF（510300）{evidence['relative5']*100:.2f}、{evidence['relative20']*100:.2f}个百分点"
        elif r['source']=='agent':
            item['reason']='核对研判，预计五日'+('跑赢' if r['side']=='strong' else '跑输')+'沪深300ETF（510300）'
        else:
            item['reason']='入选五日相对强度筛选'
    from .tracked_pipeline import summary,records
    for record in records(store):
        if record['code'] in active:active[record['code']]['study']=summary(record)
    return dict(rows=list(active.values()),as_of=scan.get('finished'),partial=scan.get('partial',False),
                ended={k:v for k,v in ended.items() if k not in active} if include_ended else {})


def pool_update(store,now):
    import json
    snapshot=tracking(store,include_ended=True)
    pool={r['code']:r['name'] for r in snapshot['rows']}
    with store.connect() as db:
        row=db.execute("""SELECT value FROM settings
            WHERE (key LIKE 'opening:v1:____-__-__' OR key LIKE 'tail:v1:____-__-__')
              AND json_type(value,'$.pool')='object' AND json_extract(value,'$.created')<?
            ORDER BY json_extract(value,'$.created') DESC LIMIT 1""",(now.isoformat(),)).fetchone()
    previous=json.loads(row['value'])['pool'] if row else {}
    changes=[]
    for code,name in previous.items():
        if code in pool:continue
        result=snapshot['ended'].get(code)
        reason='已无有效跟踪记录'
        if result:
            diff=(result['change']-result['benchmark'])*100
            reason=f"五日到期，相对沪深300ETF（510300）{diff:+.2f}个百分点"
        changes.append(f'移出 {name}（{code}） · {reason}')
    groups={}
    for r in snapshot['rows']:
        if r['code'] in previous:continue
        reason=r['reason']
        if r['source'] in ('partial','screen') and 'relative5' in r['evidence']:
            reason='高于20日线，近5日和20日均跑赢沪深300ETF（510300）'
        end=r['sessions'][-1][5:] if r['sessions'] else '第五个交易日'
        groups.setdefault((reason,end),[]).append(f"{r['name']}（{r['code']}）")
    for (reason,end),names in groups.items():
        changes.append(('新增' if row else '在跟')+'至'+end+' · '+reason+'\n'+'、'.join(names))
    if changes:changes.insert(0,f'五日跟踪 {len(pool)} 只 · 只统计，不下单')
    return pool,changes


def snapshot(monitor):
    data=monitor.state(compact=True)
    from .portfolio import forward_records
    from .swing_preview import preview
    now=now_cn()
    records,_=forward_records(monitor)
    candidates={c:key for r in records if (r.get('status') or r.get('state'))=='awaiting_future_data'
                for c,key in (r.get('candidate_by_asset') or {}).items()}
    for ep in data['episodes']:
        days=(ep.get('payload') or {}).get('confirm_days',3)
        sessions=[ep['date']]+window(ep['date'])
        if 1<=days<=len(sessions):ep['deadline']=sessions[days-1]
    owner=monitor.store.setting('portfolio:owner') or {}
    exits={p['code']:p['exit_at'] for p in owner.get('positions',[]) if p.get('exit_at')} if owner.get('updated','')[:10]==now.date().isoformat() else {}
    from .live_advice import decisions
    advice=decisions(monitor.store,data['watches'],now)
    for w in data['watches']:
        w['live']=advice[w['code']]
        w['owner_exit']=exits.get(w['code'])
        problem=any(x['code']==w['code'] for x in data['brief'].get('issues',[]))
        w['swing']=None if problem else preview(w['data'],now,candidates.get(w['code']))
        w['data']={k:v for k,v in w['data'].items() if k!='bars'}
    data.pop('assistant_monitor',None)
    data['tracking']=tracking(monitor.store)
    data['preferences']=monitor.store.setting(KEY)
    return data
