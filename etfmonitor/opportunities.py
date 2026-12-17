"""Read-only ETF discovery. No brokerage, trading signals or new model calls."""
import json
from datetime import datetime,timedelta
from .market import now_cn,daily_bars

BENCH='510300'
KEY='discovery:v1:'

def shortlist(quotes):
    liquid=[q for q in quotes if (q.get('amount') or 0)>=100_000_000 and q['high']>q['low']]
    if not liquid:return [],None
    breadth=sum(q['price']>q['previous'] for q in liquid)/len(liquid)
    # A strong close alone does not establish a multi-day trend.
    rows=[q for q in liquid if q['price']>q['previous'] and
          (q['price']-q['low'])/(q['high']-q['low'])>=.75 and q['code']!=BENCH]
    return sorted(rows,key=lambda q:(-q['price']/q['previous'],q['code']))[:8],breadth

def rank(q,bars,benchmark):
    dates=[b['date'] for b in benchmark[-21:]]
    if len(dates)!=21 or dates[-1]!=q['date'] or dates!=[b['date'] for b in bars[-21:]]:return
    price=q['price']
    if abs(bars[-1]['close']/price-1)>.01:return
    def excess(n):
        return price/bars[-1-n]['close']-benchmark[-1]['close']/benchmark[-1-n]['close']
    if min(excess(5),excess(20))<=0 or price<=sum(x['close'] for x in bars[-20:-1]+[dict(close=price)])/20:return
    return dict(name=q['name'],code=q['code'],relative5=round(excess(5),5),
                relative20=round(excess(20),5),invalidate_below=q['low'],at=q['timestamp'])

def scan(m,clock,slot):
    u=m.workbench.universe
    with u.lock:
        codes=[r['code'] for r in u.catalogue()['rows'] if r['kind']=='etf']
    rows=[];failed=0;excluded=0;unpriced=0
    for i in range(0,len(codes),80):
        if m.stop.wait(.18):raise InterruptedError
        batch=codes[i:i+80]
        try:qs,errors=u.quotes(batch)
        except Exception:
            failed+=1
            if failed>=3:break
            continue
        excluded+=sum('基金类型' in msg for msg in errors.values())
        unpriced+=sum('行情价格缺失' in msg for msg in errors.values())
        for q in qs.values():
            t=datetime.fromisoformat(q['timestamp'])
            if q['date']!=clock.date().isoformat():continue
            if slot=='close' and t.strftime('%H:%M')<'15:00':continue
            if slot=='intraday' and abs((clock-t).total_seconds())>300:continue
            rows.append(q)
    top,breadth=shortlist(rows)
    result=dict(date=clock.date().isoformat(),slot=slot,scanned=len(codes),valid=len(rows),
                excluded=excluded,unpriced=unpriced,breadth=breadth,picks=[],checked=0,execution_allowed=False)
    result['partial']=len(rows)+excluded<len(codes)*.9
    result['shortlist']=[{k:q[k] for k in ('code','name','price','date','timestamp','low','amount','previous','high')} for q in top]
    if not rows or not any(q['code']==BENCH for q in rows):
        return dict(result,error='行情覆盖不足')
    benchmark=daily_bars(BENCH,count=32)
    if benchmark[-1]['date']!=result['date']:return dict(result,error='基准日线未更新')
    for q in top:
        if m.stop.wait(.18):raise InterruptedError
        try:bars=daily_bars(q['code'],count=32)
        except Exception:continue
        if bars[-1]['date']!=result['date']:continue
        result['checked']+=1
        item=rank(q,bars,benchmark)
        if item:result['picks'].append(item)
    result['picks'].sort(key=lambda x:-min(x['relative5'],x['relative20']))
    return result

def latest(store,clock):
    r=store.setting(KEY+'latest') or {}
    if r and 0<=(clock.date()-datetime.fromisoformat(r['date']).date()).days<=4:return r
    return {}

def collect(m,clock=None):
    clock=clock or now_cn()
    if clock.weekday()>4 or not m.store.setting('enabled',True):return
    hm=clock.strftime('%H:%M')
    if '13:30'<=hm<'14:50':slot='intraday'
    elif '15:01'<=hm<'15:40':slot='close'
    else:return
    key=KEY+clock.date().isoformat()+':'+slot
    if m.store.setting(key):return
    with m.store.connect() as db:
        if not db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)',(key,json.dumps({'started':clock.isoformat()}))).rowcount:return
    try:r=scan(m,clock,slot)
    except Exception as e:r=dict(date=clock.date().isoformat(),slot=slot,error=type(e).__name__,picks=[])
    r['finished']=now_cn().isoformat()
    save(m,r)

def save(m,r):
    key=KEY+r['date']+':'+r['slot']
    unique={}
    for item in r['picks']:
        unique.setdefault(item['name'].upper().split('ETF')[0] or item['code'],item)
    r['picks']=list(unique.values())[:3]
    m.store.set_settings({key:r,KEY+'latest':r})
    if not r.get('error'):
        for item in r['picks']:
            register(m.store,'partial' if r.get('partial') else 'screen',r['finished'],item['code'],'strong',key)


def register(store,source,stamp,code,side,ref,db=None):
    if side not in ('strong','weak') or not code.isdigit() or len(code)!=6 or code==BENCH:return
    key=KEY+'call:'+source+':'+stamp[:10]+':'+code
    row=dict(source=source,created=stamp,code=code,side=side,ref=ref)
    if db is None:
        with store.connect() as conn:return register(store,source,stamp,code,side,ref,conn)
    db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)',(key,json.dumps(row)))

def evaluate(row,bench,bars):
    day=row['created'][:10]
    if not any(b['date']==day for b in bench):return
    future=[b for b in bench if b['date']>day][:5]
    if len(future)<5 or not all(b.get('volume',0)>0 and b['price_basis']==future[0]['price_basis'] for b in future):return
    lookup={b['date']:b for b in bars}
    aligned=[lookup.get(b['date']) for b in future]
    if not all(b and b['volume']>0 and b['price_basis']==aligned[0]['price_basis'] for b in aligned):return
    change=aligned[-1]['close']/aligned[0]['open']-1
    base=future[-1]['close']/future[0]['open']-1
    edge=(change-base)*(1 if row['side']=='strong' else -1)
    return dict(start=future[0]['date'],end=future[-1]['date'],change=change,benchmark=base,
                directional_edge=edge,correct=edge>0)

def calls(store):
    with store.connect() as db:
        return [(x['key'],json.loads(x['value'])) for x in db.execute(
          "SELECT key,value FROM settings WHERE key LIKE ? ORDER BY key DESC",(KEY+'call:%',))]

def settle(m,clock):
    day=clock.date().isoformat()
    if clock.weekday()>4 or not '15:11'<=clock.strftime('%H:%M')<'18:00':return
    pending=[(k,r) for k,r in calls(m.store) if 'outcome' not in r and r.get('attempt')!=day and
             r['created'][:10]<=(clock.date()-timedelta(days=7)).isoformat()]
    if not pending:return
    if m.store.setting(KEY+'settled')==day:return
    m.store.set_setting(KEY+'settled',day)
    bench=daily_bars(BENCH,count=320)
    if bench[-1]['date']!=day:return
    cache={}
    for k,r in reversed(pending):
        if m.stop.is_set():return
        code=r['code']
        if code not in cache:
            if len(cache)>=24:continue
            try:cache[code]=daily_bars(code,count=320)
            except Exception:cache[code]=[]
        outcome=evaluate(r,bench,cache[code])
        if outcome:r['outcome']=outcome
        r['attempt']=day
        m.store.set_setting(k,r)

def review(store,clock):
    rows=sorted((r for _,r in calls(store)),key=lambda r:r['created'],reverse=True)
    stats={}
    for source in ('screen','partial','agent'):
        group=[r for r in rows if r['source']==source]
        done=[r['outcome'] for r in group if 'outcome' in r]
        stats[source]=dict(pending=len(group)-len(done),count=len(done),
            hit=sum(x['correct'] for x in done)/len(done) if done else None,
            edge=sum(x['directional_edge'] for x in done)/len(done) if done else None)
    from .tracked_pipeline import summary,records
    return dict(studies=[summary(r) for r in records(store)],limit=store.setting('tracked-limit'),
                scan=compact_scan(store,clock),audit=store.setting(KEY+'audit') or {},stats=stats,calls=rows[:12],execution_allowed=False)


def compact_scan(store,clock):
    r=latest(store,clock)
    if not r:return {}
    return {k:v for k,v in r.items() if k!='shortlist'}

def candidate_review(store):
    """Only the sealed development period. Never open forward results."""
    from . import research_protocol as protocol
    import gzip
    root=store.directory
    status=root/'assistant/research-maintenance/status.json'
    if not status.exists():return {}
    info=protocol.load(status).get('forward',{})
    candidates=info.get('candidate_by_asset',{})
    if not candidates:return {}
    folder=root/'profile_research'
    identity=protocol.load(folder/'latest.json')['id']
    if len(identity)!=64 or not all(c in '0123456789abcdef' for c in identity):return {}
    folder=folder/identity
    plan=protocol.load(folder/'plan.json')
    if plan['windows'][0]['end']!='2026-12-10' or protocol.digest({k:v for k,v in plan.items() if k!='id'})!=identity:return {}
    result=[]
    for code,rule in candidates.items():
        if not rule or not code.isdigit():continue
        path=folder/(code+'.json.gz')
        if protocol.filehash(path)!=(folder/(code+'.sha256')).read_text().strip():raise ValueError('历史逐笔记录校验失败')
        with gzip.open(path) as stream:ledger=json.load(stream)
        if ledger['plan_id']!=identity or ledger['code']!=code:raise ValueError('历史计划不一致')
        runs={x['cell']['strategy']:x['result'] for x in ledger['runs']
              if x['cell']['stress'] and x['cell']['window']['id']=='full'}
        base=runs['static20_80'];r=runs[rule]
        pnl=[t['profit'] for t in r['trades'] if not t.get('forced')]
        residual=sum(pnl)-max(pnl,default=0)
        flags=[]
        if residual<=0:flags.append('去掉最大盈利单后不赚钱')
        if r['net_return']<=base['net_return'] and r['max_drawdown']<=base['max_drawdown']:
            flags.append('收益和回撤均落后固定股债组合')
        result.append(dict(code=code,rule=rule,flags=flags,without_best=residual,
            benchmark=base['net_return'],benchmark_dd=base['max_drawdown'],
            **{k:r[k] for k in ('net_return','max_drawdown','trades_count','win_rate','payoff','max_consecutive_losses','start','end')}))
    return dict(plan=identity,rows=result,execution_allowed=False,
                required_through=info.get('required_through'))

def tick(m):
    clock=now_cn()
    if not m.store.setting('enabled',True):return
    collect(m,clock)
    settle(m,clock)
    from . import tracked_pipeline
    tracked_pipeline.tick(m.store,clock)
    pointer=m.store.directory/'profile_research/latest.json'
    if pointer.exists() and (m.store.setting(KEY+'audit') or {}).get('plan')!=json.loads(pointer.read_text())['id']:
        if m.store.setting(KEY+'audit-day')==str(clock.date()):return
        m.store.set_setting(KEY+'audit-day',str(clock.date()))
        m.store.set_setting(KEY+'audit',candidate_review(m.store))
