import unittest
from etfmonitor.desk import same_time_amount,trailing_returns
class OverviewTests(unittest.TestCase):
 def data(self):
  return {'data':{'sz159516':{'data':[{'date':'20261210','data':['0930 1 1 100','1000 1 2 300','1001 1 3 900']},{'date':'20261209','data':['0930 1 1 50','1000 1 2 200','1500 1 3 2000']}]}}}
 def quote(self):return dict(date='2026-12-10',timestamp='2026-12-10T10:00:20+08:00')
 def test_same_time_not_yesterday_full_day_and_not_future_minute(self):
  d=same_time_amount(self.data(),'sz159516',self.quote(),'2026-12-09')
  self.assertEqual(d['change_amount'],100);self.assertEqual(d['change_pct'],50);self.assertEqual(d['current_amount'],300);self.assertEqual(d['time'],'10:00')
 def test_missing_exact_minute_zero_and_wrong_previous_day_rejected(self):
  for mode in ('minute','zero','day','late'):
   d=self.data();q=self.quote();prior='2026-12-09'
   if mode=='minute':d['data']['sz159516']['data'][1]['data'][1]='0959 1 2 200'
   if mode=='zero':d['data']['sz159516']['data'][1]['data']=['1000 1 2 0']
   if mode=='day':prior='2026-12-08'
   if mode=='late':q['timestamp']='2026-12-10T10:10:00+08:00'
   with self.subTest(mode=mode),self.assertRaises(ValueError):same_time_amount(d,'sz159516',q,prior)
 def test_returns_use_five_intervals_not_five_rows(self):
  bars=[dict(close=x,date=str(i)) for i,x in enumerate([100,110,120,130,140,150])]
  self.assertEqual(trailing_returns(bars)['5']['change_pct'],50)
  self.assertNotIn('20',trailing_returns(bars))

 def test_decrease_is_signed_absolute_amount(self):
  d=self.data();d['data']['sz159516']['data'][0]['data'][1]='1000 1 2 150'
  value=same_time_amount(d,'sz159516',self.quote(),'2026-12-09')
  self.assertEqual(value['change_amount'],-50)
