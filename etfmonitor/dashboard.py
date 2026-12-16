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

def tracking(store):
    scan=compact_scan(store,now_cn())
    names={w['code']:w['name'] for w in store.watches()}
    snapshots={}
    active={}
    for _,r in sorted(calls(store),key=lambda pair:pair[1]['created'],reverse=True):
        if r.get('outcome'):continue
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
    return dict(rows=list(active.values()),as_of=scan.get('finished'),partial=scan.get('partial',False))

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
