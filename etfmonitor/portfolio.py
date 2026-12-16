"""Owner portfolio and independent paper executions, persisted alongside the monitor."""
import json
import math
import os
import uuid
from datetime import datetime
from pathlib import Path
from .market import now_cn, symbol_for
from .strategy_pool import StrategyPool

KEY = 'portfolio:owner'
PAPER_KEY = 'portfolio:paper'
COMMISSION = .000085


def number(value, label, zero=False):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or (not zero and value == 0):
        raise ValueError(label+'须为有效正数' if not zero else label+'须为有效非负数')
    return float(value)


def positions(rows):
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError('持仓最多100项')
    seen = set()
    result = []
    for row in rows:
        code = row.get('code', '')
        symbol_for(code)
        if code in seen:
            raise ValueError('持仓代码重复')
        seen.add(code)
        quantity = row.get('quantity')
        if type(quantity) is not int or quantity <= 0:
            raise ValueError('持仓份额须为正整数')
        position=dict(code=code, quantity=quantity, cost=number(row.get('cost'), '成本'))
        if row.get('exit_at') is not None:
            position['exit_at']=number(row['exit_at'], '盘中退出价')
        if row.get('available') is not None:
            n=row['available']
            if type(n) is not int or not 0<=n<=quantity:
                raise ValueError('可卖份额须为0至持仓份额之间的整数')
            position['available']=n
        if row.get('entry_day'):
            position['entry_day']=datetime.strptime(row['entry_day'],'%Y-%m-%d').date().isoformat()
        result.append(position)
    return result


def read_file(path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding='utf-8-sig'))


def forward_records(monitor):
    root = Path(os.environ.get('PERSONAL_AGENT_DATA_DIR') or monitor.store.directory/'assistant')
    state = read_file(root/'research-maintenance/status.json', {})
    forward = state.get('forward') or {}
    registrations = []
    for record in [forward] + forward.get('registered', []):
        if not record.get('plan_id'):
            continue
        registrations.append({k: record.get(k) for k in (
            'plan_id', 'status', 'state', 'observed_through', 'required_through',
            'execution_allowed', 'candidate_by_asset')})
    return registrations, state.get('day')


def strategy_view(monitor):
    registrations, day = forward_records(monitor)
    pool = StrategyPool(monitor.store).list()
    return dict(pool=pool['records'], research=monitor.store.research_list(),
                forward=registrations, data_day=day,
                gates=pool['policy']['gates'])


def marked(monitor, account):
    if not account:
        return None
    rows = []
    market_value = 0.
    complete = True
    for holding in account.get('positions', []):
        quote = monitor.store.cache(holding['code']).get('quote')
        price = quote.get('price') if quote else None
        valid = type(price) in (int, float) and math.isfinite(price) and price > 0
        value = holding['quantity']*price if valid else None
        complete &= valid
        market_value += value or 0
        rows.append(dict(**holding, price=price if valid else None,
                         quote_time=quote.get('timestamp') if quote else None,
                         market_value=value,
                         unrealized=value-holding['quantity']*holding['cost'] if valid else None))
    equity = account['cash']+market_value if complete else None
    for row in rows:
        row['weight'] = row['market_value']/equity if equity and row['market_value'] is not None else None
    result = dict(account)
    result.update(positions=rows, equity=equity,
                market_value=market_value if complete else None,
                invested_ratio=market_value/equity if complete and equity else None,
                largest_weight=max((r['weight'] or 0 for r in rows), default=0) if complete else None)
    return result


def snapshot(monitor):
    return dict(owner=marked(monitor, monitor.store.setting(KEY)),
                paper=marked(monitor, monitor.store.setting(PAPER_KEY)),
                strategies=strategy_view(monitor),
                commission=COMMISSION, as_of=now_cn().isoformat())


def update(monitor, data):
    action = data.get('action')
    stamp = now_cn().isoformat()
    if action == 'save_owner':
        account = dict(cash=number(data.get('cash'), '现金', zero=True),
                       positions=positions(data.get('positions')),
                       updated=stamp)
        if data.get('previous_session'):
            previous=datetime.strptime(data['previous_session'],'%Y-%m-%d').date()
            if previous>=datetime.fromisoformat(stamp).date():
                raise ValueError('上一交易日必须早于今天')
            account['previous_session']=previous.isoformat()
        if data.get('last_exit'):
            account['last_exit']={code:datetime.strptime(value,'%Y-%m-%d').date().isoformat()
                                  for code,value in data['last_exit'].items()}
        monitor.store.set_setting(KEY, account)
    elif action == 'open_paper':
        with monitor.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM settings WHERE key=?', (PAPER_KEY,)).fetchone():
                raise ValueError('模拟账户已经建立，资金及成交记录继续累计')
            paper = dict(cash=number(data.get('cash'), '模拟本金'), initial_cash=data['cash'],
                         positions=[], executions=[], updated=stamp)
            db.execute('INSERT INTO settings VALUES (?,?)', (PAPER_KEY, json.dumps(paper)))
    elif action == 'paper_trade':
        code, side = data.get('code', ''), data.get('side')
        symbol_for(code)
        request_id = data.get('request_id')
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 100:
            raise ValueError('模拟成交须有固定请求编号')
        quantity = data.get('quantity')
        if side not in ('buy', 'sell') or type(quantity) is not int or quantity <= 0 or quantity % 100:
            raise ValueError('方向须为买卖，份额须为100的正整数倍')
        price = number(data.get('price'), '模拟成交价')
        note = data.get('reason', '')
        if not isinstance(note, str) or not 1 <= len(note.strip()) <= 500:
            raise ValueError('请填写本次模拟的策略与理由')
        # Paper orders are explicit scenario fills. No historical or sealed series is read.
        with monitor.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            stored = db.execute('SELECT value FROM settings WHERE key=?', (PAPER_KEY,)).fetchone()
            if not stored:
                raise ValueError('先建立模拟账户')
            paper = json.loads(stored['value'])
            prior = next((e for e in paper['executions'] if e['request_id'] == request_id), None)
            if prior:
                if any(prior[k] != v for k, v in dict(code=code, side=side, quantity=quantity, price=price, reason=note).items()):
                    raise ValueError('同一请求编号的成交参数发生变化')
                return snapshot(monitor)
            current = next((r for r in paper['positions'] if r['code'] == code), None)
            fee = quantity*price*COMMISSION
            value = quantity*price
            if side == 'buy':
                if value+fee > paper['cash']:
                    raise ValueError('模拟现金不足')
                paper['cash'] -= value+fee
                if current:
                    new_quantity = current['quantity']+quantity
                    current['cost'] = (current['quantity']*current['cost']+value+fee)/new_quantity
                    current['quantity'] = new_quantity
                else:
                    paper['positions'].append(dict(code=code, quantity=quantity, cost=(value+fee)/quantity))
                realized = None
            else:
                if current is None or current['quantity'] < quantity:
                    raise ValueError('模拟可卖份额不足')
                realized = value-fee-current['cost']*quantity
                paper['cash'] += value-fee
                current['quantity'] -= quantity
                if not current['quantity']:
                    paper['positions'].remove(current)
            paper['executions'].append(dict(id=uuid.uuid4().hex, request_id=request_id, code=code, side=side,
                                             quantity=quantity, price=price, fee=fee, reason=note,
                                             created=stamp, realized=realized))
            paper['updated'] = stamp
            db.execute('UPDATE settings SET value=? WHERE key=?', (json.dumps(paper, allow_nan=False), PAPER_KEY))
    else:
        raise ValueError('账户操作无效')
    return snapshot(monitor)
