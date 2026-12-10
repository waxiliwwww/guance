"""Market boundary: normalize provider data before exposing it to rules."""
import json
import re
import math
from datetime import datetime, timezone, timedelta
from urllib.request import Request, urlopen
from urllib.parse import quote as encode_query

CN = timezone(timedelta(hours=8))
INDEXES={'sh000001':'上证指数','sz399001':'深证成指','sz399006':'创业板指','sh000300':'沪深300'}

def validate_prices(row, close='close'):
    values=[row[k] for k in ('open',close,'high','low')]
    if any(not math.isfinite(v) or v<=0 for v in values) or not math.isfinite(row['volume']) or row['volume']<0:
        raise ValueError('行情包含无效价格或成交量，暂停判断。')
    if row['low']>min(row['open'],row[close]) or row['high']<max(row['open'],row[close]):
        raise ValueError('行情高低价不一致，暂停判断。')

def now_cn():
    return datetime.now(CN)

def instrument_type(code):
    if code in INDEXES:return 'index'
    if re.fullmatch(r'(?:1[56]\d{4}|5\d{5})',code):return 'etf'
    if re.fullmatch(r'(?:60\d{4}|68\d{4}|00\d{4}|30\d{4})',code):return 'stock'
    raise ValueError('请输入沪深A股或场内ETF的6位代码，例如600487、002384、159516。')


def symbol_for(code):
    instrument_type(code)
    if code in INDEXES:return code
    return ('sh' if code.startswith(('5','6')) else 'sz') + code


def get_text(url, encoding='utf-8'):
    request = Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Referer': 'https://gu.qq.com/'})
    with urlopen(request, timeout=12) as response:
        raw = response.read(4_000_000)
    return raw.decode(encoding)

class TencentMarket:
    name = '腾讯公开行情'

    def search(self,query):
        query=query.strip()
        if not 1<=len(query)<=40:raise ValueError('请输入名称、代码或拼音，最多40字。')
        raw=get_text('https://smartbox.gtimg.cn/s3/?q='+encode_query(query)+'&t=all','gbk')
        match=re.search(r'="(.*)"',raw)
        if not match:raise ValueError('搜索服务没有返回有效结果。')
        value=json.loads('"'+match.group(1)+'"')
        found=[]
        for item in value.split('^'):
            fields=item.split('~')
            if len(fields)<5 or fields[0] not in ('sh','sz'):continue
            try:
                kind=instrument_type(fields[1])
                if symbol_for(fields[1])[:2]!=fields[0]:continue
                if kind=='etf' and 'ETF' not in fields[2].upper():continue
                if kind=='stock' and not fields[4].startswith('GP-A'):continue
            except ValueError:continue
            found.append(dict(code=fields[1],name=fields[2],market=fields[0],kind=kind))
        return found

    def intraday(self,code):
        symbol=symbol_for(code)
        payload=json.loads(get_text('https://web.ifzq.gtimg.cn/appstock/app/minute/query?code='+symbol))
        item=payload.get('data',{}).get(symbol,{}).get('data',{})
        date=item.get('date','');points=[]
        if re.fullmatch(r'\d{8}',date):date=date[:4]+'-'+date[4:6]+'-'+date[6:]
        datetime.strptime(date,'%Y-%m-%d')
        for line in item.get('data',[]):
            values=line.split();price=float(values[1])
            if not math.isfinite(price) or price<=0:raise ValueError('分时价格异常。')
            points.append(dict(time=values[0][:2]+':'+values[0][2:],price=price))
        if not points:raise ValueError('暂无分时数据。')
        return dict(date=date,points=points,source=self.name)

    def quote(self, code):
        symbol = symbol_for(code)
        text = get_text('https://qt.gtimg.cn/q=' + (','.join(INDEXES) if code in INDEXES else symbol), 'gbk')
        match = re.search(r'v_'+re.escape(symbol)+r'="([^"]+)"', text)
        fields = match.group(1).split('~') if match else []
        if len(fields) < 35 or fields[2] != symbol[-6:]:
            raise ValueError('行情接口未返回该代码，请核对沪深股票或ETF代码。')
        return self.parse_quote(code,fields)

    def parse_quote(self,code,fields):
        symbol=symbol_for(code)
        if len(fields)<35 or fields[2]!=symbol[-6:]:raise ValueError('代码不匹配')
        kind=instrument_type(code)
        if kind=='etf' and 'ETF' not in fields[1].upper():
            raise ValueError('此基金类型暂未支持，请选择场内ETF。')
        stamp = datetime.strptime(fields[30], '%Y%m%d%H%M%S').replace(tzinfo=CN)
        q = dict(code=code, kind=kind, market=symbol[:2], name=fields[1], price=float(fields[3]), previous=float(fields[4]),
                 open=float(fields[5]), high=float(fields[33]), low=float(fields[34]),
                 volume=float(fields[6]), timestamp=stamp.isoformat(), date=stamp.date().isoformat(),
                 source=self.name)
        if min(q[k] for k in ('price', 'previous', 'open', 'high', 'low')) <= 0:
            raise ValueError('行情价格缺失或尚未开盘，暂停信号判断。')
        validate_prices(q,'price')
        if not math.isfinite(q['previous']):raise ValueError('昨收价无效。')
        def optional(i):
            try:
                v=float(fields[i]);return v if math.isfinite(v) else None
            except (IndexError,ValueError):return None
        q.update(amount=(optional(37)*10000 if optional(37) is not None else None),turnover_pct=optional(38),amplitude_pct=(q['high']-q['low'])/q['previous']*100,volume_unit='手',
                 bids=[dict(price=optional(i),volume_lots=optional(i+1)) for i in (9,11,13,15,17)],
                 asks=[dict(price=optional(i),volume_lots=optional(i+1)) for i in (19,21,23,25,27)])
        if kind=='index':q.update(bids=[],asks=[],turnover_pct=None)
        return q

    def history(self, code):
        symbol = symbol_for(code)
        url = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=' + symbol + ',day,,,320,qfq'
        payload = json.loads(get_text(url))
        data = payload.get('data', {}).get(symbol, {})
        # Tencent can return day for a qfq request (also handled by AKShare's
        # stock_hist_tx). Preserve that distinction instead of claiming qfqday.
        field = 'qfqday' if data.get('qfqday') else 'day'
        rows = data.get(field)
        if not rows:
            raise ValueError('前复权历史行情不可用，暂不判断形态。')
        bars = []
        for row in rows:
            bar = dict(date=row[0], open=float(row[1]), close=float(row[2]),
                       high=float(row[3]), low=float(row[4]), volume=float(row[5]),price_basis=field)
            if min(bar[k] for k in ('open', 'close', 'high', 'low')) <= 0:
                raise ValueError('历史数据包含无效价格。')
            datetime.strptime(bar['date'],'%Y-%m-%d')
            validate_prices(bar)
            bars.append(bar)
        if bars != sorted(bars, key=lambda b: b['date']) or len({b['date'] for b in bars}) != len(bars):
            raise ValueError('历史行情日期异常。')
        return bars

def session(now):
    if now.weekday() >= 5:
        return 'closed'
    hm = now.hour * 60 + now.minute
    if 570 <= hm <= 690 or 780 <= hm < 900:
        return 'intraday'
    if 910 <= hm <= 1080:
        return 'closing'
    return 'closed'

def quote_ready(q, now):
    stamp = datetime.fromisoformat(q['timestamp'])
    if (now-stamp).total_seconds() < -60:
        return False, '行情时间超前，暂停判断，请检查本机时钟或数据源'
    if stamp.date() != now.date():
        return False, '等待当日行情（可能为休市日）；不使用旧价格触发提醒'
    phase = session(now)
    if phase == 'intraday' and not -60 <= (now - stamp).total_seconds() <= 600:
        return False, '行情已过期，信号判断暂停'
    if phase == 'closing' and (stamp.hour * 60 + stamp.minute < 900):
        return False, '等待完整收盘行情'
    return True, ''
