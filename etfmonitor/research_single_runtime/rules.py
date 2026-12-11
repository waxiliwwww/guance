"""Frozen batch of causal daily rules; the same functions serve simulation and monitoring."""
import numpy as np
import pandas as pd
import backtest as bt
BASE_LOAD=bt.load;BASE_DECIDE=bt.decide

def rma(series,n):
    a=np.asarray(series,dtype=float);out=np.full(len(a),np.nan);valid=np.flatnonzero(np.isfinite(a))
    if len(valid)<n:return pd.Series(out,index=series.index)
    j=valid[n-1];out[j]=np.mean(a[valid[:n]])
    for i in range(j+1,len(a)):out[i]=(out[i-1]*(n-1)+a[i])/n
    return pd.Series(out,index=series.index)

def features(bars):
    a=pd.DataFrame(bars);prev=a.close.shift();tr=pd.concat([a.high-a.low,(a.high-prev).abs(),(a.low-prev).abs()],axis=1).max(axis=1)
    a['atr14']=rma(tr,14)
    for n in [10,20,40]:a['ema'+str(n)]=a.close.ewm(span=n,adjust=False).mean()
    delta=a.close.diff();gain=rma(delta.clip(lower=0),14);loss=rma((-delta).clip(lower=0),14);a['rsi14']=100-100/(1+gain/loss);a.loc[(loss==0)&(gain==0),'rsi14']=50
    up=a.high.diff();down=-a.low.diff();plus=rma(up.where((up>down)&(up>0),0.),14)/a.atr14;minus=rma(down.where((down>up)&(down>0),0.),14)/a.atr14
    a['adx14']=rma((100*(plus-minus).abs()/(plus+minus)).fillna(0),14)
    a['high55']=a.high.rolling(55).max().shift();a['low20']=a.low.rolling(20).min().shift();a['slope60']=a.ma60/a.ma60.shift(5)-1
    for n in [20,120]:a['mom'+str(n)]=a.close/a.close.shift(n)-1
    a['eff20']=(a.close-a.close.shift(20)).abs()/a.close.diff().abs().rolling(20).sum()
    a['ibs']=(a.close-a.low)/(a.high-a.low);a['width']=4*a.std20/a.ma20;a['previous_width']=a.width.shift();a['prior_width_median']=a.width.rolling(120).median().shift()
    a['three_down']=(a.close<a.close.shift())&(a.close.shift()<a.close.shift(2))&(a.close.shift(2)<a.close.shift(3));a['previous_rsi14']=a.rsi14.shift();a['previous_high']=a.high.shift()
    return a.to_dict('records')

def load(code,raw_override=None):return features(BASE_LOAD(code,raw_override))

def decide(name,bars,i,held,age,entry,extra):
    b=bars[i];c=b['close'];atr=b['atr14']
    if not held:extra.pop('peak',None)
    else:extra['peak']=max(extra.get('peak',entry),c)
    peak=extra.get('peak',c);stop=c<entry-3*atr
    if name in ['buy_hold','rsi2_trend','boll20']:return BASE_DECIDE(name,bars,i,held,age,entry,extra)
    if name=='ema10_40':return float(c>b['ema10']>b['ema40']) if not held else float(c>=b['ema40'])
    if name=='donchian55_20':return float(c>b['high55']) if not held else float(not(c<b['low20'] or c<peak-3*atr or age>=60))
    if name=='keltner_break':return float(c>b['ema20']+2*atr and b['slope60']>0) if not held else float(not(c<b['ema20'] or c<peak-3*atr or age>=40))
    if name=='boll_break':return float(c>b['ma20']+2*b['std20'] and b['slope60']>0) if not held else float(not(c<b['ma20'] or age>=30))
    if name=='rsi2_unfiltered':return float(b['rsi2']<5) if not held else float(not(b['rsi2']>60 or age>=5))
    if name=='rsi14_rebound':return float(b['previous_rsi14']<30<=b['rsi14']) if not held else float(not(b['rsi14']>55 or age>=15 or stop))
    if name=='zscore_trend':return float(c>b['ma200'] and c<b['ma20']-1.5*b['std20']) if not held else float(not(c>=b['ma20'] or age>=10 or stop))
    if name=='three_down_trend':return float(b['three_down'] and c>b['ma200']) if not held else float(not(c>b['ma5'] or age>=10 or stop))
    if name=='ibs_reversal':return float(b['ibs']<.2 and c>b['ma200']) if not held else float(not(c>b['previous_high'] or age>=5 or stop))
    if name=='range_rsi':return float(b['adx14']<20 and b['rsi14']<30) if not held else float(not(b['rsi14']>55 or age>=10 or stop))
    if name=='squeeze_break':return float(b['previous_width']<b['prior_width_median'] and c>b['high20']) if not held else float(not(c<b['ema20'] or age>=20 or c<peak-3*atr))
    if name=='dual_momentum':return float(b['mom20']>0 and b['mom120']>0) if i%5==0 else None
    if name=='trend_pullback':return float(b['ema10']>b['ma60'] and b['ma60']<c<b['ema10'] and b['rsi14']<45) if not held else float(not(c>b['ema10'] or c<b['ma60'] or age>=10))
    if name=='adaptive_efficiency':return float(b['eff20']>.35 and b['mom20']>0 and c>b['ema20']) if not held else float(not(c<b['ema20'] or b['eff20']<.15 or age>=30))
    raise ValueError('Unknown frozen rule: '+name)

bt.load=load;bt.decide=decide
