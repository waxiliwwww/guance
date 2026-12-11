"""Pure, causal daily-bar rules. No future bars and no notification side effects."""
from statistics import mean

DEFAULTS = {'band_atr': 0.5, 'confirm_days': 3, 'interval_seconds': 300}

def atr(bars, period=14):
    if len(bars) < period + 1:
        raise ValueError('历史数据不足以计算 ATR。')
    ranges = [max(b['high']-b['low'], abs(b['high']-a['close']), abs(b['low']-a['close']))
              for a, b in zip(bars, bars[1:])]
    value = mean(ranges[:period])
    for r in ranges[period:]:
        value = (value * (period-1) + r) / period
    return value

def pivots(bars, kind):
    key = 'low' if kind == 'low' else 'high'
    result = []
    for i in range(2, len(bars)-2):
        value = bars[i][key]
        others = [bars[j][key] for j in (i-2, i-1, i+1, i+2)]
        if (value < min(others)) if kind == 'low' else (value > max(others)):
            result.append({'value': value, 'date': bars[i]['date'], 'confirmed': bars[i+2]['date']})
    return result

def platform(bars, volatility):
    if len(bars) < 25 or volatility <= 0:
        return None
    window = bars[-20:]
    hi, lo = max(b['high'] for b in window), min(b['low'] for b in window)
    if hi-lo > 6*volatility or abs(mean(b['close'] for b in bars[-20:])-mean(b['close'] for b in bars[-25:-5])) > volatility:
        return None
    def touches(key, level):
        previous, count = -10, 0
        for i,b in enumerate(window):
            if abs(b[key]-level) <= volatility*0.5 and i-previous >= 3:
                previous, count = i, count+1
        return count >= 2
    if touches('high', hi) and touches('low', lo):
        return {'high':hi, 'low':lo, 'date':bars[-1]['date']}
    return None

def analyze(bars, params=None, mode='both'):
    params = params or DEFAULTS
    if len(bars) < 60:
        raise ValueError('至少需要 60 个已完成交易日，当前历史不足。')
    a = atr(bars)
    if a <= 0:
        raise ValueError('波动数据异常。')
    closes = [b['close'] for b in bars]
    ma20, ma60 = mean(closes[-20:]), mean(closes[-60:])
    slope = ma20-mean(closes[-25:-5])
    up = ma20 > ma60 and slope > 0
    flat = abs(slope) <= a
    width = max(2*params.get('price_tick',.001), params['band_atr']*a)
    candidates = []
    def add(label,value,kind,date):
        if value > 0 and value <= closes[-1]+width:
            candidates.append(dict(label=label,value=round(value,6),kind=kind,date=date,width=width))
    if up and mode in ('both','pullback'):
        for label,v in [('MA20',ma20),('MA60',ma60)]:
            add(label,v,'上升回踩',bars[-1]['date'])
    lows = pivots(bars[-60:],'low')
    if lows and ((up and mode != 'range') or (flat and mode != 'pullback')):
        p = lows[-1]
        since = [b for b in bars if b['date'] >= p['confirmed']]
        if all(b['close'] >= p['value']-width for b in since):
            add('前低 '+p['date'],p['value'],'上升回踩' if up else '震荡低点',p['date'])
    box = platform(bars,a)
    if box and mode != 'pullback':
        add('平台下沿',box['low'],'震荡低点',box['date'])
    if up and mode != 'range':
        # Search only previously formed platforms; freeze the old boundary after breakout.
        for end in range(len(bars)-1,max(25,len(bars)-21),-1):
            old = platform(bars[:end],atr(bars[:end]))
            if old and bars[end]['close'] > old['high']+width and all(b['close'] >= old['high']-width for b in bars[end:]):
                add('突破后平台上沿',old['high'],'上升回踩',old['date']); break
        highs = pivots(bars[-60:],'high')
        if highs:
            p=highs[-1]
            following=[b for b in bars if b['date'] > p['confirmed']]
            crossing=next((i for i,b in enumerate(following) if b['close'] > p['value']+width),None)
            if crossing is not None and all(b['close'] >= p['value']-width for b in following[crossing:]):
                add('突破后前高 '+p['date'],p['value'],'上升回踩',p['date'])
    return dict(ma20=ma20,ma60=ma60,atr=a,trend='上升' if up else ('横盘候选' if flat else '趋势不符'),
                supports=candidates,box=box,recent_high=max(b['high'] for b in bars[-20:]),
                recent_low=min(b['low'] for b in bars[-20:]),basis_date=bars[-1]['date'],basis_close=closes[-1])

def nearby(analysis, price):
    touched=[s for s in analysis['supports'] if abs(price-s['value']) <= s['width']]
    if not touched:
        return None
    primary=min(touched,key=lambda s:abs(price-s['value']))
    return {**primary,'labels':list(dict.fromkeys(s['label'] for s in touched)),
            'basis_date':analysis['basis_date'],'basis_close':analysis['basis_close']}

def resolve_episode(episode,bars,max_days=3):
    """Evaluate completed daily bars after entry, retaining the first terminal state."""
    basis=next((b for b in bars if b['date']==episode['basis_date']),None)
    if basis is None:
        raise ValueError('缺少原预警的历史基准日，暂停核对，等待完整历史数据。')
    if bars[-1]['date'] >= episode['date'] and not any(b['date']==episode['date'] for b in bars):
        raise ValueError('缺少预警当日日线，暂停核对，避免漏判失效或到期。')
    if basis and abs(basis['close']-episode['basis_close']) > 0.002:
        return '基准变化',episode['date'],'历史复权基准发生变化，原事件停止判断'
    elapsed=0
    for i,b in enumerate(bars):
        if b['date'] < episode['date'] or i==0:
            continue
        elapsed+=1
        if b['close'] < episode['value']-episode['width']:
            return '失效',b['date'],'收盘跌破支撑带下沿'
        if b['close'] >= episode['value'] and b['close'] > bars[i-1]['high']:
            return '确认',b['date'],'收盘守住支撑，并突破前一交易日最高价'
        if elapsed>=max_days:
            return '到期',b['date'],'观察期内未出现企稳确认'
    return None
