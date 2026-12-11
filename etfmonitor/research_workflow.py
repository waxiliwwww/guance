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
import sqlite3
import sys
from datetime import date
from pathlib import Path

VERSION = 'research-workflow-1'
ENGINE = '924f800991b087ab5953f10e0fb3368b394ab738471a1c2bc308c6d91b3d1864'
PROTOCOL = 'cab2f4fd6484a504c01b4e073e96dfab667f86b656f65552693dfbde80eb3157'
RULES = ('dual_positive', 'ma200_daily', 'vol_target', 'relative_momentum', 'two_of_three')
CONTROLS = ('stock_hold', 'bond_hold', 'static20_80')
MODES = ('research', 'applicability', 'reproduction')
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
    tmp.replace(path)

def child(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('快照文件不能超出快照目录')
    return path

def snapshot(root):
    root = Path(root).resolve(); m = read(root / 'manifest.json')
    for name, expected in m['files'].items():
        if sha(child(root, name)) != expected:
            raise ValueError('数据或源码哈希变化: ' + name)
    if m['files'].get('runtime/engine.py') != ENGINE or m['files'].get('runtime/protocol.json') != PROTOCOL:
        raise ValueError('未注册的固定执行器，不能从任务配置导入任意代码')
    required = {m['actions'], *(a['file'] for a in m['assets'].values())}
    if not required <= set(m['files']):
        raise ValueError('快照引用了未冻结的数据文件')
    return m

def make_plan(root, request):
    m = snapshot(root)
    if request.get('mode') == 'confirmation':
        raise ValueError('当前适配器只开放研究/适用性/复现；新样本确认需独立封存选优结果与新时间留出，不能把旧B重新启封')
    if request.get('mode') not in MODES:
        raise ValueError('未知研究模式')
    if set(request) - {'mode', 'profile', 'strategies', 'start', 'end', 'capital_per_pair'}:
        raise ValueError('未知配置字段；费用、规则参数不能临时覆盖')
    codes = m['profiles'].get(request['profile'])
    if not codes or len(codes) != len(set(codes)):
        raise ValueError('样本池不存在或含重复标的')
    strategies = request['strategies']
    if not strategies or len(set(strategies)) != len(strategies) or not set(strategies) <= set(RULES):
        raise ValueError('策略必须来自固定注册表且不重复')
    start, end = date.fromisoformat(request['start']), date.fromisoformat(request['end'])
    if start >= end or end.isoformat() > m['cutoff']:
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
    windows = [{'id': 'full', 'start': start.isoformat(), 'end': end.isoformat()}]
    windows += [{'id': str(y), 'start': max(start, date(y, 1, 1)).isoformat(),
                 'end': min(end, date(y, 12, 31)).isoformat()} for y in range(start.year, end.year + 1)]
    cells = [dict(strategy=s, code=c, window=w, stress=t)
             for s in [*strategies, *CONTROLS] for c in codes for w in windows
             for t in ([False, True] if w['id'] == 'full' else [True])]
    plan = dict(version=VERSION, adapter='stock_bond_v1', request=request,
                workflow_sha256=sha(__file__), python_version=sys.version,
                snapshot_sha256=digest(m), engine_sha256=ENGINE, codes=codes,
                windows=windows, cells=cells, capital_per_pair=capital,
                observed_exposure={c:m['assets'][c]['exposure'] for c in codes},
                claim='historical_research_only', supports_confirmation=False,
                supports_execution=False, benchmark_ids=list(CONTROLS))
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

def compute(root, plan, cell):
    """A cell includes one full ledger; the parent persists/cache-checks it."""
    root = Path(root); m = read(root/'manifest.json')
    if digest(m)!=plan['snapshot_sha256']:raise ValueError('执行期间快照清单变化')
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

def run(root, plan, store, workers=2):
    root=Path(root).resolve(); store=Path(store).resolve(); store.mkdir(parents=True,exist_ok=True)
    check=make_plan(root,plan['request'])
    if check != plan: raise ValueError('计划、快照或配置变化；请生成新计划，不能覆盖旧任务')
    job=store/'jobs'/plan['id'];job.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(store/'sample_usage.sqlite',timeout=30)
    db.execute('CREATE TABLE IF NOT EXISTS uses (job TEXT, code TEXT, start TEXT, end TEXT, status TEXT, PRIMARY KEY(job,code))')
    db.execute('CREATE TABLE IF NOT EXISTS locks (job TEXT PRIMARY KEY)')
    manifest=read(root/'manifest.json')
    with db:
        for code,a in manifest['assets'].items():
            exposure=a.get('exposure',{})
            if exposure.get('through'):
                db.execute('INSERT OR IGNORE INTO uses VALUES (?,?,?,?,?)',
                           ('historical:'+digest(exposure),code,exposure.get('start','1900-01-01'),exposure['through'],'previously_exposed'))
    try:
        with db: db.execute('INSERT INTO locks VALUES (?)',(plan['id'],))
    except sqlite3.IntegrityError:
        db.close(); raise ValueError('同一任务已有运行者；中断遗留锁需先核实原进程再解除') from None
    try:
        write(job/'plan.json',plan)
        with db:
            for code in plan['codes']:
                db.execute('INSERT OR REPLACE INTO uses VALUES (?,?,?,?,?)',
                           (plan['id'],code,plan['request']['start'],plan['request']['end'],'started'))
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
        with concurrent.futures.ProcessPoolExecutor(max_workers=max(1,min(int(workers),4))) as pool:
            futures={pool.submit(compute,str(root),plan,cell):cell for cell in todo}
            for f in concurrent.futures.as_completed(futures):
                item=f.result(); key=digest(item['cell'])
                write(job/'cells'/(key+'.json'),dict(payload=item,sha256=digest(item)))
                results.append(item)
                write(job/'status.json',dict(status='running',total=len(plan['cells']),cached=reused,completed=len(results)))
        if make_plan(root,plan['request'])!=plan:raise ValueError('发布前快照或执行身份变化')
        e=engine(root); reports=[]
        for strategy in [*plan['request']['strategies'],*CONTROLS]:
            metrics={}
            for w in plan['windows']:
                for stress in ([False,True] if w['id']=='full' else [True]):
                    runs=sorted([x['result'] for x in results if x['cell']['strategy']==strategy and x['cell']['window']==w and x['cell']['stress']==stress],key=lambda x:x['code'])
                    if len(runs)!=len(plan['codes']):raise ValueError('缺少标的，不能缩小分母')
                    metrics[w['id']+'/'+str(stress)] = aggregate(e,runs,plan['capital_per_pair'])
            checks=gates(metrics['full/False'],metrics['full/True'],[metrics[w['id']+'/True'] for w in plan['windows'] if w['id']!='full'])
            reports.append(dict(strategy=strategy,metrics=metrics,checks=checks,
                                historical_gates_passed=all(checks.values()),is_control=strategy in CONTROLS))
        for row in reports:
            stress=row['metrics']['full/True']
            row['net_minus_bond']=stress['net_return']-next(x for x in reports if x['strategy']=='bond_hold')['metrics']['full/True']['net_return']
        report=dict(version=VERSION,plan_id=plan['id'],mode=plan['request']['mode'],
                    claim=plan['claim'],execution_allowed=False,confirmation_performed=False,
                    reports=reports,per_asset=[dict(cell=x['cell'],metrics={k:v for k,v in x['result'].items() if k not in ('equity','trades','order_log','signal_log','open_episodes')}) for x in sorted(results,key=lambda x:digest(x['cell'])) if x['cell']['window']['id']=='full'])
        write(job/'result.json',report)
        summary=dict(plan_id=plan['id'],claim=plan['claim'],execution_allowed=False,
                     rows=[dict(strategy=x['strategy'],control=x['is_control'],
                                net_return=x['metrics']['full/True']['net_return'],
                                max_drawdown=x['metrics']['full/True']['max_drawdown'],
                                win_rate=x['metrics']['full/True']['win_rate'],
                                payoff=x['metrics']['full/True']['payoff'],
                                longest_single_pair_loss_streak=x['metrics']['full/True']['max_single_instrument_loss_streak'],
                                historical_gates_passed=x['historical_gates_passed'],
                                net_minus_bond=x['net_minus_bond']) for x in reports])
        write(job/'summary.json',summary)
        with db:db.execute('UPDATE uses SET status=? WHERE job=?',('completed',plan['id']))
        write(job/'status.json',dict(status='completed',total=len(results),cached=reused,computed=len(todo),result_sha256=sha(job/'result.json')))
        return dict(job=str(job),plan_id=plan['id'],cached=reused,computed=len(todo),
                    summary=str(job/'summary.json'),result=str(job/'result.json'))
    except Exception as exc:
        write(job/'status.json',dict(status='failed',error=str(exc),sample_exposure_retained=True))
        raise
    finally:
        with db:db.execute('DELETE FROM locks WHERE job=?',(plan['id'],))
        db.close()

def main():
    parser=argparse.ArgumentParser(description='固定ETF研究流程；只读离线行情，不下单')
    sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('plan');p.add_argument('--snapshot',required=True);p.add_argument('--request',required=True);p.add_argument('--out',required=True)
    p=sub.add_parser('run');p.add_argument('--snapshot',required=True);p.add_argument('--plan',required=True);p.add_argument('--store',required=True);p.add_argument('--workers',type=int,default=2)
    p=sub.add_parser('submit');p.add_argument('--snapshot',required=True);p.add_argument('--request',required=True);p.add_argument('--store',required=True);p.add_argument('--workers',type=int,default=2)
    args=parser.parse_args()
    if args.command=='plan':
        plan=make_plan(args.snapshot,read(args.request));write(args.out,plan)
        print(json.dumps(dict(plan_id=plan['id'],codes=plan['codes'],cells=len(plan['cells']),claim=plan['claim']),ensure_ascii=False))
    else:
        plan=make_plan(args.snapshot,read(args.request)) if args.command=='submit' else read(args.plan)
        print(json.dumps(run(args.snapshot,plan,args.store,args.workers),ensure_ascii=False))

if __name__=='__main__':main()
