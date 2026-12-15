"""Dated issuer disclosures via Eastmoney. Never fetched on the quote polling path."""
from datetime import date, timedelta
from html import unescape
import re
from urllib.request import urlopen
from .market import now_cn, instrument_type


def parse(page):
    size = re.search(r'规模</a>：([\d.]+亿元)（([\d-]+)）', page)
    index = re.search(r'跟踪标的：</a>([^|<]{1,80})', page)
    if not (size and index):
        raise ValueError('missing profile')
    data = dict(size=size[1], size_date=size[2], index=unescape(index[1].strip()), stocks=[])
    table = page.partition('股票名称')[2].partition('</table>')
    stamp = re.search(r'持仓截止日期[:：]\s*(\d{4}-\d{2}-\d{2})', table[2][:400])
    if stamp:
        data['date'] = date.fromisoformat(stamp[1]).isoformat()
        for row in table[0].split('</tr>'):
            m = re.search(r'/unify/r/\d+\.(\d{5,6})"[^>]*>([^<]+)</a>\s*</td>\s*<td[^>]*>([\d.]+)%', row)
            if m and 0 < float(m[3]) <= 100:
                data['stocks'].append([m[1], unescape(m[2]), float(m[3])])
    return data


def lookup(store, code):
    if instrument_type(code) != 'etf':
        raise ValueError('仅支持 ETF')
    key = 'fund:disclosure:' + code
    old = store.setting(key) or {}
    now = now_cn()
    if now.timestamp() < old.get('retry', 0):
        return old.get('data', {})
    try:
        with urlopen('https://fund.eastmoney.com/'+code+'.html', timeout=5) as response:
            data = parse(response.read(800000).decode('utf8'))
        previous = old.get('data', {})
        if previous.get('date','') > data.get('date','') or (previous.get('stocks') and not data['stocks']):
            raise ValueError('incomplete disclosure')
        delay = 86400
    except (OSError, ValueError):
        data, delay = old.get('data', {}), 1800
    store.set_setting(key, dict(data=data, retry=now.timestamp()+delay))
    return data


def window(stamp):
    # https://www.sse.com.cn/disclosure/dealinstruc/closed/ — planned dates only.
    day = date.fromisoformat(stamp[:10])
    sessions = []
    while len(sessions) < 5:
        day += timedelta(days=1)
        if day.year != 2026:
            return []
        md = day.month*100+day.day
        if day.weekday() < 5 and not any(a <= md <= b for a,b in (
                (101,103),(215,223),(404,406),(501,505),(619,621),(925,927),(1001,1007))):
            sessions.append(day.isoformat())
    return sessions
