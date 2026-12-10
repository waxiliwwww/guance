import unittest
from etfmonitor.desk import normalize_auction

class AuctionTests(unittest.TestCase):
    def payload(self):
        return {'data':{'code':'159516','preClose':.579,'trends':[
            '2026-12-10 09:15,0.579,0.579,0.579,0.579,0,0,0.579',
            '2026-12-10 09:25,0.585,0.587,0.587,0.585,0,0,0.579',
            '2026-12-10 09:26,0.588,0.588,0.588,0.588,630257,37059111,0.579',
            '2026-12-10 09:30,0.588,0.588,0.588,0.588,0,0,0.579']}}
    def test_price_and_original_time(self):
        d=normalize_auction(self.payload(),'159516')
        self.assertEqual(len(d['points']),3)
        self.assertEqual(d['points'][1]['price'],.587)
        self.assertAlmostEqual(d['points'][-1]['change_pct'],(.588/.579-1)*100)
        self.assertIn('09:26',d['reported_trade']['reported_at'])
        self.assertEqual(d['reported_trade']['volume_lots'],630257)
    def test_zero_volume_is_not_an_unmatched_order(self):
        p=self.payload();p['data']['trends']=p['data']['trends'][:2]
        self.assertIsNone(normalize_auction(p,'159516')['reported_trade'])
    def test_bad_input_rejected(self):
        for mode in ['code','empty','basis','order','nan']:
            p=self.payload()
            if mode=='code':p['data']['code']='518880'
            if mode=='empty':p['data']['trends']=[]
            if mode=='basis':p['data']['preClose']=0
            if mode=='order':p['data']['trends'].reverse()
            if mode=='nan':p['data']['trends'][0]=p['data']['trends'][0].replace('0.579','nan')
            with self.subTest(mode=mode),self.assertRaises(ValueError):normalize_auction(p,'159516')

    def test_complete_cache_expires_on_next_day(self):
        from unittest.mock import patch,MagicMock
        from datetime import datetime
        from etfmonitor.desk import Desk,CN
        import json
        desk=Desk(None);payload=self.payload()
        payload['data']['trends'].insert(-1,'2026-12-10 09:29,0.588,0.588,0.588,0.588,0,0,0.579')
        response=MagicMock();response.__enter__.return_value.read.return_value=json.dumps(payload).encode()
        with patch('etfmonitor.desk.urlopen',return_value=response) as fetch,patch('etfmonitor.desk.now_cn',return_value=datetime(2026,12,10,13,tzinfo=CN)):
            first=desk.auction('159516');desk.cache[('auction','159516')]=(0,first)
            self.assertEqual(desk.auction('159516'),first)
            self.assertEqual(fetch.call_count,1)
        with patch('etfmonitor.desk.fetch_tdx',side_effect=OSError('offline')),patch('etfmonitor.desk.urlopen',side_effect=OSError('offline')) as fetch,patch('etfmonitor.desk.now_cn',return_value=datetime(2026,12,11,9,20,tzinfo=CN)):
            with self.assertRaises(OSError):desk.auction('159516')
            self.assertEqual(fetch.call_count,1)
