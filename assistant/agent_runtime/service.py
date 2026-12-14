from contextlib import closing
"""Provider registry and bounded asynchronous execution, independent of transports."""
import threading,time
from .contracts import RunRequest,RunCancellation

class ProviderRegistry:
    def __init__(self):self.factories={}
    def register(self,provider,factory):
        if not isinstance(provider,str) or not provider or not callable(factory):raise ValueError('provider注册无效')
        if provider in self.factories:raise ValueError('provider已注册')
        self.factories[provider]=factory
    def adapter(self,provider):
        if provider not in self.factories:raise ValueError('未安装provider: '+str(provider))
        return self.factories[provider]()
    def capabilities(self):return {name:self.adapter(name).capabilities for name in self.factories}

class RuntimeService:
    def __init__(self,store,registry,max_workers=2,context_loader=None,skills_loader=None,config_transform=None,session_context_loader=None):
        if type(max_workers) is not int or not 1<=max_workers<=8:raise ValueError('max_workers须为1至8')
        self.store=store;self.registry=registry;self.max_workers=max_workers
        self.stop_event=threading.Event();self.wake=threading.Event();self.lock=threading.Lock();self.active={};self.adapters={};self.threads=[]
        self.started_at=None;self.last_error=None
        self.context_loader=context_loader
        self.skills_loader=skills_loader
        self.config_transform=config_transform
        self.session_context_loader=session_context_loader
        self.draining=False
        self.delivery_thread=None;self.last_delivery_error=None
    def drain(self,enabled=True):
        with self.lock:self.draining=enabled
        self.wake.set()
        return self.status()
    def active_key(self):
        import sqlite3
        path=self.store.directory/'channel-state.sqlite';key='owner-default'
        if path.exists():
            with closing(sqlite3.connect(path)) as db:
                selected=db.execute("SELECT value FROM state WHERE key='active'").fetchone()
                if selected:key=selected[0]
        return key
    def chat(self,data):
        from agent_config import defaults
        defaults_=defaults();key=data.get('key') or self.active_key()
        session=self.store.session(key=key)
        if not session:session=self.create_session(dict(key=key,provider=data.get('provider',defaults_['provider']),model=data.get('model',defaults_['model']),cwd=data.get('cwd',defaults_['cwd'])))
        provider=data.get('provider',session['provider']);model=data.get('model',session['model']);cwd=data.get('cwd',session['cwd'])
        self.registry.adapter(provider)
        if (provider,model,str(cwd))!=(session['provider'],session['model'],session['cwd']):
            session=self.store.bind(session['id'],provider,model,cwd)
        return self.submit({**data,'session_id':session['id']})
    def create_session(self,data):
        self.registry.adapter(data.get('provider','codex'))
        return self.store.create_session(data.get('key'),data.get('provider','codex'),data.get('model'),data.get('cwd'),data.get('config'))
    def submit(self,data):
        value=self.store.submit(data.get('session_id'),data.get('prompt'),data.get('idempotency_key'),data.get('config'),data.get('output_schema'),data.get('images'),data.get('context_only',False))
        self.wake.set();return value
    def cancel(self,identity):
        value=self.store.cancel(identity)
        with self.lock:
            cancel=self.active.get(identity)
            if cancel:cancel.request_user_cancel()
        self.wake.set();return value
    def steer(self,data):
        identity=data.get('id');record=self.store.reserve_steer(identity,data.get('request_id'),data.get('prompt'),data.get('images'))
        if record['reused']:return record['result']
        with self.lock:adapter=self.adapters.get(identity)
        job=self.store.job(identity)
        if job['status']!='running' or not adapter or not callable(getattr(adapter,'steer',None)):
            result={'status':'not_accepted','accepted':False,'error':'当前任务未运行或适配器不支持运行中补充'}
        else:
            try:result=adapter.steer(data['prompt'],data.get('images'))
            except Exception as exc:result={'status':'unknown','accepted':None,'error':type(exc).__name__+'：未取得补充回执，不自动重放'}
        return self.store.finish_steer(record['id'],result)
    def start(self):
        if self.threads:raise ValueError('运行服务已启动')
        self.store.recover_interrupted();self.started_at=time.time()
        for index in range(self.max_workers):
            thread=threading.Thread(target=self._worker,name='agent-runtime-'+str(index),daemon=True);thread.start();self.threads.append(thread)
        self.delivery_thread=threading.Thread(target=self._delivery_worker,name='agent-delivery',daemon=True);self.delivery_thread.start()
    def _delivery_worker(self):
        from .goal_budget import deliver_pending
        while not self.stop_event.is_set():
            try:deliver_pending(self.store);self.last_delivery_error=None
            except Exception as exc:self.last_delivery_error=type(exc).__name__+': '+str(exc)[:200]
            try:
                from evolution_observations import collector
                collector(self.store.directory.parent)
                if not self.draining:
                    from evolution_loop import tick
                    tick(self.store.directory.parent,self)
                self.last_learning_error=None
            except Exception as exc:self.last_learning_error=type(exc).__name__+': '+str(exc)[:200]
            self.stop_event.wait(10)
    def _worker(self):
        while not self.stop_event.is_set():
            try:
                with self.lock:
                    job=None if self.draining else self.store.claim()
                    if job is not None:
                        cancel=RunCancellation();self.active[job['id']]=cancel
            except Exception as exc:
                self.last_error=dict(at=time.time(),error=type(exc).__name__)
                self.stop_event.wait(1);continue
            if job is None:self.wake.wait(.25);self.wake.clear();continue
            deadline=None
            try:
                current=self.store.job(job['id'])
                if current['cancel_requested']:cancel.request_user_cancel()
                elif self.stop_event.is_set():cancel.set()
                session=self.store.session(job['session_id']);adapter=self.registry.adapter(session['provider'])
                if job.get('context_only') and not adapter.capabilities.get('append_context',False):raise ValueError('Current harness does not support silent context updates; no model turn was started')
                with self.lock:self.adapters[job['id']]=adapter
                config={**session['config'],**(job['config'] or {})}
                from evolution_runtime import is_evaluation,configure as evaluation_config
                evaluation=is_evaluation(session,config)
                if evaluation:config=evaluation_config(config)
                if not evaluation and (self.context_loader or self.session_context_loader):
                    # Trusted instance properties win over stale client snapshots.
                    properties=self.session_context_loader(session) if self.session_context_loader else self.context_loader()
                    config['instructions']=properties+self.store.handover(session['id'],session['provider'],job['id'])
                if not evaluation and self.skills_loader and 'skills' not in config:config['skills']=self.skills_loader()
                if not evaluation and self.config_transform:config=self.config_transform(session,config)
                from .goal_budget import prepare,limit_text
                if session['provider']=='dsh':
                    from .dsh_goal import prepare as prepare_dsh
                    exhausted=prepare_dsh(self.store,session,job,config)
                else:
                    exhausted=prepare(self.store,session,job,config)
                if exhausted:
                    self.store.finish(job['id'],'yielded',exhausted if isinstance(exhausted,str) else limit_text(exhausted))
                    continue
                from .session_tools import bind_session
                config=bind_session(config,session['id'])
                request=RunRequest(prompt=job['prompt'],cwd=session['cwd'],model=session['model'],native_session_id=session['native_session_id'],
                    config=config,output_schema=job['output_schema'],images=tuple(job.get('images') or ()),context_only=job.get('context_only',False))
                def event(value):
                    if value.get('provider') not in (None,session['provider']):raise ValueError('运行事件provider与绑定会话不符')
                    self.store.append_event(job['id'],value)
                    if evaluation and value.get('type')=='usage':
                        total=value.get('usage',{}).get('total',{})
                        if all(type(total.get(k)) is int for k in ('inputTokens','cachedInputTokens','outputTokens')) and total['inputTokens']-total['cachedInputTokens']+total['outputTokens']>=config['goal_run_limits']['max_usage_units']:cancel.set()
                if evaluation:
                    deadline=threading.Timer(config['goal_run_limits']['max_seconds'],cancel.set)
                    deadline.daemon=True;deadline.start()
                result=adapter.run(request,event,cancel)
                status=result.status if result.status in ('completed','failed','cancelled','interrupted','yielded') else 'failed'
                if cancel.is_set():status='cancelled'
                self.store.finish(job['id'],status,result.final_text,result.error,result.usage,result.native_session_id)
            except Exception as exc:
                self.store.finish(job['id'],'cancelled' if cancel.is_set() else 'failed',error=type(exc).__name__+': '+str(exc)[:1000])
            finally:
                if deadline:deadline.cancel()
                with self.lock:
                    self.active.pop(job['id'],None);self.adapters.pop(job['id'],None)
                self.wake.set()
    def status(self):
        with self.lock:active=list(self.active)
        return dict(running=any(t.is_alive() for t in self.threads) and not self.stop_event.is_set(),draining=self.draining,started_at=self.started_at,max_workers=self.max_workers,
            worker_threads_alive=sum(t.is_alive() for t in self.threads),last_error=self.last_error,
            delivery_running=bool(self.delivery_thread and self.delivery_thread.is_alive()),delivery_error=self.last_delivery_error,
            learning_error=getattr(self,'last_learning_error',None),
            active_job_ids=active,counts=self.store.counts(),providers=self.registry.capabilities(),automatic_replay=False)
    def close(self):
        self.stop_event.set();self.wake.set()
        with self.lock:
            for cancel in self.active.values():cancel.set()
        for thread in self.threads:thread.join(5)
        if self.delivery_thread:self.delivery_thread.join(5)
