import unittest,tempfile
from datetime import datetime,timedelta
from unittest.mock import patch
from etfmonitor.market import CN
from etfmonitor.storage import Store
from etfmonitor.movements import Movements,evaluate
from etfmonitor.market_context import MarketContext,breadth

class ContextTests(unittest.TestCase):
 def test_partial_failure_and_cache(self):
  with patch('etfmonitor.market_context.indices',return_value={'rows':[]}) as i,patch('etfmonitor.market_context.breadth',side_effect=ValueError('missing')),patch('etfmonitor.market_context.sectors',return_value={'leaders':[]}):
   c=MarketContext();r=c.get();self.assertTrue(r['sections']['indices']['available']);self.assertFalse(r['sections']['breadth']['available']);self.assertEqual(c.get(),r);self.assertEqual(i.call_count,1)
 def test_breadth_not_zero_or_invented_timestamp(self):
  with patch('etfmonitor.market_context.get_text',return_value='<meta name="description" content="2026-12-10，4362家上涨；747家下跌">'):
   self.assertEqual(breadth()['timestamp_precision'],'date')
  with patch('etfmonitor.market_context.get_text',return_value='<meta name="description" content="2026-12-10，0家上涨；0家下跌">'):
   with self.assertRaises(ValueError):breadth()
 def test_observations_merge_restart_and_stale(self):
  now=datetime(2026,12,10,10,0,tzinfo=CN);q=dict(price=103,previous=100,high=106,low=99,timestamp=now.isoformat())
  with tempfile.TemporaryDirectory() as d:
   s=Store(d);s.add('159516','测试',False);m=Movements(s);m.observe('159516',q,now)
   key='movement:2026-12-10:159516';first=s.setting(key);self.assertEqual(len(first),3)
   q['timestamp']=(now+timedelta(minutes=1)).isoformat();m=Movements(Store(d));m.observe('159516',q,now+timedelta(minutes=1));second=s.setting(key);self.assertEqual(len(second),3);self.assertEqual(first['strong']['first_time'],second['strong']['first_time']);self.assertNotEqual(first['strong']['time'],second['strong']['time']);self.assertFalse(s.events())
   self.assertIsNone(evaluate(q,now+timedelta(days=1)));self.assertIsNone(evaluate(q,now.replace(hour=16)));self.assertIsNone(evaluate({**q,'price':float('nan')},now))
 def test_config_validation(self):
  with tempfile.TemporaryDirectory() as d:
   m=Movements(Store(d))
   for cfg in ({'strong':2},{'strong':float('nan'),'retreat':1,'rebound':1},{'strong':True,'retreat':1,'rebound':1}):
    with self.assertRaises(ValueError):m.configure(cfg)
   m.configure(dict(strong=3,retreat=2,rebound=1));self.assertEqual(m.config()['strong'],3)
if __name__=='__main__':unittest.main()
