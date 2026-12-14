"""Read-only chart/data contract plus explicit percentage alert rules."""
import json,math,time,threading,uuid
from datetime import datetime,timedelta
from urllib.request import Request,urlopen
from urllib.parse import urlencode
from statistics import mean,pstdev,median
from .auction import fetch_tdx
from .read_cache import ReadCache
from .market import INDEXES,CN,now_cn,get_text,symbol_for,validate_prices,quote_ready,session,minute_samples,daily_bars

PERIODS=('intraday','1','5','15','30','60','day','week','month','year')
INDICATORS=('MA','BOLL','VOL','MACD','RSI','KDJ','ATR','CCI','ROC','OBV')

def aggregate(bars,period):
    if period not in ('week','month','year'):return bars
    groups={}
    for b in bars:
        d=datetime.fromisoformat(b['date'][:10]);key=d.strftime('%Y') if period=='year' else d.strftime('%Y-%m') if period=='month' else (d-timedelta(days=d.weekday())).date().isoformat()
        if key not in groups:groups[key]={**b,'start_date':b['date']}
        else:
            g=groups[key];g.update(close=b['close'],high=max(g['high'],b['high']),low=min(g['low'],b['low']),volume=g['volume']+b['volume'],date=b['date'],timestamp=b['timestamp'])
    return list(groups.values())

def indicators(bars):
    c=[b['close'] for b in bars];v=[b['volume'] for b in bars];out=[];e12=e26=dea=None;k=d=50.;obv=0.;gain=loss=atr=None;trs=[];diffs=[];typical=[]
    for i,b in enumerate(bars):
        vals={n:{} for n in INDICATORS}
        for n in (5,10,20,60):
            if i+1>=n:vals['MA']['ma'+str(n)]=mean(c[i-n+1:i+1])
        if i>=19:
            mid=mean(c[i-19:i+1]);sd=pstdev(c[i-19:i+1]);vals['BOLL']=dict(mid=mid,upper=mid+2*sd,lower=mid-2*sd)
        vals['VOL']={'volume':v[i]}
        for n in (5,10):
            if i+1>=n:vals['VOL']['ma'+str(n)]=mean(v[i-n+1:i+1])
        e12=c[i] if e12 is None else e12+(c[i]-e12)*2/13;e26=c[i] if e26 is None else e26+(c[i]-e26)*2/27
        dif=e12-e26;dea=dif if dea is None else dea+(dif-dea)*2/10
        if i>=25:vals['MACD']=dict(dif=dif,dea=dea,hist=2*(dif-dea))
        change=c[i]-c[i-1] if i else 0
        if i:diffs.append(change)
        if i==14:gain=mean(max(x,0) for x in diffs);loss=mean(max(-x,0) for x in diffs)
        elif i>14:gain=(gain*13+max(change,0))/14;loss=(loss*13+max(-change,0))/14
        if gain is not None:vals['RSI']['rsi']=100*gain/(gain+loss) if gain+loss else 50
        if i>=8:
            hh=max(x['high'] for x in bars[i-8:i+1]);ll=min(x['low'] for x in bars[i-8:i+1]);rsv=100*(c[i]-ll)/(hh-ll) if hh>ll else 50
            k=(2*k+rsv)/3;d=(2*d+k)/3;vals['KDJ']=dict(k=k,d=d,j=3*k-2*d)
        tr=max(b['high']-b['low'],abs(b['high']-c[i-1]) if i else 0,abs(b['low']-c[i-1]) if i else 0);trs.append(tr)
        if i==13:atr=mean(trs)
        elif i>13:atr=(atr*13+tr)/14
        if atr is not None:vals['ATR']['atr']=atr
        typical.append((b['high']+b['low']+b['close'])/3)
        if i>=19:
            window=typical[-20:];avg=mean(window);dev=mean(abs(x-avg) for x in window);vals['CCI']['cci']=(typical[-1]-avg)/(.015*dev) if dev else 0
        if i>=12:vals['ROC']['roc']=(c[i]/c[i-12]-1)*100
        if i:obv+=v[i]*(1 if change>0 else -1 if change<0 else 0)
        vals['OBV']['obv']=obv;out.append(dict(timestamp=b['timestamp'],values=vals))
    return out

def statistics(bars,start=None,end=None):
    selected=[b for b in bars if (not start or b['date'][:10]>=start) and (not end or b['date'][:10]<=end)]
    if len(selected)<2:raise ValueError('区间至少需要两根行情。')
    peak=selected[0]['close'];dd=0
    for b in selected:
        peak=max(peak,b['close']);dd=min(dd,b['close']/peak-1)
    return dict(start=selected[0]['date'],end=selected[-1]['date'],count=len(selected),change_pct=(selected[-1]['close']/selected[0]['close']-1)*100,max_drawdown_pct=dd*100,volume_lots=sum(b['volume'] for b in selected),basis='首根收盘至末根收盘；回撤按收盘序列')

class Desk:
    def __init__(self,monitor):self.monitor=monitor;self.cache={};self.lock=threading.RLock();self.auction_lock=threading.RLock();self.display=ReadCache(monitor.store if monitor else None)
    def bars(self,code,period='day',adjust='qfq'):
        symbol_for(code)
        if period not in PERIODS or adjust not in ('qfq','hfq','none'):raise ValueError('周期或复权参数无效。')
        return self.display.fetch('chart:'+code+':'+period+':'+adjust,lambda:self._load_bars(code,period,adjust),fallback=lambda:self._saved_history(code,period,adjust),
                                  accept_cached=(lambda d:len(d.get('bars',[]))>1) if code in INDEXES and period in ('day','week','month','year') else None)
    def _index_history(self,code):
        """Display-only index fallback. The index itself has no adjustment basis."""
        try:
            if code=='bj899050':
                raise ValueError('北证50的腾讯日线数据不完整')
            rows=daily_bars(code,'none',640,get_text)
            if len(rows)<2:raise ValueError('指数历史日线不足')
            return dict(bars=rows,source='腾讯公开行情')
        except (ValueError,TypeError,KeyError,IndexError):
            market='1' if code.startswith('sh') else '0'
            params=dict(secid=market+'.'+code[-6:],klt=101,fqt=0,lmt=640,end='20500101',
                        fields1='f1,f2,f3',fields2='f51,f52,f53,f54,f55,f56')
            payload=json.loads(get_text('https://push2his.eastmoney.com/api/qt/stock/kline/get?'+urlencode(params)))
            data=payload.get('data') or {}
            if str(data.get('code'))!=code[-6:]:raise ValueError('指数历史行情代码不匹配')
            rows=[]
            for line in data.get('klines',[]):
                day,op,close,high,low,volume=line.split(',')
                datetime.strptime(day,'%Y-%m-%d')
                row=dict(date=day,open=float(op),close=float(close),high=float(high),low=float(low),volume=float(volume),price_basis='day')
                validate_prices(row);rows.append(row)
            dates=[row['date'] for row in rows]
            if len(dates)<2 or dates!=sorted(set(dates)):raise ValueError('指数历史日线不足或日期异常')
            return dict(bars=rows,source='东方财富 · 指数日线')

    def _saved_history(self,code,period,adjust):
        if not self.monitor or period not in ('day','week','month','year') or adjust=='hfq':return None
        old=self.monitor.store.cache(code);history=old.get('bars',[])
        # Only explicitly known qfq daily history; never synthesize intraday data.
        basis='qfqday' if adjust=='qfq' and any(b.get('price_basis')=='qfqday' for b in history) else 'day'
        history=[b for b in history if b.get('price_basis')==basis]
        actual='qfq' if basis=='qfqday' else 'none'
        if not history:return None
        rows=[]
        for b in history:
            validate_prices(b);stamp=datetime.strptime(b['date'][:10],'%Y-%m-%d').replace(hour=15,tzinfo=CN)
            rows.append({**b,'date':stamp.isoformat()[:16],'timestamp':int(stamp.timestamp()*1000)})
        if any(rows[i]['timestamp']>=rows[i+1]['timestamp'] for i in range(len(rows)-1)):return None
        rows=aggregate(rows,period)
        return dict(code=code,period=period,kind={'day':'日K','week':'周K','month':'月K','year':'年K'}[period],adjust=actual,requested_adjust=adjust,source='腾讯公开日线 · 已保存历史',fetched_at=None,data_as_of=rows[-1]['date'],bars=rows,indicators=indicators(rows),volume_unit='手',last_bar_may_be_incomplete=True)
    def quote(self,code):
        symbol_for(code)
        def fallback():
            q=self.monitor.store.cache(code).get('quote')
            return {**q,'data_as_of':q['timestamp']} if q else None
        return self.display.fetch('quote:'+code,lambda:self.monitor.market.quote(code),fallback=fallback)
    def intraday(self,code):
        symbol_for(code)
        def load():
            d=self.monitor.market.intraday(code);q=self.monitor.store.cache(code).get('quote',{})
            if q.get('date')==d['date']:d['previous']=q['previous']
            d['data_as_of']=d['date']+'T'+d['points'][-1]['time'];d['fetched_at']=now_cn().isoformat();return d
        def fallback():
            for adjust in ('qfq','none','hfq'):
                d=self.display.peek('chart:'+code+':intraday:'+adjust)
                if d:
                    return dict(date=d['bars'][0]['date'][:10],points=[dict(time=b['date'][11:16],price=b['close']) for b in d['bars']],source=d['source'],previous=d.get('previous'),fetched_at=d.get('fetched_at'),data_as_of=d.get('data_as_of'))
        return self.display.fetch('spark:'+code,load,fallback=fallback)
    def _load_bars(self,code,period='day',adjust='qfq'):

        symbol=symbol_for(code)
        if period not in PERIODS or adjust not in ('qfq','hfq','none'):raise ValueError('周期或复权参数无效。')
        key=(code,period,adjust)
        actual=adjust;rows=[];label='腾讯公开行情'
        if period=='intraday':
            provider=getattr(self.monitor,'market',None)
            data=provider.samples(code) if hasattr(provider,'samples') else minute_samples(code,get_text);day=data['date']
            lastvol=0;lastprice=None
            for p in data['points']:
                price=p['price'];total=p['total_volume'];stamp=day+'T'+p['time']+':00+08:00'
                rows.append(dict(date=stamp[:16],timestamp=int(datetime.fromisoformat(stamp).timestamp()*1000),open=price if lastprice is None else lastprice,close=price,high=max(price,lastprice or price),low=min(price,lastprice or price),volume=max(0,total-lastvol),average=p['amount']/(total*100) if p['amount'] is not None and total else None))
                lastvol=total;lastprice=price
            actual='none';kind='分时采样（非分钟OHLC）'
        else:
            if period.isdigit():
                field='m'+period;raw=json.loads(get_text('https://ifzq.gtimg.cn/appstock/app/kline/mkline?param='+symbol+','+field+',,320'))['data'][symbol];source=raw.get(field,[]);actual='none';kind=period+'分钟K'
            else:
                if code in INDEXES:
                    data=self.display.fetch('index-daily:'+code,lambda:self._index_history(code))
                    source=data['bars'];label=data['source'];actual='none'
                    if data.get('stale'):raise ValueError(data['refresh_error'])
                else:
                    source=daily_bars(code,adjust,640,get_text)
                    actual=adjust if source[0]['price_basis']!='day' else 'none'
                kind={'day':'日K','week':'周K','month':'月K','year':'年K'}[period]
            for f in source:
                date=f[0] if period.isdigit() else f['date']
                stamp=datetime.strptime(date,'%Y%m%d%H%M').replace(tzinfo=CN) if period.isdigit() else datetime.strptime(date,'%Y-%m-%d').replace(hour=15,tzinfo=CN)
                row=dict(date=stamp.isoformat()[:16],timestamp=int(stamp.timestamp()*1000),**({k:f[k] for k in ('open','close','high','low','volume')} if not period.isdigit() else dict(open=float(f[1]),close=float(f[2]),high=float(f[3]),low=float(f[4]),volume=float(f[5]))));validate_prices(row);rows.append(row)
            if period in ('day','week','month','year') and actual in ('qfq','none'):
                q=self.monitor.store.cache(code).get('quote')
                prior=[b for b in rows if q and b['date'][:10]<q['date']]
                if q and prior and rows[-1]['date'][:10]==q['date'] and abs(prior[-1]['close']-q['previous'])<0.00051:
                    # The daily endpoint rounds the live bar to two decimals. Quote OHLC retains ETF precision.
                    rows[-1].update(open=q['open'],high=q['high'],low=q['low'],close=q['price'],volume=q['volume'],quote_time=q['timestamp'])
            rows=aggregate(rows,period)
        if not rows:raise ValueError('该周期暂无可用行情。')
        if any(rows[i]['timestamp']>=rows[i+1]['timestamp'] for i in range(len(rows)-1)):raise ValueError('行情时间顺序异常。')
        for row in rows:validate_prices(row)
        result=dict(code=code,period=period,kind=kind,adjust=actual,requested_adjust=adjust,source=label,fetched_at=now_cn().isoformat(),bars=rows,indicators=indicators(rows),volume_unit='手',last_bar_may_be_incomplete=True)
        if period=='intraday':
            q=self.monitor.store.cache(code).get('quote',{}) if self.monitor else {}
            if q.get('date')==rows[-1]['date'][:10]:result['previous']=q['previous']
        result['data_as_of']=rows[-1]['date']
        return result
    def overview(self,code):
        symbol_for(code);key='overview:'+code;old=self.display.peek(key)
        try:
            result=self._load_overview(code)
            if (result.get('errors') or result.get('stale')) and old:
                return {**old,'stale':True,'refresh_error':'部分统计更新失败，保留上次记录','last_attempt_at':now_cn().isoformat()}
            if not result.get('errors') and not result.get('stale'):self.display.save(key,result)
            return result
        except Exception as e:
            if old:return {**old,'stale':True,'refresh_error':str(e),'last_attempt_at':now_cn().isoformat()}
            raise
    def _load_overview(self,code):

        symbol=symbol_for(code);q=self.monitor.store.cache(code).get('quote')
        if not q or not any(w['code']==code for w in self.monitor.store.watches()):q=self.quote(code)
        result=dict(code=code,date=q['date'],quote=q,returns={},activity=None,errors={})
        try:
            d=self.bars(code,'day','qfq');bars=d['bars'];result.update(stale=bool(d.get('stale') or q.get('stale')),data_as_of=d.get('data_as_of'))
            if bars[-1]['date'][:10]!=q['date']:raise ValueError('日线与报价日期未对齐。')
            if len(bars)<2 or abs(bars[-2]['close']-q['previous'])>=0.00051:raise ValueError('近期涨幅的复权基准尚未对齐。')
            aligned=bars[:-1]+[{**bars[-1],'close':q['price'],'date':q['timestamp']}]
            result['returns']=trailing_returns(aligned)
            for value in result['returns'].values():value['basis']=('前复权' if d['adjust']=='qfq' else '不复权')+'收盘，末根为记录时最新价'
            prior=bars[-2]['date'][:10] if len(bars)>1 else None
        except Exception as e:
            result['errors']['returns']=str(e);prior=None
        try:
            key=('activity',code);old=self.cache.get(key)
            if old and time.monotonic()-old[0]<30:payload=old[1]
            else:
                payload=json.loads(get_text('https://web.ifzq.gtimg.cn/appstock/app/day/query?code='+symbol))
                self.cache[key]=(time.monotonic(),payload)
            if not prior:raise ValueError('缺少上一交易日基准。')
            result['activity']=same_time_amount(payload,symbol,q,prior)
            result['activity']['forecast']=forecast_amount(payload,symbol,result['activity'])
        except Exception as e:result['errors']['activity']=str(e)
        return result
    def auction(self,code):
        symbol_for(code);key=('auction',code);now=now_cn()
        path=self.monitor.store.directory/'auction'/f'{code}.json' if self.monitor else None
        def valid(d):
            if d['code']!=code or d['date']!=now.date().isoformat() or not d['points']:return False
            if not math.isfinite(d['previous']) or d['previous']<=0:return False
            last=''
            for p in d['points']:
                if p['timestamp']<=last or p['timestamp'][:10]!=d['date'] or not '09:15'<=p['time']<'09:30' or not math.isfinite(p['price']) or p['price']<=0:return False
                last=p['timestamp']
            q=self.monitor.store.cache(code).get('quote') if self.monitor else None
            return not q or (q['date']==d['date'] and abs(q['previous']-d['previous'])<.0006)
        def complete(d):return (d.get('complete') or d['points'][-1]['time']=='09:29') and now.strftime('%H:%M')>='09:30'
        # Serialize cold loads so refreshes cannot create competing source attempts.
        with self.auction_lock:
            old=self.cache.get(key)
            if old and valid(old[1]) and (complete(old[1]) or time.monotonic()-old[0]<30):return old[1]
            if path and path.exists():
                try:
                    saved=json.loads(path.read_text(encoding='utf-8'))
                    if valid(saved) and complete(saved):
                        saved['cache']='disk';self.cache[key]=(time.monotonic(),saved);return saved
                except (OSError,ValueError,KeyError,TypeError):pass
            failed=self.cache.get(('auction_error',code))
            if failed and time.monotonic()-failed[0]<30:raise OSError(failed[1])
            errors=[];result=None
            params=dict(fields1='f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13',fields2='f51,f52,f53,f54,f55,f56,f57,f58',ndays='1',iscr='1',iscca='0',secid=('1.' if symbol_for(code).startswith('sh') else '0.')+code)
            req=Request('https://push2.eastmoney.com/api/qt/stock/trends2/get?'+urlencode(params),headers={'User-Agent':'Mozilla/5.0','Referer':'https://quote.eastmoney.com/'})
            try:
                with urlopen(req,timeout=4) as r:result=normalize_auction(json.loads(r.read(4000000)),code)
                if not valid(result):raise ValueError('日期或昨收不匹配')
            except Exception as e:
                errors.append('东方财富: '+type(e).__name__+': '+str(e));result=None
            if result is None:
                try:
                    result=fetch_tdx(code)
                    if not valid(result):raise ValueError('日期或昨收不匹配')
                except Exception as e:
                    errors.append('通达信: '+type(e).__name__+': '+str(e));result=None
            if result is None:
                error='；'.join(errors);self.cache[('auction_error',code)]=(time.monotonic(),error)
                raise OSError(error)
            result['source_errors']=errors;result['cache']='live';result['complete']=complete(result)
            self.cache[key]=(time.monotonic(),result)
            if path and result['complete']:
                try:
                    path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_suffix('.tmp')
                    temp.write_text(json.dumps(result,ensure_ascii=False),encoding='utf-8');temp.replace(path)
                except OSError:pass # A read-only disk must not discard a verified live response.
            return result
    def interval(self,code,period='day',adjust='qfq',start=None,end=None):
        for date in (start,end):
            if date:datetime.strptime(date,'%Y-%m-%d')
        if start and end and start>end:raise ValueError('开始日期不能晚于结束日期。')
        data=self.bars(code,period,adjust)
        return {**statistics(data['bars'],start,end),'source':data['source'],'adjust':data['adjust'],'available_start':data['bars'][0]['date'],'available_end':data['bars'][-1]['date']}
    def alerts(self):return self.monitor.store.setting('price_alerts',[])
    def set_alert(self,data):
        code=str(data.get('code',''));symbol_for(code)
        if not any(w['code']==code for w in self.monitor.store.watches()):raise ValueError('先加入自选。')
        if data.get('delete'):
            rules=[r for r in self.alerts() if not (r['code']==code and r['id']==data.get('id'))]
        else:
            value=data.get('value');direction=data.get('direction');expires=data.get('expires')
            if type(value) not in (float,int) or not math.isfinite(value) or not -50<=value<=50 or direction not in ('above','below'):raise ValueError('涨跌幅须在−50%至50%之间，并选择达到/跌至。')
            if not isinstance(expires,str):raise ValueError('请选择提醒有效期。')
            expiry=datetime.strptime(expires,'%Y-%m-%d').date()
            if expiry<now_cn().date() or (expiry-now_cn().date()).days>366:raise ValueError('有效期需在今天至一年内。')
            rules=self.alerts()
            if len(rules)>=60:raise ValueError('最多60条条件提醒。')
            rules.append(dict(id=uuid.uuid4().hex,code=code,value=value,direction=direction,expires=expires,created=now_cn().isoformat(),last_day=None))
        self.monitor.store.set_setting('price_alerts',rules);return rules
    def evaluate_alerts(self,code,q,now):
        if not self.monitor.store.setting('enabled',True) or session(now)!='intraday' or not quote_ready(q,now)[0]:return
        rules=self.alerts();changed=False
        for r in rules:
            if r['code']!=code or r['expires']<now.date().isoformat() or r['last_day']==now.date().isoformat():continue
            value=(q['price']/q['previous']-1)*100
            if (r['direction']=='above' and value>=r['value']) or (r['direction']=='below' and value<=r['value']):
                body=f"{q['name']} {code}\n日内涨跌幅 {value:+.2f}%，已{'达到' if r['direction']=='above' else '跌至'} {r['value']:+.2f}%\n行情时间 {q['timestamp']}；相对昨收；此为条件通知，不是买卖指令。"
                self.monitor.notify_event(code,'涨跌幅条件',body,'price:'+r['id']+':'+now.date().isoformat(),True)
                r['last_day']=now.date().isoformat();changed=True
        if changed:self.monitor.store.set_setting('price_alerts',rules)


def normalize_auction(payload,code):
    data=payload.get('data') or {}
    if data.get('code')!=code:raise ValueError('竞价代码不匹配。')
    previous=float(data.get('preClose',0))
    if not math.isfinite(previous) or previous<=0:raise ValueError('竞价昨收无效。')
    points=[];reported=None;trades=[];day=None
    for raw in data.get('trends',[]):
        f=raw.split(',');stamp=datetime.strptime(f[0],'%Y-%m-%d %H:%M').replace(tzinfo=CN)
        if not '09:15'<=stamp.strftime('%H:%M')<'09:30':continue
        date=stamp.date().isoformat()
        if day and day!=date:raise ValueError('竞价日期混杂。')
        day=date;price=float(f[2]);volume=float(f[5]);amount=float(f[6])
        if any(not math.isfinite(x) for x in (price,volume,amount)) or price<=0 or min(volume,amount)<0:raise ValueError('竞价数据无效。')
        point=dict(timestamp=stamp.isoformat(),time=stamp.strftime('%H:%M'),price=price,change_pct=(price/previous-1)*100)
        if points and point['timestamp']<=points[-1]['timestamp']:raise ValueError('竞价时间顺序异常。')
        points.append(point)
        if volume>0 and amount>0:
            trades.append(dict(reported_at=stamp.isoformat(),price=amount/(volume*100),volume_lots=volume,amount=amount))
    if not points:raise ValueError('当前数据源没有返回竞价时段记录。')
    if trades:
        total_volume=sum(t['volume_lots'] for t in trades);total_amount=sum(t['amount'] for t in trades)
        reported=dict(reported_at=trades[-1]['reported_at'],price=total_amount/(total_volume*100),volume_lots=total_volume,amount=total_amount)
    return dict(code=code,date=day,previous=previous,points=points,reported_trade=reported,trade_records=trades,source='东方财富公开盘前分时',fetched_at=now_cn().isoformat(),note='分钟采样参考价，不是逐笔撮合；成交时刻按源记录显示，未提供虚拟匹配量和未匹配量。')


def trailing_returns(bars):
    return {str(n):dict(change_pct=(bars[-1]['close']/bars[-1-n]['close']-1)*100,start=bars[-1-n]['date'],end=bars[-1]['date'],basis='前复权收盘，末根为当日最新价') for n in (5,20) if len(bars)>n}

def same_time_amount(payload,symbol,quote,prior):
    days=payload.get('data',{}).get(symbol,{}).get('data',[]);series={}
    for day in days:
        date=datetime.strptime(day['date'],'%Y%m%d').date().isoformat()
        if date not in (quote['date'],prior):continue
        points={};last=-1;last_time=''
        for raw in day['data']:
            f=raw.split();tm=f[0]
            if not ('0930'<=tm<='1130' or '1300'<=tm<='1500'):continue
            amount=float(f[3])
            if not math.isfinite(amount) or amount<last or tm<=last_time:raise ValueError('累计成交额或时间异常。')
            points[tm]=amount;last=amount;last_time=tm
        series[date]=points
    current=series.get(quote['date'],{});previous=series.get(prior,{})
    limit=quote['timestamp'][11:16].replace(':','')
    available=sorted(t for t in current if t<=limit)
    if not available:raise ValueError('尚无可比较的盘中成交额。')
    tm=available[-1]
    if tm not in previous or previous[tm]<=0:raise ValueError('缺少昨日同一分钟成交额。')
    expected=min(limit,'1500')
    if '1130'<expected<'1300':expected='1130'
    mins=lambda t:int(t[:2])*60+int(t[2:])
    if mins(expected)-mins(tm)>3:raise ValueError('成交额数据延迟。')
    return dict(change_pct=(current[tm]/previous[tm]-1)*100,change_amount=current[tm]-previous[tm],current_amount=current[tm],previous_amount=previous[tm],date=quote['date'],previous_date=prior,time=tm[:2]+':'+tm[2:],source='腾讯五日分时累计成交额',basis='同一时刻累计成交额比较，含开盘成交；不是全天预测')


def forecast_amount(payload,symbol,activity):
    """Estimate by past intraday profiles, excluding today's eventual full total."""
    tm=activity['time'].replace(':','');day=activity['date'];prior=activity['previous_date']
    profiles=[];yesterday=None
    for d in payload.get('data',{}).get(symbol,{}).get('data',[]):
        date=datetime.strptime(d['date'],'%Y%m%d').date().isoformat()
        if date>=day:continue
        points={};last=-1;last_time='';valid=True
        for raw in d['data']:
            f=raw.split();t=f[0]
            if not ('0930'<=t<='1130' or '1300'<=t<='1500'):continue
            amount=float(f[3])
            if not math.isfinite(amount) or amount<last or t<=last_time:valid=False;break
            points[t]=amount;last=amount;last_time=t
        total=points.get('1500',0)
        if not valid or total<=0:continue
        if date==prior:yesterday=total
        if points.get(tm,0)>0:profiles.append(dict(date=date,fraction=points[tm]/total))
    if not yesterday:return dict(available=False,reason='缺少昨日全天成交额')
    current=activity['current_amount']
    if tm=='1500':return dict(available=True,total=current,change_amount=current-yesterday,previous_total=yesterday,actual=True,samples=0,basis='收盘实际成交额对比昨日全天')
    if tm<'1000' or len(profiles)<3:return dict(available=False,reason='10:00起且至少3个完整历史日才估算',samples=len(profiles))
    fraction=median(p['fraction'] for p in profiles);total=current/fraction
    candidates=[current/p['fraction'] for p in profiles]
    return dict(available=True,total=total,change_amount=total-yesterday,previous_total=yesterday,actual=False,samples=len(profiles),profiles=profiles,low=min(candidates),high=max(candidates),basis='当前累计额 ÷ 过去完整交易日同刻成交占全天比例的中位数；范围为历史轮廓敏感性，不是概率区间')
