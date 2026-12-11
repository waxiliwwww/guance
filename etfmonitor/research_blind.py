"""One sealed cross-instrument test of a fixed rolling selection procedure.

This is NOT new-time confirmation and never authorizes live sizing. Results of
unselected candidates in a test year are not computed for selection that year.
The shared market regime and exposed bond benchmark are explicitly disclosed.
"""
import concurrent.futures
import gzip
import json
import tempfile
from pathlib import Path
from . import research_guarded as guarded
from . import research_expansion as x
from . import research_expansion_rules as rules
from . import research_single_adapter as single
from . import research_workflow as w
from . import research_protocol as p

def seal(snapshot, sample_plan):
    guarded.configure();m=w.snapshot(snapshot);samples=p.load(sample_plan)
    codes=list(samples['codes'])
    if codes!=m['profiles']['blind']:raise ValueError('预先指定的样本不完整或被替换')
    core=w.make_plan(snapshot,dict(mode='research',profile='blind',strategies='all',start=samples['validation'][0],end=samples['cutoff'],capital_per_pair=x.CAPITAL))
    w.quality(snapshot,core)
    source={Path(module.__file__).name:p.filehash(module.__file__) for module in (guarded,x,rules,single,w,p)}
    source[Path(__file__).name]=p.filehash(__file__)
    plan=dict(version='cross-instrument-sealed-1',sample_plan=samples,sample_plan_sha256=p.filehash(sample_plan),core_plan=core,
        source=source,strategies=list(x.STRATEGIES),codes=codes,snapshot_sha256=p.digest(m),
        policy='prior-three-years-fixed-profile-gates-stress-calmar-id',
        training_gates=dict(minimum_closed_trades=30,positive_base_and_stress=True,profit_factor_gt=1,majority_years_positive=True,median_hold=[2,30],payoff_gt=1,beats_bond=True),
        validation_gates='same gates, evaluated separately on each ETF; no test-set candidate reselection; no aggregate masking of failures',
        selection_timing='before each year using only completed prior years; no eligible candidate means cash; annual liquidation costs included',
        request=dict(mode='confirmation',start=samples['validation'][0],end=samples['cutoff']),
        exposure_assets=codes,training_outcome_reads=[dict(assets=codes,start='2019-01-01',end='2025-12-31')],
        shared_known_benchmark=m['bond'],claim='unseen_instrument_test_same_market_period',new_time_independent=False,
        execution_allowed=False,risk_sizing=None)
    plan['selection_id']=p.digest(dict(source=source,policy=plan['policy'],sample_plan_sha256=plan['sample_plan_sha256']))
    plan['id']=p.digest(plan);return plan

def verify(plan,snapshot,sample_plan):
    if seal(snapshot,sample_plan)!=plan:raise ValueError('封存后的代码、规则、数据或样本发生变化；拒绝打开验证')

def checks(base,stress,annual,bond):
    return dict(positive_base_net=base['net_return']>0,positive_stress_net=stress['net_return']>0,
        stress_profit_factor_gt1=x.pf_pass(stress),majority_calendar_folds_positive=sum(a['net_return']>0 for a in annual)>len(annual)/2,
        at_least_30_completed_trades=stress['trades_count']>=30,**x.personal_checks(stress,bond))

def worker(args):
    snapshot,plan,code,output=args;guarded.configure();snapshot=Path(snapshot);output=Path(output)
    cached=output/(code+'.json.gz');stamp=output/(code+'.sha256')
    if cached.exists():
        if not stamp.exists() or p.filehash(cached)!=stamp.read_text():raise ValueError('盲测缓存损坏')
        value=json.loads(gzip.decompress(cached.read_bytes()))
        if value['plan_id']!=plan['id']:raise ValueError('盲测缓存不属于封存候选')
        return value
    m=w.snapshot(snapshot);bt=single.runtime(snapshot,m);original=bt.decide
    bt.decide=lambda name,bars,i,held,age,entry,extra:rules.decide(name,bars,i,held,age,entry,extra) if name in rules.RULES else original(name,bars,i,held,age,entry,extra)
    data,raw=single._raw(snapshot,m,code);master=single._raw(snapshot,m,m['bond'])[1]
    actions=w.frozen_json(snapshot,m,m['actions']);engine=w.engine(snapshot);cache={};trace=[]
    with tempfile.TemporaryDirectory(prefix='guance-blind-') as temp:
        d=Path(temp);(d/'data').mkdir();p.save(d/'data'/(code+'.json'),data);p.save(d/'corporate-actions.json',{code:actions[code]});bt.ROOT=d;bt._CODE=code
        bars=rules.features(bt.load(code))
        def compute(name,start,end,stress):
            key=(name,start,end,stress)
            if key in cache:return cache[key]
            cell=dict(code=code,strategy=name,window=dict(id=start+'/'+end,start=start,end=end),stress=stress)
            if name in tuple(w.RULES)+('bond_hold','stock_hold','static20_80'):r=w.compute(snapshot,plan['core_plan'],cell)['result']
            else:
                prefix=[b for b in bars if b['date']<=end]
                count=sum(i>=200 and start<=b['date'] for i,b in enumerate(prefix))
                r=None if 0<count<30 else bt.simulate(prefix,name,start,end,capital=x.CAPITAL,stress=stress)
                r=x.pad_result(bt,r,[b['date'] for b in master if start<=b['date']<=end],{b['date'] for b in raw},set(m['assets'][code].get('verified_halts',[])))
            cache[key]=r;return r
        paths={False:[],True:[]};trades={False:[],True:[]};scales={False:1.,True:1.};annual=[];selections=[]
        for year in (2024,2025,2026):
            start=f'{year-3}-01-01';end=f'{year-1}-12-31'
            training={s:compute(s,start,end,True) for s in plan['strategies']}
            bases={s:compute(s,start,end,False) for s in plan['strategies']}
            folds={s:[compute(s,f'{y}-01-01',f'{y}-12-31',True) for y in range(year-3,year)] for s in plan['strategies']}
            selected=x.choose(training,bases,folds,compute('bond_hold',start,end,True))
            selections.append(dict(year=year,selected=selected,training_end=end))
            start=f'{year}-01-01';end=min(m['cutoff'],f'{year}-12-31')
            for stress in (False,True):
                if selected:r=compute(selected,start,end,stress)
                else:r=dict(equity=[dict(date=b['date'],value=1.) for b in master if start<=b['date']<=end],trades=[],net_return=0.)
                scale=scales[stress]
                paths[stress].extend(dict(date=q['date'],value=q['value']*scale) for q in r['equity'])
                trades[stress].extend(dict(t,profit=t['profit']*scale,forced=False) for t in r['trades'])
                scales[stress]=paths[stress][-1]['value']
                trace.append(dict(year=year,stress=stress,strategy=selected,ledger=r))
                if stress:annual.append(dict(net_return=r['net_return']))
        metrics={str(stress):dict(engine.metrics(paths[stress],trades[stress],x.CAPITAL),**x.diagnostics(paths[stress],trades[stress])) for stress in (False,True)}
        bond=compute('bond_hold','2024-01-01',m['cutoff'],True)
        gates=checks(metrics['False'],metrics['True'],annual,bond)
        value=dict(plan_id=plan['id'],code=code,selections=selections,metrics=metrics,checks=gates,statistical_pass=all(gates.values()),
            execution_allowed=False,failed=[k for k,v in gates.items() if not v],bond_net=bond['net_return'],selected_ledgers=trace,
            cells_computed=len(cache),training_only_or_preselected_test=True)
    cached.write_bytes(gzip.compress(json.dumps(value,ensure_ascii=False,allow_nan=False).encode(),mtime=0));stamp.write_text(p.filehash(cached));return value

def run(snapshot,sample_plan,output,workers=4,ledger=None):
    plan=seal(snapshot,sample_plan);folder=Path(output)/plan['id'];folder.mkdir(parents=True,exist_ok=True)
    lock=p.JobLock(folder/'.lock');lock.acquire()
    try:
        prior=folder/'plan.json'
        if prior.exists() and p.load(prior)!=plan:raise ValueError('已有封存被改动')
        p.save(prior,plan)
        # Uses the shared atomic reservation guard, with an explicitly different
        # claim type. This does not create a normal live-strategy selection.
        p.reserve(plan,w.snapshot(snapshot),ledger);verify(plan,snapshot,sample_plan)
        completed=folder/'result.json'
        if completed.exists():
            if p.filehash(completed)!=p.load(folder/'status.json')['result_sha256']:raise ValueError('结果校验失败')
            return p.load(completed)
        p.started(plan,ledger);rows=[]
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
            futures=[pool.submit(worker,(str(snapshot),plan,c,str(folder))) for c in plan['codes']]
            for future in concurrent.futures.as_completed(futures):
                row=future.result();rows.append({k:v for k,v in row.items() if k!='selected_ledgers'})
                print(json.dumps(dict(completed=len(rows),total=len(futures),code=row['code']),ensure_ascii=False),flush=True)
        verify(plan,snapshot,sample_plan);rows.sort(key=lambda r:plan['codes'].index(r['code']))
        result=dict(plan_id=plan['id'],claim=plan['claim'],new_time_independent=False,execution_allowed=False,risk_sizing=None,per_asset=rows,
            coverage_complete=len(rows)==len(plan['codes']),cross_instrument_pass=all(r['statistical_pass'] for r in rows),
            limitations=['same historical market regimes','shared exposed bond benchmark','selected surviving representative ETFs, not survivorship-free full universe','user drawdown budget not established','not a new-time test of current four holdings'])
        p.save(completed,result);p.save(folder/'status.json',dict(status='completed',result_sha256=p.filehash(completed)))
        p.finish(plan,'confirmed_pass' if result['cross_instrument_pass'] else 'confirmed_fail',ledger)
        return result
    except Exception:
        p.finish(plan,'interrupted',ledger);raise
    finally:lock.release()

if __name__=='__main__':
    import argparse
    cli=argparse.ArgumentParser();cli.add_argument('--snapshot',required=True);cli.add_argument('--samples',required=True);cli.add_argument('--output',required=True);cli.add_argument('--workers',type=int,default=4)
    a=cli.parse_args();result=run(a.snapshot,a.samples,a.output,a.workers);print(json.dumps(dict(plan_id=result['plan_id'],cross_instrument_pass=result['cross_instrument_pass'],execution_allowed=False)))
