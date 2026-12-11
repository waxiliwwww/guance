"""Predeclared daily research candidates, not an executable live strategy pool."""
import numpy as np
import pandas as pd

RULES = {
    'supertrend_swing': 'ATR趋势带波段',
    'kama_swing': '自适应均线波段',
    'macd_positive': '零轴上MACD交叉',
    'stoch_reentry': '趋势内随机指标回升',
    'cci_reentry': '趋势内CCI回升',
    'williams_reentry': '趋势内威廉指标回升',
    'nr7_breakout': '七日最窄振幅突破',
    'gap_recovery': '趋势内跳空回收',
    'obv_breakout': '量价同步突破',
    'channel10_swing': '十日通道短波段',
    'rsi2_bounded_scale': '趋势内RSI分批限时',
    'momentum_acceleration': '二十日动量加速',
}

def features(bars):
    a=pd.DataFrame(bars);c=a.close
    a['macd']=c.ewm(span=12,adjust=False).mean()-c.ewm(span=26,adjust=False).mean()
    a['macd_signal']=a.macd.ewm(span=9,adjust=False).mean()
    lo=a.low.rolling(14).min();hi=a.high.rolling(14).max()
    a['stoch']=100*(c-lo)/(hi-lo);a['stoch_d']=a.stoch.rolling(3).mean();a['wr']=a.stoch-100
    tp=(a.high+a.low+c)/3;mean=tp.rolling(20).mean()
    dev=tp.rolling(20).apply(lambda x: np.mean(np.abs(x-x.mean())),raw=True)
    a['cci']=(tp-mean)/(.015*dev)
    a['high10']=a.high.rolling(10).max().shift();a['low5']=a.low.rolling(5).min().shift()
    ranges=a.high-a.low;a['nr7_previous']=(ranges==ranges.rolling(7).min()).shift(fill_value=False)
    obv=(np.sign(c.diff()).fillna(0)*a.volume).cumsum();a['obv']=obv;a['obv_high20']=obv.rolling(20).max().shift()
    a['mom10']=c/c.shift(10)-1;a['old_mom20']=a.mom20.shift(5)
    er=(c-c.shift(10)).abs()/c.diff().abs().rolling(10).sum()
    sc=(er.fillna(0)*(2/3-2/31)+2/31)**2;kama=[float(c.iloc[0])]
    for i in range(1,len(a)):kama.append(kama[-1]+float(sc.iloc[i])*(float(c.iloc[i])-kama[-1]))
    a['kama']=kama;a['kama_previous']=a.kama.shift()
    mid=(a.high+a.low)/2;upper=mid+3*a.atr14;lower=mid-3*a.atr14
    fu=fl=None;up=False;directions=[]
    for i in range(len(a)):
        if not np.isfinite(upper.iloc[i]):directions.append(False);continue
        u=float(upper.iloc[i]);l=float(lower.iloc[i]);prev=float(c.iloc[i-1]) if i else float(c.iloc[i])
        if fu is None:fu,fl=u,l
        else:
            fu=u if u<fu or prev>fu else fu
            fl=l if l>fl or prev<fl else fl
        up=bool(c.iloc[i]>=fl) if up else bool(c.iloc[i]>fu)
        directions.append(up)
    a['atr_trend_up']=directions
    for k in ['macd','macd_signal','stoch','stoch_d','cci','wr','atr14']:
        a['p_'+k]=a[k].shift()
    return a.to_dict('records')

def decide(name,bars,i,held,age,entry,extra):
    b=bars[i];c=b['close'];atr=b['atr14']
    if held:extra['peak']=max(extra.get('peak',entry),c)
    else:extra.clear()
    # Close-based protective exits execute next open; a gap can exceed this distance.
    protective=held and (c<entry-2*atr or c<extra.get('peak',c)-3*atr)
    if protective:return 0.
    trend=c>b['ma200']
    if name=='supertrend_swing':return float(b['atr_trend_up']) if not held else float(b['atr_trend_up'] and age<20)
    if name=='kama_swing':return float(c>b['kama']>b['kama_previous'] and c>b['ma60']) if not held else float(c>=b['kama'] and age<20)
    if name=='macd_positive':return float(b['p_macd']<=b['p_macd_signal'] and b['macd']>b['macd_signal'] and b['macd']>0) if not held else float(b['macd']>=b['macd_signal'] and age<20)
    if name=='stoch_reentry':return float(trend and b['p_stoch']<=b['p_stoch_d'] and b['stoch']>b['stoch_d'] and b['stoch']<30) if not held else float(b['stoch']<80 and age<10)
    if name=='cci_reentry':return float(trend and b['p_cci']<-100<=b['cci']) if not held else float(b['cci']<100 and age<10)
    if name=='williams_reentry':return float(trend and b['p_wr']<-80<=b['wr']) if not held else float(b['wr']<-20 and age<10)
    if name=='nr7_breakout':return float(b['nr7_previous'] and c>b['previous_high'] and c>b['ma60']) if not held else float(c>=b['ema10'] and age<10)
    if name=='gap_recovery':return float(trend and b['open']<b['prev_close']-b['p_atr14'] and c>b['open']) if not held else float(c<b['ma5'] and age<3)
    if name=='obv_breakout':return float(c>b['high20'] and b['obv']>b['obv_high20'] and c>b['ma60']) if not held else float(c>=b['ema20'] and age<20)
    if name=='channel10_swing':return float(c>b['high10'] and c>b['ma60']) if not held else float(c>=b['low5'] and age<10)
    if name=='rsi2_bounded_scale':
        if not trend or (held and (b['rsi2']>60 or age>=5)):return 0.
        return 1. if b['rsi2']<5 else .5 if b['rsi2']<15 else None if held else 0.
    if name=='momentum_acceleration':return float(b['mom20']>max(0,b['old_mom20']) and c>b['ema40']) if not held else float(b['mom10']>=0 and c>=b['ema20'] and age<20)
    raise ValueError(name)
