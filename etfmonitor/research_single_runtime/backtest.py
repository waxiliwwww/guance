"""Isolated, close-to-next-open comparative ETF research. Not a broker execution system."""
import json,math,sys,statistics
from pathlib import Path
import numpy as np
import pandas as pd
sys.path.insert(0,str(Path(__file__).resolve().parent/'vendor'))
import etfmonitor.strategy as original
from etfmonitor.rules import analyze as original_analyze
ROOT=Path(__file__).resolve().parent
P=json.loads((ROOT/'protocol.json').read_text(encoding='utf8'))
STRATS=list(P['strategies'])
COST=.000085
_ANALYSIS={};_CODE=''
def cached_analyze(history,params,mode):
 key=(_CODE,len(history),mode,params['band_atr'])
 if key not in _ANALYSIS:_ANALYSIS[key]=original_analyze(history,params,mode)
 return _ANALYSIS[key]
original.analyze=cached_analyze

def load(code,raw_override=None):
 d=json.loads((ROOT/'data'/f'{code}.json').read_text(encoding='utf8'));raw=d['series']['raw'];
 if raw_override:
  for z in raw:
   if z['date'] in raw_override:z.update(raw_override[z['date']])
 actions=json.loads((ROOT/'corporate-actions.json').read_text(encoding='utf8'))[code];rows=[]
 for i,b in enumerate(raw):
  z=dict(b);previous=raw[i-1]['date'] if i else b['date'];split=1.;rounding='floor';cashdiv=0.;pay=b['date']
  for e in actions['splits']:
   if i and previous<=e['date']<b['date']:split*=e['ratio'];rounding=e.get('rounding','floor')
  for e in actions['dividends']:
   if i and previous<e['ex']<=b['date']:cashdiv+=e['cash_per_share'];pay=e['pay']
  z.update(split_ratio=split,split_rounding=rounding,dividend=cashdiv,dividend_pay=pay)
  for k in ['open','close','high','low']:
   z['raw_'+k]=b[k];z[k]=rows[-1]['close']*(b[k]*split+cashdiv)/raw[i-1]['close'] if i else b[k]
  z['factor']=z['close']/z['raw_close'];rows.append(z)
 a=pd.DataFrame(rows)
 for n in [5,20,60,200]:a['ma'+str(n)]=a.close.rolling(n).mean()
 a['std20']=a.close.rolling(20).std(ddof=0);a['high20']=a.high.rolling(20).max().shift();a['low10']=a.low.rolling(10).min().shift();a['lo20']=a.low.rolling(20).min();a['hi20']=a.high.rolling(20).max();a['mom60']=a.close/a.close.shift(60)-1;a['slope20']=a.ma20/a.ma20.shift(5)-1
 delta=a.close.diff();up=delta.clip(lower=0).to_numpy();down=(-delta.clip(upper=0)).to_numpy();rs=[float('nan')]*len(a);g=np.nanmean(up[1:3]);l=np.nanmean(down[1:3]);rs[2]=100 if l==0 else 100-100/(1+g/l)
 for i in range(3,len(a)):
  g=(g+up[i])/2;l=(l+down[i])/2;rs[i]=100 if l==0 else 100-100/(1+g/l)
 a['rsi2']=rs
 return a.to_dict('records')
def slip(row,stress=False):return max(.001 if stress else .0002,(.001 if stress else .0005)/row['raw_open'])
def decide(name,bars,i,held,age,entry,extra):
 b=bars[i];c=b['close']
 if name=='buy_hold':return 1.
 if name=='sma20_60':return float(c>b['ma20']>b['ma60']) if not held else float(c>=b['ma20'] and b['ma20']>=b['ma60'])
 if name=='donchian20_10':return float(c>b['high20']) if not held else float(not(c<b['low10'] or age>=20))
 if name=='momentum60':return float(b['mom60']>0) if i%5==0 else None
 if name=='rsi2_trend':return float(c>b['ma200'] and b['rsi2']<10) if not held else float(not(b['rsi2']>60 or age>=10))
 if name=='boll20':return float(c<b['ma20']-2*b['std20']) if not held else float(not(c>=b['ma20'] or age>=10 or c<=entry*.92))
 if name=='grid_limited':
  if 'center' not in extra:
   if i<extra.get('cooldown_until',0):return 0.
   if b['hi20']/b['lo20']<=1.2 and abs(b['slope20'])<=.02 and abs(c/b['ma20']-1)<=.03:extra.update(center=b['ma20'],grid_start=i)
   else:return 0.
  z=c/extra['center']
  if z<=.88 or i-extra['grid_start']>=20 or z>=1.03:
   extra.pop('center');extra['cooldown_until']=i+5;return 0.
  return .25 if z>=1 else .5 if z>=.97 else .75 if z>=.94 else 1.
 raise ValueError(name)

def simulate(bars,name,start='2015-01-01',end='2026-12-10',capital=100000.,stress=False,keep_path=True):
 indexes=[i for i,b in enumerate(bars) if i>=200 and start<=b['date']<=end]
 if len(indexes)<30:return None
 first,last=indexes[0],indexes[-1];cash=float(capital);qty=0.;last_target=0.;pending=None;episode=None;closed=[];equity=[];orders=[];extra={};repo_state={};fees=0.;slippage_cost=0.;age=0;entry=0.;costbasis=0.;turnover=0.;exposure=[];receivables=[];dividend_income=0.;closing_cost_provision=0.
 def trade(target,b,i,terminal=False):
  nonlocal cash,qty,episode,fees,slippage_cost,costbasis,entry,age,turnover
  s=slip(b,stress);px=b['raw_close'] if terminal else b['raw_open'];rawpx=px;factor=1.
  if terminal:s=max(.001 if stress else .0002,(.001 if stress else .0005)/rawpx)
  before=cash+qty*px;wanted=before*target;value=qty*px
  if target==0:delta=-qty
  elif wanted>value+rawpx*100:
   spend=min(cash,wanted-value);lots=math.floor((spend/(1+COST)/(1+s))/rawpx/100);delta=lots*100/factor
  elif wanted<value-rawpx*100:
   lots=math.floor((value-wanted)/rawpx/100);delta=-min(qty,lots*100/factor)
  else:return
  if abs(delta)<1e-10:return
  buy=delta>0;fill=px*(1+s if buy else 1-s);gross=abs(delta)*fill;fee=gross*COST;cost_slip=abs(delta)*px*s
  if buy:
   spend=gross+fee
   if spend>cash+1e-6:raise AssertionError('cash overspend')
   if qty<1e-10:episode={'entry':b['date'],'buy_cost':0.,'sell_net':0.,'fees':0.,'entry_index':i,'dividends':0.};age=0;entry=b['open']*(1+s)
   episode['buy_cost']+=spend;cash-=spend;costbasis+=spend;qty+=delta
  else:
   received=gross-fee;cash+=received;episode['sell_net']+=received;qty+=delta
  episode['fees']+=fee;fees+=fee;slippage_cost+=cost_slip;turnover+=gross
  orders.append({'date':b['date'],'side':'buy' if buy else 'sell','amount':gross,'fee':fee,'raw_equivalent_units':abs(delta)*factor,'target':target,'terminal':terminal})
  if qty<1e-8:
   qty=0.;pnl=episode['sell_net']+episode.get('dividends',0)-episode['buy_cost'];closed.append({**episode,'exit':b['date'],'profit':pnl,'return':pnl/episode['buy_cost'],'hold_bars':i-episode['entry_index'],'forced':terminal});episode=None;costbasis=0.;entry=0.;age=0
  assert cash>=-1e-6
 for i in indexes:
  b=bars[i]
  ratio=b.get('split_ratio',1.)
  if qty and ratio!=1.:qty=float(math.ceil(qty*ratio) if b.get('split_rounding')=='ceil' else math.floor(qty*ratio+1e-7))
  if qty and b.get('dividend',0):
   income=qty*b['dividend'];receivables.append({'pay':b['dividend_pay'],'value':income});dividend_income+=income
   if episode:episode['dividends']+=income
  for rec in receivables:
   if rec['pay']<=b['date']:cash+=rec['value'];rec['value']=0.
  if pending is not None and b['volume']>0:
   trade(pending,b,i);last_target=pending;pending=None
  if qty>0:age+=1
  if i==last:
   pre_terminal=bool(qty>0)
   if qty>0:
    raw=b['raw_close'];s=max(.001 if stress else .0002,(.001 if stress else .0005)/raw)
    closing_cost_provision=qty*raw*s+qty*raw*(1-s)*COST
    pnl=episode['sell_net']+episode.get('dividends',0)+qty*raw-closing_cost_provision-episode['buy_cost']
    closed.append({**episode,'exit':b['date'],'profit':pnl,'return':pnl/episode['buy_cost'],'hold_bars':i-episode['entry_index'],'forced':True,'valuation_only':True,'remaining_units':qty})
  val=cash+qty*b['raw_close']+sum(rec['value'] for rec in receivables)-closing_cost_provision;equity.append({'date':b['date'],'value':val/capital,'exposure':qty*b['raw_close']/val if val else 0.});exposure.append(qty*b['raw_close']/val if val else 0.)
  if i==last:break
  if name.startswith('repo_'):
   mode='pullback' if 'pullback' in name else 'range';ent='confirmed' if name.endswith('confirmed') else 'near'
   cfg=original.specification({'mode':mode,'entry':ent,'commission':COST,'slippage':slip(b,stress)})
   repo_state,sigs=original.advance(bars[:i+1],repo_state,cfg)
   target=None
   for sig in sigs:target=1. if sig['action']=='entry' else 0.
  else:target=decide(name,bars,i,qty>0,age,entry,extra)
  if target is not None:
   pending=target if (target!=last_target or (target>0 and qty==0)) else None
 # The initial decision is on first completed close, so every strategy executes no earlier than next open.
 m=metrics(equity,closed,capital);m.update(strategy=name,start=bars[first]['date'],end=bars[last]['date'],stress=stress,fees=fees,slippage_cost=slippage_cost,turnover=turnover/capital,exposure=float(np.mean(exposure)),orders=len(orders),terminal_open=pre_terminal,closing_cost_provision=closing_cost_provision,terminal_units=qty,terminal_cash=cash,dividend_income=dividend_income,dividend_receivable=sum(r['value'] for r in receivables))
 if keep_path:m.update(equity=equity,trades=closed,order_log=orders)
 return m

def metrics(equity,trades,capital=100000):
 values=np.array([1.]+[r['value'] for r in equity]);ret=values[-1]-1;dd=values/np.maximum.accumulate(values)-1
 years=(pd.Timestamp(equity[-1]['date'])-pd.Timestamp(equity[0]['date'])).days/365.25
 natural=[t for t in trades if not t['forced']];wins=[t['profit'] for t in natural if t['profit']>0];loss=[-t['profit'] for t in natural if t['profit']<0];streak=mx=0
 for t in natural:
  streak=streak+1 if t['profit']<0 else 0;mx=max(mx,streak)
 return {'net_return':float(ret),'cagr':float(values[-1]**(1/years)-1) if years>0 else None,'max_drawdown':float(dd.min()),'trades_count':len(natural),'wins':len(wins),'win_rate':len(wins)/len(natural) if natural else None,'gross_profit':sum(wins),'gross_loss':sum(loss),'profit_factor_infinite':bool(wins and not loss),'profit_factor':sum(wins)/sum(loss) if loss else None,'payoff':np.mean(wins)/np.mean(loss) if wins and loss else None,'mean_trade_return':np.mean([t['return'] for t in natural]) if natural else None,'median_holding_bars':float(np.median([t['hold_bars'] for t in natural])) if natural else None,'max_consecutive_losses':mx,'forced_trades':len(trades)-len(natural),'net_profit':ret*capital}

def run():
 global _CODE
 out=[];periods={'full':'2015-01-01','middle':'2021-01-01','late':'2024-01-01','recent':'2026-01-01'}
 for code in P['universe']:
  _CODE=code;_ANALYSIS.clear();bars=load(code)
  for label,start in periods.items():
   for stress in [False,True]:
    for name in STRATS:
     r=simulate(bars,name,start,stress=stress)
     if r:r.update(code=code,period=label);out.append(r)
   print('finished',code,label,flush=True)
  (ROOT/'runs').mkdir(exist_ok=True);(ROOT/'runs'/f'{code}.json').write_text(json.dumps([r for r in out if r['code']==code],ensure_ascii=False,allow_nan=False),encoding='utf8')
 summary=[{k:v for k,v in r.items() if k not in ('equity','trades','order_log')} for r in out]
 (ROOT/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8');print('DONE',len(summary),flush=True)
if __name__=='__main__':run()
