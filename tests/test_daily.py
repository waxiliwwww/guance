import tempfile,unittest
from datetime import datetime
from etfmonitor.storage import Store
from etfmonitor.service import Monitor
from etfmonitor.daily import journal,overview,save_brief
from etfmonitor.market import CN

class Notifier:
    def configured(self):return False
class DailyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=Store(self.temp.name)
        self.m=Monitor(self.store,None,Notifier())
        self.store.add('510300','沪深300ETF')
        self.q=dict(price=4.1,previous=4.,date='2026-12-10',timestamp='2026-12-10T10:00:00+08:00')
        self.store.put_cache('510300',{'quote':self.q})
    def tearDown(self):self.m.close();self.temp.cleanup()
    def test_signal_review_excludes_late_events_and_keeps_terminal_result(self):
        from etfmonitor.closing import summarize
        day='2026-12-10'
        self.store.event('159516','接近支撑',day+'T14:15:00+08:00','x','episode:1:预警','仅记录')
        self.store.event('515880','观察条件',day+'T15:11:00+08:00','x','movement-crossing:'+day+':515880:rebound','仅记录')
        r=dict(created=day+'T15:10:02+08:00',
               quotes=[dict(code='159516',name='设备',price=.564,high=.581),dict(code='515880',name='通信',change=.01)],
               focus=[dict(code='159516',prior_high=.58,status='等待企稳',floor=.528)])
        lines=summarize(self.store,day,r)
        self.assertEqual(len(lines),1)
        for text in ('14:15','没守住前高 0.580','收盘能否超过 0.581','低于 0.528'):self.assertIn(text,lines[0])
        r['review']=[dict(code='159516',outcome=dict(id=3),status='失效')]
        self.assertEqual(summarize(self.store,day,r),['设备（159516） · 收盘跌破支撑带下沿。'])

    def test_favorite_is_not_alert_and_duplicate_add_preserves_choice(self):
        self.assertFalse(self.store.watches()[0]['enabled'])
        self.store.add('510300','ETF',enabled=True)
        self.assertFalse(self.store.watches()[0]['enabled'])
        b=overview(self.m,datetime(2026,12,10,10,1,tzinfo=CN))
        self.assertEqual(b['up'],1);self.assertEqual(b['monitored'],0)
        self.assertIn('未开启',b['headline'])
    def test_group_rename_delete_and_restart_keep_favorites(self):
        self.store.edit_group('宽基');self.store.organize('510300','宽基',True)
        self.store.edit_group('宽基','长期观察')
        restored=Store(self.temp.name)
        self.assertEqual(restored.metadata()['510300']['group_name'],'长期观察')
        restored.edit_group('长期观察',remove=True)
        self.assertEqual(restored.metadata()['510300']['group_name'],'')
        self.assertEqual(len(restored.watches()),1)
    def test_stale_failed_future_quotes_do_not_become_no_changes(self):
        for data in ({'quote':self.q},{'quote':self.q,'quote_error':'断流'},
                     {'quote':{**self.q,'timestamp':'2026-12-10T11:00:00+08:00'}}):
            self.store.put_cache('510300',data)
            b=overview(self.m,datetime(2026,12,10,10,10,tzinfo=CN))
            self.assertEqual(b['available'],0);self.assertEqual(len(b['issues']),1)
            self.assertIn('不完整',b['headline'])
    def test_phase_records_never_backfill_missing_morning(self):
        save_brief(self.m,datetime(2026,12,10,10,1,tzinfo=CN))
        self.assertIsNone(self.store.setting('brief:2026-12-10:盘前'))
        morning=self.store.setting('brief:2026-12-10:盘中')
        self.store.put_cache('510300',{'quote':{**self.q,'price':3.9,'timestamp':'2026-12-10T15:00:00+08:00'}})
        b=save_brief(self.m,datetime(2026,12,10,15,10,tzinfo=CN))
        self.assertEqual(b['down'],1)
        self.assertEqual(self.store.setting('brief:2026-12-10:盘中'),morning)
    def test_incomplete_close_and_old_quote_not_final_summary(self):
        b=overview(self.m,datetime(2026,12,10,15,10,tzinfo=CN))
        self.assertEqual(b['available'],0)
        b=overview(self.m,datetime(2026,12,11,10,0,tzinfo=CN))
        self.assertEqual(b['available'],0)
    def test_disable_cancels_unstarted_notifications(self):
        self.store.event('510300','确认','2026-12-10T10:00:00+08:00','body','one','等待发送')
        self.store.update_watch('510300',False,'both')
        self.assertEqual(self.store.events()[0]['delivery'],'已取消')
    def test_time_nodes_are_recorded_only_when_observed(self):
        save_brief(self.m,datetime(2026,12,10,10,1,tzinfo=CN))
        self.assertIsNotNone(self.store.setting('node_brief:2026-12-10:10:00'))
        self.assertIsNone(self.store.setting('node_brief:2026-12-10:09:30'))
        snapshot=self.store.setting('node_brief:2026-12-10:10:00')
        save_brief(self.m,datetime(2026,12,10,10,2,tzinfo=CN))
        self.assertEqual(snapshot,self.store.setting('node_brief:2026-12-10:10:00'))
    def test_journal_links_frozen_observation_to_close_outcome(self):
        day='2026-12-10'
        identity,_=self.store.open_observation('510300',day,dict(value=4.,width=.05),day+'T09:15:00+08:00','观察')
        save_brief(self.m,datetime(2026,12,10,9,16,tzinfo=CN))
        self.store.close_observation(identity,'确认',day+'T15:08:00+08:00','条件满足')
        self.store.put_cache('510300',{'quote':{**self.q,'timestamp':day+'T15:00:00+08:00'}})
        save_brief(self.m,datetime(2026,12,10,15,10,tzinfo=CN))
        from etfmonitor.daily import journal_review
        self.assertIsNone(self.store.setting('node_brief:'+day+':15:10'))
        morning,_,_=journal(self.store,day)['nodes']
        self.assertEqual(morning['record']['observations'][0]['payload']['value'],4.)
        review=journal_review(self.store,day)[0]
        self.assertEqual((review['episode_id'],review['status'],review['was_in_brief']),(identity,'确认',True))
        self.assertTrue(review['outcome']['id'])
        self.assertTrue(all(node['record'] is None for node in journal(self.store,'2026-12-11')['nodes']))

    def test_fresh_price_does_not_hide_failed_rule_evaluation(self):
        self.store.update_watch('510300',True,'both')
        self.store.put_cache('510300',{'quote':self.q,'health':'数据异常','message':'历史复权不一致'})
        result=overview(self.m,datetime(2026,12,10,10,1,tzinfo=CN))
        self.assertEqual(result['available'],1)
        self.assertIn('不完整',result['headline'])
        self.assertIn('形态判断失败',result['issues'][0]['reason'])

class FocusTests(unittest.TestCase):
    setUp=DailyTests.setUp
    tearDown=DailyTests.tearDown
    def data(self,price=4.1):
        return dict(quote={**self.q,'price':price,'high':4.2},health='正常',
            bars=[dict(date='2026-12-09',close=4.,high=4.2)],
            analysis=dict(basis_date='2026-12-09',supports=[dict(value=4.1,width=.1,label='MA20')]))
    def test_near_support_names_missing_and_next_condition_without_enabling(self):
        self.store.put_cache('510300',self.data())
        b=overview(self.m,datetime(2026,12,10,10,1,tzinfo=CN));c=b['focus'][0]
        self.assertIn('4.200',c['missing']);self.assertIn('收盘',c['wait'])
        self.assertFalse(c['alert_enabled']);self.assertEqual(self.store.events(),[])
    def test_large_gain_far_from_support_is_not_priority(self):
        self.store.put_cache('510300',self.data(5.))
        b=overview(self.m,datetime(2026,12,10,10,1,tzinfo=CN))
        self.assertEqual(b['focus'],[]);self.assertIn('4.000–4.200',b['deferred'][0]['reason'])
    def test_observation_keeps_frozen_support_and_not_intraday_confirmation(self):
        self.store.update_watch('510300',True,'both')
        d=self.data(4.25);d['analysis']['supports'][0]['value']=5
        self.store.put_cache('510300',d)
        self.store.open_observation('510300','2026-12-10',dict(value=4.1,width=.1,labels=['冻结支撑'],basis_date='2026-12-09',basis_close=4.,date='2026-12-10',confirm_days=3),'2026-12-10T10:00:00+08:00','body')
        b=overview(self.m,datetime(2026,12,10,10,1,tzinfo=CN))
        self.assertEqual(b['focus'][0]['status'],'等待企稳')
        self.assertIn('4.000–4.200',b['focus'][0]['why'])

    def test_stale_quote_cannot_be_focus(self):
        self.store.put_cache('510300',self.data())
        self.assertEqual(overview(self.m,datetime(2026,12,10,10,10,tzinfo=CN))['focus'],[])
    def test_inconsistent_history_not_focus(self):
        d=self.data();d['bars'][0]['close']=3
        self.store.put_cache('510300',d)
        self.assertEqual(overview(self.m,datetime(2026,12,10,10,1,tzinfo=CN))['focus'],[])

if __name__=='__main__':unittest.main()
