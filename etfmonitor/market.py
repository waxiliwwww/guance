"""Market boundary: normalize provider data before exposing it to rules."""
import json
import re
import math
import copy,threading,time
import socket,ssl
from datetime import datetime, timezone, timedelta
from urllib.request import Request, urlopen
from urllib.parse import quote as encode_query,urlparse
from urllib.error import URLError,HTTPError

CN = timezone(timedelta(hours=8))
BENCHMARKS={'sh000001':'上证指数','sz399006':'创业板指','sh000688':'科创50','bj899050':'北证50'}
INDEXES={**BENCHMARKS,'sz399001':'深证成指','sh000300':'沪深300'}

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


class MarketTransportError(ValueError):
    """Safe provider diagnostics, without copying URLs or exception payloads."""
    def __init__(self,host,reason,attempts):
        self.details=dict(host=host,reason=reason,attempts=attempts)
        super().__init__(f'行情请求失败（{host}；{reason}；已尝试{attempts}次），本次暂停判断。')

def get_text(url, encoding='utf-8'):
    request = Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Referer': 'https://gu.qq.com/'})
    # A single transient transport failure must not poison a whole polling interval.
    # Retry only this read-only request, never invalid prices/provider payloads.
    for attempt in (1,2):
        try:
            with urlopen(request, timeout=12) as response:
                raw = response.read(4_000_000)
            return raw.decode(encoding)
        except (URLError,TimeoutError,ConnectionError,ssl.SSLError) as exc:
            if isinstance(exc,HTTPError):
                reason='HTTP '+str(exc.code)
                retry=exc.code in (408,429,500,502,503,504)
            else:
                cause=getattr(exc,'reason',exc)
                reason=('连接超时' if isinstance(cause,(TimeoutError,socket.timeout)) else
                        'TLS连接失败' if isinstance(cause,ssl.SSLError) else
                        '域名解析失败' if isinstance(cause,socket.gaierror) else '网络连接失败')
                retry=True
            if attempt==2 or not retry:
                raise MarketTransportError(urlparse(url).hostname or '行情源',reason,attempt) from exc
            time.sleep(.2)

def minute_samples(code,fetch=None):
    """One validated provider contract for main charts and compact charts."""
    symbol=symbol_for(code)
    payload=json.loads((fetch or get_text)('https://web.ifzq.gtimg.cn/appstock/app/minute/query?code='+symbol))
    item=payload.get('data',{}).get(symbol,{}).get('data',{})
    day=item.get('date','')
    if re.fullmatch(r'\d{8}',day):day=day[:4]+'-'+day[4:6]+'-'+day[6:]
    datetime.strptime(day,'%Y-%m-%d');points=[]
    for raw in item.get('data',[]):
        f=raw.split();tm=datetime.strptime(f[0],'%H%M').strftime('%H:%M');price=float(f[1]);total=float(f[2])
        amount=float(f[3]) if len(f)>3 else None
        if not math.isfinite(price) or price<=0 or not math.isfinite(total) or total<0 or (amount is not None and (not math.isfinite(amount) or amount<0)):raise ValueError('分时价格或成交量异常。')
        if points and tm<=points[-1]['time']:raise ValueError('分时时间重复或顺序异常。')
        points.append(dict(time=tm,price=price,total_volume=total,amount=amount))
    if not points:raise ValueError('暂无分时数据。')
    return dict(date=day,points=points)

def daily_bars(code,adjust='qfq',count=320,fetch=None):
    """Shared normalization, adjustment identity and validation; caller owns freshness policy."""
    symbol=symbol_for(code)
    if adjust not in ('qfq','hfq','none'):raise ValueError('复权参数无效。')
    suffix='' if adjust=='none' else adjust
    payload=json.loads((fetch or get_text)('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param='+symbol+',day,,,'+str(count)+','+suffix))
    data=payload.get('data',{}).get(symbol,{})
    field=suffix+'day' if suffix and data.get(suffix+'day') else 'day'
    bars=[]
    for row in data.get(field,[]):
        bar=dict(date=row[0],open=float(row[1]),close=float(row[2]),high=float(row[3]),low=float(row[4]),volume=float(row[5]),price_basis=field)
        datetime.strptime(bar['date'],'%Y-%m-%d');validate_prices(bar);bars.append(bar)
    if not bars:raise ValueError('历史行情不可用，暂不判断形态。')
    dates=[b['date'] for b in bars]
    if dates!=sorted(set(dates)):raise ValueError('历史行情日期异常。')
    return bars

class TencentMarket:
    name = '腾讯公开行情'
    def __init__(self):self._samples={};self._samples_lock=threading.Lock();self._sample_locks={}
    def samples(self,code):
        # Display-only feed: main and compact charts share successful samples.
        # No stale fallback here; each display owner records failure explicitly.
        with self._samples_lock:lock=self._sample_locks.setdefault(code,threading.Lock())
        with lock:
            cached=self._samples.get(code)
            if cached and time.monotonic()-cached[0]<30:return copy.deepcopy(cached[1])
            result=minute_samples(code);self._samples[code]=(time.monotonic(),result)
            return copy.deepcopy(result)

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
        return {**self.samples(code), 'source':self.name}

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

    def history(self, code,count=320):
        return daily_bars(code,count=count)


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
