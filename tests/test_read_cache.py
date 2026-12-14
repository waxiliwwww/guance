import tempfile,unittest,json
from unittest.mock import patch
from etfmonitor.storage import Store
from etfmonitor.desk import Desk
from etfmonitor.read_cache import ReadCache

class ReadCacheTests(unittest.TestCase):
 def test_success_failure_restart_recovery(self):
  with tempfile.TemporaryDirectory() as d:
   store=Store(d);c=ReadCache(store);first=c.fetch('chart:A:day:qfq',lambda:dict(bars=[1],fetched_at='2026-12-09T15:00'));self.assertFalse(first['stale'])
   c=ReadCache(Store(d))
   def fail():raise OSError('offline')
   cached=c.fetch('chart:A:day:qfq',fail);self.assertTrue(cached['stale']);self.assertEqual(cached['bars'],[1]);self.assertEqual(cached['fetched_at'],first['fetched_at'])
   with self.assertRaises(OSError):c.fetch('chart:B:day:qfq',fail)
   with self.assertRaises(OSError):c.fetch('chart:A:day:none',fail)
   c=ReadCache(Store(d));fresh=c.fetch('chart:A:day:qfq',lambda:dict(bars=[2],fetched_at='2026-12-10T15:00'));self.assertFalse(fresh['stale']);self.assertEqual(fresh['bars'],[2]);self.assertNotIn('refresh_error',c.peek('chart:A:day:qfq'))
 def test_existing_daily_history_restores_without_inventing_intraday(self):
  with tempfile.TemporaryDirectory() as d:
   store=Store(d);store.put_cache('159516',dict(bars=[dict(date='2026-12-09',open=1.,close=1.01,high=1.02,low=.99,volume=100,price_basis='qfqday')]))
   class M:pass
   m=M();m.store=store;desk=Desk(m)
   with patch('etfmonitor.desk.get_text',side_effect=OSError('offline')):
    day=desk.bars('159516','day');self.assertTrue(day['stale']);self.assertEqual(day['bars'][0]['close'],1.01);self.assertIsNone(day['fetched_at'])
    with self.assertRaises(OSError):desk.bars('159516','intraday')
    with self.assertRaises(OSError):desk.bars('159516','day','hfq')
   self.assertFalse(store.events());self.assertFalse(store.episodes())
 def test_invalid_response_does_not_replace_success(self):
  with tempfile.TemporaryDirectory() as d:
   c=ReadCache(Store(d));c.fetch('x',lambda:dict(value=12));c=ReadCache(Store(d))
   def invalid():raise ValueError('bad units')
   self.assertEqual(c.fetch('x',invalid)['value'],12);self.assertEqual(c.peek('x')['value'],12)
 def test_benchmark_rejects_old_single_bar_cache_and_recovers_full_history(self):
  with tempfile.TemporaryDirectory() as d:
   store=Store(d)
   desk=Desk(type('Monitor',(),{'store':store})())
   desk.display.save('chart:bj899050:day:qfq',{'bars':[{'date':'2026-12-14'}]})
   with patch('etfmonitor.desk.get_text',side_effect=OSError('offline')):
    with self.assertRaises(OSError):desk.bars('bj899050')
   rows=['2026-12-11,801,810,814,797,100','2026-12-14,821,827,829,820,110']
   with patch('etfmonitor.desk.get_text',return_value=json.dumps({'data':{'code':'899050','klines':rows}})) as fetch:
    result=Desk(type('Monitor',(),{'store':store})()).bars('bj899050')
    self.assertIn('secid=0.899050',fetch.call_args.args[0])
    self.assertEqual(result['adjust'],'none')
    self.assertIn('东方财富',result['source'])
    self.assertEqual([row['close'] for row in result['bars']],[810,827])
   with patch('etfmonitor.desk.get_text',side_effect=OSError('offline')):
    restored=Desk(type('Monitor',(),{'store':store})()).bars('bj899050')
    self.assertTrue(restored['stale'])
    self.assertEqual(len(restored['bars']),2)
if __name__=='__main__':unittest.main()
