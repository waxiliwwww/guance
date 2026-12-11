"""Independent public market context. Failures remain scoped and explicit."""
import json, re, math, threading, time
from concurrent.futures import ThreadPoolExecutor
from .market import get_text, now_cn, INDEXES,BENCHMARKS
from .read_cache import ReadCache


def indices(include_activity=True):
    wanted={**BENCHMARKS,**({'sz399001':INDEXES['sz399001']} if include_activity else {})}
    raw=get_text('https://qt.gtimg.cn/q='+','.join(wanted),'gbk'); allrows=[]
    for symbol,name in wanted.items():
        match=re.search(r'v_'+symbol+r'="([^"]+)"',raw)
        if not match:raise ValueError('指数返回不完整')
        f=match[1].split('~');price,previous,amount=map(float,(f[3],f[4],f[37]))
        if not all(math.isfinite(x) and x>0 for x in (price,previous,amount)):raise ValueError('指数数据无效')
        stamp=f[30]
        if not re.fullmatch(r'\d{14}',stamp):raise ValueError('指数时间缺失')
        allrows.append(dict(symbol=symbol,name=name,price=price,change_pct=(price/previous-1)*100,amount=amount*10000,timestamp=stamp[:4]+'-'+stamp[4:6]+'-'+stamp[6:8]+'T'+stamp[8:10]+':'+stamp[10:12]+':'+stamp[12:]+'+08:00'))
    # Shanghai composite and Shenzhen component quote turnover represent their markets;
    # never add ChiNext again, as it overlaps Shenzhen.
    by_code={r['symbol']:r for r in allrows};rows=[by_code[c] for c in BENCHMARKS]
    amount=(by_code['sh000001']['amount']+by_code['sz399001']['amount']) if include_activity else None
    result=dict(rows=rows,source='腾讯公开行情',scope='沪深指数',amount=amount,amount_basis='沪市＋深市成交额，不重复累加创业板',date=rows[0]['timestamp'][:10])
    if not include_activity:return result
    try:
        from .desk import same_time_amount,forecast_amount
        forecasts=[];times=[];prior_dates=[]
        for row in [by_code['sh000001'],by_code['sz399001']]:
            symbol=row['symbol'];payload=json.loads(get_text('https://web.ifzq.gtimg.cn/appstock/app/day/query?code='+symbol))
            dates=sorted(d['date'] for d in payload['data'][symbol]['data'] if d['date']<row['timestamp'][:10].replace('-',''))
            prior=dates[-1];prior=prior[:4]+'-'+prior[4:6]+'-'+prior[6:]
            activity=same_time_amount(payload,symbol,dict(date=row['timestamp'][:10],timestamp=row['timestamp']),prior)
            if abs(activity['current_amount']/row['amount']-1)>.05:raise ValueError('指数成交额尺度未对齐')
            forecasts.append(forecast_amount(payload,symbol,activity));times.append(activity['time']);prior_dates.append(prior)
        if len(set(times))!=1 or len(set(prior_dates))!=1 or not all(f['available'] for f in forecasts):raise ValueError('两市估算基准未对齐')
        result['forecast']=dict(available=True,actual=all(f['actual'] for f in forecasts),change_amount=sum(f['change_amount'] for f in forecasts),total=sum(f['total'] for f in forecasts),previous_date=prior_dates[0],time=times[0],basis='复用个股历史成交轮廓法，沪深分别估算再相加；收盘为实际值')
    except Exception as e:result['forecast']=dict(available=False,reason=str(e))
    return result


def breadth():
    raw=get_text('https://legulegu.com/stockdata/market-activity')
    m=re.search(r'<meta name="description" content="([^"]+)"',raw)
    if not m:raise ValueError('市场统计格式变化')
    s=m[1];date=re.search(r'\d{4}-\d{2}-\d{2}',s);up=re.search(r'(\d+)家上涨',s);down=re.search(r'(\d+)家下跌',s)
    if not(date and up and down) or int(up[1])+int(down[1])<100:raise ValueError('市场统计缺失')
    return dict(up=int(up[1]),down=int(down[1]),date=date[0],source='乐咕乐股',scope='来源网站A股统计，平盘与停牌未计入涨跌',timestamp_precision='date')

def sectors():
    raw=get_text('https://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php','gbk')
    data=json.loads(raw[raw.index('{'):raw.rindex('}')+1]);rows=[]
    for v in data.values():
        f=v.split(',');change=float(f[5])
        if f[0]=='new_stock':continue
        if not math.isfinite(change):continue
        rows.append(dict(code=f[0],name=f[1],change_pct=change,count=int(f[2])))
    if len(rows)<10:raise ValueError('行业列表不完整')
    rows.sort(key=lambda r:r['change_pct'],reverse=True)
    return dict(leaders=rows[:5],laggards=rows[-5:][::-1],count=len(rows),source='新浪行业分类',scope='新浪行业平均涨跌幅，不等于行业指数收益',timestamp_precision='unavailable')

class MarketContext:
    def __init__(self,store=None):self.display=ReadCache(store);self.lock=threading.Lock();self.cached=None;self.at=0;self.quote_lock=threading.Lock();self.quote_cache=None;self.quote_at=0
    def saved_quotes(self):
        if not self.display.store:return None
        rows=[];known=False
        for code,name in BENCHMARKS.items():
            q=self.display.store.cache(code).get('quote',{})
            try:
                if min(q['price'],q['previous'])<=0:raise ValueError('bad quote')
                rows.append(dict(symbol=code,name=name,price=q['price'],change_pct=(q['price']/q['previous']-1)*100,timestamp=q['timestamp']));known=True
            except (KeyError,TypeError,ValueError):rows.append(dict(symbol=code,name=name,price=None,change_pct=None,timestamp=''))
        return dict(rows=rows,source='本机已保存指数报价',data_as_of=max(r['timestamp'] for r in rows),partial=True) if known else None
    def quotes(self):
        with self.quote_lock:
            if self.quote_cache and time.monotonic()-self.quote_at<30:return self.quote_cache
            result=self.display.fetch('benchmark-quotes-v2',lambda:indices(False),fallback=self.saved_quotes);self.quote_cache=result;self.quote_at=time.monotonic();return result
    def get(self):
        with self.lock:
            if self.cached and time.monotonic()-self.at<60:return self.cached
            result={'fetched_at':now_cn().isoformat(),'sections':{}}
            def read(item):
                name,fn=item
                try:return name,dict(available=True,**self.display.fetch('context-v2:'+name,fn,60))
                except Exception as e:return name,dict(available=False,error=str(e))
            with ThreadPoolExecutor(max_workers=3) as pool:
                for name,value in pool.map(read,[('indices',indices),('breadth',breadth),('sectors',sectors)]):result['sections'][name]=value
            self.cached=result;self.at=time.monotonic();return result
