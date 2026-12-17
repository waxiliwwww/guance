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


def recommendation(a):
    # Buy-side opinion only. Neither volatility nor an unvalidated signal is a probability.
    if a.get('sell') or a.get('reason')=='个人退出计划优先':return '★☆☆☆☆ 不宜买入'
    if a.get('buy'):return '★★★★☆ 建议买入'
    if a.get('reason')=='已偏离开盘价，不追':return '★★☆☆☆ 不建议追价'
    return '★★★☆☆ 不评价'


def action_lines(rows):
    lines=[]
    pending={}
    for row in rows:
        a=row['live']
        name=f"{row['name']}（{row['code']}）"
        trigger=a.get('buy_price') or a.get('sell_price')
        change=f" · 较昨收 {trigger/a['previous']-1:+.2%}" if trigger and a.get('previous') else ''
        if a.get('buy') or a.get('sell') or a.get('sell_price'):
            name+=' '+recommendation(a)
        if a.get('buy'):
            units=a['buy']
            amount=a['buy_price']*units
            pct=f" · 可用现金的{a['cash_fraction']:.1%}" if a.get('cash_fraction') else ''
            lines.append(f"{name} 限价 {a['buy_price']:.3f} 买 {units:,} 份，约 {amount:,.0f} 元{pct}{change}\n"
                         f"{a['reason']}，压力损失约 {a['risk_cny']:,.0f} 元。{a['sell_text']}")
        elif a.get('sell'):
            units=a['sell']
            pct=f"减仓 {a['sell_fraction']:.0%}，" if a.get('sell_fraction') else ''
            price=row['price']
            lines.append(f"{name} {a['reason']} · {a['sell_price']:.3f} 元{change}\n"
                         f"{pct}卖 {units:,} 份，按 {price:.3f} 元约 {price*units:,.0f} 元")
        elif a.get('sell_price') or '触发退出' in a['sell_text'] or '达到退出价' in a['sell_text']:
            lines.append(f"{name} 不买。{a['sell_text']}{change}")
        else:
            sell=a['sell_text']
            label={'未持有':'空仓观望','未触发退出，不卖':'持仓不动，不加仓',
                   '未核实今日持仓':'不买，卖出需核对今天的持仓','无已验证卖点':'不加仓，暂无策略卖点'}.get(sell,'不买，'+sell)
            pending.setdefault(label,[]).append(name)
    for label,names in pending.items():
        if len(names)==len(rows) and len(rows)>1:
            lines.append(f'跟踪的 {len(names)} 只均{label}')
        else:
            lines.append('、'.join(names)+' · '+label)
    if pending:
        ratings=list(dict.fromkeys(recommendation(row['live']) for row in rows if not any(row['live'].get(k) for k in ('buy','sell','sell_price'))))
        if len(ratings)==1:lines.append('买入评级 '+ratings[0])
        else:
            lines.extend(f"{r['name']}（{r['code']}） "+recommendation(r['live']) for r in rows if not any(r['live'].get(k) for k in ('buy','sell','sell_price')))
    return lines


def format_call(stamp, rows, missing, verified=False):
    lines=[stamp+' 实盘建议 · 尾盘']
    if rows and all('live' in r for r in rows):
        lines.extend(action_lines(rows))
        if all('未完成独立验证' in r['live']['reason'] or r['live']['reason']=='无已验证策略' for r in rows):
            lines.append('近期策略 · 入场规则还在验证，不追涨、不补仓。')
        elif not any(r['live'].get('sell') or r['live'].get('buy') for r in rows):
            lines.extend(dict.fromkeys(r['live']['reason'] for r in rows if not r['live'].get('sell_price')))
    elif rows:
        lines.append('缺少实盘计划，不给买卖指令。')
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


def decision(store, now, *, scheduled=True, alerts=True):
    from .market import session
    day = now.date().isoformat()
    if session(now)!='intraday' or not store.setting('enabled',True):
        return
    if not alerts and not (scheduled and now.strftime('%H:%M')=='14:50'):return
    fallback = scheduled and now.strftime('%H:%M')=='14:50'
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
            lines=[now.strftime('%H:%M')+' 实盘建议',*action_lines([
                dict(name=w['name'],code=w['code'],price=advice[w['code']].get('buy_price') or advice[w['code']]['sell_price'],
                     live=advice[w['code']]) for w in active])]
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
    # Merge an exit at 14:50 into that report. A later new exit still has its own key.
    for row in valid:
        if not row.get('sell'):
            continue
        identity=f"trade-alert-{day}-{row['code']}-{row['exit_at']}"
        key='intraday:'+identity
        report=store.setting('tail:v1:'+day)
        if fallback and not report:continue
        if report and any(x.get('sell') and x['code']==row['code'] and x.get('exit_at')==row['exit_at']
                          for x in report.get('quotes',[])):continue
        if not alerts:continue
        pending=store.setting(key)
        if pending:
            age=(now-datetime.fromisoformat(pending['created'])).total_seconds()
            if 0<=age<120 and pending['created']>=store.setting('assistant:push_since','') and not delivered_today(store,now,identity):
                return pending
            continue
        record=dict(created=now.isoformat(),quotes=[row],identity=identity,
                    text=format_call(now.strftime('%H:%M'),[row],[],True).replace('实盘建议 · 尾盘','实盘建议 · 盘中'))
        with store.connect() as db:
            db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)',(key,json.dumps(record,ensure_ascii=False)))
        return store.setting(key)
    if not fallback or delivered_today(store,now,'brief-'+day+'-close'):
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
    morning=store.setting(f'node_brief:{day}:09:15') or {}
    focus=(morning.get('thread') or {}).get('focus',[])
    text=format_call(now.strftime('%H:%M'),valid,missing,verified)
    opening=store.setting('opening:v1:'+day) or {}
    for row in valid:
        ref=opening.get('prices',{}).get(row['code'])
        stop=row['live'].get('sell_price')
        if ref and stop and (ref['price']<=stop)!=(row['price']<=stop):
            text+=f"\n{row['name']}（{row['code']}）竞价 {ref['price']:.3f} → 现在 {row['price']:.3f}，"+('已到退出线。' if row['price']<=stop else '已回到退出线上方。')
    record=dict(created=now.isoformat(),quotes=valid,text=text,focus=focus)
    with store.connect() as db:
        db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)',(key,json.dumps(record,ensure_ascii=False)))
    return store.setting(key)
