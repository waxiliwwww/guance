"""Durable model work queue over the monitor's existing facts and events.

This module does not fetch prices, run a model or send an external message.
Workers claim bounded leases, deliver the immediate fact, then return analysis.
"""
import json,secrets,uuid
from datetime import datetime,timedelta
from .market import now_cn,session,quote_ready,BENCHMARKS
from .movements import explain_observation

from . import monitor_policy as policy

def dumps(v):return json.dumps(v,ensure_ascii=False,allow_nan=False)

class Proactive:
    def __init__(self,monitor):
        self.m=monitor;self.store=monitor.store
        with self.store.connect() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS assistant_jobs(
                id TEXT PRIMARY KEY, unique_key TEXT UNIQUE, kind TEXT, created TEXT,
                expires TEXT, status TEXT, payload TEXT, worker TEXT, lease TEXT,
                lease_until TEXT, result TEXT, error TEXT, finished TEXT);
                CREATE TABLE IF NOT EXISTS assistant_meta(key TEXT PRIMARY KEY,value TEXT);''')
    def enabled(self):return self.store.setting('assistant:monitor',{}).get('enabled',False)
    def configure(self,d):
        with self.m.lock:return self._configure(d)
    def _configure(self,d,settings=None):
        enabled=d.get('enabled')
        if type(enabled) is not bool:raise ValueError('enabled必须为布尔值')
        stamp=now_cn().isoformat()
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute("SELECT value FROM settings WHERE key='assistant:monitor'").fetchone()
            previous=json.loads(row[0]).get('enabled',False) if row else False
            values=dict(settings or {})
            values['assistant:monitor']=dict(enabled=enabled,updated=stamp)
            db.executemany('INSERT OR REPLACE INTO settings VALUES (?,?)',[(k,dumps(v)) for k,v in values.items()])
            changed=False
            if policy.KEY in values:
                prior=policy.read(self.store)
                changed=any(prior[k]!=values[policy.KEY][k] for k in prior if k!='push_types')
                if changed:
                    db.execute("UPDATE assistant_jobs SET status='cancelled',error='研判规则已修改',finished=? WHERE status='pending' AND kind IN ('event','observation','morning','close')",(stamp,))
            if enabled and (not previous or changed):
                maximum=db.execute('SELECT COALESCE(MAX(id),0) FROM events').fetchone()[0]
                db.execute("INSERT OR REPLACE INTO assistant_meta VALUES ('event_cursor',?)",(str(maximum),))
            if not enabled and (previous or settings is None):
                db.execute("UPDATE assistant_jobs SET status='cancelled',error='主动监控已暂停',finished=? WHERE status IN ('pending','running')",(stamp,))
        if settings is None:return self.snapshot()
    def facts(self,now):
        rows=[]
        for w in self.store.watches():
            c=self.store.cache(w['code']);q=c.get('quote');ready=False;reason='缺少报价'
            if q:
                try:ready,reason=quote_ready(q,now)
                except (ValueError,TypeError,KeyError):reason='报价时间无效'
            rows.append(dict(code=w['code'],name=w['name'],alert_enabled=bool(w['enabled']),quote=q,
                checked=c.get('quote_checked') or c.get('checked'),quote_error=c.get('quote_error',''),
                health=c.get('health'),message=c.get('message'),signal=c.get('signal'),analysis=c.get('analysis'),
                ready=ready,unready_reason=reason))
        indices=[]
        for code,name in BENCHMARKS.items():
            c=self.store.cache(code)
            indices.append(dict(code=code,name=name,quote=c.get('quote'),quote_error=c.get('quote_error','')))
        return dict(as_of=now.isoformat(),watches=rows,benchmarks=indices,benchmark_snapshot=self.store.setting('assistant:benchmarks',{'available':False,'reason':'后台尚未取得指数报价'}),
            context=self.m.context.cached or {'available':False,'reason':'后台尚无市场背景快照'},
            movements=self.m.movements.get(),plans=self.m.workbench.records('plans'),
            strategy_status='尚无通过个人适配与独立未来验证的可执行策略；不得推导实盘仓位')
    def refresh_benchmarks(self):
        # Reuse the same parser/cache as the dashboard, with stale/error intact.
        now=now_cn()
        if not self.enabled() or session(now)!='intraday':return
        with self.store.connect() as db:
            row=db.execute("SELECT value FROM assistant_meta WHERE key='benchmark_attempt'").fetchone()
        if row and (now-datetime.fromisoformat(row['value'])).total_seconds()<30:return
        with self.store.connect() as db:db.execute("INSERT OR REPLACE INTO assistant_meta VALUES ('benchmark_attempt',?)",(now.isoformat(),))
        try:value=dict(available=True,**self.m.context.quotes())
        except Exception as e:value=dict(available=False,error=type(e).__name__,attempted_at=now.isoformat())
        self.store.set_setting('assistant:benchmarks',value)
    def _insert(self,db,kind,key,payload,now,seconds=900):
        identity=uuid.uuid4().hex
        db.execute('INSERT OR IGNORE INTO assistant_jobs(id,unique_key,kind,created,expires,status,payload) VALUES (?,?,?,?,?,?,?)',
            (identity,key,kind,now.isoformat(),(now+timedelta(seconds=seconds)).isoformat(),'pending',dumps(payload)))
    def source_health(self,db,now):
        """Observe repeated source attempts, including favorites without rule alerts.

        A five-second queue poll is not another quote attempt. Two independently
        timestamped failures spanning a minute are needed; no per-tick notices.
        """
        if session(now)!='intraday':return
        for watch in self.store.watches():
            code=watch['code'];cache=self.store.cache(code)
            error=cache.get('quote_error') or (cache.get('message') if cache.get('health')=='数据异常' else '')
            checked=(cache.get('quote_checked') if cache.get('quote_error') else cache.get('checked')) if error else (cache.get('quote_checked') or cache.get('checked'))
            try:
                stamp=datetime.fromisoformat(checked)
                if not -60<=(now-stamp).total_seconds()<=180:continue
            except (ValueError,TypeError):continue
            key='source_health:'+code;row=db.execute('SELECT value FROM assistant_meta WHERE key=?',(key,)).fetchone()
            state=json.loads(row['value']) if row else {}
            if state.get('checked')==checked:continue
            if error:
                if not state.get('failing'):
                    state=dict(failing=True,first_failure=checked,attempts=0,notified=False)
                state.update(checked=checked,error=str(error)[:500],attempts=state.get('attempts',0)+1)
                duration=(stamp-datetime.fromisoformat(state['first_failure'])).total_seconds()
                if state['attempts']>=2 and duration>=60 and not state['notified']:
                    # Existing rule checks may have already recorded this source
                    # failure. Preserve that identity instead of double-alerting.
                    existing=db.execute("SELECT id FROM events WHERE code=? AND kind='数据异常' AND created>=? LIMIT 1",(code,state['first_failure'])).fetchone()
                    if not existing:
                        body=watch['name']+' '+code+'\n连续行情/数据检查异常，至少两次独立检查跨越60秒。\n'+state['error']+'\n首次失败：'+state['first_failure']+'\n最近检查：'+checked+'\n保留旧行情；本次不能据此生成交易信号。'
                        db.execute('INSERT OR IGNORE INTO events(code,kind,created,body,delivery,unique_key) VALUES (?,?,?,?,?,?)',(code,'数据异常',now.isoformat(),body,'仅记录','assistant:source-error:'+code+':'+now.date().isoformat()))
                    state['notified']=True
            else:
                quote=cache.get('quote')
                try:ready=bool(quote) and quote_ready(quote,now)[0]
                except (ValueError,TypeError,KeyError):ready=False
                if not ready:continue
                if state.get('failing') and state.get('notified'):
                    body=watch['name']+' '+code+'\n行情读取恢复，最近报价时间：'+quote['timestamp']+'\n恢复是数据状态，不是买卖信号。'
                    db.execute('INSERT OR IGNORE INTO events(code,kind,created,body,delivery,unique_key) VALUES (?,?,?,?,?,?)',(code,'数据恢复',now.isoformat(),body,'仅记录','assistant:source-recovery:'+code+':'+now.date().isoformat()))
                state=dict(failing=False,checked=checked,attempts=0,notified=False)
            db.execute('INSERT OR REPLACE INTO assistant_meta VALUES (?,?)',(key,dumps(state)))
    def budget_ok(self,now):
        from .expenses import allow_automatic
        gate=allow_automatic(self.m,now)
        if self.store.setting('assistant:budget_reason')!=gate['reason']:
            self.store.set_setting('assistant:budget_reason',gate['reason'])
        return gate['allowed']
    def in_window(self,now):
        phase=session(now)
        return phase=='intraday' or (phase=='closing' and policy.read(self.store)['closing'])
    def brief_window(self,now):
        if now.weekday()>4 or not policy.read(self.store)['deep']:return None
        for key,(t,_) in policy.BRIEFS.items():
            if key=='close':continue  # legacy journals remain readable; no post-close report job
            delta=now.hour*60+now.minute-int(t[:2])*60-int(t[3:])
            if 0<=delta<3:return key
    def tick(self,clock=None):
        now=clock or now_cn()
        with self.m.lock,self.store.connect() as db:
            key=self.brief_window(now)
            allowed=self.enabled() and (key or self.in_window(now)) and self.budget_ok(now)
            db.execute("UPDATE assistant_jobs SET status='expired',error='超过有效时间，未补发旧研判' WHERE status IN ('pending','running') AND expires<?",(now.isoformat(),))
            if not self.enabled():return
            if key and allowed:
                day=now.date().isoformat()
                stamp=policy.BRIEFS[key][0]
                node=self.store.setting('node_brief:'+day+':'+stamp)
                if not node or len(policy.today(db,now))>=policy.read(self.store)['max_jobs']:return
                if node['created']<self.store.setting('assistant:monitor',{}).get('updated',''):return
                fields=('context_lines','context_links','summary','focus','quotes','issues','created')
                evidence={k:node[k][:8] if isinstance(node[k],list) else node[k] for k in fields if k in node}
                if not node.get('context_lines') and not node.get('available'):return
                from .opportunities import compact_scan
                scan=compact_scan(self.store,now)
                if scan.get('picks') and scan['slot']=='close' and ((key=='morning' and scan['date']<day) or (key=='close' and scan['date']==day)):
                    evidence['discovery']=scan
                if key=='close':
                    morning=self.store.setting('node_brief:'+day+':09:15') or {}
                    evidence['morning']=morning.get('deep_analysis') or morning.get('context_lines')
                self._insert(db,key,'brief:'+day+':'+key,dict(watches=[],report=evidence),now,seconds=330)
                return
            if not allowed:return
            self.source_health(db,now)
            last=db.execute("SELECT value FROM assistant_meta WHERE key='event_cursor'").fetchone()
            # Turning this feature on never replays the monitor's old history.
            if last is None:
                old_id=db.execute('SELECT COALESCE(MAX(id),0) FROM events').fetchone()[0]
                db.execute("INSERT INTO assistant_meta VALUES ('event_cursor',?)",(str(old_id),))
            else:old_id=int(last['value'])
            events=[explain_observation(dict(r)) for r in db.execute('SELECT * FROM events WHERE id>? ORDER BY id',(old_id,))]
            facts=None
            day=now.date().isoformat()
            phase=session(now)
            rules=policy.read(self.store)
            jobs=policy.today(db,now)
            remaining=rules['max_jobs']-len(jobs)
            event_count=sum(j['kind']=='event' for j in jobs)
            recent={(j['code'],j['trigger_kind']) for j in jobs if j['kind']=='event'
                    and now-datetime.fromisoformat(j['created'])<timedelta(minutes=rules['cooldown'])}
            for e in events:
                if remaining<=0 or event_count>=rules['max_events']:break
                if e['kind'] not in rules['event_kinds'] or e['created'][:10]!=day:continue
                pair=(e['code'],e['kind'])
                if pair in recent:continue
                try:age=(now-datetime.fromisoformat(e['created'])).total_seconds()
                except (ValueError,TypeError):continue
                if not -60<=age<=180:continue
                if facts is None:facts=self.facts(now)
                self._insert(db,'event','event:'+str(e['id']),dict(event=e,**facts),now)
                event_count+=1
                remaining-=1
                if rules['cooldown']:recent.add(pair)
            db.execute("INSERT OR REPLACE INTO assistant_meta VALUES ('event_cursor',?)",(str(events[-1]['id'] if events else old_id),))
            db.execute("INSERT OR REPLACE INTO assistant_meta VALUES ('last_tick',?)",(now.isoformat(),))
            if phase!='intraday' or remaining<=0:return
            checkpoint=next((t for t in rules['checkpoints']
                if 0<=now.hour*60+now.minute-int(t[:2])*60-int(t[3:])<3),None)
            if checkpoint is None:return
            if facts is None:facts=self.facts(now)
            if not any(w['ready'] and not w['quote_error'] for w in facts['watches']):return
            self._insert(db,'observation',f'checkpoint:{day}:{checkpoint}',dict(checkpoint=checkpoint,**facts),now)
    def request(self,d):
        kind=d.get('kind','manual')
        if kind not in ('manual','test'):raise ValueError('手动任务kind仅支持manual或test')
        question=d.get('question','核对监控运行状态和数据时间；没有新证据时不要给买卖指令。')
        if not isinstance(question,str) or not 1<=len(question)<=2000:raise ValueError('问题长度无效')
        now=now_cn()
        with self.m.lock,self.store.connect() as db:
            self._insert(db,kind,kind+':'+uuid.uuid4().hex,dict(question=question,**self.facts(now)),now)
        return self.snapshot()
    def claim(self,d):
        worker=d.get('worker')
        if not isinstance(worker,str) or not 1<=len(worker)<=80:raise ValueError('worker长度无效')
        now=now_cn();self.tick(now)
        with self.m.lock,self.store.connect() as db:
            brief=self.brief_window(now)
            allowed=self.enabled() and (brief or self.in_window(now)) and self.budget_ok(now)
            db.execute('BEGIN IMMEDIATE')
            db.execute("INSERT OR REPLACE INTO assistant_meta VALUES ('worker_poll',?)",(dumps(dict(worker=worker,at=now.isoformat())),))
            db.execute("UPDATE assistant_jobs SET status='pending',worker=NULL,lease=NULL WHERE status='running' AND lease_until<? AND expires>?",(now.isoformat(),now.isoformat()))
            query="SELECT * FROM assistant_jobs WHERE status='pending' AND expires>?"
            if brief:query+=" AND kind IN ('manual','test','morning','close')"
            else:query+=" AND kind NOT IN ('morning','close')"
            if not brief and session(now)=='closing':query+=" AND (kind IN ('manual','test') OR (kind='event' AND substr(created,12,5)>='15:10'))"
            if not allowed or not self.enabled():query+=" AND kind IN ('manual','test')"
            row=db.execute(query+" ORDER BY CASE kind WHEN 'test' THEN 0 WHEN 'manual' THEN 0 WHEN 'event' THEN 1 ELSE 2 END,created LIMIT 1",(now.isoformat(),)).fetchone()
            if not row:return {'job':None}
            lease=secrets.token_urlsafe(24);until=min(datetime.fromisoformat(row['expires']),now+timedelta(seconds=360)).isoformat()
            db.execute("UPDATE assistant_jobs SET status='running',worker=?,lease=?,lease_until=? WHERE id=?",(worker,lease,until,row['id']))
            db.execute("INSERT OR REPLACE INTO assistant_meta VALUES ('worker_claim',?)",(dumps(dict(worker=worker,at=now.isoformat(),id=row['id'])),))
            return dict(job=dict(id=row['id'],kind=row['kind'],created=row['created'],expires=row['expires'],lease=lease,lease_until=until,payload=json.loads(row['payload'])))
    def complete(self,d):
        result=d.get('result')
        if not isinstance(result,dict):raise ValueError('result格式无效')
        analysis=result.get('analysis');notify=result.get('notify');sources=result.get('sources',[]);actions=result.get('actions',[])
        if not isinstance(analysis,str) or not 1<=len(analysis)<=6000 or type(notify) is not bool:raise ValueError('analysis/notify格式无效')
        if not isinstance(sources,list) or len(sources)>20 or not isinstance(actions,list) or len(actions)>20 or len(dumps(sources))+len(dumps(actions))>1700:raise ValueError('sources/actions格式无效或超过1700字')
        now=now_cn()
        with self.m.lock,self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE');row=db.execute('SELECT * FROM assistant_jobs WHERE id=?',(d.get('id'),)).fetchone()
            if not row:raise ValueError('任务不存在')
            if row['lease']!=d.get('lease'):raise ValueError('领取凭证已变化')
            if row['status']=='complete':return dict(id=row['id'],status='complete',result=json.loads(row['result']),reused=True)
            if row['status']!='running' or row['expires']<now.isoformat() or row['lease_until']<now.isoformat():raise ValueError('任务已失效；不发布旧研判')
            payload=json.loads(row['payload']);event=payload.get('event');codes=[event['code']] if event and event.get('code') else [w['code'] for w in payload['watches']][:30]
            if row['kind'] in policy.BRIEFS:
                name='node_brief:'+row['created'][:10]+':'+policy.BRIEFS[row['kind']][0]
                node=self.store.setting(name)
                if not node:raise ValueError('报告快照不存在')
                node.update(deep_analysis=analysis,deep_sources=sources,deep_job=row['id'])
                db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',(name,dumps(node)))
            body=analysis+'\n\n依据：'+dumps(sources)+'\n条件化操作参考：'+dumps(actions)
            notes=self.m.workbench.records('notes');note_id=None
            if len(notes)<300:
                note_id=uuid.uuid5(uuid.NAMESPACE_URL,'guance:assistant:'+row['id']).hex
                note=dict(id=note_id,title='助手验收' if row['kind']=='test' else '自动观察研判',body=body,codes=codes,kind='commentary',source='本机观策智能体',created=now.isoformat(),updated=now.isoformat(),revision=1,assistant_job_id=row['id'],source_event_id=event['id'] if event else None)
                db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',('workbench:notes',dumps([note]+notes)))
            event_ids=[]
            if row['kind']!='test' and (notify or row['kind'] in ('event','manual')):
                for code in codes:
                    key='assistant:'+row['id']+':'+code
                    db.execute("INSERT OR IGNORE INTO events(code,kind,created,body,delivery,unique_key) VALUES (?,?,?,?,?,?)",(code,'智能体研判',now.isoformat(),body,'仅记录',key))
                    event_ids.append(db.execute('SELECT id FROM events WHERE unique_key=?',(key,)).fetchone()[0])
            final={**result,'notify':row['kind']=='test' and notify,'note_id':note_id,'note_status':'saved' if note_id else 'capacity_reached_result_preserved','event_ids':event_ids}
            db.execute("UPDATE assistant_jobs SET status='complete',result=?,finished=? WHERE id=?",(dumps(final),now.isoformat(),row['id']))
            db.execute("INSERT OR REPLACE INTO assistant_meta VALUES ('worker_complete',?)",(dumps(dict(worker=row['worker'],at=now.isoformat(),id=row['id'])),))
            return dict(id=row['id'],status='complete',result=final,reused=False)
    def fail(self,d):
        error=d.get('error','研判未完成')
        if not isinstance(error,str) or not 1<=len(error)<=1000:raise ValueError('错误长度无效')
        with self.store.connect() as db:
            n=db.execute("UPDATE assistant_jobs SET status='failed',error=?,finished=? WHERE id=? AND lease=? AND status='running'",(error,now_cn().isoformat(),d.get('id'),d.get('lease'))).rowcount
        if not n:raise ValueError('领取凭证无效或任务已结束')
        return {'ok':True}
    def delivery(self,d):
        delivery=d.get('delivery')
        if not isinstance(delivery,dict) or set(delivery)-{'weixin','qq'} or len(dumps(delivery))>3000:raise ValueError('投递回执格式无效')
        for receipt in delivery.values():
            if not isinstance(receipt,dict) or not isinstance(receipt.get('status'),str) or not 1<=len(receipt['status'])<=40:raise ValueError('渠道status格式无效')
            if receipt.get('error') is None:receipt['error']=''
            if not isinstance(receipt.get('error',''),str) or len(receipt.get('error',''))>500:raise ValueError('渠道error格式无效')
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute("SELECT result FROM assistant_jobs WHERE id=? AND status='complete'",(d.get('id'),)).fetchone()
            if not row:raise ValueError('仅可回填已完成研判的投递回执')
            result=json.loads(row['result']);result['delivery']={**result.get('delivery',{}),**delivery}
            db.execute('UPDATE assistant_jobs SET result=? WHERE id=?',(dumps(result),d['id']))
        return dict(id=d['id'],delivery=result['delivery'])
    def snapshot(self):
        with self.store.connect() as db:
            counts={r['status']:r['n'] for r in db.execute('SELECT status,COUNT(*) n FROM assistant_jobs GROUP BY status')}
            jobs=[]
            for r in db.execute('SELECT id,kind,created,expires,status,worker,lease_until,result,error,finished,payload FROM assistant_jobs ORDER BY created DESC LIMIT 30'):
                value=dict(r);payload=json.loads(value.pop('payload'));event=payload.get('event')
                value.update(result=json.loads(r['result']) if r['result'] else None,source_event_id=event['id'] if event else None,
                    source_event={key:event.get(key) for key in ('id','code','kind','body','created')} if event else None,
                    codes=[event['code']] if event and event.get('code') else [w['code'] for w in payload.get('watches',[])])
                jobs.append(value)
            last=db.execute("SELECT value FROM assistant_meta WHERE key='last_tick'").fetchone()
            worker={r['key'].removeprefix('worker_'):json.loads(r['value']) for r in db.execute("SELECT key,value FROM assistant_meta WHERE key LIKE 'worker_%'")}
            sources={r['key'].removeprefix('source_health:'):json.loads(r['value']) for r in db.execute("SELECT key,value FROM assistant_meta WHERE key LIKE 'source_health:%'")}
        rules=policy.read(self.store)
        return dict(enabled=self.enabled(),phase=session(now_cn()),checkpoints=rules['checkpoints'],deep=rules['deep'],
                    bulletins=policy.bulletins(self.store,now_cn(),jobs),daily_job_limit=rules['max_jobs'],
                    daily_event_limit=rules['max_events'] if rules['event_kinds'] else 0,event_scan_seconds=5,event_max_age_seconds=180,job_ttl_seconds=900,lease_seconds=360,last_tick=last['value'] if last else None,loop_error=self.store.setting('assistant:loop_error'),benchmark_loop_error=self.store.setting('assistant:benchmark_loop_error'),source_health=sources,worker=worker,counts=counts,jobs=jobs,external_news_collection=True,budget_reason=self.store.setting("assistant:budget_reason"),model_worker_required=True)
