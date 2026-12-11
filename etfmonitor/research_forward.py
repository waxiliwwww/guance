"""Freeze one research candidate per holding before genuinely new market time.

No live allocation. A failed or low-sample attempt cannot be extended until it
passes. The fixed end date is a research horizon, not a promised delivery date.
"""
import gzip,json,tempfile
from pathlib import Path
from . import research_protocol as p
from . import research_workflow as w
from . import research_expansion as x
from . import research_guarded as g
from . import research_blind as b
from . import research_single_adapter as single
from . import research_expansion_rules as rules

HOLDINGS=('513120','518850','515880','159516')
START='2026-12-14';END='2027-12-31'

def prepare(source,snapshot,output,ledger=None):
    g.configure();source=Path(source);snapshot=Path(snapshot);m=w.snapshot(snapshot)
    development=p.load(source/'plan.json');result=p.load(source/'result.json');status=p.load(source/'status.json')
    if development!=g.freeze(snapshot) or status.get('status')!='completed' or p.filehash(source/'result.json')!=status['result_sha256']:raise ValueError('开发结果或代码未通过冻结校验')
    selected={};historical_inputs={};hist_actions=w.frozen_json(snapshot,m,m['actions'])
    for code in HOLDINGS:
        f=source/(code+'.json.gz')
        if p.filehash(f)!=(source/(code+'.sha256')).read_text():raise ValueError('训练账本损坏')
        content=json.loads(gzip.decompress(f.read_bytes()))
        if content['plan_id']!=development['id']:raise ValueError('训练任务错配')
        index={(r['cell']['strategy'],r['cell']['window']['id'],r['cell']['stress']):r['result'] for r in content['runs']}
        candidates=development['strategies']
        selected[code]=x.choose({s:index[s,'full',True] for s in candidates},{s:index[s,'full',False] for s in candidates},
            {s:[index[s,str(year),True] for year in (2024,2025,2026)] for s in candidates},index['bond_hold','full',True])
    for code in (*HOLDINGS,m['bond']):
        historical_inputs[code]=dict(raw_sha256=p.digest(w.frozen_json(snapshot,m,m['assets'][code]['file'])['series']['raw']),
            actions=hist_actions[code],last=m['assets'][code]['last'])
    sources={name:p.filehash(Path(__file__).with_name(name)) for name in ('research_forward.py','research_blind.py','research_guarded.py','research_expansion.py','research_expansion_rules.py','research_single_adapter.py','research_workflow.py','research_protocol.py')}
    plan=dict(version='prospective-holdings-1',request=dict(mode='confirmation',start=START,end=END),
        exposure_assets=list(HOLDINGS),training_outcome_reads=[dict(assets=list(HOLDINGS),start='2024-01-01',end='2026-12-10')],
        source=sources,development_plan_id=development['id'],development_result_sha256=p.filehash(source/'result.json'),
        candidate_by_asset=selected,candidates=development['strategies'],historical_inputs=historical_inputs,
        training_period=['2024-01-01','2026-12-10'],training_selection='same profile gates, stress CAGR / absolute drawdown, stable id; none means cash',
        test_period=[START,END],no_reselection=True,no_optional_stopping=True,minimum_completed_trades=30,
        criterion='positive base/stress net, PF>1, majority calendar years positive, >=30 closed trades, median hold 2..30, payoff>1, beats bond; per asset',
        state='awaiting_future_data',execution_allowed=False,risk_sizing=None,
        horizon_reason='About thirteen months to observe days-to-weeks trades. Insufficient trades at end remains inconclusive; never extend this attempt until passing.',
        qualification='Future statistical pass is necessary, not sufficient: execution/slippage and personal drawdown suitability still required.')
    plan['selection_id']=p.digest(dict(source=sources,candidates=selected,development=development['id'],period=plan['test_period']))
    plan['id']=p.digest(plan);folder=Path(output)/plan['id'];folder.mkdir(parents=True,exist_ok=True)
    target=folder/'plan.json'
    if target.exists() and p.load(target)!=plan:raise ValueError('前向候选封存被改写')
    p.save(target,plan);p.reserve(plan,m,ledger)
    p.save(folder/'status.json',dict(status='awaiting_future_data',start=START,end=END,execution_allowed=False))
    return plan

def readiness(plan,snapshot):
    if p.digest({k:v for k,v in plan.items() if k!='id'})!=plan['id']:raise ValueError('前向计划内容被修改')
    for name,expected in plan['source'].items():
        if p.filehash(Path(__file__).with_name(name))!=expected:raise ValueError('前向冻结执行器变化: '+name)
    m=w.snapshot(snapshot);actions=w.frozen_json(snapshot,m,m['actions'])
    for code,old in plan['historical_inputs'].items():
        bars=w.frozen_json(snapshot,m,m['assets'][code]['file'])['series']['raw']
        if p.digest([r for r in bars if r['date']<=old['last']])!=old['raw_sha256']:raise ValueError('前向样本改写了已冻结历史: '+code)
        for kind,datekey in [('dividends','ex'),('splits','date')]:
            oldevents=old['actions'][kind];events=[r for r in actions[code][kind] if r[datekey]<=old['last']]
            if events!=oldevents:raise ValueError('前向样本改写了历史公司行动: '+code)
    return dict(status='ready' if m['cutoff']>=plan['request']['end'] else 'awaiting_future_data',observed_through=m['cutoff'],required_through=plan['request']['end'],execution_allowed=False)

def annual_returns(equity):
    """Attribute the continuous path; a short first year is not a new backtest."""
    years=sorted({r['date'][:4] for r in equity});previous=1.;result=[]
    for year in years:
        segment=[r for r in equity if r['date'].startswith(year)];last=segment[-1]['value']
        result.append(dict(year=year,net_return=last/previous-1));previous=last
    return result

def evaluate(plan,snapshot,output,ledger=None):
    """Only open a completed fixed horizon, never intermediate pass/fail peeking."""
    state=readiness(plan,snapshot)
    if state['status']!='ready':return state
    g.configure();snapshot=Path(snapshot);m=w.snapshot(snapshot);folder=Path(output)/plan['id'];folder.mkdir(parents=True,exist_ok=True)
    lock=p.JobLock(folder/'.lock');lock.acquire()
    try:
        p.reserve(plan,m,ledger)
        if (folder/'result.json').exists():
            if p.filehash(folder/'result.json')!=p.load(folder/'status.json')['result_sha256']:raise ValueError('前向结果损坏')
            return p.load(folder/'result.json')
        core=dict(snapshot_sha256=p.digest(m),capital_per_pair=x.CAPITAL)
        master=single._raw(snapshot,m,m['bond'])[1];actions=w.frozen_json(snapshot,m,m['actions']);rows=[]
        # Validate dates/OHLC/actions before opening any outcome.
        for code in plan['exposure_assets']:
            raw=single._raw(snapshot,m,code)[1];single.validate_actions(raw,actions[code],code)
            missing={r['date'] for r in master if raw[0]['date']<=r['date']<=plan['request']['end']}-{r['date'] for r in raw}
            if missing-set(m['assets'][code].get('verified_halts',[])):raise ValueError('未核实的前向缺数: '+code)
        p.started(plan,ledger)
        start,end=plan['test_period']
        windows=[dict(id='full',start=start,end=end,stress=s) for s in (False,True)]
        for code,name in plan['candidate_by_asset'].items():
            bt=single.runtime(snapshot,m);original=bt.decide
            bt.decide=lambda name,bars,i,held,age,entry,extra:rules.decide(name,bars,i,held,age,entry,extra) if name in rules.RULES else original(name,bars,i,held,age,entry,extra)
            data,raw=single._raw(snapshot,m,code);runs={}
            with tempfile.TemporaryDirectory(prefix='guance-future-') as temp:
                d=Path(temp);(d/'data').mkdir();p.save(d/'data'/(code+'.json'),data);p.save(d/'corporate-actions.json',{code:actions[code]});bt.ROOT=d;bt._CODE=code;bars=rules.features(bt.load(code))
                for window in windows:
                    a,z,stress=window['start'],window['end'],window['stress'];dates=[r['date'] for r in master if a<=r['date']<=z]
                    cell=dict(code=code,strategy=name,window=window,stress=stress)
                    if name in w.RULES:r=w.compute(snapshot,core,cell)['result']
                    else:
                        r=bt.simulate([v for v in bars if v['date']<=z],name,a,z,capital=x.CAPITAL,stress=stress) if name else None
                        r=x.pad_result(bt,r,dates,{v['date'] for v in raw},set(m['assets'][code].get('verified_halts',[])))
                    r.update(x.diagnostics(r['equity'],r['trades']));runs[window['id']+'/'+str(stress)]=r
            bond=w.compute(snapshot,core,dict(code=code,strategy='bond_hold',window=dict(start=start,end=end),stress=True))['result']
            yearly=annual_returns(runs['full/True']['equity'])
            gates=b.checks(runs['full/False'],runs['full/True'],yearly,bond)
            p.save(folder/(code+'.json'),dict(strategy=name,runs=runs,bond=bond))
            rows.append(dict(code=code,strategy=name,checks=gates,statistical_pass=all(gates.values()),annual_returns=yearly,metrics={k:{a:v for a,v in r.items() if a not in ('equity','trades','order_log')} for k,r in runs.items()},execution_allowed=False))
        result=dict(plan_id=plan['id'],claim='prospective_time_test',per_asset=rows,execution_allowed=False,risk_sizing=None)
        readiness(plan,snapshot);p.save(folder/'result.json',result);p.save(folder/'status.json',dict(status='completed',result_sha256=p.filehash(folder/'result.json')))
        p.finish(plan,'confirmed_pass' if all(r['statistical_pass'] for r in rows) else 'confirmed_fail',ledger);return result
    except Exception:
        p.finish(plan,'interrupted',ledger);raise
    finally:lock.release()

if __name__=='__main__':
    import argparse
    cli=argparse.ArgumentParser();cli.add_argument('--source');cli.add_argument('--plan');cli.add_argument('--snapshot',required=True);cli.add_argument('--output',required=True)
    a=cli.parse_args()
    if a.plan:print(json.dumps(evaluate(p.load(a.plan),a.snapshot,a.output),ensure_ascii=False))
    else:
        if not a.source:cli.error('--source or --plan required')
        plan=prepare(a.source,a.snapshot,a.output);print(json.dumps(dict(id=plan['id'],candidate_by_asset=plan['candidate_by_asset'],**readiness(plan,a.snapshot)),ensure_ascii=False))
