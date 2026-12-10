"""Free auction adapter for this personal research tool; no trading integration."""
import math
from dataclasses import asdict
from datetime import datetime
from .market import CN, now_cn, symbol_for

def normalize_tdx(data, code):
    if data.get('code') != symbol_for(code):
        raise ValueError('竞价代码不匹配。')
    day = str(data['trading_date'])
    datetime.strptime(day, '%Y-%m-%d')
    previous = float(data['pre_close_price'])
    if not math.isfinite(previous) or previous <= 0:
        raise ValueError('竞价昨收无效。')
    points = []
    for raw in data['series']['points']:
        stamp = datetime.fromisoformat(day+'T'+raw['time_label']).replace(tzinfo=CN)
        if not '09:15:00' <= stamp.strftime('%H:%M:%S') < '09:25:00':
            continue
        price = float(raw['price_milli']) / 1000
        if not math.isfinite(price) or not .5 < price / previous < 1.5:
            raise ValueError('竞价价格单位或范围异常。')
        if points and stamp.isoformat() <= points[-1]['timestamp']:
            raise ValueError('竞价时间顺序异常。')
        points.append(dict(timestamp=stamp.isoformat(),time=stamp.strftime('%H:%M'),price=price,change_pct=(price/previous-1)*100))
    if not points:
        raise ValueError('通达信未返回竞价过程。')
    # eltdx 3.3.8 snapshot_0925 has a different ETF scale. Do not expose its
    # price, amount or change_pct; the independently checked series is valid.
    return dict(code=code,date=day,previous=previous,points=points,reported_trade=None,trade_records=[],source='通达信公开行情（个人研究）',fetched_at=now_cn().isoformat(),complete=points[-1]['time']=='09:24' and now_cn().strftime('%H:%M')>='09:30',note='原始竞价参考价；09:25快照单位未通过校验，未采用。图上按分钟保留末次采样。')

def fetch_tdx(code):
    from eltdx import TdxClient
    with TdxClient(timeout=3) as client:
        return normalize_tdx(asdict(client.helpers.auction_data(symbol_for(code))),code)
