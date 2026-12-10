"""Read-only chart/data contract plus explicit percentage alert rules."""
import json,math,time,threading,uuid
from datetime import datetime,timedelta
from statistics import mean,pstdev
from .market import CN,now_cn,get_text,symbol_for,validate_prices,quote_ready,session

PERIODS=('intraday','1','5','15','30','60','day','week','month')
INDICATORS=('MA','BOLL','VOL','MACD','RSI','KDJ','ATR','CCI','ROC','OBV')

def aggregate(bars,period):
    if period not in ('week','month'):return bars
    groups={}
    for b in bars:
        d=datetime.fromisoformat(b['date'][:10]);key=d.strftime('%Y-%m') if period=='month' else (d-timedelta(days=d.weekday())).date().isoformat()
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
    def __init__(self,monitor):self.monitor=monitor;self.cache={};self.lock=threading.RLock()
    def bars(self,code,period='day',adjust='qfq'):
        symbol=symbol_for(code)
        if period not in PERIODS or adjust not in ('qfq','hfq','none'):raise ValueError('周期或复权参数无效。')
        key=(code,period,adjust)
        with self.lock:
            old=self.cache.get(key)
            if old and time.monotonic()-old[0]<30:return old[1]
        actual=adjust;rows=[]
        if period=='intraday':
            data=json.loads(get_text('https://web.ifzq.gtimg.cn/appstock/app/minute/query?code='+symbol))['data'][symbol]['data'];day=data['date'];day=day[:4]+'-'+day[4:6]+'-'+day[6:] if '-' not in day else day
            lastvol=0;lastprice=None
            for raw in data.get('data',[]):
                f=raw.split();price=float(f[1]);total=float(f[2]);stamp=day+'T'+f[0][:2]+':'+f[0][2:]+':00+08:00'
                rows.append(dict(date=stamp[:16],timestamp=int(datetime.fromisoformat(stamp).timestamp()*1000),open=price if lastprice is None else lastprice,close=price,high=max(price,lastprice or price),low=min(price,lastprice or price),volume=max(0,total-lastvol),average=float(f[3])/(total*100) if len(f)>3 and total else None))
                lastvol=total;lastprice=price
            actual='none';kind='分时采样（非分钟OHLC）'
        else:
            if period.isdigit():
                field='m'+period;raw=json.loads(get_text('https://ifzq.gtimg.cn/appstock/app/kline/mkline?param='+symbol+','+field+',,320'))['data'][symbol];source=raw.get(field,[]);actual='none';kind=period+'分钟K'
            else:
                suffix='' if adjust=='none' else adjust
                raw=json.loads(get_text('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param='+symbol+',day,,,640,'+suffix))['data'][symbol];field=suffix+'day' if suffix and raw.get(suffix+'day') else 'day';source=raw.get(field,[]);actual=adjust if field!='day' else 'none';kind={'day':'日K','week':'周K','month':'月K'}[period]
            for f in source:
                date=f[0]
                stamp=datetime.strptime(date,'%Y%m%d%H%M').replace(tzinfo=CN) if period.isdigit() else datetime.strptime(date,'%Y-%m-%d').replace(hour=15,tzinfo=CN)
                row=dict(date=stamp.isoformat()[:16],timestamp=int(stamp.timestamp()*1000),open=float(f[1]),close=float(f[2]),high=float(f[3]),low=float(f[4]),volume=float(f[5]));validate_prices(row);rows.append(row)
            if period in ('day','week','month') and actual in ('qfq','none'):
                q=self.monitor.store.cache(code).get('quote')
                prior=[b for b in rows if q and b['date'][:10]<q['date']]
                if q and prior and rows[-1]['date'][:10]==q['date'] and abs(prior[-1]['close']-q['previous'])<0.00051:
                    # The daily endpoint rounds the live bar to two decimals. Quote OHLC retains ETF precision.
                    rows[-1].update(open=q['open'],high=q['high'],low=q['low'],close=q['price'],volume=q['volume'],quote_time=q['timestamp'])
            rows=aggregate(rows,period)
        if not rows:raise ValueError('该周期暂无可用行情。')
        if any(rows[i]['timestamp']>=rows[i+1]['timestamp'] for i in range(len(rows)-1)):raise ValueError('行情时间顺序异常。')
        for row in rows:validate_prices(row)
        result=dict(code=code,period=period,kind=kind,adjust=actual,requested_adjust=adjust,source='腾讯公开行情',fetched_at=now_cn().isoformat(),bars=rows,indicators=indicators(rows),volume_unit='手',last_bar_may_be_incomplete=True)
        with self.lock:self.cache[key]=(time.monotonic(),result)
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
