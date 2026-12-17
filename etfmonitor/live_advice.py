"""Advice only. Reuse sealed outcomes and the original close-to-open rules."""
import json
import math
import sqlite3
import os
from datetime import datetime
from pathlib import Path
from .market import session
from .portfolio import COMMISSION

NAMES = {'kama_swing_risk10':'自适应均线', 'kama_swing_risk10_cool5':'自适应均线（冷静期）',
         'momentum_acceleration':'动量加速', 'regression_trend':'回归趋势'}


def positive(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def release(store, code, day):
    """A statistical pass alone is insufficient. Require a separate reviewed allocation."""
    root = Path(os.environ.get('PERSONAL_AGENT_DATA_DIR') or store.directory/'assistant')/'research-maintenance'
    from . import tracked_pipeline as pipeline
    tracked=store.setting(pipeline.tr.KEY+code)
    if tracked and tracked.get('status')==pipeline.PASSED:
        from . import research_protocol as protocol,independent_research
        package=independent_research.read(store.directory)
        if code in (package.get('future') or {}).get('candidate_by_asset',{}):
            return None,'原前向计划优先'
        base=store.directory/'tracked-research'/code
        plan=pipeline.checked_plan(base,tracked)
        if day<=plan['request']['end'] or plan['strategy'] not in NAMES:return None,'前向期未结束'
        with pipeline.closing(protocol.connection()) as db:
            if not db.execute("SELECT 1 FROM confirmation WHERE selection=? AND attempt=? AND status='confirmed_pass'",
                              (plan['selection_id'],plan['id'])).fetchone():return None,'前向结果未确认'
        return reviewed(base/'prospective',plan,plan['strategy'],code,day)
    status = root/'status.json'
    if not status.exists():
        return None, '无已验证策略'
    f = json.loads(status.read_text(encoding='utf-8-sig')).get('forward') or {}
    strategy = (f.get('candidate_by_asset') or {}).get(code)
    if strategy not in NAMES:
        return None, '无已验证策略'
    if f.get('status')!='ready' or not f.get('required_through') or day<=f['required_through']:
        return None, NAMES[strategy]+'未完成独立验证'
    from . import independent_research, research_protocol as protocol
    plan = independent_research.read(store.directory)['future']
    if (plan['id']!=f['plan_id'] or plan['candidate_by_asset'].get(code)!=strategy
            or plan['request']['end']!=f['required_through'] or f['observed_through']<f['required_through']):
        return None, '验证记录不匹配'
    if not plan.get('source') or any(protocol.filehash(Path(__file__).with_name(k))!=v for k,v in plan['source'].items()):
        return None, '策略版本已变化'
    return reviewed(root/'forward'/plan['id'],plan,strategy,code,day)


def reviewed(folder,plan,strategy,code,day):
    from . import research_protocol as protocol
    receipt = protocol.load(folder/'status.json')
    digest = protocol.filehash(folder/'result.json')
    if receipt['status']!='completed' or receipt['result_sha256']!=digest:
        return None, '验证记录不完整'
    result = protocol.load(folder/'result.json')
    if result['plan_id']!=plan['id'] or result['claim']!='prospective_time_test':
        return None, '非登记的独立验证'
    row, = [r for r in result['per_asset'] if r['code']==code]
    checks = {'positive_base_net','positive_stress_net','stress_profit_factor_gt1',
              'majority_calendar_folds_positive','at_least_30_completed_trades',
              'holding_days_to_weeks','average_win_exceeds_loss','beats_bond'}
    if 'history' in plan:checks.add('beats_hold')
    if (row['strategy']!=strategy or row['statistical_pass'] is not True
            or not checks.issubset(row['checks']) or not all(v is True for v in row['checks'].values())):
        return None, NAMES[strategy]+'未通过验证'
    stress = row['metrics']['full/True']
    if stress['trades_count']<max(30,plan['minimum_completed_trades']):
        return None, '独立交易样本不足'
    path = folder/'live-review.json'
    if not path.exists():
        return None, '尚未核准执行成本和风险额度'
    review = protocol.load(path)
    cfg = review['assets'][code]
    if (review['result_sha256']!=digest or review['plan_id']!=plan['id']
            or not plan['request']['end']<review['approved_on']<=day<=review['valid_through']
            or cfg['strategy']!=strategy or cfg['execution_allowed'] is not True
            or cfg['slippage_verified'] is not True or cfg['profile_verified'] is not True
            or not all(positive(cfg[k]) for k in ('capital','loss_limit','trade_limit','loss_fraction'))
            or not 0<cfg['loss_fraction']<=1 or cfg['trade_limit']>cfg['loss_limit']):
        return None, '风险或执行复核未通过'
    if (not positive(review['remaining_loss_budget']) or
            any(not positive(a['loss_limit']) for a in review['assets'].values() if a.get('execution_allowed') is True) or
            sum(a['loss_limit'] for a in review['assets'].values() if a.get('execution_allowed') is True)>review['remaining_loss_budget']):
        return None, '总风险额度不足'
    return (cfg,stress), ''


def signal(store, code, strategy, pos, q, owner):
    """Read the completed verified snapshot, never today's partial candle."""
    import tempfile
    from . import research_jobs, research_single_adapter as single, research_workflow as wf
    from . import research_expansion_rules as rules, research_guarded as guarded, research_protocol as p
    root = research_jobs.ResearchJobs(store.directory/'research_jobs').snapshot_root
    m = wf.snapshot(root)
    if code in m['assets']:
        data, raw = single._raw(root,m,code)
        actions = wf.frozen_json(root,m,m['actions'])
    else:
        from . import tracked_pipeline as pipeline
        row=store.setting(pipeline.tr.KEY+code)
        base=store.directory/'tracked-research'/code
        plan=pipeline.checked_plan(base,row)
        current=p.load(base/'current.json')
        if (current['plan']!=plan['id'] or plan['strategy']!=strategy
                or p.digest(current['data'])!=current['digest']):raise ValueError('行情版本不一致')
        raw=current['data']['raw']
        data=dict(code=code,series=dict(raw=raw))
        actions={code:current['data']['actions']}
    single.validate_actions(raw,actions[code],code)
    if (raw[-1]['date']!=owner['previous_session'] or raw[-1]['date']!=m['cutoff'] or raw[-1]['date']>=q['date']
            or abs(raw[-1]['close']-q['previous'])>.00001 or len(raw)<200
            or any(e[key]==q['date'] for kind,key in [('dividends','ex'),('splits','date')] for e in actions[code][kind])):
        raise ValueError('日线未对齐')
    bt = single.runtime(root,m)
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp)
        (d/'data').mkdir()
        p.save(d/'data'/(code+'.json'),data)
        p.save(d/'corporate-actions.json',{code:actions[code]})
        bt.ROOT=d
        bt._CODE=code
        bars=rules.features(bt.load(code))
    dates=[b['date'] for b in bars]
    age,entry,extra=0,0.,{}
    if pos:
        start=dates.index(pos['entry_day'])
        age=len(bars)-start
        entry=pos['cost']*bars[start]['factor']
        extra['peak']=max([entry]+[b['close'] for b in bars[start:]])
    elif strategy.endswith('_cool5'):
        last=owner['last_exit'].get(code)
        if last and last>=dates[-5]:
            return 0., '退出后冷静期'
    if strategy in guarded.NEW:
        fn=guarded.guarded_decide
        extra={'inner':extra}
    else:
        fn=rules.decide if strategy in rules.RULES else bt.decide
    target=fn(strategy,bars,len(bars)-1,bool(pos),age,entry,extra)
    if not math.isfinite(target) or not 0<=target<=1:
        raise ValueError('无有效目标')
    return target, NAMES[strategy]+' · '+dates[-1]+' 收盘'


def size(cfg, stress, price, cash, target):
    # Approved loss fraction includes gaps and costs. Do not treat a stop as a guaranteed fill.
    dd=-stress['max_drawdown']
    streak=stress['max_consecutive_losses']
    if not positive(dd) or not positive(streak) or not positive(stress['loss_return_p95']):
        return 0,0.
    loss=max(cfg['loss_fraction'],stress['loss_return_p95'])
    cap=min(cfg['capital'],cfg['loss_limit']/dd)
    limit=min(cash,cap*target,cfg['trade_limit']/loss,cfg['loss_limit']/streak/loss)
    lots=math.floor(limit/(price*(1+COMMISSION)*100))
    return lots*100,round(lots*100*price*loss,2)


def account_equity(store,owner,now):
    total=owner['cash']
    for pos in owner.get('positions',[]):
        data=store.cache(pos['code']) or {}
        q=data.get('quote') or {}
        if (q.get('date')!=now.date().isoformat() or q.get('code',pos['code'])!=pos['code']
                or q.get('stale') or q.get('refresh_error') or data.get('quote_error') or data.get('stale')
                or not positive(q.get('price')) or not positive(pos.get('quantity'))
                or not q.get('timestamp') or not 0<=(now-datetime.fromisoformat(q['timestamp'])).total_seconds()<=120):
            return None
        total+=q['price']*pos['quantity']
    return total


def decisions(store, watches, now):
    day=now.date().isoformat()
    owner=store.setting('portfolio:owner') or {}
    verified=owner.get('updated','')[:10]==day
    positions={r['code']:r for r in owner.get('positions',[])} if verified else {}
    cash=owner.get('cash',0) if verified else 0
    out={}
    for w in watches:
        code=w['code']
        pos=positions.get(code)
        action=out[code]=dict(buy=0,sell=0,reason='无已验证策略',buy_text='不买 · 0 份',
                              sell_text='未核实今日持仓' if not verified else '未持有' if not pos else '无已验证卖点')
        try:
            d=w.get('data') or store.cache(code)
            q=d.get('quote') or {}
            fresh=(session(now)=='intraday' and q.get('code',code)==code and q.get('date')==day
                   and not (d.get('quote_error') or d.get('stale') or q.get('stale') or q.get('refresh_error'))
                   and positive(q.get('price')) and q.get('timestamp')
                   and 0<=(now-datetime.fromisoformat(q['timestamp'])).total_seconds()<=120)
            if fresh and positive(q.get('previous')):
                action.update(previous=q['previous'],quote_price=q['price'])
            if pos and pos.get('exit_at'):
                stop=pos['exit_at']
                qty=pos.get('available')
                sale='核对可卖份额后卖出' if qty is None else f'卖出 {qty:,} 份' if qty else '今日可卖 0 份'
                action.update(sell_text=f"按个人计划 ≤ {stop:.3f} {sale}",sell_price=stop)
                if fresh and q['price']<=stop:
                    units=pos.get('available')
                    if units==0:
                        action.update(sell_text='达到退出价，今日可卖 0 份',reason='个人退出计划优先')
                        continue
                    action.update(sell=units,sell_fraction=units/pos['quantity'] if units else None,sell_text=f"已触及 {stop:.3f}，卖出"+(f"{units} 份" if units is not None else "可卖份额"),
                                  reason='个人退出计划优先')
                    continue
            approved,why=release(store,code,day)
            if not approved:
                action.update(reason=why)
                continue
            cfg,stress=approved
            if not verified or not fresh or not w.get('enabled') or not positive(q.get('open')):
                action.update(reason='等待当日持仓和有效开盘报价')
                continue
            if not now.strftime('%H:%M')==q['timestamp'][11:16]=='09:30':
                action.update(reason='仅按开盘信号执行，不追价')
                continue
            target,why=signal(store,code,cfg['strategy'],pos,q,owner)
            action.update(reason=why)
            if pos:
                if target==0 and pos.get('available'):
                    n=pos['available']
                    action.update(sell=n,sell_fraction=n/pos['quantity'],sell_price=q['open'],sell_text=f"开盘参考 {q['open']:.3f}，卖 {n} 份")
                elif target==0:
                    action.update(sell_text='触发退出，待核对可卖份额')
                elif not pos.get('exit_at'):
                    action.update(sell_text='未触发退出，不卖')
                continue
            if not target:
                action.update(reason=why+'未触发入场')
                continue
            price=q['open']
            if q['price']!=price:
                action.update(reason='已偏离开盘价，不追')
                continue
            equity=account_equity(store,owner,now)
            if not positive(equity) or not action.get('previous'):
                action.update(reason='待核对账户总资产和昨收')
                continue
            units,risk=size(cfg,stress,price,cash,target)
            if not units:
                action.update(reason='可用现金或风险额度不足一手')
                continue
            cash-=price*units*(1+COMMISSION)
            exit_rule={'regression_trend':'斜率转负、跌破20日指数均线或满30日',
                       'momentum_acceleration':'10日动量转负、跌破20日指数均线、触发保护线或满20日'}.get(
                           cfg['strategy'],'跌破自适应均线、触发保护线或满20日')
            action.update(buy=units,equity_fraction=price*units/equity,cash_fraction=price*units/owner['cash'],buy_price=price,risk_cny=risk,
                          buy_text=f"限价 {price:.3f} 买 {units} 份 · 压力损失估算 {risk:.2f} 元",
                          sell_text='收盘'+exit_rule+'，次日开盘退出')
        except (KeyError,ValueError,TypeError,OSError,IndexError,ArithmeticError,ImportError,sqlite3.Error):
            action.update(reason='验证资料或交易数据不完整')
    from .tail import recommendation
    for action in out.values():
        action['rating']=recommendation(action)
    return out
