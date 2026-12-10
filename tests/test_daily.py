import tempfile,unittest
from datetime import datetime
from etfmonitor.storage import Store
from etfmonitor.service import Monitor
from etfmonitor.daily import overview,save_brief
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
    def test_fresh_price_does_not_hide_failed_rule_evaluation(self):
        self.store.update_watch('510300',True,'both')
        self.store.put_cache('510300',{'quote':self.q,'health':'数据异常','message':'历史复权不一致'})
        result=overview(self.m,datetime(2026,12,10,10,1,tzinfo=CN))
        self.assertEqual(result['available'],1)
        self.assertIn('不完整',result['headline'])
        self.assertIn('形态判断失败',result['issues'][0]['reason'])

if __name__=='__main__':unittest.main()
