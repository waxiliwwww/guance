"""Application service shared by HTTP and future MCP/indicator adapters."""
import threading
import time
import uuid
import math
from . import __version__
from datetime import datetime
from .market import now_cn,session,quote_ready,instrument_type
from .rules import DEFAULTS,analyze,nearby,resolve_episode
from .research import Research
from .daily import overview,save_brief
from .desk import Desk
from .market_context import MarketContext
from .movements import Movements
from .workbench import Workbench
from .annotations import Annotations
from .proactive import Proactive

CANDIDATES=[{'code':'159516','name':'半导体设备ETF国泰'},{'code':'518880','name':'黄金ETF华安'},{'code':'513120','name':'港股创新药ETF广发'}]

class Monitor:
    def __init__(self,store,market,notifier,dataset_dir=None):
        self.store,self.market,self.notifier=store,market,notifier
        self.lock=threading.RLock();self.stop=threading.Event();self.busy=False
        self.last_check=None;self.next_check=None;self.worker=None
        self.sender_lock=threading.Lock();self.sender=None;self.scheduler_thread=None
        self.reconciled_dates={}
        self.research=Research(self,dataset_dir)
        self.desk=Desk(self)
        self.context=MarketContext(store);self.movements=Movements(store)
        self.quote_worker=None
        self.workbench=Workbench(self);self.annotations=Annotations(self);self.plan_worker=None
        self.proactive=Proactive(self);self.proactive_worker=None;self.proactive_context_worker=None
        # A crashed in-flight send is ambiguous: never blindly repeat an external message.
        for e in store.pending_deliveries():
            if e['delivery'] in ('待发送','发送中'):store.delivery(e['id'],'结果未知','上次发送时运行中断，请核对微信，不自动重复发送')

    def parameters(self):return {**DEFAULTS,**self.store.setting('parameters',{})}
    def profile_research(self):
        from .profile_research import read
        return read(self.store.directory)
    def state(self,compact=False):
        rows=[{**w,'data':self.store.cache(w['code'])} for w in self.store.watches()]
        return dict(assistant_monitor=None if compact else self.proactive.snapshot(),workbench=self.workbench.snapshot(),version=__version__,movements=self.movements.get(),watches=rows,events=self.store.events(),episodes=self.store.episodes(),
                    candidates=CANDIDATES,enabled=self.store.setting('enabled',True),parameters=self.parameters(),
                    wechat_configured=self.notifier.configured(),busy=self.busy,last_check=self.last_check,
                    next_check=self.next_check,server_time=now_cn().isoformat(),phase=session(now_cn()),
                    research_runs=self.store.research_list(),subscriptions=self.research.subscriptions(),
                    price_alerts=self.desk.alerts(),groups=self.store.groups(),metadata=self.store.metadata(),brief=overview(self),
                    briefs={p:self.store.setting('brief:'+now_cn().date().isoformat()+':'+p) for p in ('盘前','盘中','盘后')})
    def add(self,code,group=None):
        if instrument_type(code)=='index':raise ValueError('指数从大盘入口查看，无需加入收藏')
        quote=self.market.quote(code)
        with self.lock:
            self.store.add(code,quote['name'],enabled=False,group=group)
            self.store.put_cache(code,{**self.store.cache(code),'quote':quote,'quote_checked':now_cn().isoformat(),'quote_error':''})
        self.launch_check()
        return quote
    def monitoring_settings(self):
        from . import monitor_policy as policy,expenses
        with self.lock:
            with self.store.connect() as db:used=len(policy.today(db,now_cn()))
            return dict(enabled=self.store.setting('enabled',True),parameters=self.parameters(),
                        policy=policy.read(self.store),used=used,
                        push_paused=self.store.setting('assistant:push_paused',False),
                        daily_limit_cny=self.store.setting(expenses.SETTING,{}).get('daily_limit_cny'),
                        automatic=self.proactive.enabled(),channels=self.store.setting('assistant:channels',['weixin','qq']))
    def configure(self,data):
        with self.lock:
            values={}
            if 'enabled' in data:
                if type(data['enabled']) is not bool:raise ValueError('监控开关必须为布尔值。')
                values['enabled']=data['enabled']
            if 'parameters' in data:
                p=data['parameters']
                if not isinstance(p,dict):raise ValueError('监控参数格式无效。')
                merged={**self.parameters(),**p}
                band=merged['band_atr'];days=merged['confirm_days'];interval=merged['interval_seconds']
                if type(band) not in (int,float) or not math.isfinite(band) or not 0.1<=band<=2 or type(days) is not int or not 1<=days<=10 or type(interval) is not int or interval not in (60,300,900):
                    raise ValueError('参数超出可调整范围。')
                values['parameters']=dict(band_atr=band,confirm_days=days,interval_seconds=interval)
            if 'channels' in data:
                channels=data['channels']
                if not isinstance(channels,list) or any(c not in ('weixin','qq') for c in channels) or len(set(channels))!=len(channels):
                    raise ValueError('请选择微信或 QQ')
                values['assistant:channels']=channels
            if 'automatic' in data and type(data['automatic']) is not bool:raise ValueError('自动研判开关无效')
            from . import monitor_policy as policy,expenses
            if 'daily_limit_cny' in data:
                values[expenses.SETTING]=expenses.validated_budget({'daily_limit_cny':data['daily_limit_cny']})
            if 'policy' in data:
                values[policy.KEY]=policy.validate(data['policy'])
            selected=values.get(policy.KEY,policy.read(self.store))
            if 'push_paused' in data:
                if type(data['push_paused'])!=bool:raise ValueError('推送开关无效')
                values['assistant:push_paused']=data['push_paused']
            if 'channels' in data or 'push_paused' in data or selected['push_types']!=policy.read(self.store)['push_types']:
                values['assistant:push_since']=now_cn().isoformat()
            if data.get('automatic',self.proactive.enabled()) and not (selected['deep'] or selected['checkpoints'] or (selected['event_kinds'] and selected['max_events'])):
                raise ValueError('请先选择研判时间或事件，或关闭自动研判')
            if data.get('token') and data.get('clear_token'):raise ValueError('不能同时保存和清除密钥。')
            # Validate and protect credentials before committing any settings.
            if data.get('token'):self.notifier.save(data['token'])
            if data.get('clear_token'):self.notifier.clear()
            if 'automatic' in data or policy.KEY in values:
                self.proactive._configure({'enabled':data.get('automatic',self.proactive.enabled())},values)
            else:self.store.set_settings(values)
            self.next_check=None
    def flush_notifications(self,clock=None):
        # One sender; network requests never hold the application lock.
        if not self.sender_lock.acquire(blocking=False):return
        try:
            for e in self.store.pending_deliveries():
                if self.stop.is_set():break
                if e['delivery']!='等待发送':continue
                with self.lock:
                    now=clock or now_cn()
                    # No live strategy adapter has passed admission. Old market
                    # candidates in the delivery queue become timeline records.
                    if e['kind']!='测试':
                        self.store.delivery(e['id'],'仅记录','');continue
                    try:age=(now-datetime.fromisoformat(e['created'])).total_seconds()
                    except (ValueError,TypeError):age=float('inf')
                    if age>900 or age < -60:
                        self.store.delivery(e['id'],'已过期','未发送旧提醒；请查看原发生时间与当前监控状态');continue
                    if not self.store.claim_delivery(e['id']):continue
                self.deliver(e['id'],e['kind'],e['body']+'\n记录时间：'+e['created'])
        finally:self.sender_lock.release()
    def notification_loop(self):
        while not self.stop.is_set():
            self.flush_notifications()
            self.stop.wait(.5)
    def notify_event(self,code,kind,body,key,push=True):
        id=self.store.event(code,kind,now_cn().isoformat(),body,key,'等待发送' if push and kind=='测试' else '仅记录')
        return id
    def deliver(self,id,kind,body):
        try:status,detail=self.notifier.send('观策 · '+kind,body)
        except Exception:status,detail='发送失败','通知模块失败，请检查本机设置'
        self.store.delivery(id,status,detail)
    def test_notification(self):
        with self.lock:
            recent=self.store.setting('last_test',0)
            if time.time()-recent<30:raise ValueError('测试通知间隔至少 30 秒。')
            self.store.set_setting('last_test',time.time())
            id=self.notify_event(None,'测试','这是一条 ETF 观察测试通知，不是行情信号。\n'+now_cn().isoformat(),str(uuid.uuid4()))
            return next(e for e in self.store.events() if e['id']==id)
    def launch_check(self):
        with self.lock:
            if self.busy or self.stop.is_set():return False
            self.busy=True
        self.worker=threading.Thread(target=self.check,args=(True,),daemon=True);self.worker.start();return True
    def check(self,claimed=False,clock=None):
        with self.lock:
            if self.busy and not claimed:return False
            self.busy=True
        now=clock or now_cn()
        try:
            for watch in self.store.watches():
                if self.stop.is_set():break
                code=watch['code'];old=self.store.cache(code)
                stage='quote'
                try:
                    q=self.market.quote(code)
                    stage='history'
                    # Reuse history within the same date; closing must obtain complete bars.
                    cached=old.get('bars',[])
                    if old.get('history_date')==now.date().isoformat() and session(now)=='intraday' and cached and cached[-1]['date']==q['date']:
                        bars=cached
                    else:bars=self.market.history(code)
                    stage='validation';now=clock or now_cn()
                    if not bars or bars[-1]['date']!=q['date']:
                        raise ValueError('历史行情尚未更新至当前报价日期，等待数据同步。')
                    prior=[b for b in bars if b['date']<q['date']]
                    if not prior:raise ValueError('没有可用于判断的已完成历史行情。')
                    if abs(prior[-1]['close']-q['previous'])>max(0.003,q['previous']*0.001):
                        raise ValueError('历史复权与当前报价基准不一致，暂停信号判断。')
                    ready,reason=quote_ready(q,now)
                    phase=session(now)
                    complete=prior
                    stamp=datetime.fromisoformat(q['timestamp'])
                    finished=ready and now.hour*60+now.minute>=910 and stamp.hour*60+stamp.minute>=900
                    if q['date']<now.date().isoformat():
                        # Historical final bars outrank an old intraday quote snapshot.
                        complete=bars
                    elif finished:
                        complete=prior+[dict(date=q['date'],open=q['open'],close=q['price'],high=q['high'],low=q['low'],volume=q['volume'])]
                    # UI can change/remove a watch while network I/O is in flight.
                    # Re-read and compute under the same lock as configuration edits.
                    with self.lock:
                        current=next((w for w in self.store.watches() if w['code']==code),None)
                        if not current:continue
                        analysis=analyze(prior,{**self.parameters(),'price_tick':.01 if q.get('kind')=='stock' else .001},current['mode'])
                        data=dict(quote=q,bars=bars,analysis=analysis,history_date=now.date().isoformat(),checked=now.isoformat(),
                                  health='正常' if ready else '等待行情',message=reason,signal='非监控时段' if phase=='closed' else '条件未触发')
                        if current['enabled'] and self.store.setting('enabled',True) and not self.stop.is_set():
                            self.evaluate(current,data,complete,phase,now,allow_new=ready and phase!='closed')
                            self.research.forward(code,complete,now)
                        elif not self.store.setting('enabled',True) or not current['enabled']:data['signal']='监控已暂停'
                        if not ready and data['signal'] not in ('确认','失效','到期','基准变化'):data['signal']='无当日行情；仅核对历史观察'
                        self.store.put_cache(code,data)
                        if finished:self.reconciled_dates[code]=now.date().isoformat()
                except Exception as exc:
                    now=clock or now_cn()
                    error=str(exc) if isinstance(exc,ValueError) else '行情服务暂不可用，请稍后重试（'+type(exc).__name__+'）'
                    with self.lock:
                        current=next((w for w in self.store.watches() if w['code']==code),None)
                        if not current or self.stop.is_set():continue
                        self.store.put_cache(code,{**old,'health':'数据异常','message':error,'checked':now.isoformat(),'signal':'本次未判断',
                                                   'error_details':dict(stage=stage,type=type(exc).__name__,**getattr(exc,'details',{}))})
                        if current['enabled']:self.notify_event(code,'数据异常',watch['name']+' '+code+'\n'+error,'error:'+code+':'+now.date().isoformat(),push=self.store.setting('enabled',True))
            self.last_check=now.isoformat()
        finally:
            self.busy=False;self.next_check=time.time()+self.parameters()['interval_seconds']
        return True
    def evaluate(self,watch,data,complete,phase,now,allow_new=True):
        code=watch['code'];q=data['quote'];today=q['date'];all_events=self.store.episodes(code)
        active=[e for e in all_events if e['status']=='观察中']
        for e in active:
            result=resolve_episode(e['payload'],complete,e['payload']['confirm_days'])
            if result:
                status,date,reason=result
                body=f"{watch['name']} {code}\n{status} · {date}\n{reason}\n支撑 {e['payload']['value']:.3f}；来源 {'、'.join(e['payload']['labels'])}"
                event_id=self.store.close_observation(e['id'],status,now.isoformat(),body)
                data['signal']=status
            else:data['signal']='等待收盘企稳确认'
        active=[e for e in self.store.episodes(code) if e['status']=='观察中']
        # One active observation per symbol: prevents nearby overlapping supports spamming.
        last=next(iter(all_events),None)
        if last and abs(q['price']-last['payload']['value'])>last['payload']['width']*1.5:
            self.store.set_setting('rearmed:'+code,True)
        if active or not allow_new:return
        if any(e['date']==today for e in all_events):return
        support=nearby(data['analysis'],q['price'])
        if not support:return
        # Continuing to sit in the same support zone does not create another daily event.
        if last and abs(q['price']-last['payload']['value'])<=last['payload']['width'] and not self.store.setting('rearmed:'+code,False):
            return
        payload={**support,'date':today,'price':q['price'],'confirm_days':self.parameters()['confirm_days'],'rule_version':__version__}
        body=f"{watch['name']} {code}\n接近支撑，尚未确认企稳\n现价 {q['price']:.3f}；支撑 {support['value']:.3f} ± {support['width']:.3f}\n依据：{'、'.join(support['labels'])}\n行情时间：{q['timestamp']}\n来源：{q['source']}"
        id,event_id=self.store.open_observation(code,today,payload,now.isoformat(),body)
        self.store.set_setting('rearmed:'+code,False)
        data['signal']='接近支撑'
        if phase=='closing':
            result=resolve_episode(payload,complete,payload['confirm_days'])
            if result:
                status,date,reason=result;data['signal']=status
                body=f"{watch['name']} {code}\n{reason}\n收盘 {q['price']:.3f}；支撑 {support['value']:.3f}"
                event_id=self.store.close_observation(id,status,now.isoformat(),body)
    def scheduler(self):
        while not self.stop.is_set():
            now=now_cn()
            catchup=now.hour*60+now.minute>=910 and (any(e['status']=='观察中' and self.reconciled_dates.get(e['code'])!=now.date().isoformat() for e in self.store.episodes()) or any(s['enabled'] and self.reconciled_dates.get(code)!=now.date().isoformat() for code,s in self.research.subscriptions().items()))
            if (session(now)!='closed' or catchup) and not self.busy and (self.next_check is None or time.time()>=self.next_check):
                self.launch_check()
            self.stop.wait(5)
    def start(self):
        self.proactive_worker=threading.Thread(target=self.proactive_loop,daemon=True);self.proactive_worker.start()
        threading.Thread(target=self.discovery_loop,daemon=True).start()
        self.proactive_context_worker=threading.Thread(target=self.proactive_context_loop,daemon=True);self.proactive_context_worker.start()
        self.plan_worker=threading.Thread(target=self.workbench.loop,daemon=True);self.plan_worker.start()
        self.quote_worker=threading.Thread(target=self.quote_loop,daemon=True);self.quote_worker.start()
        self.sender=threading.Thread(target=self.notification_loop,daemon=True);self.sender.start()
        self.scheduler_thread=threading.Thread(target=self.scheduler,daemon=True);self.scheduler_thread.start()
        # Startup also reconciles observations if the computer missed the close.
        self.launch_check()
    def close(self):
        self.stop.set()
        for thread in (self.worker,self.sender,self.scheduler_thread,self.quote_worker,self.plan_worker,self.proactive_worker,self.proactive_context_worker):
            if thread and thread is not threading.current_thread():thread.join(26)
        for thread in list(self.workbench.jobs.values()):
            if thread is not threading.current_thread():thread.join(26)

    def proactive_loop(self):
        while not self.stop.is_set():
            try:
                self.proactive.tick()
            except Exception as exc:self.store.set_setting('assistant:loop_error',dict(at=now_cn().isoformat(),error=type(exc).__name__))
            self.stop.wait(5)

    def discovery_loop(self):
        from .opportunities import tick
        while not self.stop.is_set():
            try:tick(self)
            except Exception as exc:self.store.set_setting('discovery:error',dict(at=now_cn().isoformat(),error=type(exc).__name__))
            self.stop.wait(60)

    def proactive_context_loop(self):
        while not self.stop.is_set():
            try:
                from .bulletins import collect
                collect(self.store)
            except Exception as exc:self.store.set_setting('bulletin_error',type(exc).__name__)
            try:
                from .market_brief import collect as collect_market
                collect_market(self.store)
            except Exception as exc:self.store.set_setting('market_brief_error',type(exc).__name__)
            try:self.proactive.refresh_benchmarks()
            except Exception as exc:self.store.set_setting('assistant:benchmark_loop_error',dict(at=now_cn().isoformat(),error=type(exc).__name__))
            self.stop.wait(30)

    def quote_loop(self):
        first=True
        while not self.stop.is_set():
            now=now_cn();hm=now.strftime('%H:%M')
            if first or (now.weekday()<5 and '09:00'<=hm<='15:15'):
                view=self.store.setting('workbench:view') or {}
                targets={w['code']:w for w in self.store.watches()}
                for code in view.get('codes',[]):targets.setdefault(code,dict(code=code))
                for watch in targets.values():
                    if self.stop.is_set():break
                    code=watch['code']
                    try:
                        quote=self.market.quote(code)
                        if (datetime.fromisoformat(quote['timestamp'])-now_cn()).total_seconds()>60:raise ValueError('行情时间超前')
                        error=''
                    except Exception:quote=None;error='行情获取失败，保留上次价格'
                    with self.lock:
                        if not any(w['code']==code for w in self.store.watches()) and code not in (self.store.setting('workbench:view') or {}).get('codes',[]):continue
                        data=self.store.cache(code)
                        if quote:data['quote']=quote
                        data.update(quote_checked=now_cn().isoformat(),quote_error=error)
                        self.store.put_cache(code,data)
                        if quote:
                            self.desk.evaluate_alerts(code,quote,now_cn())
                            self.movements.observe(code,quote)
                            self.movements.track_crossings(code,quote,now_cn())
                if not self.stop.is_set():save_brief(self)
                first=False
            self.stop.wait(30)

    def demo(self):
        # Isolated deterministic fixtures: no database writes, live quotes or messages.
        ep=dict(date='2026-11-03',value=1.0,width=.02,basis_date='2026-11-02',basis_close=1.03)
        base=[dict(date='2026-11-02',close=1.03,high=1.05)]
        stable=base+[dict(date='2026-11-03',close=1.01,high=1.02),dict(date='2026-11-04',close=1.04,high=1.045)]
        failed=base+[dict(date='2026-11-03',close=.97,high=1.02)]
        return dict(mode='合成数据演示，不发送微信、不改变真实监控',support=ep,
                    steps=['现价 1.010 进入 0.980—1.020 支撑带 → 接近预警','次日收盘 1.040 高于昨日最高 1.020 → 企稳确认','另一条路径：收盘 0.970 跌破 0.980 → 失效'],
                    confirmation=resolve_episode(ep,stable),failure=resolve_episode(ep,failed))
