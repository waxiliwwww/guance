"""Reproducible expanded-pool research with chronological selection and per-ETF gates.

Run: python -m etfmonitor.research_expansion --snapshot datasets/research_v2 --output data/expansion
All existing history remains exposed. This module never activates a strategy.
"""
import argparse
import concurrent.futures
import gzip
import hashlib
import json
import math
import tempfile
from pathlib import Path
import numpy as np
from . import research_expansion_rules as rules
from . import research_single_adapter as single
from . import research_workflow as workflow
from . import research_protocol as protocol

VERSION='profile-expansion-1'
CAPITAL=100000
CONTROLS=('buy_hold','stock_hold','bond_hold','static20_80')
STRATEGIES=tuple(single.SINGLE_RULES)+tuple(workflow.RULES)+tuple(rules.RULES)

def windows(cutoff):
    out=[dict(id='full',start='2024-01-01',end=cutoff,stress=s) for s in (False,True)]
    for year in (2024,2025,2026):
        out.extend(dict(id=f'train{year}',start=f'{year-3}-01-01',end=f'{year-1}-12-31',stress=s) for s in (False,True))
        out.append(dict(id=str(year),start=f'{year}-01-01',end=min(cutoff,f'{year}-12-31'),stress=True))
    out.extend(dict(id=str(y),start=f'{y}-01-01',end=f'{y}-12-31',stress=True) for y in (2021,2022,2023))
    return out

def freeze(snapshot):
    m=workflow.snapshot(snapshot)
    request=dict(mode='research',profile='combined',strategies='all',start='2024-01-01',end=m['cutoff'],capital_per_pair=CAPITAL)
    # Use the actual declared union profile; never select assets by their return.
    profile=next((k for k,v in m['profiles'].items() if set(v)==set(m['profiles']['representative'])|set(m['profiles']['holdings'])),None)
    if profile is None:raise ValueError('完整ETF并集预设缺失')
    request['profile']=profile
    core=workflow.make_plan(snapshot,request)
    source={p.name:protocol.filehash(p) for p in [Path(__file__),Path(rules.__file__)]}
    value=dict(version=VERSION,snapshot_sha256=protocol.digest(m),core_plan=core,source=source,
        strategies=list(STRATEGIES),controls=list(CONTROLS),windows=windows(m['cutoff']),capital=CAPITAL,
        profile_constraints=dict(holding_bars=[2,30],payoff_greater_than=1,net_above_bond=True,
            minimum_closed_trades=30,account_loss_limit=None,position_sizing='only_after_independent_confirmation'),
        interpretation='2..30 trading bars is a declared operational interpretation of days-to-weeks, not a user-approved loss limit',
        training_selection='per ETF: prior three calendar years, >=30 closed trades, positive base and stress net, PF>1, majority training years positive, beats bond, 2<=median holding<=30, payoff>1; highest stress CAGR/abs(drawdown), stable id tie; otherwise cash',
        claim='historical_walk_forward_on_previously_exposed_data',independent_oos=False,execution_allowed=False,
        sources=['https://www.aqr.com/Insights/Research/Journal-Article/Time-Series-Momentum',
                 'https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf'])
    value['id']=protocol.digest(value)
    return value

def diagnostics(equity,trades):
    values=np.array([1.]+[x['value'] for x in equity]);daily=values[1:]/values[:-1]-1
    running=0;longest=0;peak=1.
    for value in values[1:]:
        if value>=peak:peak=value;running=0
        else:running+=1;longest=max(longest,running)
    returns=[t['return'] for t in trades if 'return' in t]
    losses=[-v for v in returns if v<0]
    return dict(worst_day=float(daily.min()) if len(daily) else 0.,
        worst_five_sessions=float((values[5:]/values[:-5]-1).min()) if len(values)>5 else None,
        longest_underwater_sessions=longest,currently_underwater_sessions=running,
        loss_return_p95=float(np.quantile(losses,.95)) if losses else None,
        average_trade_return=float(np.mean(returns)) if returns else None)

def pad_result(bt,result,dates,rawdates,halts):
    if result is None:result=dict(equity=[],trades=[],order_log=[],fees=0.,slippage_cost=0.,closing_cost_provision=0.,terminal_open=False)
    by={x['date']:x for x in result['equity']};first=min(by) if by else None;eq=[];prev=None
    for day in dates:
        if day in by:row=by[day]
        elif first is None or day<first:row=dict(date=day,value=1.,exposure=0.)
        elif day in halts and prev is not None:row=dict(prev,date=day,verified_halt=True)
        else:raise ValueError('未知日线缺口 '+day)
        eq.append(row);prev=row
    natural=[dict(t,asset='stock') for t in result['trades'] if not t.get('forced',False)]
    result.update(equity=eq,trades=natural,**bt.metrics(eq,natural,CAPITAL))
    result.update(gross_profits=result['gross_profit'],gross_losses=result['gross_loss'],terminal_provision=result.get('closing_cost_provision',0.))
    return result

def run_asset(args):
    snapshot,plan,code,output=args;snapshot=Path(snapshot);output=Path(output)
    cache=output/(code+'.json.gz');stamp=output/(code+'.sha256')
    if cache.exists() and stamp.exists():
        if protocol.filehash(cache)!=stamp.read_text():raise ValueError('缓存损坏 '+code)
        content=json.loads(gzip.decompress(cache.read_bytes()))
        if content['plan_id']!=plan['id']:raise ValueError('缓存任务不一致')
        return code,True,len(content['runs'])
    if freeze(snapshot)['id']!=plan['id']:raise ValueError('执行前代码或数据变化')
    m=workflow.snapshot(snapshot);bt=single.runtime(snapshot,m);old=bt.decide
    bt.decide=lambda name,bars,i,held,age,entry,extra: rules.decide(name,bars,i,held,age,entry,extra) if name in rules.RULES else old(name,bars,i,held,age,entry,extra)
    data,raw=single._raw(snapshot,m,code);acts=workflow.frozen_json(snapshot,m,m['actions'])
    master=single._raw(snapshot,m,m['bond'])[1];runs=[]
    with tempfile.TemporaryDirectory(prefix='guance-expansion-') as temp:
        d=Path(temp);(d/'data').mkdir();workflow.write(d/'data'/(code+'.json'),data);workflow.write(d/'corporate-actions.json',{code:acts[code]});bt.ROOT=d;bt._CODE=code
        bars=rules.features(bt.load(code))
        for name in STRATEGIES+CONTROLS:
            for window in plan['windows']:
                start,end=window['start'],window['end'];dates=[r['date'] for r in master if start<=r['date']<=end]
                if len(dates)<2:raise ValueError('主日历不完整')
                cell=dict(strategy=name,code=code,window={k:v for k,v in window.items() if k!='stress'},stress=window['stress'])
                if name in tuple(workflow.RULES)+('stock_hold','bond_hold','static20_80'):
                    result=workflow.compute(snapshot,plan['core_plan'],cell)['result']
                else:
                    # Both evaluation and its internally nested selection can only see the prefix.
                    prefix=[b for b in bars if b['date']<=end]
                    count=sum(i>=200 and start<=b['date'] for i,b in enumerate(prefix))
                    if 0<count<30:result=None
                    else:result=bt.simulate(prefix,name,start,end,capital=CAPITAL,stress=window['stress'])
                    result=pad_result(bt,result,dates,{r['date'] for r in raw},set(m['assets'][code].get('verified_halts',[])))
                    result['calculation_status']='insufficient_warmup' if 0<count<30 else 'computed' if count else 'cash_only_warmup'
                result.update(diagnostics(result['equity'],result['trades']))
                runs.append(dict(cell=cell,result=result))
    if freeze(snapshot)['id']!=plan['id']:raise ValueError('执行期间代码或数据变化')
    payload=dict(plan_id=plan['id'],code=code,runs=runs)
    packed=gzip.compress(json.dumps(payload,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode(),mtime=0)
    temp=cache.with_suffix('.tmp');temp.write_bytes(packed);temp.replace(cache);stamp.write_text(protocol.filehash(cache))
    return code,False,len(runs)

def pf_pass(m):return m.get('profit_factor_infinite',False) or (m.get('profit_factor') or 0)>1
def personal_checks(m,bond):
    hold=m.get('median_holding_bars')
    return dict(holding_days_to_weeks=hold is not None and 2<=hold<=30,
                average_win_exceeds_loss=(m.get('payoff') or 0)>1,
                beats_bond=m['net_return']>bond['net_return'])

def choose(training,bases,annual,bond):
    eligible=[]
    for name,m in training.items():
        hold=m.get('median_holding_bars')
        if m['trades_count']>=30 and bases[name]['net_return']>0 and m['net_return']>0 and pf_pass(m) and sum(r['net_return']>0 for r in annual[name])>len(annual[name])/2 and all(personal_checks(m,bond).values()):
            score=(m.get('cagr') or 0)/abs(m['max_drawdown']) if m['max_drawdown'] else -1e9
            eligible.append((-score,name))
    return sorted(eligible)[0][1] if eligible else None

def summarize(snapshot,plan,output):
    output=Path(output);index={};per_asset=[];m=workflow.snapshot(snapshot);e=workflow.engine(snapshot)
    for code in plan['core_plan']['codes']:
        raw=output/(code+'.json.gz')
        if protocol.filehash(raw)!=(output/(code+'.sha256')).read_text():raise ValueError('摘要读回校验失败')
        content=json.loads(gzip.decompress(raw.read_bytes()))
        if content['plan_id']!=plan['id']:raise ValueError('任务串用')
        for item in content['runs']:
            c=item['cell'];r=item['result'];r['code']=code
            index[code,c['strategy'],c['window']['id'],c['stress']]=r
    groups={k:m['profiles'][k] for k in ['representative','holdings']};summary={}
    for group,codes in groups.items():
        rows=[]
        for name in STRATEGIES+CONTROLS:
            metrics={}
            for w in [x for x in plan['windows'] if x['id'] in ('full','2024','2025','2026')]:
                runs=[index[c,name,w['id'],w['stress']] for c in codes]
                key=w['id']+'/'+str(w['stress']);metric=workflow.aggregate(e,runs,CAPITAL)
                eq=[dict(date=r['date'],value=sum(z['equity'][i]['value'] for z in runs)/len(runs)) for i,r in enumerate(runs[0]['equity'])]
                trades=[t for z in runs for t in z['trades']]
                metric.update(diagnostics(eq,trades));metrics[key]=metric
            base,stress=metrics['full/False'],metrics['full/True'];folds=[metrics[str(y)+'/True'] for y in [2024,2025,2026]]
            checks=workflow.gates(base,stress,folds)
            rows.append(dict(strategy=name,title=rules.RULES.get(name,name),new=name in rules.RULES,control=name in CONTROLS,
                metrics=metrics,checks=checks,historical_pass=all(checks.values()),execution_allowed=False))
        summary[group]=rows
    for code in plan['core_plan']['codes']:
        for name in STRATEGIES:
            base=index[code,name,'full',False];stress=index[code,name,'full',True];folds=[index[code,name,str(y),True] for y in [2024,2025,2026]]
            checks=dict(positive_base_net=base['net_return']>0,positive_stress_net=stress['net_return']>0,
                stress_profit_factor_gt1=pf_pass(stress),majority_calendar_folds_positive=sum(x['net_return']>0 for x in folds)>len(folds)/2,
                at_least_30_completed_trades=stress['trades_count']>=30)
            checks.update(personal_checks(stress,index[code,'bond_hold','full',True]))
            keys=['net_return','cagr','max_drawdown','trades_count','win_rate','payoff','profit_factor','median_holding_bars','max_consecutive_losses','worst_day','worst_five_sessions','longest_underwater_sessions','loss_return_p95']
            per_asset.append(dict(code=code,strategy=name,new=name in rules.RULES,metrics={k:stress.get(k) for k in keys},
                checks=checks,research_pass=all(checks.values()),failed=[k for k,v in checks.items() if not v],execution_allowed=False))
    selections=[];wf={}
    for code in plan['core_plan']['codes']:
        equity=[];trades=[];scale=1.
        for year in [2024,2025,2026]:
            selected=choose({s:index[code,s,f'train{year}',True] for s in STRATEGIES},
                {s:index[code,s,f'train{year}',False] for s in STRATEGIES},
                {s:[index[code,s,str(y),True] for y in range(year-3,year)] for s in STRATEGIES},
                index[code,'bond_hold',f'train{year}',True])
            selections.append(dict(code=code,year=year,selected=selected,training_end=f'{year-1}-12-31',test_start=f'{year}-01-01'))
            if selected:
                r=index[code,selected,str(year),True]
                trades.extend(dict(t,profit=t['profit']*scale,forced=False) for t in r['trades'])
                equity.extend(dict(date=q['date'],value=q['value']*scale) for q in r['equity']);scale=equity[-1]['value']
            else:
                equity.extend(dict(date=q['date'],value=scale) for q in index[code,'bond_hold',str(year),True]['equity'])
        metric=e.metrics(equity,trades,CAPITAL);metric.update(diagnostics(equity,trades));wf[code]=metric
    result=dict(plan_id=plan['id'],claim=plan['claim'],independent_oos=False,execution_allowed=False,
        baseline_count=29,new_count=len(rules.RULES),total_strategies=len(STRATEGIES),groups=summary,per_asset=per_asset,
        walk_forward=dict(selections=selections,per_asset=wf,annual_reset='each year starts fresh; prior year terminal liquidation costs provided; valuation-only exits excluded from natural-trade statistics'),
        risk_sizing=None,risk_sizing_reason='No independently confirmed, profile-qualified strategy; account loss budget remains unconfirmed.')
    workflow.write(output/'result.json',result)
    return result

def run(snapshot,output,workers=4):
    snapshot=Path(snapshot).resolve();plan=freeze(snapshot);output=Path(output).resolve()/plan['id'];output.mkdir(parents=True,exist_ok=True)
    lock=protocol.JobLock(output/'.lock');lock.acquire()
    try:
        if (output/'plan.json').exists() and workflow.read(output/'plan.json')!=plan:raise ValueError('冻结任务变化')
        workflow.write(output/'plan.json',plan)
        # Preserve all existing six gates and global exposure accounting, including training reads.
        quality=workflow.quality(snapshot,plan['core_plan']);workflow.write(output/'quality.json',quality)
        exposure=dict(plan['core_plan'],id=plan['id'],training_outcome_reads=[dict(assets=plan['core_plan']['exposure_assets'],start='2021-01-01',end='2025-12-31')])
        protocol.reserve(exposure,workflow.snapshot(snapshot))
        workflow.write(output/'status.json',dict(status='running',total=len(plan['core_plan']['codes']),completed=0))
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
            futures=[pool.submit(run_asset,(str(snapshot),plan,c,str(output))) for c in plan['core_plan']['codes']]
            for i,f in enumerate(concurrent.futures.as_completed(futures),1):
                code,cached,count=f.result();print(json.dumps(dict(completed=i,code=code,cached=cached,cells=count)),flush=True)
                workflow.write(output/'status.json',dict(status='running',total=len(futures),completed=i))
        result=summarize(snapshot,plan,output)
        workflow.write(output/'status.json',dict(status='completed',cells=len(plan['core_plan']['codes'])*len(STRATEGIES+CONTROLS)*len(plan['windows']),result_sha256=protocol.filehash(output/'result.json')))
        print(json.dumps(dict(output=str(output),strategies=len(STRATEGIES),new=len(rules.RULES),execution_allowed=False)),flush=True)
        return result
    except Exception as error:
        workflow.write(output/'status.json',dict(status='failed',error=str(error)));raise
    finally:lock.release()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--snapshot',default='datasets/research_v2');p.add_argument('--output',default='data/expansion');p.add_argument('--workers',type=int,default=4);args=p.parse_args();run(args.snapshot,args.output,args.workers)
