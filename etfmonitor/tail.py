"""One owner-only pre-close decision per trading day, independent of model quota."""
from datetime import datetime
import math
import json


def decision(store, now):
    day = now.date().isoformat()
    if not '14:50' <= now.strftime('%H:%M') < '14:57' or now.weekday()>4:
        return
    key = 'tail:v1:'+day
    saved = store.setting(key)
    if not store.setting('enabled',True):
        return
    if saved:
        return saved
    valid, missing, lines, risks = [], [], [], []
    owner = store.setting('portfolio:owner') or {}
    positions = {r['code'] for r in owner.get('positions', []) if r['quantity'] > 0} if owner.get('updated','')[:10]==day else set()
    for w in store.watches():
        if not w['enabled']:
            continue
        code = w['code']
        label = w['name']+'（'+code+'）'
        d = store.cache(code)
        q = d.get('quote') or {}
        if q.get('date') != day or not q.get('previous') or not q.get('price') or d.get('quote_error') or not q.get('timestamp') or not 0 <= (now-datetime.fromisoformat(q['timestamp'])).total_seconds() <= 120:
            missing.append(label)
            continue
        valid.append(dict(code=code,name=w['name'],price=q['price'],timestamp=q['timestamp']))
        ep = next((e for e in store.episodes(code) if e['status']=='观察中'),None)
        prior = [b for b in d.get('bars',[]) if b['date'] < day]
        if ep and prior:
            p = ep['payload']
            level = max(math.ceil(p['value']*1000),round(prior[-1]['high']*1000)+1)/1000
            if q['price'] < p['value']-p['width']:
                risks.append(f"{label} 已低于支撑区，别补仓。"+('若收盘仍跌破，优先检查原止损。' if code in positions else ''))
            else:
                lines.append(f"{label} {q['price']:.3f}，收盘 ≥ {level:.3f} 才确认反弹，盘中不追。")
        else:
            change=q['price']/q['previous']-1
            if change <= -.02:
                risks.append(f"{label} 跌幅 {abs(change):.2%}，不逆势补仓。")
    if not valid:
        from .fund_info import window
        from datetime import timedelta
        previous=(now.date()-timedelta(days=1)).isoformat()
        if not missing or day not in window(previous):
            return
    title='先控风险，暂停新增仓位' if risks else '不新开仓，不加仓'
    text = [now.strftime('%H:%M')+' 尾盘建议｜'+title+'。']
    text.extend((risks+lines)[:2] or ['盯盘范围内没有已验证的实盘入场信号。'])
    if not valid:
        text=[now.strftime('%H:%M')+' 尾盘｜行情未更新，不根据旧报价操作。']
    elif owner.get('updated','')[:10]!=day:
        text.append('没有今天的持仓记录，未判断卖出份额。')
    if missing and valid:
        text.append('行情未更新，未判断：'+'、'.join(missing))
    record = dict(created=now.isoformat(),quotes=valid,text='\n'.join(text))
    with store.connect() as db:
        db.execute('INSERT OR IGNORE INTO settings VALUES (?,?)',(key,json.dumps(record,ensure_ascii=False)))
    return store.setting(key)
