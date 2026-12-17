"""One admission per instrument. Never consume a reserved prospective sample."""
from datetime import date,timedelta
from pathlib import Path
import json
from . import market, research_snapshot as snap, research_protocol as p

KEY='tracked-research:v1:'
LIMIT=32
START='2020-01-01'


def fetch(code,end):
    # Page backwards with an explicit upper bound. No current candle or screen window.
    raw=[]
    for _ in range(4):
        def page(url):
            return market.get_text(url.replace(',day,,,',',day,'+START+','+end+','))
        group=market.daily_bars(code,'none',640,fetch=page)
        snap._valid_rows(group,date.fromisoformat(end))
        raw=group+raw
        if len(group)<640 or group[0]['date']<=START:break
        end=(date.fromisoformat(group[0]['date'])-timedelta(days=1)).isoformat()
    actions=snap.public_actions(code,asset={'type':'ETF'},now=None)
    if not actions['complete']:raise ValueError('分红折算记录不全')
    return dict(raw=raw,source='web.ifzq.gtimg.cn',actions=actions)


def inputs(root,code,end):
    path=root/code/'input.json'
    if not path.exists():
        data=fetch(code,end)
        p.save(path,dict(code=code,end=end,data=data,digest=p.digest(data)))
    saved=p.load(path)
    if saved['code']!=code or saved['end']!=end or saved['digest']!=p.digest(saved['data']):
        raise ValueError('数据版本不符')
    return saved['data']

# Published suspension and resumption notice, no synthetic prices.
HALTS={'159583':{'2025-09-11':'https://money.finance.sina.com.cn/fund/go.php/vAkFundInfo_JJGKXX/q/4769194.phtml'}}
RULES=('kama_swing_risk10','kama_swing_risk10_cool5','momentum_acceleration','regression_trend')
FIELDS=('net_return','max_drawdown','trades_count','win_rate','payoff','profit_factor','median_holding_bars',
        'max_consecutive_losses','loss_return_p95','cagr')


def validate(code,data,calendar,end):
    from . import research_single_adapter as single
    raw=data['raw']
    snap._valid_rows(raw,date.fromisoformat(end))
    days=[b['date'] for b in raw]
    expected=[d for d in calendar if days[0]<=d<=end and d not in HALTS.get(code,{})]
    if days!=expected or not expected or calendar[-1]<end or any(b['volume']<=0 for b in raw):
        raise ValueError('日线与已核对的交易日历不符')
    action=single._actions({code:data['actions']},code)
    if not action['complete']:raise ValueError('行动记录不完整')
    single.validate_actions(raw,action,code)
    for b,n in zip(raw,raw[1:]):
        split=[x for x in action['splits'] if b['date']<=x['date']<n['date']]
        dividends=[x for x in action['dividends'] if b['date']<x['ex']<=n['date']]
        ratio=split[0]['ratio'] if split else 1
        cash=sum(x['cash_per_share'] for x in dividends)
        if len(split)>1 or len(dividends)>1 or abs((n['open']*ratio+cash)/b['close']-1)>.205:
            raise ValueError('折算或跳空需核对 '+n['date'])
    return days


def windows(days):
    # Fixed before calculating returns: two thirds for development, untouched final third.
    eligible=days[200:]
    if len(eligible)<60:return []
    i=2*len(eligible)//3
    return [(eligible[0],eligible[i-1]),(eligible[i],eligible[-1])]


def source_hashes():
    return {n:p.filehash(Path(__file__).with_name(n)) for n in (
        'tracked_research.py','research_single_adapter.py','research_expansion_rules.py','research_guarded.py',
        'research_workflow.py','research_expansion.py','research_blind.py','research_forward.py','research_protocol.py')}


def run_window(snapshot,m,code,data,dates,span,names):
    import tempfile
    from . import research_workflow as wf,research_single_adapter as single,research_expansion_rules as rules
    from . import research_guarded as guard,research_expansion as x,research_forward as forward,research_blind as blind
    start,end=span
    bt=single.runtime(snapshot,m)
    original=bt.decide
    def decide(name,*args):
        if name in guard.NEW:return guard.guarded_decide(name,*args)
        return (rules.decide if name in rules.RULES else original)(name,*args)
    bt.decide=decide
    prefix=[r for r in data['raw'] if r['date']<=end]
    with tempfile.TemporaryDirectory() as temp:
        bt.ROOT=Path(temp)
        bt._CODE=code
        p.save(bt.ROOT/'data'/(code+'.json'),dict(series=dict(raw=prefix)))
        p.save(bt.ROOT/'corporate-actions.json',{code:data['actions']})
        bars=rules.features(bt.load(code))
    days=[d for d in dates if start<=d<=end]
    runs={}
    for name in (*names,'buy_hold'):
        runs[name]={}
        for stress in ([True] if name=='buy_hold' else [False,True]):
            r=bt.simulate(bars,name,start,end,capital=x.CAPITAL,stress=stress)
            if r is None:raise ValueError('有效交易日不足')
            r=x.pad_result(bt,r,days,{b['date'] for b in prefix},set(HALTS.get(code,{})))
            r.update(x.diagnostics(r['equity'],r['trades']))
            runs[name][str(stress)]=r
    return summarize(snapshot,m,span,names,runs),runs


def summarize(snapshot,m,span,names,runs):
    from . import research_workflow as wf,research_expansion as x,research_forward as forward,research_blind as blind
    start,end=span
    # Existing bond engine requires a paired calendar. Use an already-listed reference.
    plan=dict(id='tracked-bond',snapshot_sha256=wf.digest(m),capital_per_pair=x.CAPITAL)
    cell=dict(code='510300',strategy='bond_hold',window=dict(start=start,end=end),stress=True)
    bond=wf.compute(snapshot,plan,cell)['result']
    stats={}
    hold=runs['buy_hold']['True']
    for name in names:
        base,r=runs[name]['False'],runs[name]['True']
        checks=blind.checks(base,r,forward.annual_returns(r['equity']),bond)
        checks['beats_hold']=r['net_return']>hold['net_return']
        stats[name]=dict(checks={k:bool(v) for k,v in checks.items()},base=base['net_return'],**{k:r.get(k) for k in FIELDS})
    choice=select(stats)
    return dict(start=start,end=end,hold=hold['net_return'],hold_dd=hold['max_drawdown'],
                bond=bond['net_return'],strategies=stats,selected=choice)


def select(stats):
    # The original eight gates determine training eligibility. Passive is a separate review.
    eligible=[n for n,r in stats.items() if all(v for k,v in r['checks'].items() if k!='beats_hold')]
    choice=min(eligible,key=lambda n:(-stats[n]['cagr']/abs(stats[n]['max_drawdown']) if stats[n]['max_drawdown'] else 1e9,n),default=None)
    return choice


def stage(root,snapshot,m,code,data,calendar,span,names,selection=None,ledger=None):
    import gzip
    mode='confirmation' if selection else 'research'
    path=root/code/mode
    path.mkdir(parents=True,exist_ok=True)
    plan=dict(code=code,source=source_hashes(),rules=list(names),capital=100000,
              snapshot=p.digest(m),data_hash=p.digest(data),exposure_assets=[code],
              request=dict(mode=mode,start=span[0],end=span[1]),selection_id=selection,
              execution_allowed=False)
    plan['id']=p.digest(plan)
    if (path/'receipt.json').exists():
        return checked_stage(path,plan)
    if (path/'started').exists():raise ValueError('已有未完成计算，保留现场')
    p.save(path/'plan.json',plan)
    p.reserve(plan,{'assets':{}},ledger)
    (path/'started').touch(exist_ok=False)
    p.started(plan,ledger)
    try:
        stats,runs=run_window(snapshot,m,code,data,calendar,span,names)
        with gzip.open(path/'runs.json.gz','wt',encoding='utf8') as out:
            json.dump(runs,out,ensure_ascii=False,allow_nan=False,default=lambda v:v.item())
        p.save(path/'stats.json',stats)
        receipt=dict(plan=plan['id'],stats=p.filehash(path/'stats.json'),runs=p.filehash(path/'runs.json.gz'))
        p.finish(plan,'confirmed_pass' if stats['selected'] else 'confirmed_fail',ledger)
        p.save(path/'receipt.json',receipt)
        return stats
    except Exception:
        p.finish(plan,'interrupted',ledger)
        raise


def checked_stage(path,plan):
    receipt=p.load(path/'receipt.json')
    if (receipt['plan']!=plan['id'] or p.load(path/'plan.json')!=plan
            or receipt['stats']!=p.filehash(path/'stats.json') or receipt['runs']!=p.filehash(path/'runs.json.gz')):
        raise ValueError('研究回执校验失败')
    return p.load(path/'stats.json')


def evaluate(store,code,end,ledger=None):
    from . import independent_research as ir,research_jobs,research_single_adapter as single,research_workflow as wf
    from contextlib import closing
    base=store.directory
    root=base/'tracked-research'
    package=ir.read(base)
    if package.get('available'):
        if code in package['future']['candidate_by_asset']:return dict(status='原前向计划继续',execution_allowed=False)
        for row in package['cross']['per_asset']:
            if row['code']==code:
                return dict(status='复用原独立验证',passed=row['statistical_pass'],failed=row['failed'],
                            plan=row['plan_id'],execution_allowed=False,
                            **{k:row['metrics']['True'].get(k) for k in FIELDS})
    snapshot=research_jobs.ResearchJobs(base/'research_jobs').snapshot_root
    m=wf.snapshot(snapshot)
    if code in m['assets']:return dict(status='已有固定研究池，禁止重复选优')
    with closing(p.connection(ledger)) as db:
        if p.overlap(db,[code],START,end,'') or any(r[0]==code for r in store_research(store)):
            return dict(status='样本已使用，禁止重测')
    calendar=[b['date'] for b in single._raw(snapshot,m,m['bond'])[1]]
    data=inputs(root,code,end)
    days=validate(code,data,calendar,end)
    spans=windows(days)
    if not spans:return dict(status='历史不足',days=len(days),required=260)
    train,test=spans
    train_stats=stage(root,snapshot,m,code,data,calendar,train,RULES,ledger=ledger)
    result=dict(status='初筛未通过',training=train_stats,holdout=test,execution_allowed=False)
    return confirm(root,snapshot,m,code,data,calendar,result,ledger)


def confirm(root,snapshot,m,code,data,calendar,result,ledger=None):
    path=root/code/'research'
    plan=p.load(path/'plan.json')
    train_stats=checked_stage(path,plan)
    if plan['data_hash']!=p.digest(data) or plan['snapshot']!=p.digest(m):raise ValueError('训练输入变化')
    train,test=windows([r['date'] for r in data['raw']])
    if list(test)!=list(result['holdout']) or train_stats['end']>=test[0]:raise ValueError('验证区间重叠')
    name=select(train_stats['strategies'])
    result['candidate']=name
    if not name:return result
    selection=p.digest(dict(train=p.load(root/code/'research/receipt.json'),name=name,span=test))
    p.save(root/code/'selection.json',dict(id=selection,code=code,strategy=name,span=test))
    verified=stage(root,snapshot,m,code,data,calendar,test,[name],selection,ledger)
    status='独立验证未通过'
    if verified['selected']:
        status='待实盘审核' if verified['strategies'][name]['checks']['beats_hold'] else '未跑赢持有，停止'
    result.update(status=status,
                  validation=verified,selection=selection)
    return result


def store_research(store):
    with store.connect() as db:return db.execute('SELECT DISTINCT code FROM research').fetchall()


def cutoff(since):
    # Drop the entire screening month and the previous month (5/20-session signal).
    last=date.fromisoformat(since[:10]).replace(day=1)-timedelta(days=1)
    return (last.replace(day=1)-timedelta(days=1)).isoformat()


def process(store,row,ledger=None):
    code=row['code']
    if not code.isascii() or not code.isdigit() or len(code)!=6:raise ValueError('无效代码')
    key=KEY+code
    first=dict(code=code,name=row['name'],since=row['since'],end=cutoff(row['since']),execution_allowed=False)
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT COUNT(*) FROM settings WHERE key LIKE ?',(KEY+'%',)).fetchone()[0]>=LIMIT:
            return {'status':'本批额度已满'}
        if not db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)',
                (key,json.dumps(dict(first,status='已认领')))).rowcount:
            return json.loads(db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()[0])
    try:result=evaluate(store,code,first['end'],ledger)
    except Exception as exc:result=dict(status='需核对数据或计算回执',error=type(exc).__name__+': '+str(exc)[:240])
    saved={**first,**result}
    store.set_setting(key,saved)
    return saved
