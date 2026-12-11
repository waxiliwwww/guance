import tempfile,unittest
from datetime import datetime,timedelta
from unittest.mock import patch
from etfmonitor.desk import aggregate,indicators,statistics,Desk
from etfmonitor.storage import Store
from etfmonitor.service import Monitor
from etfmonitor.market import CN
class Notifier:
 def configured(self):return False
 def send(self,*a):return '仅本机记录','未配置'
class DeskTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.s=Store(self.temp.name);self.m=Monitor(self.s,None,Notifier());self.s.add('510300','ETF');self.now=datetime(2026,12,10,10,tzinfo=CN)
 def tearDown(self):self.m.close();self.temp.cleanup()
 def rule(self):
  with patch('etfmonitor.desk.now_cn',return_value=self.now):self.m.desk.set_alert(dict(code='510300',value=1,direction='above',expires='2026-12-10'))
 def q(self):return dict(price=1.02,previous=1,name='ETF',date='2026-12-10',timestamp=self.now.isoformat())
 def test_percentage_alert_independent_of_shape_and_deduplicated_after_restart(self):
  self.rule();self.m.desk.evaluate_alerts('510300',self.q(),self.now);self.m.desk.evaluate_alerts('510300',self.q(),self.now)
  self.assertEqual(len(self.s.events()),1);self.assertFalse(self.s.watches()[0]['enabled'])
  self.m.desk.monitor.store=Store(self.temp.name);self.m.desk.evaluate_alerts('510300',self.q(),self.now);self.assertEqual(len(self.s.events()),1)
 def test_no_alert_for_stale_future_paused_expired(self):
  self.rule()
  for stamp in [self.now-timedelta(hours=1),self.now+timedelta(hours=1)]:self.m.desk.evaluate_alerts('510300',{**self.q(),'timestamp':stamp.isoformat()},self.now)
  self.s.set_setting('enabled',False);self.m.desk.evaluate_alerts('510300',self.q(),self.now);self.assertEqual(self.s.events(),[])
  self.s.set_setting('enabled',True);self.m.desk.evaluate_alerts('510300',{**self.q(),'timestamp':(self.now+timedelta(days=1)).isoformat()},self.now+timedelta(days=1));self.assertEqual(self.s.events(),[])
 def test_remove_watch_drops_rule_and_delete_cancels_queued(self):
  self.rule();r=self.m.desk.alerts()[0];self.m.desk.evaluate_alerts('510300',self.q(),self.now);self.m.desk.set_alert(dict(code='510300',id=r['id'],delete=True));self.m.flush_notifications(self.now);self.assertEqual(self.s.events()[0]['delivery'],'已取消')
  self.rule();self.s.remove('510300');self.s.add('510300','ETF');self.assertEqual(self.m.desk.alerts(),[])
 def test_indicators_warmup_and_reference_values(self):
  bars=[dict(date=f'2026-12-{i+1:02d}',timestamp=i,open=i+1,close=i+1,high=i+2,low=i+.5,volume=100) for i in range(25)]
  result=indicators(bars);self.assertEqual(result[18]['values']['BOLL'],{});v=result[19]['values'];self.assertEqual(v['MA']['ma20'],10.5);self.assertAlmostEqual(v['BOLL']['upper'],22.032562594670797);self.assertEqual(v['RSI']['rsi'],100)
 def test_week_month_ohlcv_and_statistics(self):
  bars=[dict(date=d,timestamp=i,open=c,close=c,high=c+1,low=c-1,volume=10) for i,(d,c) in enumerate([('2026-11-30',10),('2026-12-01',12),('2026-12-04',9),('2026-12-07',11)])]
  w=aggregate(bars,'week');self.assertEqual(len(w),2);self.assertEqual((w[0]['open'],w[0]['close'],w[0]['high'],w[0]['low'],w[0]['volume']),(10,9,13,8,30));self.assertEqual(len(aggregate(bars,'month')),2)
  s=statistics(bars);self.assertAlmostEqual(s['change_pct'],10);self.assertAlmostEqual(s['max_drawdown_pct'],-25)
  with self.assertRaises(ValueError):statistics(bars,'2026-12-07')
 def test_live_daily_precision_and_week_aggregation_use_quote_only_with_matching_basis(self):
     import json
     self.s.put_cache('510300',{'quote':dict(date='2026-12-10',timestamp=self.now.isoformat(),previous=.579,price=.626,open=.588,high=.637,low=.579,volume=123)})
     payload={'data':{'sh510300':{'qfqday':[['2026-12-09','.571','.579','.586','.568','100'],['2026-12-10','.59','.63','.64','.58','120']]}}}
     with patch('etfmonitor.desk.get_text',return_value=json.dumps(payload)):
         d=self.m.desk.bars('510300','day');self.assertEqual(d['bars'][-1]['close'],.626);self.assertEqual(d['bars'][-1]['volume'],123)
         w=self.m.desk.bars('510300','week');self.assertEqual(w['bars'][0]['close'],.626);self.assertEqual(w['bars'][0]['volume'],223)
     self.m.desk=Desk(self.m);payload['data']['sh510300']['qfqday'][0][2]='.580'
     with patch('etfmonitor.desk.get_text',return_value=json.dumps(payload)):
         self.assertEqual(self.m.desk.bars('510300')['bars'][-1]['close'],.63)
