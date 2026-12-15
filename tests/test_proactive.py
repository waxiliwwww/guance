import json,tempfile,unittest,threading,urllib.request
from datetime import datetime,timedelta
from unittest.mock import patch
from etfmonitor.storage import Store
from etfmonitor.service import Monitor
from etfmonitor.market import CN
from etfmonitor.server import make_server

class Notifier:
    def configured(self):return False

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.m=Monitor(Store(self.tmp.name),None,Notifier());self.p=self.m.proactive
        self.now=datetime(2026,12,11,10,1,tzinfo=CN)
        self.m.store.add('159516','设备ETF')
        self.m.store.put_cache('159516',dict(quote=dict(price=1,previous=1,date='2026-12-11',timestamp=self.now.isoformat()),quote_error=''))
        self.p.configure({'enabled':True})
    def tearDown(self):self.m.close();self.tmp.cleanup()
    def event(self,key='x',age=0,kind='确认'):
        return self.m.store.event('159516',kind,(self.now-timedelta(seconds=age)).isoformat(),'事实',key,'仅记录')
    def test_policy_respects_count_cooldown_and_past_record(self):
        from etfmonitor.daily import journal
        rules=dict(self.m.monitoring_settings()['policy'],checkpoints=['10:01'],max_jobs=2,
                   event_kinds=['确认'],cooldown=15)
        self.m.configure(dict(policy=rules))
        self.event('ignored',kind='失效')
        self.event('a');self.event('b');self.p.tick(self.now)
        self.assertEqual(self.p.snapshot()['counts'],{'pending':2})
        self.assertEqual([j['kind'] for j in journal(self.m.store,'2026-12-11')['assessments']].count('event'),1)
        self.m.configure(dict(policy={**rules,'checkpoints':['10:05']}))
        self.event('later');self.p.tick(self.now+timedelta(minutes=1))
        self.assertEqual(self.p.snapshot()['counts'],{'cancelled':2})
        self.assertIn('10:01',[x['time'] for x in journal(self.m.store,'2026-12-11')['nodes']])

    def test_deep_briefs_once_and_event_only_between(self):
        with patch('etfmonitor.proactive.now_cn',return_value=self.now.replace(hour=8)):
            rules=dict(self.m.monitoring_settings()['policy'],deep=True,checkpoints=[],push_types=['morning','close'])
            self.m.configure(dict(policy=rules))
        self.m.store.set_setting('assistant:push_since','')
        for hour,minute,kind in [(9,15,'morning'),(15,10,'close')]:
            now=self.now.replace(hour=hour,minute=minute)
            name='node_brief:'+now.isoformat()[:10]+':'+now.strftime('%H:%M')
            self.m.store.set_setting(name,dict(created=now.isoformat(),available=1,context_lines=['大盘分化']))
            with patch('etfmonitor.proactive.now_cn',return_value=now):
                job=self.p.claim({'worker':'local'})['job']
                self.assertEqual(job['kind'],kind)
                self.assertFalse(self.p.snapshot()['bulletins'])
                if kind=='close':self.assertEqual(job['payload']['report']['morning'],'通信若失去资金支持就取消观察')
                self.p.complete(dict(id=job['id'],lease=job['lease'],result=dict(analysis='通信若失去资金支持就取消观察',notify=False)))
                self.assertIsNone(self.p.claim({'worker':'local'})['job'])
                self.assertEqual(len(self.p.snapshot()['bulletins']),1)
                self.assertIn('通信若失去资金支持就取消观察',self.p.snapshot()['bulletins'][0]['text'])
        self.p.tick(self.now)
        self.assertEqual(self.p.snapshot()['counts'],{'complete':2})

    def test_after_hours_requires_opt_in(self):
        self.now=self.now.replace(hour=15,minute=12)
        self.event('unselected')
        self.p.tick(self.now)
        self.assertFalse(self.p.snapshot()['jobs'])
        self.m.configure(dict(policy={**self.m.monitoring_settings()['policy'],'closing':True}))
        self.event('selected')
        with patch('etfmonitor.proactive.now_cn',return_value=self.now):
            self.assertEqual(self.p.claim(dict(worker='check'))['job']['kind'],'event')
        self.assertEqual(len(self.p.snapshot()['jobs']),1)

    def test_dated_fallback_and_review(self):
        from etfmonitor.monitor_policy import format_brief
        store=self.m.store
        prev=dict(date='2026-12-10',created='2026-12-10T15:10',quote_dates=['2026-12-10'],up=0,down=1,flat=0,available=1,total=1,
                  focus=[dict(name='通信',code='515880',missing='还需日线收盘 ≥ 0.393，且 > 前一交易日高点 0.422')])
        store.set_setting('brief:2026-12-10:盘后',prev)
        store.set_setting('node_brief:2026-12-11:09:15',dict(available=0))
        self.assertIn('沿用 2026-12-10 收盘 · 通信（515880）',format_brief(store,'2026-12-11','morning',dict(available=0)))
        close=dict(available=1,total=1,up=1,down=0,flat=0,quotes=[dict(code='515880',name='通信',price=.406,change=.01)])
        self.assertIn('未超过原观察价 0.422',format_brief(store,'2026-12-11','close',close))
        self.m.configure(dict(push_paused=True))
        self.assertTrue(self.m.monitoring_settings()['push_paused'])
        self.assertTrue(self.p.enabled())

    def test_policy_atomic_budget_and_digest(self):
        from etfmonitor.monitor_policy import bulletins
        before=self.m.monitoring_settings()
        for bad in (dict(checkpoints=['12:00']),dict(checkpoints=['10:00','10:02']),
                    dict(max_jobs=True),dict(push_types=['raw'])):
            with self.assertRaises(ValueError):
                self.m.configure(dict(automatic=False,daily_limit_cny=1,policy={**before['policy'],**bad}))
            self.assertEqual(self.m.monitoring_settings(),before)
        rules={**before['policy'],'push_types':['morning','event']}
        with patch('etfmonitor.service.now_cn',return_value=self.now-timedelta(hours=1)):
            self.m.configure(dict(policy=rules,daily_limit_cny=1))
        self.p.tick(self.now)
        self.assertFalse(self.p.snapshot()['jobs']) # no ledger, protect budget
        t=self.now.replace(hour=9,minute=15)
        self.m.store.set_setting('node_brief:2026-12-11:09:15',dict(created=t.isoformat(),available=1,
            total=1,focus=[],quote_dates=['2026-12-10'],up=1,down=0,flat=0))
        self.assertEqual(bulletins(self.m.store,t,[]),[]) # no material change
        job=dict(id='a',created=self.now.isoformat(),finished=self.now.isoformat(),kind='event',
                 expires=(self.now+timedelta(minutes=10)).isoformat(),status='complete',
                 result=dict(analysis='价格回升。冻结日志'),source_event=dict(code='159516'))
        msgs=bulletins(self.m.store,self.now,[job])
        self.assertEqual(len(msgs),1)
        self.assertTrue(msgs[0]['text'].endswith('价格回升'))
        job['result']['analysis']='买入123份'
        self.assertEqual(bulletins(self.m.store,self.now,[job]),[])
        self.m.configure(dict(channels=[]))
        self.assertEqual(bulletins(self.m.store,t,[]),[])

    def test_baseline_dedup_expiry_and_no_feedback(self):
        self.p.configure({'enabled':False});self.event('history');self.p.configure({'enabled':True});self.p.tick(self.now)
        self.assertEqual(self.p.snapshot()['counts'],{'pending':1}) # periodic only
        self.event('new');self.event('old',age=400);self.event('analysis',kind='智能体研判')
        self.p.tick(self.now);self.p.tick(self.now)
        self.assertEqual(self.p.snapshot()['counts'],{'pending':2})
        again=Monitor(Store(self.tmp.name),None,Notifier()).proactive
        again.tick(self.now);self.assertEqual(again.snapshot()['counts'],{'pending':2})
        again.tick(self.now+timedelta(minutes=16));self.assertEqual(again.snapshot()['counts'].get('expired'),2)
    def test_own_watch_crossing_persists_on_chart_with_or_without_alerts(self):
        first={**self.m.store.cache('159516')['quote'],'price':1.01,'high':1.01,'low':1.0}
        later=self.now+timedelta(seconds=30)
        crossing={**first,'price':1.021,'high':1.021,'timestamp':later.isoformat()}
        self.m.movements.track_crossings('159516',first,self.now)
        self.assertEqual(self.m.store.events(),[])
        restarted=Monitor(Store(self.tmp.name),None,Notifier())
        restarted.movements.track_crossings('159516',crossing,later)
        restarted.movements.track_crossings('159516',crossing,later)
        events=restarted.store.events('159516')
        self.assertEqual(len(events),2)  # both strength and rebound crossed
        self.assertTrue(all(e['kind']=='观察条件' for e in events))
        strength=next(e['body'] for e in events if e['unique_key'].endswith(':strong'))
        rebound=next(e['body'] for e in events if e['unique_key'].endswith(':rebound'))
        self.assertIn('为什么看：较昨收上涨 2.10%',strength)
        self.assertIn('接下来等：',strength)
        self.assertIn('停止跟踪：较日内低点的回升幅度低于 1.5%',rebound)
        restarted.proactive.tick(later)
        self.assertFalse(any(j['kind']=='event' for j in restarted.proactive.snapshot()['jobs']))
        self.assertFalse(restarted.store.watches()[0]['enabled'])
        restarted.close()
    def test_no_periodic_work_closed_or_stale(self):
        self.p.tick(self.now.replace(hour=17))
        self.assertFalse(self.p.snapshot()['counts'])
        self.p.tick(self.now+timedelta(days=3))
        self.assertFalse(self.p.snapshot()['counts'])
    def test_only_checkpoints_and_material_events_enter_model_queue(self):
        self.event('wide-band',kind='接近支撑')
        self.event('movement',kind='观察条件')
        for index in range(3):self.event('confirm-'+str(index))
        self.p.tick(self.now)
        self.p.tick(self.now.replace(hour=10,minute=15))
        later=self.now.replace(hour=14,minute=31)
        self.m.store.put_cache('159516',dict(quote=dict(price=1,previous=1,date='2026-12-11',timestamp=later.isoformat()),quote_error=''))
        self.p.tick(later)
        self.p.tick(later.replace(hour=15,minute=12))
        with self.m.store.connect() as db:
            keys={r['unique_key'] for r in db.execute('SELECT unique_key FROM assistant_jobs')}
        self.assertEqual(len([key for key in keys if key.startswith('event:')]),2)
        self.assertEqual({key for key in keys if key.startswith('checkpoint:')},
                         {'checkpoint:2026-12-11:10:00','checkpoint:2026-12-11:14:30'})

    def test_claim_lease_idempotent_completion_and_chart_record(self):
        self.p.tick(self.now);self.event('new');self.p.tick(self.now)
        with patch('etfmonitor.proactive.now_cn',return_value=self.now):
            claim=self.p.claim({'worker':'test'})['job'];self.assertEqual(claim['kind'],'event')
            self.assertEqual(self.p.claim({'worker':'second'})['job']['kind'],'observation')
            self.assertIsNone(self.p.claim({'worker':'third'})['job'])
            body=dict(id=claim['id'],lease=claim['lease'],result=dict(analysis='先核对事实和条件，不生成仓位',notify=True,sources=['本机事件'],actions=['条件失效时不执行']))
            with self.assertRaises(ValueError):self.p.complete({**body,'lease':'wrong'})
            first=self.p.complete(body);second=self.p.complete(body)
            self.assertFalse(first['reused']);self.assertTrue(second['reused']);self.assertFalse(first['result']['notify'])
            self.assertEqual(len(self.m.workbench.records('notes')),1)
            self.assertEqual(len([e for e in self.m.store.events() if e['kind']=='智能体研判']),1)
            self.assertEqual(self.m.workbench.records('notes')[0]['source_event_id'],claim['payload']['event']['id'])
            source=next(j for j in self.p.snapshot()['jobs'] if j['id']==claim['id'])['source_event']
            self.assertEqual(source,dict(id=claim['payload']['event']['id'],code='159516',kind='确认',body='事实',created=self.now.isoformat()))
            self.p.delivery(dict(id=claim['id'],delivery={'qq':{'status':'sent','error':''}}))
            self.p.delivery(dict(id=claim['id'],delivery={'qq':{'status':'sent','error':''}}))
            saved=next(j for j in self.p.snapshot()['jobs'] if j['id']==claim['id'])
            self.assertEqual(saved['result']['delivery']['qq']['status'],'sent')
    def test_closed_manual_test_and_pause(self):
        closed=self.now.replace(hour=19)
        self.p.configure({'enabled':False})
        with patch('etfmonitor.proactive.now_cn',return_value=closed):
            self.p.request(dict(kind='test',question='验证通道'))
            j=self.p.claim({'worker':'test'})['job'];self.assertEqual(j['kind'],'test')
            self.p.complete(dict(id=j['id'],lease=j['lease'],result=dict(analysis='测试回执',notify=True,sources=[],actions=[])))
        self.assertFalse(self.m.store.events())
    def test_http_csrf_and_queue_contract(self):
        server=make_server(self.m,0);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base='http://127.0.0.1:'+str(server.server_port)
        try:
            state=json.load(urllib.request.urlopen(base+'/api/state'))
            log=json.load(urllib.request.urlopen(base+'/api/market-journal?date=2026-12-11'))
            self.assertEqual([n['time'] for n in log['nodes']],['09:15','10:00','14:30','15:10'])
            def post(path,data,token):
                req=urllib.request.Request(base+'/api/assistant/monitor/'+path,data=json.dumps(data).encode(),headers={'Content-Type':'application/json','X-App-Token':token})
                return json.load(urllib.request.urlopen(req))
            with self.assertRaises(urllib.error.HTTPError):post('request',{'kind':'test'},'wrong')
            post('request',{'kind':'test'},state['csrf'])
            job=post('claim',{'worker':'integration'},state['csrf'])['job'];self.assertEqual(job['kind'],'test')
            result=post('complete',dict(id=job['id'],lease=job['lease'],result=dict(analysis='HTTP回执',notify=True,sources=[],actions=[])),state['csrf'])
            self.assertEqual(result['status'],'complete')
            self.assertEqual(json.load(urllib.request.urlopen(base+'/api/assistant/monitor'))['counts']['complete'],1)
        finally:server.shutdown();server.server_close();thread.join(2)
    def test_source_failure_needs_repeated_attempts_and_recovers_once(self):
        cache=self.m.store.cache('159516')
        cache.update(quote_error='受控连接失败',quote_checked=self.now.isoformat())
        self.m.store.put_cache('159516',cache);self.p.tick(self.now)
        self.p.tick(self.now+timedelta(seconds=60))
        self.assertFalse(self.m.store.events()) # same attempt, not two failures
        later=self.now+timedelta(seconds=61);cache['quote_checked']=later.isoformat()
        self.m.store.put_cache('159516',cache);self.p.tick(later);self.p.tick(later)
        errors=[e for e in self.m.store.events() if e['kind']=='数据异常'];self.assertEqual(len(errors),1)
        self.assertFalse(self.m.store.watches()[0]['enabled']) # favorites also covered
        self.assertEqual(self.p.snapshot()['counts'].get('pending',0),0) # data-health records stay out of the model queue
        restored=later+timedelta(seconds=31);cache.update(quote_error='',quote_checked=restored.isoformat(),quote={**cache['quote'],'timestamp':restored.isoformat()})
        self.m.store.put_cache('159516',cache);self.p.tick(restored);self.p.tick(restored)
        self.assertEqual(len([e for e in self.m.store.events() if e['kind']=='数据恢复']),1)
        self.assertFalse(self.p.snapshot()['source_health']['159516']['failing'])
    def test_pause_rejects_inflight_result_and_quiet_observation_has_no_popup_event(self):
        self.p.tick(self.now)
        with patch('etfmonitor.proactive.now_cn',return_value=self.now):
            job=self.p.claim({'worker':'test'})['job']
            self.assertEqual(job['kind'],'observation')
            result=dict(id=job['id'],lease=job['lease'],result=dict(analysis='无重要变化',notify=False,sources=[],actions=[]))
            done=self.p.complete(result)
            self.assertEqual(done['result']['event_ids'],[]);self.assertFalse(self.m.store.events())
            self.p.delivery(dict(id=job['id'],delivery={'qq':{'status':'skipped','error':None}}))
            self.p.request({'kind':'manual','question':'核对'})
            next_job=self.p.claim({'worker':'test'})['job']
            self.p.configure({'enabled':False})
            with self.assertRaises(ValueError):self.p.complete({**result,'id':next_job['id'],'lease':next_job['lease']})
            self.assertEqual(self.p.snapshot()['counts'].get('cancelled'),1)

if __name__=='__main__':unittest.main()
