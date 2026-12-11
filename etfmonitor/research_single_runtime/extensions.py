"""Second frozen batch. Stage A now development; stage B remains sealed."""
import json,math
from pathlib import Path
import numpy as np
import pandas as pd
import rules
from rules import bt
PRE_LOAD=bt.load;PRE_DECIDE=bt.decide;TRAIN_CACHE={}
R=Path(__file__).resolve().parent
EXT=json.loads((R/'extension-protocol.json').read_text(encoding='utf8'))['new_strategies']

def rsi(series,n):
    delta=series.diff();g=rules.rma(delta.clip(lower=0),n);l=rules.rma((-delta).clip(lower=0),n)
    ans=100-100/(1+g/l);ans[(l==0)&(g==0)]=50;return ans

def add_features(bars,code='synthetic'):
    a=pd.DataFrame(bars);returns=a.close.pct_change();streak=[0]
    for x in returns.iloc[1:]:streak.append(max(0,streak[-1])+1 if x>0 else min(0,streak[-1])-1 if x<0 else 0)
    rank=[np.nan]*len(a)
    for i in range(101,len(a)):rank[i]=100*float(np.mean(returns.iloc[i-100:i].to_numpy()<returns.iloc[i]))
    a['connors']=(rsi(a.close,3)+rsi(pd.Series(streak),2)+rank)/3
    a['vol60']=returns.rolling(60).std(ddof=1)*math.sqrt(252)
    a['prev_lower']= (a.ma20-2*a.std20).shift();a['prev_close']=a.close.shift()
    x=np.arange(20,dtype=float);x-=x.mean();xx=np.dot(x,x);ts=[np.nan]*len(a)
    for i in range(19,len(a)):
        y=np.log(a.close.iloc[i-19:i+1].to_numpy());slope=np.dot(x,y-y.mean())/xx;res=y-y.mean()-slope*x;se=math.sqrt(np.dot(res,res)/18/xx);ts[i]=slope/se if se>1e-15 else (1e6 if slope>0 else -1e6)
    a['slope_t']=ts;a['instrument']=code
    return a.to_dict('records')

def load(code,raw_override=None):return add_features(PRE_LOAD(code,raw_override),code)

def choose(bars,i):
    b=bars[i];year=int(b['date'][:4]);code=b['instrument'];key=(code,year)
    if key in TRAIN_CACHE:return TRAIN_CACHE[key]
    start=f'{year-3}-01-01';end=f'{year-1}-12-31';hist=bars[:i]
    ranked=[]
    for name in bt.P['strategies']:
        if name=='buy_hold':continue
        r=bt.simulate(hist,name,start,end,stress=True,keep_path=False)
        if r and r['trades_count']>=8 and r['net_return']>0 and ((r['profit_factor'] or 0)>1 or (r['gross_profit']>0 and r['gross_loss']==0)):
            ranked.append((r['cagr']/abs(r['max_drawdown']) if r['max_drawdown'] else -1e9,name))
    ranked.sort(key=lambda x:(-x[0],x[1]));selected=ranked[0][1] if ranked else None;TRAIN_CACHE[key]=selected;return selected

def decide(name,bars,i,held,age,entry,extra):
    if name not in EXT:return PRE_DECIDE(name,bars,i,held,age,entry,extra)
    b=bars[i];c=b['close'];stop=c<entry-3*b['atr14']
    if name=='wf_select':
        year=b['date'][:4]
        if extra.get('year')!=year:
            previous=extra.get('chosen');selected=choose(bars,i);extra.update(year=year,chosen=selected)
            if previous!=selected:
                extra['substate']={}
                if held:return 0.
        selected=extra['chosen']
        return PRE_DECIDE(selected,bars,i,held,age,entry,extra.setdefault('substate',{})) if selected else 0.
    if name=='regime_switch':
        if not held:extra['chosen']='ema10_40' if b['adx14']>=25 else 'rsi14_rebound';extra['substate']={}
        return PRE_DECIDE(extra['chosen'],bars,i,held,age,entry,extra.setdefault('substate',{}))
    if name=='boll_reentry':return float(b['prev_close']<b['prev_lower'] and c>=b['ma20']-2*b['std20']) if not held else float(not(c>=b['ma20'] or age>=10 or stop))
    if name=='turtle_soup':return float(b['low']<b['low20']<c and c>b['open']) if not held else float(not(c>=b['ma20'] or age>=10 or stop))
    if name=='connors_reversal':return float(b['connors']<10) if not held else float(not(b['connors']>70 or age>=5 or stop))
    if name=='trend_vote':return float(sum([c>b['ema40'],b['mom60']>0,b['mom120']>0])>=2) if i%5==0 else None
    if name=='vol_target_trend':return (min(1,.10/b['vol60']) if c>b['ma200'] and b['vol60']>0 else 0.) if i%5==0 else None
    if name=='regression_trend':return float(b['slope_t']>2 and c>b['ma60']) if not held else float(not(b['slope_t']<0 or c<b['ema20'] or age>=30))
    raise ValueError(name)

bt.load=load;bt.decide=decide
