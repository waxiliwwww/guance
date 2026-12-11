"""Persisted discussions, display commands and executable tracking plans."""
import copy,uuid,math,threading,time
from datetime import datetime
from .market import now_cn,symbol_for,quote_ready,session
from .desk import PERIODS,INDICATORS,indicators
from .universe import Universe

FIELDS={'change_pct','amount','turnover_pct','retreat_pct','rebound_pct','ma5_distance_pct','ma10_distance_pct','ma20_distance_pct','ma60_distance_pct','boll_lower_distance_pct','boll_upper_distance_pct','rsi14','macd_hist'}
QUOTE_FIELDS={'change_pct','amount','turnover_pct','retreat_pct','rebound_pct'}

FIELD_LABELS={'change_pct':'日内涨跌幅','amount':'成交额','turnover_pct':'换手率','retreat_pct':'较日高回落','rebound_pct':'较日低回升','ma5_distance_pct':'距前日MA5','ma10_distance_pct':'距前日MA10','ma20_distance_pct':'距前日MA20','ma60_distance_pct':'距前日MA60','boll_lower_distance_pct':'距前日BOLL下轨','boll_upper_distance_pct':'距前日BOLL上轨','rsi14':'前日RSI14','macd_hist':'前日MACD柱'}

def condition_message(items,values):
    def fmt(field,v):
        if field=='amount':return f'{v/1e8:.2f}亿' if abs(v)>=1e8 else f'{v:.0f}元'
        return f'{v:.2f}'+('%' if field.endswith('_pct') else '')
    return '；'.join(FIELD_LABELS[c['field']]+' '+fmt(c['field'],values[c['field']])+'（条件 '+c['op']+fmt(c['field'],c['value'])+'）' for c in items)

def text(value,name,limit):
    if not isinstance(value,str) or not 1<=len(value.strip())<=limit:raise ValueError(name+'长度无效')
    return value.strip()

def conditions_valid(items):
    if not isinstance(items,list) or not 1<=len(items)<=12:raise ValueError('需要1至12个明确条件，条件间为AND')
    for c in items:
        if not isinstance(c,dict) or set(c)!={'field','op','value'} or c['field'] not in FIELDS or c['op'] not in ('>=','<=') or type(c['value']) not in (int,float) or not math.isfinite(c['value']):raise ValueError('条件格式无效：field/op/value，op只支持>=或<=')
    return items

def quote_values(q):
    return dict(change_pct=(q['price']/q['previous']-1)*100,amount=q.get('amount'),turnover_pct=q.get('turnover_pct'),retreat_pct=(1-q['price']/q['high'])*100,rebound_pct=(q['price']/q['low']-1)*100)

def matches(conditions,values):
    unknown=False
    for c in conditions:
        v=values.get(c['field'])
        if v is None or not math.isfinite(v):unknown=True;continue
        if (c['op']=='>=' and v<c['value']) or (c['op']=='<=' and v>c['value']):return False
    return None if unknown else True

class Workbench:
    def __init__(self,monitor):
        self.m=monitor;self.universe=Universe(monitor);self.jobs={};self.joblock=threading.Lock()
    def records(self,key):return self.m.store.setting('workbench:'+key,[])
    def snapshot(self):
        view=self.m.store.setting('workbench:view')
        if view:
            for q in view['instruments']:
                cached=self.m.store.cache(q['code'])
                if cached.get('quote'):q.update(cached['quote'])
                q['quote_error']=cached.get('quote_error','')
        return dict(annotations=self.m.annotations.list(),notifications=dict(enabled=self.m.store.setting('enabled',True),configured=self.m.notifier.configured()),view=view,notes=self.records('notes'),plans=self.records('plans'),capabilities=dict(fields=sorted(FIELDS),operators=['>=','<='],combine='AND',max_active=5,full_market_min_interval=900,scope=['all','watchlist','group','codes'],field_units={'amount':'元，其余pct字段单位百分数；均线/BOLL距离=(现价/前一完成交易日指标-1)*100','rsi14':'前一完成日线RSI14，0到100','macd_hist':'前一完成日线MACD柱，价格单位'},execution='AND条件，不支持任意代码或自然语言直接执行；全市场逐批行情不是同一瞬间快照'))
    def revision(self,kind,id,revision):
        if kind not in ('plan','note') or not isinstance(id,str) or len(id)!=32 or any(c not in '0123456789abcdef' for c in id) or type(revision) is not int or revision<1:raise ValueError('版本查询参数无效')
        value=self.m.store.setting('workbench:'+kind+'-history:'+id+':'+str(revision))
        current=next((x for x in self.records('plans' if kind=='plan' else 'notes') if x['id']==id and x['revision']==revision),None)
        if value is None and current is None:raise ValueError('版本不存在')
        return value or current
    def view(self,d):
        if d.get('clear') is True:
            with self.m.lock:self.m.store.set_setting('workbench:view',None)
            return {'cleared':True}
        codes=d.get('codes');mode=d.get('mode','single');inds=d.get('indicators',['MA','VOL']);period=d.get('period','intraday')
        if mode not in ('single','compare') or not isinstance(codes,list) or not 1<=len(codes)<= (1 if mode=='single' else 3) or len(set(codes))!=len(codes):raise ValueError('单标的1只，对比1至3只')
        for c in codes:symbol_for(c)
        if period not in PERIODS or d.get('adjust','qfq') not in ('qfq','hfq','none') or d.get('axis','percent') not in ('percent','price'):raise ValueError('周期/坐标参数无效')
        if not isinstance(inds,list) or len(inds)>(10 if mode=='single' else 3) or any(i not in INDICATORS for i in inds):raise ValueError('指标选择无效')
        # View-only instruments are ephemeral in the browser; never auto-favorite.
        instruments=[self.m.desk.quote(c) for c in codes]
        v=dict(id=uuid.uuid4().hex,mode=mode,codes=codes,instruments=instruments,period=period,indicators=inds,adjust=d.get('adjust','qfq'),axis=d.get('axis','percent'),created=now_cn().isoformat())
        for key,allowed in [('list_sort',('default','asc','desc')),('list_filter',('all','alerts','changes','stocks','etfs','auto:strong','auto:retreat','auto:rebound'))]:
            if key in d:
                if d[key] not in allowed:raise ValueError('清单筛选或排序无效')
                v[key]=d[key]
        if 'list_group' in d:
            if d['list_group'] not in ['', '__none']+self.m.store.groups():raise ValueError('展示分组不存在')
            v['list_group']=d['list_group']
        with self.m.lock:
            for q in instruments:
                if not q.get('stale'):self.m.store.put_cache(q['code'],{**self.m.store.cache(q['code']),'quote':q,'quote_error':'','quote_checked':now_cn().isoformat()})
            self.m.store.set_setting('workbench:view',v)
        return v
    def note(self,d):
        id=d.get('id') or uuid.uuid4().hex
        with self.m.lock:
            notes=self.records('notes');old=next((n for n in notes if n['id']==id),None)
            if d.get('id') and old is None:raise ValueError('记录不存在')
            if d.get('delete'):
                self.m.store.set_setting('workbench:notes',[n for n in notes if n['id']!=id]);return {'ok':True}
            codes=d.get('codes',[])
            if not isinstance(codes,list) or len(codes)>30:raise ValueError('最多关联30只')
            for c in codes:symbol_for(c)
            kind=d.get('kind','commentary')
            if kind not in ('commentary','discussion','strategy'):raise ValueError('记录类型无效')
            n=dict(id=id,title=text(d.get('title'),'标题',80),body=text(d.get('body'),'正文',8000),codes=codes,kind=kind,source=text(d.get('source','外部智能体'),'来源',80),created=old['created'] if old else now_cn().isoformat(),updated=now_cn().isoformat(),revision=(old or {}).get('revision',0)+1)
            if len(notes)>=300 and old is None:raise ValueError('记录已满，请先整理')
            if old:self.m.store.set_setting('workbench:note-history:'+id+':'+str(old['revision']),old)
            self.m.store.set_setting('workbench:notes',[n]+[x for x in notes if x['id']!=id]);return n
    def plan(self,d):
        with self.m.lock:
            plans=self.records('plans');old=next((p for p in plans if p['id']==d.get('id')),None)
            if d.get('id') and not old:raise ValueError('方案不存在')
            if d.get('action') in ('pause','activate','archive'):
                if d['action']=='activate' and old.get('expires','9999')<now_cn().date().isoformat():raise ValueError('方案已到期')
                p=copy.deepcopy(old);p['status']={'pause':'paused','activate':'active','archive':'archived'}[d['action']];p['updated']=now_cn().isoformat();p['revision']+=1
                if p['status']!='active' and p.get('run') and p['run']['status']=='running':p['run'].update(status='cancelled',finished=now_cn().isoformat())
            else:
                scope=d.get('scope','all');codes=d.get('codes',[]);interval=d.get('interval_seconds',900 if scope=='all' else 60)
                if scope not in ('all','watchlist','group','codes'):raise ValueError('筛选范围无效')
                if not isinstance(codes,list) or len(codes)>500:raise ValueError('候选池最多500只')
                for c in codes:symbol_for(c)
                if scope=='codes' and not codes:raise ValueError('候选池不能为空')
                if scope=='group' and d.get('group') not in self.m.store.groups():raise ValueError('分组不存在')
                if type(interval) is not int or not (900 if scope=='all' else 30)<=interval<=86400:raise ValueError('全市场最短15分钟；指定池最短30秒')
                if d.get('kind','all') not in ('all','stock','etf'):raise ValueError('证券类型无效')
                expires=d.get('expires',now_cn().date().isoformat());datetime.strptime(expires,'%Y-%m-%d')
                if expires<now_cn().date().isoformat():raise ValueError('方案已到期')
                name_contains=d.get('name_contains','')
                if not isinstance(name_contains,str) or len(name_contains)>30:raise ValueError('名称关键字最多30字')
                active=d.get('activate',False);push=d.get('notify',False)
                if type(active) is not bool or type(push) is not bool:raise ValueError('启用/通知需为布尔值')
                p=dict(id=old['id'] if old else uuid.uuid4().hex,title=text(d.get('title'),'标题',80),thesis=text(d.get('thesis'),'方案说明',4000),scope=scope,name_contains=name_contains,codes=list(dict.fromkeys(codes)),group=d.get('group',''),kind=d.get('kind','all'),conditions=conditions_valid(d.get('conditions')),interval_seconds=interval,expires=expires,notify=push,status='active' if active else 'draft',revision=(old or {}).get('revision',0)+1,created=(old or {}).get('created',now_cn().isoformat()),updated=now_cn().isoformat(),run=None)
            if p['status']=='active' and sum(x['status']=='active' and x['expires']>=now_cn().date().isoformat() for x in plans if x['id']!=p['id'])>=5:raise ValueError('最多同时运行5个方案')
            if len(plans)>=100 and not old:raise ValueError('最多保存100个方案')
            if old:self.m.store.set_setting('workbench:plan-history:'+p['id']+':'+str(old['revision']),old)
            self.m.store.set_setting('workbench:plans',[p]+[x for x in plans if x['id']!=p['id']]);self.cancel_pending(p['id'])
            if p['status']=='active':self.launch(p)
            return p
    def cancel_pending(self,id):
        with self.m.store.connect() as db:db.execute("UPDATE events SET delivery='已取消',detail='方案已修改或暂停' WHERE unique_key LIKE ? AND delivery='等待发送'",('plan:'+id+':%',))
    def publish(self,id,revision,run):
        with self.m.lock:
            plans=self.records('plans');p=next((p for p in plans if p['id']==id),None)
            if not p or p['revision']!=revision or p['status']!='active':return False
            p['run']=copy.deepcopy(run);self.m.store.set_setting('workbench:plans',plans);return True
    def valid(self,p):
        return not self.m.stop.is_set() and any(x['id']==p['id'] and x['revision']==p['revision'] and x['status']=='active' for x in self.records('plans'))
    def run(self,p):
        run=dict(id=uuid.uuid4().hex,started=now_cn().isoformat(),status='running',total=0,checked=0,valid=0,unknown=0,excluded=0,unknown_samples=[],matches=[],error='',source='腾讯公开行情',coverage='尚未取得候选范围')
        new_hits=[]
        try:
            if not self.publish(p['id'],p['revision'],run):return
            if p['scope']=='all':
                with self.universe.lock:cat=self.universe.catalogue()
                candidates=[r for r in cat['rows'] if p['kind']=='all' or r['kind']==p['kind']];run['catalogue']=dict(date=cat['date'],counts=cat['counts'],source=cat['source']);codes=[r['code'] for r in candidates]
            elif p['scope']=='codes':codes=p['codes']
            else:
                meta=self.m.store.metadata();codes=[w['code'] for w in self.m.store.watches() if p['scope']=='watchlist' or meta.get(w['code'],{}).get('group_name')==p['group']]
            if p['kind']!='all':
                from .market import instrument_type
                codes=[c for c in codes if instrument_type(c)==p['kind']]
            run['total']=len(codes);run['coverage']='沪深证券目录候选；非ETF基金单独排除，异常/过期报价计未判断';self.publish(p['id'],p['revision'],run)
            for start in range(0,len(codes),60):
                if not self.valid(p):
                    run.update(status='interrupted',finished=now_cn().isoformat());return
                batch=codes[start:start+60]
                try:quotes,errors=self.universe.quotes(batch)
                except Exception as e:quotes={};errors={c:str(e) for c in batch}
                for code,error in errors.items():
                    if '此基金类型暂未支持' in error:run['excluded']+=1
                    else:
                        run['unknown']+=1
                        if len(run['unknown_samples'])<10:run['unknown_samples'].append(dict(code=code,error=error))
                for code,q in quotes.items():
                    if not self.valid(p):
                        run.update(status='interrupted',finished=now_cn().isoformat());return
                    if p.get('name_contains') and p['name_contains'] not in q['name']:
                        run['valid']+=1;continue
                    ready,reason=quote_ready(q,now_cn())
                    if not ready:
                        run['unknown']+=1
                        if len(run['unknown_samples'])<10:run['unknown_samples'].append(dict(code=code,error=reason))
                        continue
                    vals=quote_values(q);pre=[c for c in p['conditions'] if c['field'] in QUOTE_FIELDS]
                    if matches(pre,vals) is False:run['valid']+=1;continue
                    if any(c['field'] not in QUOTE_FIELDS for c in p['conditions']):
                        try:
                            history=[b for b in self.m.market.history(code) if b['date']<q['date']]
                            if not history or abs(history[-1]['close']-q['previous'])>(.011 if q['kind']=='stock' else .00051):raise ValueError('复权基准未对齐')
                            iv=indicators([{**b,'timestamp':i} for i,b in enumerate(history)])[-1]['values']
                            for n in (5,10,20,60):
                                ma=iv['MA'].get('ma'+str(n));vals['ma'+str(n)+'_distance_pct']=(q['price']/ma-1)*100 if ma else None
                            for side in ('lower','upper'):
                                value=iv['BOLL'].get(side);vals['boll_'+side+'_distance_pct']=(q['price']/value-1)*100 if value else None
                            vals.update(rsi14=iv['RSI'].get('rsi'),macd_hist=iv['MACD'].get('hist'))
                            self.m.stop.wait(.1)
                        except Exception as e:
                            run['unknown']+=1
                            if len(run['unknown_samples'])<10:run['unknown_samples'].append(dict(code=code,error=str(e)))
                            continue
                    ok=matches(p['conditions'],vals)
                    if ok is None:run['unknown']+=1;continue
                    run['valid']+=1
                    if ok:
                        hit=dict(code=code,name=q['name'],timestamp=q['timestamp'],change_pct=vals['change_pct'],values={c['field']:vals.get(c['field']) for c in p['conditions']});run['matches'].append(hit)
                        with self.m.lock:
                            if self.valid(p):
                                event=self.m.notify_event(code,'跟踪方案',p['title']+'\n'+q['name']+' '+code+'\n'+condition_message(p['conditions'],hit['values'])+'\n行情时间：'+q['timestamp'],'plan:'+p['id']+':'+str(p['revision'])+':'+code+':'+q['date'],False)
                                if event:new_hits.append(hit)
                run['checked']+=len(batch);self.publish(p['id'],p['revision'],run);self.m.stop.wait(.25)
            run['status']='partial' if run['unknown'] else 'complete';run['finished']=now_cn().isoformat()
            fresh=[h for h in new_hits if -60<=(now_cn()-datetime.fromisoformat(h['timestamp'])).total_seconds()<=600]
            with self.m.lock:
                if fresh and self.valid(p) and p['notify'] and session(now_cn())=='intraday' and self.m.store.setting('enabled',True):
                    body=p['title']+'：新增 '+str(len(fresh))+' 只符合条件。\n'+'\n'.join(h['name']+' '+h['code']+' '+str(round(h['change_pct'],2))+'%' for h in fresh[:10])+'\n完整条件、行情时间与结果见观策跟踪面板。'
                    self.m.notify_event(None,'跟踪方案',body,'plan:'+p['id']+':'+str(p['revision'])+':digest:'+run['id'],True)
        except Exception as e:run.update(status='error',error=str(e),finished=now_cn().isoformat())
        finally:
            self.publish(p['id'],p['revision'],run)
            with self.joblock:self.jobs.pop(p['id'],None)
    def loop(self):
        first=True
        while not self.m.stop.is_set():
            now=now_cn()
            for p in self.records('plans'):
                if p['status']!='active' or p['expires']<now.date().isoformat():continue
                # Automatic scans run during trading; startup/explicit requests may
                # record a dated close snapshot but never push it as an intraday hit.
                if not first and session(now)!='intraday':continue
                r=p.get('run') or {};last=r.get('finished')
                if last and (now-datetime.fromisoformat(last)).total_seconds()<p['interval_seconds']:continue
                self.launch(p)
            first=False;self.m.stop.wait(5)
    def launch(self,p):
        with self.joblock:
            if p['id'] in self.jobs:return False
            t=threading.Thread(target=self.run,args=(copy.deepcopy(p),),daemon=True);self.jobs[p['id']]=t;t.start();return True
    def check(self,id):
        p=next((p for p in self.records('plans') if p['id']==id),None)
        if not p or p['status']!='active':raise ValueError('方案未启用')
        if p['expires']<now_cn().date().isoformat():raise ValueError('方案已到期')
        return dict(started=self.launch(p))
