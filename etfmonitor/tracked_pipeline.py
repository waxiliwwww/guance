"""Automatic admission, immutable prospective plan and independent release receipts."""
import json
from contextlib import closing
from datetime import date,timedelta
from pathlib import Path
from . import tracked_research as tr,research_protocol as p,market

WAIT='前向核验中'
REVIEW='待实盘审核'
PASSED='待核准风险额度'
GATES={'positive_base_net','positive_stress_net','stress_profit_factor_gt1',
       'majority_calendar_folds_positive','at_least_30_completed_trades',
       'holding_days_to_weeks','average_win_exceeds_loss','beats_bond'}
LABELS={'positive_base_net':'扣费后亏损或持平','positive_stress_net':'高成本下没赚钱',
        'stress_profit_factor_gt1':'总盈利未覆盖总亏损','majority_calendar_folds_positive':'盈利年份未过半',
        'at_least_30_completed_trades':'不足30笔','holding_days_to_weeks':'持仓周期不符',
        'average_win_exceeds_loss':'平均盈利不及亏损','beats_bond':'没跑赢债券','beats_hold':'没跑赢持有'}


def records(store):
    with store.connect() as db:
        return [json.loads(r[0]) for r in db.execute(
            'SELECT value FROM settings WHERE key LIKE ? ORDER BY rowid DESC',(tr.KEY+'%',))]


def summary(row):
    state=row['status']
    result=dict(code=row['code'],name=row['name'],status=state,reason=state)
    if state=='历史不足':
        result['reason']=f"日线 {row['days']}/{row['required']} 根"
    if row.get('through'):result['through']=row['through']
    if row.get('failed'):
        result.update({k:row[k] for k in ('net_return','max_drawdown','trades_count')})
        result['reason']='、'.join(LABELS.get(k,k) for k in row['failed'])
    block=row.get('prospective') or row.get('validation') or row.get('training')
    if not block:return result
    stats=block['strategies']
    name=row.get('candidate') or max(stats,key=lambda n:stats[n]['net_return'])
    metric=stats[name]
    bad=[LABELS[k] for k,v in metric['checks'].items() if not v and k in LABELS]
    result.update(strategy=name,stage='前向验证' if row.get('prospective') else '历史留出' if row.get('validation') else '初筛最高收益',
                  start=block['start'],end=block['end'],hold=block['hold'],hold_dd=block['hold_dd'],
                  bond=block['bond'],reason='、'.join(bad[:2]) or state,
                  **{k:metric[k] for k in ('net_return','max_drawdown','trades_count')})
    return result


def sources():
    return dict(tr.source_hashes(),tracked_pipeline=p.filehash(__file__))


def require_pass(metric):
    checks=metric['checks']
    if not GATES.issubset(checks) or not all(checks[k] is True for k in GATES) or metric['trades_count']<30:
        raise ValueError('原验证门槛未全部通过')


def register(store,row,today,ledger=None):
    code=row['code']
    base=store.directory/'tracked-research'/code
    train=base/'research'
    test=base/'confirmation'
    a,b=[p.load(d/'plan.json') for d in (train,test)]
    for plan in (a,b):
        if (plan['code']!=code or plan['source']!=tr.source_hashes()
                or p.digest({k:v for k,v in plan.items() if k!='id'})!=plan['id']):
            raise ValueError('历史执行器或计划不匹配')
    before=tr.checked_stage(train,a)
    after=tr.checked_stage(test,b)
    name=tr.select(before['strategies'])
    require_pass(before['strategies'][name])
    require_pass(after['strategies'][name])
    span=[after['start'],after['end']]
    identity=p.digest(dict(train=p.load(train/'receipt.json'),name=name,span=span))
    if (a['data_hash']!=b['data_hash'] or before['end']>=after['start'] or after['end']>=today
            or b['rules']!=[name] or after['selected']!=name or b['selection_id']!=identity
            or not after['strategies'][name]['checks']['beats_hold']):
        raise ValueError('候选与独立确认记录不符')
    with closing(p.connection(ledger)) as db:
        if not db.execute("SELECT 1 FROM confirmation WHERE attempt=? AND selection=? AND status='confirmed_pass'",
                          (b['id'],identity)).fetchone():raise ValueError('缺少确认回执')
    # A historical screen conditions on later prices. Require untouched subsequent data.
    first=date.fromisoformat(today)+timedelta(days=1)
    last=first+timedelta(days=395)
    plan=dict(source=sources(),code=code,strategy=name,history=b['data_hash'],selection_id=p.digest([identity,'prospective']),
              request=dict(mode='confirmation',start=first.isoformat(),end=last.isoformat()),exposure_assets=[code],
              minimum_completed_trades=30,execution_allowed=False)
    plan['id']=p.digest(plan)
    p.reserve(plan,{'assets':{}},ledger)
    p.save(base/'forward.json',plan)
    row.update(status=WAIT,plan=plan['id'],through=last.isoformat())
    store.set_setting(tr.KEY+code,row)


def checked_plan(base,row):
    plan=p.load(base/'forward.json')
    if (plan['id']!=row['plan'] or plan['code']!=row['code'] or plan['source']!=sources()
            or p.digest({k:v for k,v in plan.items() if k!='id'})!=plan['id']):
        raise ValueError('前向计划或执行器已变化')
    return plan


def aligned(base,code,calendar,end):
    # Never splice revised prefixes. New actions need explicit review before release.
    frozen=p.load(base/'input.json')
    data=tr.fetch(code,end)
    tr.validate(code,data,calendar,end)
    old=frozen['data']
    if (p.digest(old)!=frozen['digest'] or data['raw'][:len(old['raw'])]!=old['raw']
            or any(data['actions'][k]!=old['actions'][k] for k in ('splits','dividends'))):
        raise ValueError('历史或分红折算变化，须重新核对')
    return data


def advance(store,row,snapshot,m,calendar,ledger=None):
    code=row['code']
    base=store.directory/'tracked-research'/code
    plan=checked_plan(base,row)
    end=plan['request']['end']
    if m['cutoff']<end:return
    folder=base/'prospective'
    name=plan['strategy']
    if not (folder/'status.json').exists():
        if (folder/'started').exists():raise ValueError('前向回执未完成，禁止重复打开')
        data=aligned(base,code,calendar,end)
        if p.load(base/'input.json')['digest']!=plan['history']:raise ValueError('历史数据指纹不一致')
        folder.mkdir(exist_ok=True)
        (folder/'started').touch(exist_ok=False)
        p.started(plan,ledger)
        try:
            stats,runs=tr.run_window(snapshot,m,code,data,calendar,(plan['request']['start'],end),[name])
            metric=stats['strategies'][name]
            passed=stats['selected']==name and metric['checks']['beats_hold']
            asset=dict(code=code,strategy=name,statistical_pass=passed,checks=metric['checks'],metrics={'full/True':metric})
            result=dict(plan_id=plan['id'],claim='prospective_time_test',per_asset=[asset],execution_allowed=False,
                        stats=stats,snapshot=p.digest(m),raw=data)
            p.save(folder/'result.json',result)
            import gzip
            with gzip.open(folder/'runs.json.gz','wt',encoding='utf8') as out:
                json.dump(runs,out,allow_nan=False,default=lambda v:v.item())
            p.finish(plan,'confirmed_pass' if passed else 'confirmed_fail',ledger)
            p.save(folder/'status.json',dict(status='completed',result_sha256=p.filehash(folder/'result.json')))
        except Exception:
            p.finish(plan,'interrupted',ledger)
            raise
    if p.filehash(folder/'result.json')!=p.load(folder/'status.json')['result_sha256']:raise ValueError('前向回执损坏')
    result=p.load(folder/'result.json')
    row.update(status=PASSED if result['per_asset'][0]['statistical_pass'] else '前向未通过',prospective=result['stats'])
    store.set_setting(tr.KEY+code,row)


def mature(store,row,day,calendar):
    # A short history has never been simulated. Require an untouched test period
    # entirely after the original screen before extending the raw data once.
    code=row['code']
    base=store.directory/'tracked-research'/code
    prior=p.load(base/'input.json')
    end=tr.cutoff(day)
    if end>=calendar[-1] or end<=prior['end']:return False
    days=[d for d in calendar if prior['data']['raw'][0]['date']<=d<=end and d not in tr.HALTS.get(code,{})]
    spans=tr.windows(days)
    if not spans or spans[1][0]<=row['since'][:10]:return False
    row.update(status='已认领',end=end)
    store.set_setting(tr.KEY+code,row)
    try:
        if p.digest(prior['data'])!=prior['digest']:raise ValueError('原始数据指纹不符')
        data=tr.fetch(code,end)
        tr.validate(code,data,calendar,end)
        if data['raw'][:row['days']]!=prior['data']['raw']:raise ValueError('已保存日线发生变化')
        p.save(base/'initial.json',prior)
        p.save(base/'input.json',dict(code=code,end=end,data=data,digest=p.digest(data)))
        row.update(tr.evaluate(store,code,end))
    except Exception as exc:
        row.update(status='需核对数据或计算回执',error=type(exc).__name__+': '+str(exc)[:240])
    store.set_setting(tr.KEY+code,row)
    return True


def tick(store,now):
    from . import opportunities,research_jobs,research_workflow as wf,research_single_adapter as single
    if now.weekday()>=5 or now.strftime('%H:%M')<'16:15':return
    items={r['code']:r for r in records(store)}
    day=now.date().isoformat()
    for row in items.values():
        state=row['status']
        if state=='历史不足' and row.get('month')!=day[:7]:
            snapshot=research_jobs.ResearchJobs(store.directory/'research_jobs').snapshot_root
            m=wf.snapshot(snapshot)
            calendar=[r['date'] for r in single._raw(snapshot,m,m['bond'])[1]]
            row['month']=day[:7]
            store.set_setting(tr.KEY+row['code'],row)
            if mature(store,row,day,calendar):return
        if state==REVIEW:
            try:register(store,row,day)
            except Exception as exc:
                row.update(status='前向登记需核对',error=str(exc)[:240])
                store.set_setting(tr.KEY+row['code'],row)
            return
        if state not in (WAIT,PASSED) or row.get('checked')==day:continue
        if state==WAIT and row['through']>day:continue
        snapshot=research_jobs.ResearchJobs(store.directory/'research_jobs').snapshot_root
        m=wf.snapshot(snapshot)
        if state==WAIT and m['cutoff']<row['through']:continue
        calendar=[r['date'] for r in single._raw(snapshot,m,m['bond'])[1]]
        row['checked']=day
        store.set_setting(tr.KEY+row['code'],row)
        if state==WAIT:advance(store,row,snapshot,m,calendar)
        else:
            base=store.directory/'tracked-research'/row['code']
            checked_plan(base,row)
            data=aligned(base,row['code'],calendar,m['cutoff'])
            original=p.load(base/'prospective/result.json')['raw']['raw']
            if data['raw'][:len(original)]!=original:raise ValueError('前向历史变化')
            p.save(base/'current.json',dict(data=data,digest=p.digest(data),plan=row['plan']))
        return
    for _,call in reversed(opportunities.calls(store)):
        c=call['code']
        if c in items or call['source'] not in ('screen','partial') or call.get('outcome'):continue
        if market.instrument_type(c)!='etf':continue
        source=store.setting(call['ref']) or {}
        pick=next((x for x in source.get('picks',[]) if x['code']==c),None)
        if not pick:continue
        result=tr.process(store,dict(code=c,name=pick['name'],since=call['created']))
        if result['status']=='历史不足':
            store.set_setting(tr.KEY+c,dict(result,month=day[:7]))
        if result['status']=='本批额度已满' and not store.setting('tracked-limit'):
            store.set_setting('tracked-limit',tr.LIMIT)
        return
