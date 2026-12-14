import json
import tempfile
import threading
import unittest
from datetime import datetime,timedelta
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from etfmonitor.market import CN,quote_ready,session,symbol_for
from etfmonitor.rules import analyze,pivots,resolve_episode
from etfmonitor.storage import Store
from etfmonitor.service import Monitor
from etfmonitor.server import make_server
from etfmonitor.notify import protect
import os

class FakeMarket:
    def quote(self,code):raise OSError('network unavailable')

class RecordingNotifier:
    def __init__(self):self.sent=[]
    def configured(self):return True
    def send(self,title,body):self.sent.append((title,body));return '平台已接收','受控测试，不代表微信送达'

def history(n=70):
    start=datetime(2026,7,1)
    bars=[]
    for i in range(n):
        c=1+i*.01
        bars.append(dict(date=(start+timedelta(days=i)).date().isoformat(),open=c-.01,close=c,low=c-.02,high=c+.02,volume=100))
    return bars

class RulesTest(unittest.TestCase):
    def test_pivot_is_not_available_until_two_right_bars_complete(self):
        b=[dict(date=str(i),low=v,high=v+.5) for i,v in enumerate([3,2,1,2,3])]
        self.assertEqual(pivots(b[:4],'low'),[])
        self.assertEqual(pivots(b,'low')[0]['confirmed'],'4')
    def test_confirmation_requires_close_above_previous_high(self):
        ep=dict(date='2026-11-03',value=1,width=.02,basis_date='2026-11-02',basis_close=1.03)
        bars=[dict(date='2026-11-02',close=1.03,high=1.05),dict(date='2026-11-03',close=1.01,high=1.02)]
        self.assertIsNone(resolve_episode(ep,bars))
        bars.append(dict(date='2026-11-04',close=1.04,high=1.06))
        self.assertEqual(resolve_episode(ep,bars)[0],'确认')
    def test_failure_wins_even_if_later_price_recovers(self):
        ep=dict(date='2026-11-03',value=1,width=.02,basis_date='2026-11-02',basis_close=1.03)
        b=[dict(date='2026-11-02',close=1.03,high=1.05),dict(date='2026-11-03',close=.97,high=1.02),dict(date='2026-11-04',close=1.1,high=1.2)]
        self.assertEqual(resolve_episode(ep,b)[0],'失效')
    def test_expiry_and_adjustment_change(self):
        ep=dict(date='2026-11-03',value=1,width=.02,basis_date='2026-11-02',basis_close=1.03)
        b=[dict(date='2026-11-02',close=1.03,high=1.05)]+[dict(date=f'2026-11-0{i}',close=1.01,high=1.05) for i in (3,4,5)]
        self.assertEqual(resolve_episode(ep,b)[0],'到期')
        b[0]['close']=.9
        self.assertEqual(resolve_episode(ep,b)[0],'基准变化')
    def test_uptrend_support_and_insufficient_history(self):
        result=analyze(history())
        self.assertEqual(result['trend'],'上升');self.assertIn('MA20',[s['label'] for s in result['supports']])
        with self.assertRaises(ValueError):analyze(history(20))
    def test_stale_quote_is_never_ready(self):
        now=datetime(2026,12,8,10,0,tzinfo=CN)
        self.assertFalse(quote_ready({'timestamp':'2026-12-07T10:00:00+08:00'},now)[0])
        self.assertFalse(quote_ready({'timestamp':'2026-12-08T09:31:00+08:00'},now)[0])
        self.assertTrue(quote_ready({'timestamp':'2026-12-08T09:59:00+08:00'},now)[0])
        self.assertEqual(session(datetime(2026,12,8,12,0,tzinfo=CN)),'closed')

class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(self.temp.name);self.push=RecordingNotifier();self.monitor=Monitor(self.store,FakeMarket(),self.push)
        self.store.add('159516','测试 ETF',enabled=True)
    def support_data(self,date='2026-11-03',price=1.01):
        q=dict(date=date,price=price,timestamp=date+'T10:00:00+08:00',source='受控数据')
        a=dict(supports=[dict(label='测试平台',value=1,width=.02,kind='震荡低点',date='2026-11-02')],basis_date='2026-11-02',basis_close=1.03)
        return dict(quote=q,analysis=a)
    def test_dashboard_controls(self):
        m=self.monitor
        original=m.monitoring_settings()
        with self.assertRaises(ValueError):m.configure(dict(channels=['unknown'],automatic=True,enabled=False))
        self.assertEqual(m.monitoring_settings(),original)
        m.configure(dict(channels=['qq'],automatic=True,enabled=False))
        self.assertTrue(m.proactive.enabled())
        self.assertFalse(m.monitoring_settings()['enabled'])
        restored=Monitor(Store(self.temp.name),FakeMarket(),self.push)
        self.assertEqual(restored.monitoring_settings()['channels'],['qq'])
        restored.configure(dict(automatic=False,enabled=True,channels=[]))
        self.assertFalse(m.proactive.enabled())
        self.assertEqual(m.monitoring_settings()['channels'],[])
    def test_repeat_check_and_restart_do_not_duplicate_alert(self):
        watch=self.store.watches()[0];d=self.support_data();base=[dict(date='2026-11-02',close=1.03,high=1.05)]
        now=datetime(2026,11,3,10,tzinfo=CN)
        self.monitor.evaluate(watch,d,base,'intraday',now)
        self.monitor.evaluate(watch,d,base,'intraday',now)
        self.monitor.flush_notifications(clock=now)
        restored=Monitor(Store(self.temp.name),FakeMarket(),self.push)
        restored.flush_notifications(clock=now)
        restored.evaluate(watch,d,base,'intraday',now)
        self.assertEqual(len(self.store.episodes()),1);self.assertEqual(len(self.push.sent),0)
        self.assertEqual(self.store.events()[0]['delivery'],'仅记录')
    def test_existing_event_uses_frozen_parameters(self):
        watch=self.store.watches()[0];d=self.support_data();base=[dict(date='2026-11-02',close=1.03,high=1.05)]
        self.monitor.evaluate(watch,d,base,'intraday',datetime(2026,11,3,10,tzinfo=CN))
        self.monitor.flush_notifications(clock=datetime(2026,11,3,10,tzinfo=CN))
        self.monitor.configure({'parameters':{'band_atr':1.5,'confirm_days':1,'interval_seconds':60}})
        ep=self.store.episodes()[0]['payload'];self.assertEqual(ep['width'],.02);self.assertEqual(ep['confirm_days'],3)
        completed=base+[dict(date='2026-11-03',close=1.01,high=1.02),dict(date='2026-11-04',close=1.04,high=1.05)]
        self.monitor.evaluate(watch,self.support_data('2026-11-04',1.04),completed,'closing',datetime(2026,11,4,16,tzinfo=CN))
        self.assertEqual(self.store.episodes()[0]['status'],'确认')
        self.monitor.flush_notifications(clock=datetime(2026,11,4,16,tzinfo=CN))
        self.assertEqual(len(self.push.sent),0)
    def test_failed_market_does_not_claim_condition_not_met(self):
        self.monitor.check(clock=datetime(2026,12,8,10,tzinfo=CN))
        c=self.store.cache('159516');self.assertEqual(c['health'],'数据异常');self.assertEqual(c['signal'],'本次未判断')
        self.monitor.check(clock=datetime(2026,12,8,10,5,tzinfo=CN));self.monitor.flush_notifications();self.assertEqual(len(self.push.sent),0)
    def test_crashed_notification_is_marked_unknown_not_resent(self):
        id=self.store.event('159516','预警','now','body','key')
        Monitor(self.store,FakeMarket(),self.push)
        self.assertEqual(self.store.events()[0]['delivery'],'结果未知');self.assertEqual(self.push.sent,[])
    def test_demo_does_not_write_or_send(self):
        d=self.monitor.demo();self.assertEqual(d['confirmation'][0],'确认');self.assertEqual(d['failure'][0],'失效')
        self.assertEqual(self.store.events(),[]);self.assertEqual(self.push.sent,[])
    def test_pause_and_remove_persist(self):
        self.store.update_watch('159516',False,'range')
        self.assertFalse(Store(self.temp.name).watches()[0]['enabled'])
        self.store.remove('159516');self.assertEqual(Store(self.temp.name).watches(),[])
    def test_observations_persist_without_mobile_delivery(self):
        payload={**self.support_data()['analysis']['supports'][0], 'labels':['测试平台'], 'basis_date':'2026-11-02','basis_close':1.03,'date':'2026-11-03','confirm_days':3}
        now=datetime(2026,11,3,10,tzinfo=CN)
        episode,event=self.store.open_observation('159516','2026-11-03',payload,now.isoformat(),'prewarning')
        restored=Monitor(Store(self.temp.name),FakeMarket(),self.push)
        self.assertEqual(self.push.sent,[]) # Construction must never send.
        restored.flush_notifications(clock=now)
        self.assertEqual(len(self.push.sent),0)
        self.store.close_observation(episode,'确认',now.isoformat(),'confirmed')
        restored=Monitor(Store(self.temp.name),FakeMarket(),self.push)
        restored.flush_notifications(clock=now)
        self.assertEqual(len(self.push.sent),0)
        restored.flush_notifications(clock=now)
        self.assertEqual(len(self.push.sent),0)
        self.assertEqual({e['delivery'] for e in self.store.events()},{'仅记录'})
    def test_pause_or_remove_during_failed_request_does_not_notify(self):
        for remove in (False,True):
            with self.subTest(remove=remove):
                self.store.add('159516','测试 ETF',enabled=True);self.store.update_watch('159516',True,'both')
                entered,release=threading.Event(),threading.Event()
                class BlockingMarket:
                    def quote(_,code):entered.set();release.wait(3);raise OSError('network')
                monitor=Monitor(self.store,BlockingMarket(),self.push)
                worker=threading.Thread(target=monitor.check);worker.start();self.assertTrue(entered.wait(2))
                with monitor.lock:
                    if remove:self.store.remove('159516')
                    else:self.store.update_watch('159516',False,'both')
                release.set();worker.join(4)
                self.assertFalse(worker.is_alive());self.assertEqual(self.push.sent,[])
    def test_changed_mode_is_applied_after_inflight_request(self):
        entered,release=threading.Event(),threading.Event();bars=history()
        quote_date='2026-12-08';prior=bars[-1]['close'];price=sum(b['close'] for b in bars[-20:])/20
        # Uptrend slope exceeds the range threshold; only MA pullback could trigger.
        class BlockingMarket:
            def quote(_,code):return dict(code=code,name='测试 ETF',price=price,previous=prior,open=price,high=price,low=price,volume=1,date=quote_date,timestamp=quote_date+'T10:00:00+08:00',source='fixture')
            def history(_,code):
                entered.set();release.wait(3)
                return bars+[dict(date=quote_date,open=price,close=price,high=price,low=price,volume=1)]
        monitor=Monitor(self.store,BlockingMarket(),self.push)
        worker=threading.Thread(target=lambda:monitor.check(clock=datetime(2026,12,8,10,tzinfo=CN)));worker.start();self.assertTrue(entered.wait(2))
        with monitor.lock:self.store.update_watch('159516',True,'range')
        release.set();worker.join(4)
        self.assertFalse(worker.is_alive());self.assertEqual(self.push.sent,[])
        self.assertEqual(self.store.cache('159516')['analysis']['supports'],[])

class HTTPTest(unittest.TestCase):
    def test_loopback_api_and_csrf(self):
        with tempfile.TemporaryDirectory() as directory:
            service=Monitor(Store(directory),FakeMarket(),RecordingNotifier())
            server=make_server(service,0);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                url='http://127.0.0.1:'+str(server.server_port)
                state=json.load(urlopen(url+'/api/state'))
                with self.assertRaises(HTTPError) as error:urlopen(Request(url+'/api/settings',data=b'{"enabled":false}',headers={'Content-Type':'application/json'}))
                self.assertEqual(error.exception.code,403)
                req=Request(url+'/api/settings',data=b'{"enabled":false}',headers={'Content-Type':'application/json','X-App-Token':state['csrf']})
                self.assertTrue(json.load(urlopen(req))['ok'])
                self.assertFalse(json.load(urlopen(url+'/api/state'))['enabled'])
                self.assertEqual(urlopen(url+'/app.js').status,200)
                with self.assertRaises(HTTPError):urlopen(Request(url+'/api/state',headers={'Host':'evil.example'}))
            finally:server.shutdown();server.server_close();thread.join()

@unittest.skipUnless(os.name=='nt','Windows credential protection')
class SecretTest(unittest.TestCase):
    def test_dpapi_roundtrip(self):
        raw=b'test-only-token';encrypted=protect(raw);self.assertNotEqual(encrypted,raw);self.assertEqual(protect(encrypted,True),raw)

if __name__=='__main__':unittest.main()
