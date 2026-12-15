"""Read-only closing scenarios for the registered KAMA candidate. No order sizing."""
from math import ceil, floor, isfinite
from .fund_info import window


def thresholds(closes):
    # Same 10-period efficiency ratio and 2/30 smoothing as research_expansion_rules.
    k = closes[0]
    for i, x in enumerate(closes[1:], 1):
        travel = sum(abs(closes[j]-closes[j-1]) for j in range(i-9, i+1)) if i >= 10 else 0
        er = abs(x-closes[i-10])/travel if travel else 0
        k += (er*(2/3-2/31)+2/31)**2*(x-k)
    # KAMA lies between the prior KAMA and today's close. A close above
    # today's MA60 is equivalent to a close above the preceding 59-day mean.
    buy = max(k, sum(closes[-59:])/59)
    return dict(enter=(floor(round(buy*1000, 9))+1)/1000,
                exit=(ceil(round(k*1000, 9))-1)/1000)


def volatility(bars):
    atr = 0
    for i, b in enumerate(bars):
        high, low = b.get('high'), b.get('low')
        if not high or not low or high < low:
            return
        prev = bars[i-1]['close'] if i else low
        tr = max(high, prev)-min(low, prev)
        atr = atr+tr/14 if i<14 else (13*atr+tr)/14
    return atr


def preview(data, now, candidate):
    if candidate not in ('kama_swing_risk10', 'kama_swing_risk10_cool5'):
        return
    q = data.get('quote') or {}
    stamp = q.get('timestamp','')
    day = q.get('date')
    if not day or stamp[:10] != day or data.get('quote_error') or day > now.date().isoformat():
        return
    prior = [b for b in data.get('bars',[]) if b['date'] < day]
    if len(prior) < 60 or len({b.get('price_basis') for b in prior}) != 1:
        return
    dates = [b['date'] for b in prior]
    if dates != sorted(set(dates)):
        return
    closes = [b.get('close') for b in prior]
    price = q.get('price')
    if not all(isinstance(x,(int,float)) and isfinite(x) and x>0 for x in closes+[price,q.get('previous')]):
        return
    if abs(closes[-1]-q['previous']) > .00051 or len(set(closes[-59:]))==1:
        return
    sessions = window(day)
    final = stamp[11:16] >= '15:00' and (day < now.date().isoformat() or now.strftime('%H:%M') >= '15:10')
    if not final and day != now.date().isoformat():
        return
    levels = thresholds(closes)
    atr = volatility(prior+[q])
    return dict(**levels, date=day, stamp=stamp, final=final, price=price,
                next_day=sessions[0] if sessions else None,
                next_levels=thresholds(closes+[price]), atr=atr,
                cooldown=candidate.endswith('cool5'))
