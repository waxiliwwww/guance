import json
import tempfile
import unittest
from pathlib import Path
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch
from etfmonitor.auction import normalize_tdx
from etfmonitor.desk import Desk, CN, forecast_amount, aggregate

class SessionTests(unittest.TestCase):
    def auction(self):
        return dict(code='sz159516',trading_date='2026-12-10',pre_close_price=.579,
                    series=dict(points=[dict(time_label='09:15:00',price_milli=579),dict(time_label='09:24:57',price_milli=587)]),
                    snapshot_0925=dict(price=5.88),open_amount=370591116)

    def test_snapshot_wrong_scale_never_used(self):
        d=normalize_tdx(self.auction(),'159516')
        self.assertEqual(d['points'][-1]['price'],.587)
        self.assertTrue(d['points'][-1]['timestamp'].endswith('09:24:57+08:00'))
        self.assertIsNone(d['reported_trade'])
        a=self.auction();a['series']['points'][-1]['price_milli']=5870
        with self.assertRaises(ValueError):normalize_tdx(a,'159516')

    def test_fallback_restart_cache_and_next_day_invalidation(self):
        with tempfile.TemporaryDirectory() as tmp:
            monitor=SimpleNamespace(store=SimpleNamespace(directory=Path(tmp),cache=lambda code:{}))
            with patch('etfmonitor.desk.now_cn',return_value=datetime(2026,12,10,13,tzinfo=CN)),patch('etfmonitor.auction.now_cn',return_value=datetime(2026,12,10,13,tzinfo=CN)),patch('etfmonitor.desk.urlopen',side_effect=OSError('closed')) as em,patch('etfmonitor.desk.fetch_tdx',return_value=normalize_tdx(self.auction(),'159516')) as tdx:
                first=Desk(monitor).auction('159516')
                restored=Desk(monitor).auction('159516')
                self.assertEqual(restored['cache'],'disk')
                self.assertEqual(restored['points'],first['points'])
                self.assertEqual(em.call_count,1);self.assertEqual(tdx.call_count,1)
            with patch('etfmonitor.desk.now_cn',return_value=datetime(2026,12,11,13,tzinfo=CN)),patch('etfmonitor.desk.urlopen',side_effect=OSError('closed')),patch('etfmonitor.desk.fetch_tdx',side_effect=OSError('offline')) as tdx:
                desk=Desk(monitor)
                for _ in range(2):
                    with self.assertRaises(OSError):desk.auction('159516')
                self.assertEqual(tdx.call_count,1)

    def payload(self):
        return {'data':{'sz159516':{'data':[{'date':date,'data':[f'1000 1 1 {part}','1500 1 1 1000']} for date,part in [('20261207',100),('20261208',200),('20261209',300),('20261210',999)]]}}}

    def activity(self):return dict(date='2026-12-10',previous_date='2026-12-09',time='10:00',current_amount=400)

    def test_forecast_uses_past_profiles_not_future_or_linear_clock(self):
        result=forecast_amount(self.payload(),'sz159516',self.activity())
        self.assertEqual(result['samples'],3)
        self.assertEqual(result['total'],2000)
        self.assertEqual(result['change_amount'],1000)
        self.assertEqual(result['low'],400/.3)
        self.assertEqual(result['high'],4000)

    def test_forecast_missing_history_early_and_close(self):
        p=self.payload();p['data']['sz159516']['data'].pop(0)
        self.assertFalse(forecast_amount(p,'sz159516',self.activity())['available'])
        a=self.activity();a['time']='09:30'
        self.assertFalse(forecast_amount(self.payload(),'sz159516',a)['available'])
        a.update(time='15:00',current_amount=800)
        r=forecast_amount(self.payload(),'sz159516',a)
        self.assertTrue(r['actual']);self.assertEqual(r['change_amount'],-200)

    def test_year_ohlc_and_volume(self):
        bars=[dict(date=d,timestamp=i,open=1,close=c,high=c,low=1,volume=10) for i,(d,c) in enumerate([('2025-01-02',2),('2025-12-31',3),('2026-01-02',4)])]
        result=aggregate(bars,'year')
        self.assertEqual(len(result),2);self.assertEqual(result[0]['close'],3);self.assertEqual(result[0]['volume'],20)
