"""Offline, repeatable research jobs. No broker, remote code, or activation.

The first adapter reuses the reviewed stock/bond ledger byte-for-byte. All
existing snapshots are marked previously exposed; changing a directory or a
strategy does not make historical observations an unseen holdout again.
"""
import argparse
import concurrent.futures
import hashlib
import importlib.util
import json
import math
import logging
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path
from . import research_protocol as protocol

VERSION = 'research-workflow-2'
ENGINE = '924f800991b087ab5953f10e0fb3368b394ab738471a1c2bc308c6d91b3d1864'
PROTOCOL = 'cab2f4fd6484a504c01b4e073e96dfab667f86b656f65552693dfbde80eb3157'
RULES = ('dual_positive', 'ma200_daily', 'vol_target', 'relative_momentum', 'two_of_three')
CONTROLS = ('stock_hold', 'bond_hold', 'static20_80')
MODES = ('research', 'applicability', 'reproduction', 'confirmation')
_PREPARED = {}

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def write(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
    first_error=None
    for attempt in range(6):
        try:
            tmp.replace(path)
            return
        except PermissionError as exc:
            if first_error is None:
                first_error=exc
                logging.getLogger(__name__).warning('Atomic result publication sharing conflict; retrying only replace: %s',exc)
            if attempt==5:raise OSError('原子写入在有限重试后仍失败: '+str(path)) from first_error
            time.sleep(.01*(attempt+1))

def child(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('快照文件不能超出快照目录')
    return path

def snapshot(root):
    root = Path(root).resolve(); m = read(root / 'manifest.json')
    if m.get('bond')!='511010':raise ValueError('固定股债执行器的债券腿必须为511010，不能替换封存规则')
    for name, expected in m['files'].items():
        if sha(child(root, name)) != expected:
            raise ValueError('数据或源码哈希变化: ' + name)
    if m['files'].get('runtime/engine.py') != ENGINE or m['files'].get('runtime/protocol.json') != PROTOCOL:
        raise ValueError('未注册的固定执行器，不能从任务配置导入任意代码')
    required = {m['actions'], *(a['file'] for a in m['assets'].values())}
    if not required <= set(m['files']):
        raise ValueError('快照引用了未冻结的数据文件')
    return m

def registry():
    from . import research_single_adapter as single
    return single, tuple(RULES)+tuple(single.SINGLE_RULES), tuple(CONTROLS)+tuple(single.SINGLE_CONTROLS)

def make_plan(root, request, store=None):
    if not isinstance(request,dict) or not {'mode','profile','start','end'}<=set(request):raise ValueError('研究请求缺少用途、样本池或日期')
    m = snapshot(root)
    single,rules,all_controls=registry()
    if request.get('mode') not in MODES:
        raise ValueError('未知研究模式')
    if set(request) - {'mode', 'profile', 'strategies', 'start', 'end', 'capital_per_pair', 'selection_id'}:
        raise ValueError('未知配置字段；费用、规则参数不能临时覆盖')
    codes = m['profiles'].get(request['profile'])
    if not codes or len(codes) != len(set(codes)):
        raise ValueError('样本池不存在或含重复标的')
    if m['bond'] in codes:raise ValueError('债券基准不能再与自身配对作为股票腿')
    selection=None
    if request['mode']=='confirmation':
        if not store or 'strategies' in request:raise ValueError('新样本确认只能引用程序封存ID，不能传候选列表')
        selection=protocol.selected(store,request.get('selection_id'))
        strategies=[selection['candidate']]
    else:
        if 'selection_id' in request:raise ValueError('只有确认任务可引用封存')
        strategies=list(rules) if request.get('strategies')=='all' else request.get('strategies')
    if not strategies or not isinstance(strategies,list) or len(set(strategies)) != len(strategies) or not set(strategies) <= set(rules):
        raise ValueError('策略必须来自固定注册表且不重复')
    start, end = protocol.interval(request['start'],request['end'])
    if start >= end or end.isoformat() > min(m['cutoff'],m.get('closed_through',m['cutoff'])):
        raise ValueError('无效区间或请求超出数据截止日')
    capital = request.get('capital_per_pair', 100000)
    if type(capital) not in (int, float) or not math.isfinite(capital) or capital <= 0:
        raise ValueError('每组资金须为有限正数')
    for code in [*codes, m['bond']]:
        asset = m['assets'][code]
        if asset['type'] != 'ETF':
            raise ValueError('当前执行器不支持个股规则')
        if not asset.get('exposure'):
            raise ValueError('必须明确既有样本使用状态，不默认视为未看过')
    needs_single=any(s in single.SINGLE_RULES for s in strategies)
    controls=list(all_controls if needs_single else CONTROLS)
    if needs_single:single.validate_runtime(Path(root),m)
    identity=dict(workflow=sha(__file__),protocol=sha(protocol.__file__),single_adapter=sha(single.__file__),
                  allocation_engine=ENGINE,allocation_protocol=PROTOCOL,bond=m['bond'],python_version=sys.version,
                  data_kind='synthetic' if m.get('synthetic') else 'market',
                  dependencies=single.dependency_versions(),
                  single_runtime={n:h for n,h in m['files'].items() if n.startswith('runtime/single/')})
    if selection:
        if selection['codes']!=codes or selection['capital_per_pair']!=capital or selection['execution_identity']!=identity:
            raise ValueError('确认的标的、资金、规则或执行版本与封存不一致')
        if start.isoformat()<=selection['source_end']:raise ValueError('确认必须是探索结束之后的独立时间区间')
    windows = [{'id': 'full', 'start': start.isoformat(), 'end': end.isoformat()}]
    windows += [{'id': str(y), 'start': max(start, date(y, 1, 1)).isoformat(),
                 'end': min(end, date(y, 12, 31)).isoformat()} for y in range(start.year, end.year + 1)]
    cells = [dict(strategy=s, code=c, window=w, stress=t)
             for s in [*strategies, *controls] for c in codes for w in windows
             for t in ([False, True] if w['id'] == 'full' else [True])]
    training_reads=[]
    if 'wf_select' in strategies:
        if start.year<4:raise ValueError('历史选择规则需要三个完整先行年份')
        training_reads=[dict(kind='nested_training_outcomes',assets=list(codes),
                             start=f'{y-3:04d}-01-01',end=f'{y-1:04d}-12-31') for y in range(start.year,end.year+1)]
    plan = dict(version=VERSION, adapter='registered_etf_engines', request=request,strategies=strategies,
                workflow_sha256=sha(__file__), python_version=sys.version,
                execution_identity=identity,selection_id=selection['id'] if selection else None,
                snapshot_sha256=digest(m), engine_sha256=ENGINE, codes=codes,
                windows=windows, cells=cells, capital_per_pair=capital,
                observed_exposure={c:m['assets'][c]['exposure'] for c in codes},
                claim='synthetic_software_test' if m.get('synthetic') else ('new_time_confirmation' if selection else 'historical_research_only'), supports_confirmation=True,
                supports_execution=False, benchmark_ids=controls,exposure_assets=sorted(set(codes+[m['bond']])),
                training_outcome_reads=training_reads)
    plan['id'] = digest(plan)
    return plan

def engine(root):
    path = Path(root) / 'runtime/engine.py'
    source=path.read_bytes()
    if hashlib.sha256(source).hexdigest() != ENGINE: raise ValueError('执行器发生变化')
    protocol_path=path.with_name('protocol.json');protocol_bytes=protocol_path.read_bytes()
    if hashlib.sha256(protocol_bytes).hexdigest()!=PROTOCOL:raise ValueError('执行协议发生变化')
    spec = importlib.util.spec_from_file_location('_guance_audited_allocation', path)
    module = importlib.util.module_from_spec(spec)
    exec(compile(source,str(path),'exec'),module.__dict__)
    if module.P!=json.loads(protocol_bytes):raise ValueError('执行期间协议变化')
    return module

def frozen_json(root, manifest, name):
    content=child(Path(root),name).read_bytes()
    if hashlib.sha256(content).hexdigest()!=manifest['files'].get(name):
        raise ValueError('执行期间快照文件变化: '+name)
    return json.loads(content)

def quality(root,plan):
    """Data only. Does not call strategy functions or mark information consumed."""
    root=Path(root);m=snapshot(root)
    if digest(m)!=plan['snapshot_sha256']:raise ValueError('数据快照与计划不一致')
    master=frozen_json(root,m,m['assets'][m['bond']]['file'])['series']['raw']
    master_dates={r['date'] for r in master};end=plan['request']['end'];rows=[]
    if master[-1]['date']<end:raise ValueError('确认/研究区间真实日线尚未齐全，不补未来数据')
    for window in plan['windows']:
        if sum(window['start']<=d<=window['end'] for d in master_dates)<2:raise ValueError('窗口内主交易日不足两天: '+window['id'])
    for code in plan['exposure_assets']:
        document=frozen_json(root,m,m['assets'][code]['file'])
        if document.get('code')!=code:raise ValueError('原始行情文件代码错配: '+code)
        bars=document['series']['raw']
        dates=[b['date'] for b in bars]
        if not bars or dates!=sorted(set(dates)):raise ValueError('数据为空、乱序或重复: '+code)
        for d in dates:protocol.interval(d,d)
        if any(b.get('price_basis')!='day' for b in bars):raise ValueError('只接受显式day未复权价格: '+code)
        if any(not math.isfinite(b[k]) or b[k]<=0 for b in bars for k in ('open','close','high','low')):
            raise ValueError('非有限或非正价格: '+code)
        if any(b['high']<max(b['open'],b['close']) or b['low']>min(b['open'],b['close']) or not math.isfinite(b['volume']) or b['volume']<0 for b in bars):
            raise ValueError('无效OHLC/成交量: '+code)
        gaps={d for d in master_dates if dates[0]<=d<=end}-set(dates)
        unknown=gaps-set(m['assets'][code].get('verified_halts',[]))
        if unknown:raise ValueError('未核实的缺失日线: '+code+' '+','.join(sorted(unknown)))
        if any(d not in master_dates for d in dates if master[0]['date']<=d<=end):raise ValueError('主日历不包含标的交易日: '+code)
        rows.append(dict(code=code,rows=len(bars),first=dates[0],last=dates[-1],known_halts=sorted(gaps)))
    actions=frozen_json(root,m,m['actions'])
    for code in plan['exposure_assets']:
        a=actions[code]
        for split in a.get('splits',[]):
            date.fromisoformat(split['date'])
            if not math.isfinite(split['ratio']) or split['ratio']<=0 or split.get('rounding','floor') not in ('floor','ceil'):raise ValueError('无效份额行动')
        for div in a.get('dividends',[]):
            if date.fromisoformat(div['pay'])<date.fromisoformat(div['ex']) or not math.isfinite(div['cash_per_share']) or div['cash_per_share']<0:raise ValueError('无效分红行动')
    single,_,_=registry()
    if any(s in tuple(single.SINGLE_RULES)+tuple(single.SINGLE_CONTROLS) for s in plan['strategies']+plan['benchmark_ids']):
        for code in plan['codes']:
            bars=frozen_json(root,m,m['assets'][code]['file'])['series']['raw']
            single.validate_actions(bars,actions[code],code)
            for window in plan['windows']:
                count=sum(i>=200 and window['start']<=b['date']<=window['end'] for i,b in enumerate(bars))
                if 0<count<30:raise ValueError('固定单标的账本至少需要30根可计算日线: '+code+' '+window['id'])
    return dict(status='passed',plan_id=plan['id'],strategy_evaluations=0,assets=rows)

def compute(root, plan, cell):
    """A cell includes one full ledger; the parent persists/cache-checks it."""
    root = Path(root); m = read(root/'manifest.json')
    if digest(m)!=plan['snapshot_sha256']:raise ValueError('执行期间快照清单变化')
    single,_,_=registry()
    if cell['strategy'] in tuple(single.SINGLE_RULES)+tuple(single.SINGLE_CONTROLS):
        return single.compute(root,plan,cell)
    e = engine(root)
    actions = frozen_json(root,m,m['actions'])
    def load(code):
        key=(str(root),plan['snapshot_sha256'],code)
        if key in _PREPARED:return _PREPARED[key]
        rows = frozen_json(root,m,m['assets'][code]['file'])
        raw = rows['series']['raw']
        if not raw or any(a['date'] >= b['date'] for a,b in zip(raw,raw[1:])):
            raise ValueError('日线为空、重复或乱序: '+code)
        if any(not math.isfinite(r[k]) or r[k]<=0 for r in raw for k in ('open','high','low','close')):
            raise ValueError('无效原始价格: '+code)
        if any(r['high']<max(r['open'],r['close']) or r['low']>min(r['open'],r['close'])
               or not math.isfinite(r['volume']) or r['volume']<0 for r in raw):
            raise ValueError('无效OHLC或成交量: '+code)
        _PREPARED[key]=e.prepare(raw, actions[code])
        return _PREPARED[key]
    stock, bond = load(cell['code']), load(m['bond'])
    observed={r['date'] for r in stock}
    gaps={r['date'] for r in bond if stock[0]['date']<=r['date']<=min(m['cutoff'],cell['window']['end'])} - observed
    if gaps-set(m['assets'][cell['code']].get('verified_halts',[])):
        raise ValueError('未核实的缺失日线，不能当停牌: '+cell['code'])
    pairs = e.paired([r for r in stock if r['date'] >= bond[0]['date']], bond)
    start,end = cell['window']['start'],cell['window']['end']
    dates = [r['date'] for r in bond if start <= r['date'] <= end]
    if len(dates) < 2: raise ValueError('区间内主交易日不足')
    result = e.simulate(pairs, cell['strategy'], start, end,
                        capital=plan['capital_per_pair'], stress=cell['stress'])
    if result is None:
        result = dict(equity=[], trades=[], order_log=[], signal_log=[], fees=0.,
                      slippage_cost=0., terminal_provision=0., terminal_open_episodes=0)
    by_date = {r['date']:r for r in result['equity']}
    first = min(by_date) if by_date else None
    # Before inception/warmup keep the sleeve in cash; never drop its denominator.
    if any(d not in by_date and first and d >= first for d in dates):
        raise ValueError('计算中途缺交易日，不能当成停牌或删除样本')
    result['equity'] = [by_date.get(d, dict(date=d,value=1.,raw_value=1.,stock_weight=0.,bond_weight=0.)) for d in dates]
    result.update(e.metrics(result['equity'],result['trades'],plan['capital_per_pair']))
    result['cash_prefix_days'] = sum(d not in by_date for d in dates)
    result['code'] = cell['code']
    return dict(plan_id=plan['id'], cell=cell, result=result)

def aggregate(e, runs, capital):
    dates = [r['date'] for r in runs[0]['equity']]
    if any([r['date'] for r in x['equity']] != dates for x in runs):
        raise ValueError('组间日历不一致')
    eq = [dict(date=d,value=sum(x['equity'][i]['value'] for x in runs)/len(runs)) for i,d in enumerate(dates)]
    trades = sorted([dict(t,code=x['code']) for x in runs for t in x['trades']], key=lambda t:(t['exit'],t['code'],t['asset']))
    out = e.metrics(eq,trades,capital*len(runs))
    out.update(positive_instruments=sum(x['net_return']>0 for x in runs), instruments=len(runs),
               max_single_instrument_loss_streak=max(x['max_consecutive_losses'] for x in runs),
               fees=sum(x['fees'] for x in runs), slippage_cost=sum(x['slippage_cost'] for x in runs),
               terminal_provision=sum(x['terminal_provision'] for x in runs))
    return out

def gates(base, stress, folds):
    return dict(positive_base_net=base['net_return']>0,
                positive_stress_net=stress['net_return']>0,
                stress_profit_factor_gt1=stress['profit_factor_infinite'] or (stress['profit_factor'] or 0)>1,
                majority_pairs_positive=stress['positive_instruments']>stress['instruments']/2,
                majority_calendar_folds_positive=sum(x['net_return']>0 for x in folds)>len(folds)/2,
                at_least_30_completed_trades=stress['trades_count']>=30)

def run(root, plan, store, workers=2, ledger=None):
    root=Path(root).resolve(); store=Path(store).resolve(); store.mkdir(parents=True,exist_ok=True)
    check=make_plan(root,plan['request'],store)
    if check != plan: raise ValueError('计划、快照或配置变化；请生成新计划，不能覆盖旧任务')
    job=store/'jobs'/plan['id'];job.mkdir(parents=True,exist_ok=True)
    lock=protocol.JobLock(job/'.run.lock');lock.acquire()
    try:
        write(job/'plan.json',plan)
        write(job/'source.json',dict(snapshot_root=str(root),snapshot_sha256=plan['snapshot_sha256']))
        write(job/'quality.json',quality(root,plan))
        protocol.reserve(plan,read(root/'manifest.json'),ledger)
        results=[];todo=[];reused=0
        for cell in plan['cells']:
            key=digest(cell); path=job/'cells'/(key+'.json')
            if path.exists():
                saved=read(path)
                if (saved['sha256'] != digest(saved['payload']) or saved['payload']['cell']!=cell
                        or saved['payload'].get('plan_id')!=plan['id']):
                    raise ValueError('缓存内容不一致: '+key)
                results.append(saved['payload']); reused+=1
            else:todo.append(cell)
        write(job/'status.json',dict(status='running',total=len(plan['cells']),cached=reused,completed=reused))
        protocol.started(plan,ledger)
        with concurrent.futures.ProcessPoolExecutor(max_workers=max(1,min(int(workers),4))) as pool:
            futures={pool.submit(compute,str(root),plan,cell):cell for cell in todo}
            for f in concurrent.futures.as_completed(futures):
                item=f.result(); key=digest(item['cell'])
                write(job/'cells'/(key+'.json'),dict(payload=item,sha256=digest(item)))
                results.append(item)
                write(job/'status.json',dict(status='running',total=len(plan['cells']),cached=reused,completed=len(results)))
        if make_plan(root,plan['request'],store)!=plan:raise ValueError('发布前快照或执行身份变化')
        e=engine(root); reports=[]
        for strategy in [*plan['strategies'],*plan['benchmark_ids']]:
            metrics={}
            for w in plan['windows']:
                for stress in ([False,True] if w['id']=='full' else [True]):
                    runs=sorted([x['result'] for x in results if x['cell']['strategy']==strategy and x['cell']['window']==w and x['cell']['stress']==stress],key=lambda x:x['code'])
                    if len(runs)!=len(plan['codes']):raise ValueError('缺少标的，不能缩小分母')
                    metrics[w['id']+'/'+str(stress)] = aggregate(e,runs,plan['capital_per_pair'])
            checks=gates(metrics['full/False'],metrics['full/True'],[metrics[w['id']+'/True'] for w in plan['windows'] if w['id']!='full'])
            reports.append(dict(strategy=strategy,metrics=metrics,checks=checks,
                                historical_gates_passed=all(checks.values()),is_control=strategy in plan['benchmark_ids']))
        for row in reports:
            stress=row['metrics']['full/True']
            row['net_minus_bond']=stress['net_return']-next(x for x in reports if x['strategy']=='bond_hold')['metrics']['full/True']['net_return']
        report=dict(version=VERSION,plan_id=plan['id'],mode=plan['request']['mode'],
                    claim=plan['claim'],execution_allowed=False,confirmation_performed=plan['request']['mode']=='confirmation',
                    reports=reports,per_asset=[dict(cell=x['cell'],metrics={k:v for k,v in x['result'].items() if k not in ('equity','trades','order_log','signal_log','open_episodes')}) for x in sorted(results,key=lambda x:digest(x['cell'])) if x['cell']['window']['id']=='full'])
        write(job/'result.json',report)
        selection=protocol.seal(plan,report,job/'result.json',store)
        if selection:write(job/'selection.json',selection)
        confirmation_status=None
        if plan['request']['mode']=='confirmation':
            candidate=next(x for x in reports if not x['is_control'])
            confirmation_status='confirmed_pass' if candidate['historical_gates_passed'] else 'confirmed_fail'
            protocol.finish(plan,confirmation_status,ledger)
        summary=dict(plan_id=plan['id'],claim=plan['claim'],execution_allowed=False,
                     rows=[dict(strategy=x['strategy'],control=x['is_control'],
                                net_return=x['metrics']['full/True']['net_return'],
                                max_drawdown=x['metrics']['full/True']['max_drawdown'],
                                win_rate=x['metrics']['full/True']['win_rate'],
                                trades_count=x['metrics']['full/True']['trades_count'],
                                payoff=x['metrics']['full/True']['payoff'],
                                longest_single_pair_loss_streak=x['metrics']['full/True']['max_single_instrument_loss_streak'],
                                historical_gates_passed=x['historical_gates_passed'],
                                net_minus_bond=x['net_minus_bond']) for x in reports])
        write(job/'summary.json',summary)
        write(job/'status.json',dict(status=confirmation_status or 'completed',total=len(results),cached=reused,computed=len(todo),result_sha256=sha(job/'result.json'),selection_id=selection['id'] if selection else plan['selection_id']))
        return dict(job=str(job),plan_id=plan['id'],cached=reused,computed=len(todo),
                    summary=str(job/'summary.json'),result=str(job/'result.json'),
                    selection_id=selection['id'] if selection else plan['selection_id'],confirmation_status=confirmation_status)
    except Exception as exc:
        protocol.finish(plan,'interrupted',ledger)
        write(job/'status.json',dict(status='failed',error=str(exc),sample_exposure_retained=True))
        raise
    finally:
        lock.release()

def main():
    parser=argparse.ArgumentParser(description='固定ETF研究流程；只读离线行情，不下单')
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('plan');p.add_argument('--snapshot',required=True);p.add_argument('--request',required=True);p.add_argument('--out',required=True);p.add_argument('--store',default='runs')
    p=sub.add_parser('run');p.add_argument('--snapshot',required=True);p.add_argument('--plan',required=True);p.add_argument('--store',required=True);p.add_argument('--workers',type=int,default=2)
    p=sub.add_parser('submit');p.add_argument('--snapshot',required=True);p.add_argument('--request',required=True);p.add_argument('--store',required=True);p.add_argument('--workers',type=int,default=2)
    args=parser.parse_args()
    if args.command=='plan':
        plan=make_plan(args.snapshot,read(args.request),args.store);write(args.out,plan)
        print(json.dumps(dict(plan_id=plan['id'],codes=plan['codes'],cells=len(plan['cells']),claim=plan['claim']),ensure_ascii=False))
    else:
        plan=make_plan(args.snapshot,read(args.request),args.store) if args.command=='submit' else read(args.plan)
        print(json.dumps(run(args.snapshot,plan,args.store,args.workers),ensure_ascii=False))

if __name__=='__main__':main()
