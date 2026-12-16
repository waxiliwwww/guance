"""Event-driven alerts and a receipt-aware fallback, independent of model quota."""
from datetime import datetime
import math
import json
from statistics import fmean, stdev


def evidence(prior, price, previous):
    # Never include the live, partially populated daily bar twice.
    dates = [b['date'] for b in prior]
    closes = [b.get('close') for b in prior]
    if (not closes or dates != sorted(set(dates)) or
            len({b.get('price_basis') for b in prior}) != 1 or
            not all(isinstance(x,(float,int)) and math.isfinite(x) and x>0 for x in closes+[price,previous])
            or abs(closes[-1]-previous) > .00051):
        return {}
    prices = closes + [price]
    out = {}
    if len(prices)>=20:
        out.update(ma5=fmean(prices[-5:]),ma20=fmean(prices[-20:]))
    if len(prices)>=273:
        returns = [b/a-1 for a,b in zip(prices[-273:-1],prices[-272:])]
        vol = [stdev(returns[i-20:i]) for i in range(20,273)]
        rank = sum(v<vol[-1] for v in vol[:-1])/252
        out.update(score=min(10,1+int(rank*10)),rank=rank,volatility=vol[-1],method='vol20-rank252-v1')
    return out


def explain(row):
    label = f"{row['name']}（{row['code']}）"
    price = row['price']
    score = str(row['score'])+'/10' if 'score' in row else '未评分'
    if row.get('sell'):
        reason = f"触及你设的盘中退出价 {row['exit_at']:.3f}，按计划卖出可卖份额。"
    elif row.get('floor') and price < row['floor']:
        reason = f"跌破支撑区下沿 {row['floor']:.3f}，不补仓。"
    elif row.get('confirm'):
        reason = f"收盘 ≥ {row['confirm']:.3f} 才确认反弹，盘中不追。"
    elif 'ma20' in row:
        fast,slow=row['ma5'],row['ma20']
        if price<slow:
            reason=f"低于20日线 {slow:.3f}，不抄底。"
        elif price<fast:
            reason=f"低于5日线 {fast:.3f}，仍守住20日线 {slow:.3f}。"
        else:
            reason=f"站在5日线 {fast:.3f} 和20日线 {slow:.3f} 上，尚无已验证的入场信号。"
    else:
        reason='缺可比日线，暂不判断趋势。'
    return f"{label} 波动风险 {score}\n{price:.3f}，{reason}"


def format_call(stamp, rows, missing, verified=False):
    lines=[stamp+' 尾盘建议']
    if rows and all('live' in r for r in rows):
        for r in rows:
            a=r['live']
            risk=f" · 波动风险 {r['score']}/10" if 'score' in r else ''
            lines.append(f"{r['name']}（{r['code']}）{risk}\n买：{a['buy_text']}。卖：{a['sell_text']}。{a['reason']}")
    elif rows:
        exits=[r for r in rows if r.get('sell')]
        if exits:
            names='、'.join(f"{r['name']}（{r['code']}）" for r in exits)
            lines.append('买：不新开仓，不加仓。卖：按退出计划卖出'+names+'。'+('其余不卖。' if len(rows)>len(exits) else ''))
        else:
            lines.append('买：不新开仓，不加仓。卖：不减仓，不清仓。')
        lines.extend(explain(r) for r in rows)
        if not verified:
            lines.append('仅按盘面判断，已有止损计划优先。')
    if missing:
        lines.append('行情未更新，买卖均不判断：'+'、'.join(missing))
    return '\n'.join(lines)



def delivered_today(store, now, attempted_id=None):
    # Both channels share the same notification ledger, including after restart.
    import os, sqlite3
    from pathlib import Path
    from contextlib import closing
    from .market import CN
    root = Path(os.getenv('PERSONAL_AGENT_DATA_DIR') or os.getenv('GUANCE_ASSISTANT_DATA_DIR') or store.directory/'assistant')
    path = root/'monitor-state'/'delivery.sqlite'
    if not path.is_file():
        return False
    start = now.replace(hour=9,minute=30,second=0,microsecond=0,tzinfo=CN)
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=.5)) as db:
            if attempted_id:
                return bool(db.execute('SELECT 1 FROM delivery WHERE id=? LIMIT 1',(attempted_id,)).fetchone())
            return bool(db.execute('''SELECT 1 FROM delivery WHERE status='sent'
                AND channel IN ('qq','weixin') AND updated BETWEEN ? AND ?
                AND (id LIKE 'digest-%' OR id LIKE 'trade-alert-%' OR id=?) LIMIT 1''',
                (start.timestamp(),now.replace(tzinfo=CN).timestamp(),'tail-'+now.date().isoformat())).fetchone())
    except sqlite3.OperationalError:
        return False


def decision(store, now):
    from .market import session
    day = now.date().isoformat()
    if session(now)!='intraday' or not store.setting('enabled',True):
        return
    # Give the five-second delivery loop a short lead before the deadline.
    fallback = '14:49:45' <= now.strftime('%H:%M:%S') < '14:51:00'
    owner = store.setting('portfolio:owner') or {}
    verified = owner.get('updated','')[:10]==day
    plans={r['code']:r['exit_at'] for r in owner.get('positions',[]) if r.get('exit_at')} if verified else {}
    opening=now.strftime('%H:%M')=='09:30'
    if not fallback and not plans and not opening:
        return
    from .live_advice import decisions
    watches=store.watches()
    advice=decisions(store,watches,now)
    if opening:
        active=[w for w in watches if w['enabled'] and (advice[w['code']]['buy'] or
                (advice[w['code']]['sell'] and advice[w['code']]['reason']!='个人退出计划优先'))]
        if active and not any(a['reason']=='个人退出计划优先' for a in advice.values()):
            identity='trade-open-'+day
            key='intraday:'+identity
            lines=[]
            for w in active:
                a=advice[w['code']]
                lines.append(f"{w['name']}（{w['code']}） 买：{a['buy_text']}。卖：{a['sell_text']}。{a['reason']}")
            record=dict(created=now.isoformat(),identity=identity,text='\n'.join(lines),
                        quotes=[dict(code=w['code'],name=w['name'],price=advice[w['code']].get('buy_price') or
                                     advice[w['code']]['sell_price'],**advice[w['code']]) for w in active])
            if delivered_today(store,now,identity):
                return
            with store.connect() as db:
                db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)',(key,json.dumps(record,ensure_ascii=False)))
            saved=store.setting(key)
            if saved['text']==record['text'] and saved['created']>=store.setting('assistant:push_since',''):
                return saved
            return
    valid, missing = [], []
    for w in watches:
        if not w['enabled']:
            continue
        code = w['code']
        if not fallback and (code not in plans or advice[code]['reason']!='个人退出计划优先'):
            continue
        label = w['name']+'（'+code+'）'
        d = store.cache(code)
        q = d.get('quote') or {}
        if q.get('date') != day or not q.get('previous') or not q.get('price') or d.get('quote_error') or not q.get('timestamp') or not 0 <= (now-datetime.fromisoformat(q['timestamp'])).total_seconds() <= 120:
            missing.append(label)
            continue
        if not fallback and q['price']>plans[code]:
            continue
        valid.append(dict(code=code,name=w['name'],price=q['price'],timestamp=q['timestamp']))
        valid[-1]['live']=advice[code]
        if code in plans:
            valid[-1].update(exit_at=plans[code],sell=advice[code]['reason']=='个人退出计划优先' and advice[code]['sell']!=0)
        ep = next((e for e in store.episodes(code) if e['status']=='观察中'),None)
        prior = [b for b in d.get('bars',[]) if b['date'] < day]
        valid[-1].update(evidence(prior,q['price'],q['previous']))
        if ep and 'ma20' in valid[-1]:
            p = ep['payload']
            level = max(math.ceil(p['value']*1000),round(prior[-1]['high']*1000)+1)/1000
            valid[-1].update(confirm=level,floor=p['value']-p['width'])
    # A new exit always outranks the fallback. Its own key prevents repeated ticks.
    for row in valid:
        if not row.get('sell'):
            continue
        identity=f"trade-alert-{day}-{row['code']}-{row['exit_at']}"
        key='intraday:'+identity
        pending=store.setting(key)
        if pending:
            age=(now-datetime.fromisoformat(pending['created'])).total_seconds()
            if 0<=age<120 and pending['created']>=store.setting('assistant:push_since','') and not delivered_today(store,now,identity):
                return pending
            continue
        record=dict(created=now.isoformat(),quotes=[row],identity=identity,
                    text=format_call(now.strftime('%H:%M'),[row],[],True).replace('尾盘建议','盘中建议'))
        with store.connect() as db:
            db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)',(key,json.dumps(record,ensure_ascii=False)))
        return store.setting(key)
    if not fallback or delivered_today(store,now):
        return
    key = 'tail:v1:'+day
    saved = store.setting(key)
    if saved:
        return saved
    if not valid:
        from .fund_info import window
        from datetime import timedelta
        previous=(now.date()-timedelta(days=1)).isoformat()
        if not missing or day not in window(previous):
            return
    record = dict(created=now.isoformat(),quotes=valid,
                  text=format_call(now.strftime('%H:%M'),valid,missing,verified))
    with store.connect() as db:
        db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)',(key,json.dumps(record,ensure_ascii=False)))
    return store.setting(key)
