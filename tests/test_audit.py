import tempfile
import threading
import unittest
from datetime import datetime,timedelta
from unittest.mock import patch

from etfmonitor.market import CN
from etfmonitor.service import Monitor
from etfmonitor.storage import Store
from test_monitor import RecordingNotifier

def bars_until(day):
    dates=[];d=day
    while len(dates)<80:
        if d.weekday()<5:dates.append(d)
        d-=timedelta(days=1)
    return [dict(date=d.isoformat(),open=1.0,close=1.01,high=1.05,low=.97,volume=100) for d in reversed(dates)]

class ChangingMarket:
    def __init__(self,stamp):self.stamp=stamp;self.history_calls=0
    def quote(self,code):
        return dict(code=code,name='测试ETF',date=self.stamp.date().isoformat(),timestamp=self.stamp.isoformat(),
                    price=1.01,previous=1.01,open=1.,high=1.05,low=.97,volume=100,source='controlled')
    def history(self,code):self.history_calls+=1;return bars_until(self.stamp.date())

class CrossSessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=Store(self.tmp.name);self.store.add('159516','测试ETF',enabled=True);self.push=RecordingNotifier()
    def test_preopen_cache_refreshes_when_quote_date_rolls(self):
        market=ChangingMarket(datetime(2026,12,7,15,1,tzinfo=CN));m=Monitor(self.store,market,self.push)
        m.check(clock=datetime(2026,12,8,8,tzinfo=CN))
        market.stamp=datetime(2026,12,8,10,tzinfo=CN)
        m.check(clock=market.stamp)
        self.assertEqual(market.history_calls,2)
        self.assertEqual(self.store.cache('159516')['health'],'正常')
    def test_evening_check_reconciles_existing_signal_without_new_alert(self):
        market=ChangingMarket(datetime(2026,12,8,16,tzinfo=CN))
        q=market.quote('159516');q.update(price=1.08,high=1.09)
        market.quote=lambda _:q
        payload=dict(date='2026-12-08',value=1.,width=.03,basis_date='2026-12-07',basis_close=1.01,labels=['支撑'],confirm_days=3)
        self.store.create_episode('159516','2026-12-08',payload)
        m=Monitor(self.store,market,self.push);m.check(clock=datetime(2026,12,8,21,tzinfo=CN))
        self.assertEqual(self.store.episodes()[0]['status'],'确认')
        self.assertEqual(len(self.store.episodes()),1)
    def test_invalid_combined_settings_does_not_partially_pause(self):
        m=Monitor(self.store,ChangingMarket(datetime(2026,12,8,10,tzinfo=CN)),self.push)
        with self.assertRaises(ValueError):m.configure({'enabled':False,'parameters':{'band_atr':-1}})
        self.assertTrue(self.store.setting('enabled',True))


class ReliabilityTests(unittest.TestCase):
    setUp=CrossSessionTests.setUp
    def test_old_or_paused_outbox_is_not_sent_on_restart(self):
        for enabled,created,expected in [(False,'2026-12-08T10:00:00+08:00','已取消'),(True,'2026-11-08T10:00:00+08:00','已过期')]:
            self.store.set_setting('enabled',enabled)
            eid=self.store.event('159516','接近支撑',created,'old alert',str(enabled),'等待发送')
            m=Monitor(self.store,ChangingMarket(datetime(2026,12,8,10,tzinfo=CN)),self.push)
            self.assertEqual(self.push.sent,[])
            m.flush_notifications(clock=datetime(2026,12,8,10,tzinfo=CN))
            self.assertEqual(next(e for e in self.store.events() if e['id']==eid)['delivery'],expected)
        self.assertEqual(self.push.sent,[])

    def test_missing_basis_and_entry_never_confirm(self):
        from etfmonitor.rules import resolve_episode
        ep=dict(date='2026-11-03',basis_date='2026-11-02',basis_close=1.,value=1.,width=.03)
        with self.assertRaises(ValueError):resolve_episode(ep,[dict(date='2026-11-04',close=1.04,high=1.05),dict(date='2026-11-05',close=1.08,high=1.09)])
        with self.assertRaises(ValueError):resolve_episode(ep,[dict(date='2026-11-02',close=1.,high=1.02),dict(date='2026-11-05',close=1.08,high=1.09)])

    def test_future_quote_and_nonfinite_prices_rejected(self):
        from etfmonitor.market import quote_ready,validate_prices
        self.assertFalse(quote_ready({'timestamp':'2026-12-08T23:00:00+08:00'},datetime(2026,12,8,15,10,tzinfo=CN))[0])
        for value in (float('nan'),float('inf'),-1):
            with self.assertRaises(ValueError):validate_prices(dict(open=1,close=value,high=2,low=.5,volume=1))

    def test_bad_token_does_not_commit_parameters(self):
        from etfmonitor.notify import PushPlus
        m=Monitor(self.store,ChangingMarket(datetime(2026,12,8,10,tzinfo=CN)),PushPlus(self.tmp.name))
        with self.assertRaises(ValueError):m.configure({'enabled':False,'parameters':{'band_atr':1.2},'token':'invalid token'})
        self.assertTrue(self.store.setting('enabled',True));self.assertEqual(m.parameters()['band_atr'],.5)

    def test_slow_notification_does_not_block_pause_or_duplicate(self):
        entered,release=threading.Event(),threading.Event()
        class SlowNotifier(RecordingNotifier):
            def send(self,title,body):entered.set();release.wait(3);return super().send(title,body)
        n=SlowNotifier();m=Monitor(self.store,ChangingMarket(datetime(2026,12,8,10,tzinfo=CN)),n)
        now=datetime(2026,12,8,10,tzinfo=CN)
        for i in range(2):self.store.event('159516','接近支撑',now.isoformat(),'body',str(i),'等待发送')
        worker=threading.Thread(target=lambda:m.flush_notifications(clock=now));worker.start()
        try:
            self.assertTrue(entered.wait(2))
            m.configure({'enabled':False})
            m.flush_notifications(clock=now)
        finally:release.set();worker.join(4)
        self.assertFalse(worker.is_alive());self.assertEqual(len(n.sent),1)
        self.assertEqual(self.store.events()[0]['delivery'],'已取消')

    def test_single_instance_lock_releases_and_rejects_second_owner(self):
        from etfmonitor.instance import InstanceLock
        lock=InstanceLock(self.tmp.name)
        try:
            with self.assertRaises(ValueError):InstanceLock(self.tmp.name)
        finally:lock.close()
        lock=InstanceLock(self.tmp.name);lock.close()

    def test_pushplus_receipt_and_timeout_are_distinct_without_real_send(self):
        import io,json
        from etfmonitor.notify import PushPlus
        n=PushPlus(self.tmp.name)
        with patch.object(n,'token',return_value='test-token'),patch('etfmonitor.notify.urlopen',return_value=io.BytesIO(json.dumps({'code':200,'data':'fixture'}).encode())):
            self.assertEqual(n.send('test','body')[0],'平台已接收')
        with patch.object(n,'token',return_value='test-token'),patch('etfmonitor.notify.urlopen',side_effect=TimeoutError):
            status,detail=n.send('test','body');self.assertEqual(status,'结果未知');self.assertNotIn('test-token',detail)
    def test_old_intraday_quote_does_not_replace_historical_close(self):
        market=ChangingMarket(datetime(2026,12,8,10,tzinfo=CN))
        bars=bars_until(market.stamp.date());bars[-1].update(close=.96,low=.95)
        market.history=lambda _:bars
        q=market.quote('159516');q.update(price=1.08,high=1.09);market.quote=lambda _:q
        self.store.create_episode('159516','2026-12-08',dict(date='2026-12-08',value=1.,width=.03,basis_date='2026-12-07',basis_close=1.01,labels=['支撑'],confirm_days=3))
        m=Monitor(self.store,market,self.push);m.check(clock=datetime(2026,12,9,8,tzinfo=CN))
        self.assertEqual(self.store.episodes()[0]['status'],'失效')

if __name__=='__main__':unittest.main()
