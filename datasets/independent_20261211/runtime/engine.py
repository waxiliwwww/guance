"""Frozen stock/bond accounting. Raw share ledger; causal indicators only."""
import json,math,statistics,hashlib,datetime
from pathlib import Path
R=Path(__file__).resolve().parent;S=R.parent/'expanded_pool'
P=json.loads((R/'protocol.json').read_text(encoding='utf8'));COST=.000085
def load(code):
 assert code in P['A']+[P['bond']], 'B sealed'
 path=(R if code==P['bond'] else S)/'data'/f'{code}.json'
 raw=json.loads(path.read_text(encoding='utf8'))['series']['raw']
 acts=json.loads((R/'bond-actions.json').read_text(encoding='utf8')) if code==P['bond'] else json.loads((S/'corporate-actions.json').read_text(encoding='utf8'))[code]
 return prepare(raw,acts)
def prepare(raw,acts):
 rows=[];tr=[];rets=[];ema=None
 for i,b in enumerate(raw):
  prev=raw[i-1] if i else b;ratio=1.;rounding='floor'
  for e in acts.get('splits',[]):
   if i and prev['date']<=e['date']<b['date']:ratio*=e['ratio'];rounding=e.get('rounding','floor')
  divs=[e for e in acts.get('dividends',[]) if i and prev['date']<e['ex']<=b['date']]
  div=sum(e['cash_per_share'] for e in divs)
  c=tr[-1]*((b['close']+div)*ratio)/prev['close'] if i else b['close']
  if i:rets.append(c/tr[-1]-1)
  tr.append(c);ema=c if ema is None else (2/41)*c+(39/41)*ema
  rows.append(dict(b,split_ratio=ratio,split_rounding=rounding,divs=divs,trclose=c,ema40=ema,
   ma200=statistics.fmean(tr[-200:]) if i>=199 else None,
   mom60=c/tr[i-60]-1 if i>=60 else None,mom120=c/tr[i-120]-1 if i>=120 else None,
   vol60=statistics.stdev(rets[-60:])*math.sqrt(252) if i>=60 else None))
 return rows
def paired(s,b):
 # All actual A stock dates are a subset of the bond trading calendar.
 # Preserve suspension-day valuation without duplicating an indicator observation.
 lookup={r['date']:r for r in s};bd={r['date'] for r in b};assert set(lookup)<=bd,'unexpected stock date absent from master calendar'
 out=[];previous=None
 for bond in b:
  date=bond['date']
  if date in lookup:stock=lookup[date];previous=stock
  elif previous is not None:
   stock=dict(previous,date=date,volume=0.,split_ratio=1.,divs=[],synthetic_halt=True)
   stock.update({k:previous['close'] for k in ['open','high','low','close']})
  else:continue
  out.append((stock,bond))
 return out
def slip(px,stress):return max(.001 if stress else .0002,(.001 if stress else .0005)/px)
def target(name,pair,i,first):
 s,b=pair;c=s['trclose'];bond=b['trclose']
 if name in ('stock_hold','bond_hold'):
  return ((1.,0.) if name=='stock_hold' else (0.,1.)) if first else None
 if name!='ma200_daily' and i%5:return None
 if name=='static20_80':return (.2,.8)
 if name=='dual_positive':return (1.,0.) if s['mom60']>0 and s['mom120']>0 else (0.,1.)
 if name=='ma200_daily':return (1.,0.) if c>s['ma200'] else (0.,1.)
 if name=='vol_target':
  w=min(.5,.1/s['vol60']) if c>s['ma200'] and s['vol60']>0 else (0.5 if c>s['ma200'] else 0.)
  return (w,1-w)
 if name=='relative_momentum':
  if max(s['mom60'],b['mom60'])<=0:return (0.,0.)
  return (1.,0.) if s['mom60']>b['mom60'] else (0.,1.)
 if name=='two_of_three':
  return (.2,.8) if sum([c>s['ema40'],s['mom60']>0,s['mom120']>0])>=2 else (0.,1.)
 raise ValueError(name)
def metrics(equity,trades,capital):
 vals=[1.]+[r['value'] for r in equity];peak=1.;dd=0.
 for v in vals:peak=max(peak,v);dd=min(dd,v/peak-1)
 wins=[x['profit'] for x in trades if x['profit']>0];loss=[-x['profit'] for x in trades if x['profit']<0];gp=sum(wins);gl=sum(loss);streak=mx=0
 for t in trades:
  streak=streak+1 if t['profit']<0 else 0;mx=max(mx,streak)
 years=(datetime.date.fromisoformat(equity[-1]['date'])-datetime.date.fromisoformat(equity[0]['date'])).days/365.25
 return dict(net_return=vals[-1]-1,net_profit=(vals[-1]-1)*capital,cagr=vals[-1]**(1/years)-1 if years else None,max_drawdown=dd,trades_count=len(trades),wins=len(wins),win_rate=len(wins)/len(trades) if trades else None,
  gross_profits=gp,gross_losses=gl,profit_factor=gp/gl if gl else None,profit_factor_infinite=bool(gp>0 and gl==0),payoff=statistics.fmean(wins)/statistics.fmean(loss) if wins and loss else None,max_consecutive_losses=mx,median_holding_bars=statistics.median([t['hold_bars'] for t in trades]) if trades else None,forced_trades=0)
def simulate(pairs,name,start,end=P['cutoff'],capital=100000.,stress=False,keep_path=True,target_func=None):
 ix=[i for i,(s,b) in enumerate(pairs) if start<=s['date']<=end and s['ma200'] is not None and b['ma200'] is not None]
 if not ix:return None
 first,last=ix[0],ix[-1];cash=capital;qty=[0.,0.];episodes=[None,None];closed=[];orders=[];signals=[];eq=[];pending=None;rec=[];fees=[0.,0.];slips=[0.,0.];buyraw=[0.,0.];sellraw=[0.,0.];divs=[0.,0.];turnover=0.;provision=[0.,0.]
 def trade(k,delta,b,i,w):
  nonlocal cash,turnover
  if abs(delta)<1e-8:return
  px=b['open'];sp=slip(px,stress);buy=delta>0;fill=px*(1+sp if buy else 1-sp);gross=abs(delta)*fill;fee=gross*COST
  if buy:
   cost=gross+fee;assert cost<=cash+1e-7
   if qty[k]<1e-8:episodes[k]={'asset':'stock' if k==0 else 'bond','entry':b['date'],'entry_index':i,'buy_cost':0.,'sell_net':0.,'dividends':0.}
   episodes[k]['buy_cost']+=cost;cash-=cost;buyraw[k]+=delta*px
  else:
   assert -delta<=qty[k]+1e-7
   cash+=gross-fee;episodes[k]['sell_net']+=gross-fee;sellraw[k]+=-delta*px
  qty[k]+=delta;fees[k]+=fee;slips[k]+=abs(delta)*px*sp;turnover+=gross
  orders.append(dict(date=b['date'],asset='stock' if k==0 else 'bond',side='buy' if buy else 'sell',quantity=abs(delta),raw_price=px,fill=fill,amount=gross,fee=fee,target=w))
  if qty[k]<1e-8:
   e=episodes[k];profit=e['sell_net']+e['dividends']-e['buy_cost'];closed.append(dict(e,exit=b['date'],profit=profit,return_=profit/e['buy_cost'],hold_bars=i-e['entry_index'],forced=False));qty[k]=0.;episodes[k]=None
 for i in ix:
  pair=pairs[i];date=pair[0]['date']
  for k,b in enumerate(pair):
   if qty[k] and b['split_ratio']!=1:
    q=qty[k]*b['split_ratio'];qty[k]=float(math.ceil(q-1e-9) if b['split_rounding']=='ceil' else math.floor(q+1e-7))
   for d in b['divs']:
    income=qty[k]*d['cash_per_share']
    if income:
     divs[k]+=income;rec.append({'pay':d['pay'],'amount':income})
     if episodes[k]:episodes[k]['dividends']+=income
  for r in rec:
   if r['pay']<=date:cash+=r['amount'];r['amount']=0.
  if pending is not None and all(b['volume']>0 for b in pair):
   w=pending;nav=cash+sum(qty[k]*pair[k]['open'] for k in range(2))+sum(r['amount'] for r in rec)
   # Sell only entering-session shares. No buy precedes any sell.
   for k,b in enumerate(pair):
    value=qty[k]*b['open'];desired=nav*w[k]
    if w[k]==0:delta=-qty[k]
    elif value-desired>b['open']*100:delta=-min(qty[k],math.floor((value-desired)/b['open']/100)*100)
    else:delta=0.
    trade(k,delta,b,i,w[k])
   for k,b in enumerate(pair):
    gap=nav*w[k]-qty[k]*b['open'];sp=slip(b['open'],stress)
    if gap>b['open']*100:
     spend=min(cash,gap);n=math.floor(spend/((1+COST)*(1+sp)*b['open'])/100)*100
     trade(k,n,b,i,w[k])
   pending=None
  rawvalue=cash+sum(qty[k]*pair[k]['close'] for k in range(2))+sum(r['amount'] for r in rec)
  if i==last:
   provision=[qty[k]*b['close']*slip(b['close'],stress)+qty[k]*b['close']*(1-slip(b['close'],stress))*COST for k,b in enumerate(pair)]
  value=rawvalue-sum(provision);eq.append(dict(date=date,value=value/capital,raw_value=rawvalue/capital,stock_weight=qty[0]*pair[0]['close']/rawvalue,bond_weight=qty[1]*pair[1]['close']/rawvalue))
  if i==last:continue
  t=(target_func or target)(name,pair,i,i==first)
  if t is not None:
   assert min(t)>=0 and sum(t)<=1+1e-9
   pending=t;signals.append(dict(date=date,stock=t[0],bond=t[1]))
  assert cash>=-1e-6
 contribution={}
 for k,asset in enumerate(['stock','bond']):
  pricepnl=sellraw[k]+qty[k]*pairs[last][k]['close']-buyraw[k]
  contribution[asset]=dict(raw_price_profit=pricepnl,cash_dividends=divs[k],gross_profit=pricepnl+divs[k],actual_commission=fees[k],actual_slippage=slips[k],terminal_provision=provision[k],net_contribution=pricepnl+divs[k]-fees[k]-slips[k]-provision[k])
 result=metrics(eq,closed,capital);assert abs(sum(x['net_contribution'] for x in contribution.values())-result['net_profit'])<1e-5
 result.update(strategy=name,stress=stress,start=eq[0]['date'],end=eq[-1]['date'],fees=sum(fees),slippage_cost=sum(slips),turnover=turnover/capital,terminal_provision=sum(provision),terminal_open_episodes=sum(e is not None for e in episodes),terminal_shares={'stock':qty[0],'bond':qty[1]},dividend_receivable=sum(r['amount'] for r in rec),contribution=contribution)
 if keep_path:result.update(equity=eq,trades=closed,order_log=orders,signal_log=signals,open_episodes=episodes)
 return result
def aggregate(runs):
 assert len({tuple(e['date'] for e in r['equity']) for r in runs})==1
 eq=[dict(date=e['date'],value=sum(r['equity'][j]['value'] for r in runs)/len(runs)) for j,e in enumerate(runs[0]['equity'])]
 trades=sorted([dict(t,code=r['code']) for r in runs for t in r['trades']],key=lambda t:(t['exit'],t['code'],t['asset']))
 m=metrics(eq,trades,100000*len(runs));m.update(positive_instruments=sum(r['net_return']>0 for r in runs),instruments=len(runs),max_single_instrument_loss_streak=max(r['max_consecutive_losses'] for r in runs),terminal_open_episodes=sum(r['terminal_open_episodes'] for r in runs),terminal_provision=sum(r['terminal_provision'] for r in runs),fees=sum(r['fees'] for r in runs),slippage_cost=sum(r['slippage_cost'] for r in runs),turnover=sum(r['turnover'] for r in runs)/len(runs))
 m['contribution']={a:{k:sum(r['contribution'][a][k] for r in runs) for k in runs[0]['contribution'][a]} for a in ['stock','bond']}
 m.update(equity=eq,trades=trades,pairs=[{k:v for k,v in r.items() if k not in ['equity','trades','order_log','signal_log','open_episodes']} for r in runs]);return m
