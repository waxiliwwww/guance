"""Immutable research snapshots with AKQuant execution, no arbitrary code eval."""
import hashlib
import json
import threading
import uuid
from .market import now_cn, symbol_for, validate_prices
from .strategy import specification, replay, advance
from .rules import analyze
from .datasets import DailyDatasets
from .strategy_pool import StrategyPool
from .research_jobs import ResearchJobs

INSTRUMENTS={'159516':dict(name='半导体设备ETF国泰',t_plus_one=True),'518880':dict(name='黄金ETF华安',t_plus_one=False),'518850':dict(name='黄金ETF华夏',t_plus_one=False),'513120':dict(name='港股创新药ETF广发',t_plus_one=False)}
PROFILES={code:v['t_plus_one'] for code,v in INSTRUMENTS.items()}
ENGINE_LOCK=threading.Lock()

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def checked_bars(bars):
    if len(bars)<120:raise ValueError('至少需要120根完整日线，才能预留验证区间。')
    dates=[b['date'] for b in bars]
    if dates!=sorted(set(dates)):raise ValueError('日线重复或顺序错误。')
    if len({b.get('price_basis','unknown') for b in bars})!=1:raise ValueError('复权口径混杂，暂停研究。')
    for b in bars:validate_prices(b)
    return bars

def engine_run(bars,config,code,start):
    import akquant as aq
    import pandas as pd
    final_state,signals=replay(bars,config,start)
    by_date={s['date']:s for s in signals}
    class Planned(aq.Strategy):
        def __init__(self):self.i=start-1
        def on_bar(self,bar):
            self.i+=1;signal=by_date.get(bars[self.i]['date'])
            if not signal:return
            position=self.get_position(code)
            if signal['action']=='entry' and position==0:self.buy(code,100)
            elif signal['action']=='exit' and position>0:self.sell(code,position)
    frame=pd.DataFrame([{**b,'timestamp':pd.Timestamp(b['date']+' 15:00',tz='Asia/Shanghai'),
                         'symbol':code,'volume':b['volume']*100} for b in bars[start:]])
    # Fixed research capital and units: not a recommended personal position size.
    capital=10000.
    with ENGINE_LOCK:
        result=aq.run_backtest(data=frame,strategy=Planned(),symbols=code,initial_cash=capital,
            freq='1d',timezone='Asia/Shanghai',t_plus_one=PROFILES[code],lot_size=100,
            commission_rate=config['commission'],stamp_tax_rate=0.,transfer_fee_rate=0.,min_commission=0.,
            slippage={'type':'percent','value':config['slippage']},show_progress=False)
    orders=result.orders_df.to_dict('records')
    if any('rejected' in str(o.get('status','')).lower() for o in orders):
        raise ValueError('回测存在拒单，不能将信号路径当成已成交路径。')
    trades=[]
    for t in result.trades_df.to_dict('records'):
        trades.append(dict(entry=str(t['entry_time'])[:10],exit=str(t['exit_time'])[:10],
            entry_price=float(t['entry_price']),exit_price=float(t['exit_price']),profit=float(t['net_pnl']),
            return_pct=float(t['net_pnl'])/(float(t['entry_price'])*100),commission=float(t['commission'])))
    equity=[{'date':str(date)[:10],'value':float(v)/capital} for date,v in result.equity_curve.items()]
    peak,drawdown=1.,0.
    for row in equity:peak=max(peak,row['value']);drawdown=min(drawdown,row['value']/peak-1)
    wins=[t['return_pct'] for t in trades if t['profit']>0];losses=[t['return_pct'] for t in trades if t['profit']<0]
    # Same capital and 100 units for buy-and-hold comparator, with the same costs.
    buy=bars[start]['open']*(1+config['slippage']);sell=bars[-1]['close']*(1-config['slippage'])
    baseline=(sell-buy-config['commission']*(buy+sell))*100/capital
    return dict(start=bars[start]['date'],end=bars[-1]['date'],trades=trades,signals=signals,equity=equity,
        count=len(trades),wins=len(wins),win_rate=len(wins)/len(trades) if trades else None,
        payoff=(sum(wins)/len(wins))/(-sum(losses)/len(losses)) if wins and losses else None,
        total_return=equity[-1]['value']-1 if equity else 0.,drawdown=drawdown,baseline_return=baseline,
        open_position=bool(final_state.get('position')),initial_cash=capital,pending=final_state.get('pending'))

class Research:
    def __init__(self,monitor,dataset_dir=None):
        self.monitor=monitor;self.lock=threading.Lock();self.datasets=DailyDatasets(dataset_dir or monitor.store.directory/'datasets')
        self.pool=StrategyPool(monitor.store)
        self.jobs=ResearchJobs(monitor.store.directory/'research_jobs')
    def capabilities(self):
        datasets=[]
        with self.monitor.store.connect() as db:
            for r in db.execute('SELECT code,value FROM cache'):
                bars=json.loads(r['value']).get('bars',[])
                if bars:datasets.append(dict(code=r['code'],kind='monitor_daily',count=len(bars),start=bars[0]['date'],end=bars[-1]['date'],basis=sorted({b.get('price_basis','unknown') for b in bars})))
            for r in db.execute('SELECT key,payload FROM display_cache'):
                d=json.loads(r['payload']);bars=d.get('bars',[]);points=d.get('points',[])
                if bars or points:datasets.append(dict(code=r['key'].split(':')[1],kind='display',key=r['key'],count=len(bars or points),start=bars[0]['date'] if bars else d.get('date'),end=bars[-1]['date'] if bars else d.get('data_as_of'),adjust=d.get('adjust')))
        return dict(instruments=[dict(code=c,**v) for c,v in INSTRUMENTS.items()],defaults=specification(),engine='AKQuant 0.4.19',min_complete_daily_bars=120,local_datasets=datasets,portable_datasets=self.datasets.inventory(INSTRUMENTS),saved_runs=self.monitor.store.research_list(),data_modes=['auto','local','online'],new_run_data='auto_online_then_local',offline='可用仓库日线数据创建新回测；local模式不请求行情，auto联网失败时回退本地。每次结果记录实际数据来源、截止日期和指纹。',arbitrary_strategy_code=False)
    def compare(self,code,values=None,data_mode='auto'):
        symbol_for(code)
        if code not in PROFILES:raise ValueError('此版研究标的：159516、518880、518850、513120。')
        config=specification(values)
        if data_mode not in ('auto','local','online'):raise ValueError('数据来源只支持auto/local/online。')
        if not self.lock.acquire(blocking=False):raise ValueError('已有回测运行中，请等结果返回。')
        try:
            online_error='';used_local=data_mode=='local'
            if not used_local:
                try:
                    bars=checked_bars([b for b in self.monitor.market.history(code,640) if b['date']<now_cn().date().isoformat()])
                    dataset=self.datasets.save(code,bars,self.monitor.market.name)
                except Exception as e:
                    if data_mode=='online':raise
                    online_error=str(e);used_local=True
            if used_local:
                dataset=self.datasets.load(code)
                bars=checked_bars([b for b in dataset['bars'] if b['date']<now_cn().date().isoformat()])
            data=dict(mode='local' if used_local else 'online',requested_mode=data_mode,code=code,start=bars[0]['date'],end=bars[-1]['date'],count=len(bars),sha256=digest(bars),source=dataset['source'],fetched_at=dataset['fetched_at'],price_basis=dataset['price_basis'],online_error=online_error)
            split=max(80,int(len(bars)*.7));variants=[]
            for entry,title in [('near','接近支撑'),('confirmed','企稳确认')]:
                p={**config,'entry':entry}
                variants.append(dict(id=entry,title=title,config=p,development=engine_run(bars[:split],p,code,60),
                                     validation=engine_run(bars,p,code,split)))
            run=dict(id=uuid.uuid4().hex,code=code,created=now_cn().isoformat(),source=dataset['source'],data=data,
                bars=bars,snapshot=digest(bars),split=bars[split]['date'],variants=variants,
                current_structure=analyze(bars,config,config['mode']),engine='AKQuant 0.4.19',
                methodology='固定两方案；前70%观察、后30%时间留出验证；10000元研究账户、每次100份、次日开盘成交。',
                limitations=['免费单一源、有限历史区间，未覆盖全部市场状态。','日线收盘策略不等同于盘中触及预警。',
                             '验证区间已展示，之后据此调参不再是未见数据。','费用为研究假设，不含券商最低费；胜率不是未来上涨概率。'])
            self.monitor.store.save_research(run);return run
        finally:self.lock.release()
    def activate(self,run_id,variant):
        run=self.monitor.store.research_run(run_id)
        if not run:raise ValueError('研究记录不存在。')
        selected=next((v for v in run['variants'] if v['id']==variant),None)
        if not selected:raise ValueError('请选择已经回测的方案。')
        with self.monitor.lock:
            watch=next((w for w in self.monitor.store.watches() if w['code']==run['code']),None)
            if not watch or not watch['enabled'] or not self.monitor.store.setting('enabled',True):
                raise ValueError('请先在监控设置中添加并启用此ETF。')
            with self.monitor.store.connect() as db:
                db.execute("UPDATE events SET delivery='已取消',detail='策略已替换' WHERE code=? AND kind LIKE '策略%' AND delivery='等待发送'",(run['code'],))
            self.monitor.store.set_setting('strategy:'+run['code'],dict(run_id=run_id,variant=variant,
                config=selected['config'],enabled=True,state={},activated=now_cn().isoformat(),
                cursor=run['bars'][-1]['date'],basis_close=run['bars'][-1]['close'],health='等待新的完整日线'))
        return {'ok':True,'message':'策略已订阅；从启用后新日线开始，不补发历史信号。'}
    def subscriptions(self):
        return {w['code']:self.monitor.store.setting('strategy:'+w['code']) for w in self.monitor.store.watches()
                if self.monitor.store.setting('strategy:'+w['code'])}
    def forward(self,code,bars,now):
        sub=self.monitor.store.setting('strategy:'+code)
        if not sub or not sub['enabled']:return
        basis=next((b for b in bars if b['date']==sub['cursor']),None)
        if not basis or abs(basis['close']-sub['basis_close'])>.002:
            sub.update(enabled=False,health='历史基准缺失或复权变化，请重新研究后启用')
            self.monitor.store.set_setting('strategy:'+code,sub);return
        for i,b in enumerate(bars):
            if b['date']<=sub['cursor']:continue
            signals=[]
            if b['date']>=sub['activated'][:10]:sub['state'],signals=advance(bars[:i+1],sub['state'],sub['config'])
            sub.update(cursor=b['date'],basis_close=b['close'],health='观察中')
            signals=[dict(s) for s in signals]
            for s in signals:
                s['body']=(f"{code} · {'入场候选' if s['action']=='entry' else '退出候选'}\n{s['reason']}\n"
                    f"日线 {b['date']}；下一交易日开盘参考\n支撑 {s['support']:.3f}；失效参考 {s['stop']:.3f}\n"
                    '按策略模拟持仓判断，不代表实际持仓或已下单。')
            fresh=b['date']==now.date().isoformat() and now.hour==15 and 10<=now.minute<=30
            self.monitor.store.commit_strategy(code,sub,signals,now.isoformat(),fresh)
