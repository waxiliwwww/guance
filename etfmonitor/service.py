"""Application service shared by HTTP and future MCP/indicator adapters."""
import threading
import time
import uuid
from datetime import datetime
from .market import now_cn,session,quote_ready
from .rules import DEFAULTS,analyze,nearby,resolve_episode

CANDIDATES=[{'code':'159516','name':'半导体设备ETF国泰'},{'code':'518880','name':'黄金ETF华安'},{'code':'513120','name':'港股创新药ETF广发'}]

class Monitor:
    def __init__(self,store,market,notifier):
        self.store,self.market,self.notifier=store,market,notifier
        self.lock=threading.RLock();self.stop=threading.Event();self.busy=False
        self.last_check=None;self.next_check=None;self.worker=None
        # A crashed in-flight send is ambiguous: never blindly repeat an external message.
        for e in store.pending_deliveries():
            if e['delivery'] in ('待发送','发送中'):store.delivery(e['id'],'结果未知','上次发送时运行中断，请核对微信，不自动重复发送')
            else:self.deliver(e['id'],e['kind'],e['body'])
    def parameters(self):return {**DEFAULTS,**self.store.setting('parameters',{})}
    def state(self):
        rows=[{**w,'data':self.store.cache(w['code'])} for w in self.store.watches()]
        return dict(version='0.1.0',watches=rows,events=self.store.events(),episodes=self.store.episodes(),
                    candidates=CANDIDATES,enabled=self.store.setting('enabled',True),parameters=self.parameters(),
                    wechat_configured=self.notifier.configured(),busy=self.busy,last_check=self.last_check,
                    next_check=self.next_check,server_time=now_cn().isoformat(),phase=session(now_cn()))
    def add(self,code):
        with self.lock:
            quote=self.market.quote(code);self.store.add(code,quote['name'])
        self.launch_check()
        return quote
    def configure(self,data):
        with self.lock:
            if 'enabled' in data:
                if type(data['enabled']) is not bool:raise ValueError('监控开关必须为布尔值。')
                self.store.set_setting('enabled',data['enabled'])
            if 'parameters' in data:
                p=data['parameters']
                band=float(p.get('band_atr',0.5));days=int(p.get('confirm_days',3));interval=int(p.get('interval_seconds',300))
                if not 0.1<=band<=2 or not 1<=days<=10 or interval not in (60,300,900):raise ValueError('参数超出可调整范围。')
                self.store.set_setting('parameters',dict(band_atr=band,confirm_days=days,interval_seconds=interval))
            if data.get('token'):self.notifier.save(data['token'])
            if data.get('clear_token'):self.notifier.clear()
    def notify_event(self,code,kind,body,key,push=True):
        id=self.store.event(code,kind,now_cn().isoformat(),body,key,'等待发送' if push else '仅记录')
        if id and push:self.deliver(id,kind,body)
        return id
    def deliver(self,id,kind,body):
        self.store.delivery(id,'发送中')
        try:status,detail=self.notifier.send('ETF观察 · '+kind,body)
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
            if self.busy:return False
            self.busy=True
        self.worker=threading.Thread(target=self.check,args=(True,),daemon=True);self.worker.start();return True
    def check(self,claimed=False,clock=None):
        with self.lock:
            if self.busy and not claimed:return False
            self.busy=True
        now=clock or now_cn()
        try:
            for watch in self.store.watches():
                if not watch['enabled']:continue
                code=watch['code'];old=self.store.cache(code)
                try:
                    q=self.market.quote(code)
                    # Reuse history within the same date; closing must obtain complete bars.
                    cached=old.get('bars',[])
                    if old.get('history_date')==now.date().isoformat() and session(now)!='closing' and cached:
                        bars=cached
                    else:bars=self.market.history(code)
                    now=clock or now_cn()
                    if not bars or bars[-1]['date']!=q['date']:
                        raise ValueError('历史行情尚未更新至当前报价日期，等待数据同步。')
                    prior=[b for b in bars if b['date']<q['date']]
                    if not prior:raise ValueError('没有可用于判断的已完成历史行情。')
                    if abs(prior[-1]['close']-q['previous'])>max(0.003,q['previous']*0.001):
                        raise ValueError('历史复权与当前报价基准不一致，暂停信号判断。')
                    ready,reason=quote_ready(q,now)
                    phase=session(now)
                    complete=prior
                    if ready and phase=='closing':
                        complete=prior+[dict(date=q['date'],open=q['open'],close=q['price'],high=q['high'],low=q['low'],volume=q['volume'])]
                    # UI can change/remove a watch while network I/O is in flight.
                    # Re-read and compute under the same lock as configuration edits.
                    with self.lock:
                        current=next((w for w in self.store.watches() if w['code']==code),None)
                        if not current:continue
                        analysis=analyze(prior,self.parameters(),current['mode'])
                        data=dict(quote=q,bars=bars,analysis=analysis,history_date=now.date().isoformat(),checked=now.isoformat(),
                                  health='正常' if ready else '等待行情',message=reason,signal='非监控时段' if phase=='closed' else '条件未触发')
                        if ready and phase!='closed' and current['enabled'] and self.store.setting('enabled',True):
                            self.evaluate(current,data,complete,phase,now)
                        elif not self.store.setting('enabled',True) or not current['enabled']:data['signal']='监控已暂停'
                        if not ready:data['signal']='本次未判断'
                        self.store.put_cache(code,data)
                except Exception as exc:
                    now=clock or now_cn()
                    error=str(exc) if isinstance(exc,ValueError) else '行情服务暂不可用，请稍后重试（'+type(exc).__name__+'）'
                    with self.lock:
                        current=next((w for w in self.store.watches() if w['code']==code),None)
                        if not current or not current['enabled']:continue
                        self.store.put_cache(code,{**old,'health':'数据异常','message':error,'checked':now.isoformat(),'signal':'本次未判断'})
                        self.notify_event(code,'数据异常',watch['name']+' '+code+'\n'+error,'error:'+code+':'+now.date().isoformat(),push=self.store.setting('enabled',True))
            self.last_check=now.isoformat()
        finally:
            self.busy=False;self.next_check=time.time()+self.parameters()['interval_seconds']
        return True
    def evaluate(self,watch,data,complete,phase,now):
        code=watch['code'];q=data['quote'];today=q['date'];all_events=self.store.episodes(code)
        active=[e for e in all_events if e['status']=='观察中']
        for e in active:
            result=resolve_episode(e['payload'],complete,e['payload']['confirm_days'])
            if result:
                status,date,reason=result
                body=f"{watch['name']} {code}\n{status} · {date}\n{reason}\n支撑 {e['payload']['value']:.3f}；来源 {'、'.join(e['payload']['labels'])}"
                push=status in ('确认','失效','基准变化')
                event_id=self.store.close_observation(e['id'],status,now.isoformat(),body,push)
                if event_id and push:self.deliver(event_id,status,body)
                data['signal']=status
            else:data['signal']='等待收盘企稳确认'
        active=[e for e in self.store.episodes(code) if e['status']=='观察中']
        # One active observation per symbol: prevents nearby overlapping supports spamming.
        if active:return
        if any(e['date']==today for e in all_events):return
        last=next(iter(all_events),None)
        if last and abs(q['price']-last['payload']['value'])>last['payload']['width']*1.5:
            self.store.set_setting('rearmed:'+code,True)
        support=nearby(data['analysis'],q['price'])
        if not support:return
        # Continuing to sit in the same support zone does not create another daily event.
        if last and abs(q['price']-last['payload']['value'])<=last['payload']['width'] and not self.store.setting('rearmed:'+code,False):
            return
        payload={**support,'date':today,'price':q['price'],'confirm_days':self.parameters()['confirm_days'],'rule_version':'0.1.0'}
        body=f"{watch['name']} {code}\n接近支撑，尚未确认企稳\n现价 {q['price']:.3f}；支撑 {support['value']:.3f} ± {support['width']:.3f}\n依据：{'、'.join(support['labels'])}\n行情时间：{q['timestamp']}\n来源：{q['source']}"
        id,event_id=self.store.open_observation(code,today,payload,now.isoformat(),body)
        self.store.set_setting('rearmed:'+code,False)
        data['signal']='接近支撑'
        self.deliver(event_id,'接近支撑',body)
        if phase=='closing':
            result=resolve_episode(payload,complete,payload['confirm_days'])
            if result:
                status,date,reason=result;data['signal']=status
                body=f"{watch['name']} {code}\n{reason}\n收盘 {q['price']:.3f}；支撑 {support['value']:.3f}"
                push=status in ('确认','失效')
                event_id=self.store.close_observation(id,status,now.isoformat(),body,push)
                if event_id and push:self.deliver(event_id,status,body)
    def scheduler(self):
        while not self.stop.is_set():
            if self.store.setting('enabled',True) and session(now_cn())!='closed' and not self.busy and (self.next_check is None or time.time()>=self.next_check):
                self.launch_check()
            self.stop.wait(5)
    def start(self):threading.Thread(target=self.scheduler,daemon=True).start()
    def demo(self):
        # Isolated deterministic fixtures: no database writes, live quotes or messages.
        ep=dict(date='2026-11-03',value=1.0,width=.02,basis_date='2026-11-02',basis_close=1.03)
        base=[dict(date='2026-11-02',close=1.03,high=1.05)]
        stable=base+[dict(date='2026-11-03',close=1.01,high=1.02),dict(date='2026-11-04',close=1.04,high=1.045)]
        failed=base+[dict(date='2026-11-03',close=.97,high=1.02)]
        return dict(mode='合成数据演示，不发送微信、不改变真实监控',support=ep,
                    steps=['现价 1.010 进入 0.980—1.020 支撑带 → 接近预警','次日收盘 1.040 高于昨日最高 1.020 → 企稳确认','另一条路径：收盘 0.970 跌破 0.980 → 失效'],
                    confirmation=resolve_episode(ep,stable),failure=resolve_episode(ep,failed))
