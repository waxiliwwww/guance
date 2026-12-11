import json,tempfile,unittest
from unittest.mock import patch
from etfmonitor.market import TencentMarket
from etfmonitor.service import Monitor
from etfmonitor.storage import Store

class Silent:
    def configured(self):return False

class SharedMarketTests(unittest.TestCase):
    def test_intraday_main_and_spark_share_prices_and_reject_bad_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            m=Monitor(Store(tmp),TencentMarket(),Silent())
            try:
                payload={'data':{'sz159516':{'data':{'date':'20261210','data':['0930 1 100','0931 1.02 200']}}}}
                def fetch(*args):return json.dumps(payload)
                with patch('etfmonitor.market.get_text',side_effect=fetch),patch('etfmonitor.desk.get_text',side_effect=fetch):
                    small=m.market.intraday('159516');large=m.desk._load_bars('159516','intraday')
                    self.assertEqual([p['price'] for p in small['points']],[b['close'] for b in large['bars']])
                    self.assertEqual([b['volume'] for b in large['bars']],[100,100])
                    payload['data']['sz159516']['data']['data'].append('0930 1.01 300')
                    m.market=TencentMarket()
                    for call in (lambda:m.market.intraday('159516'),lambda:m.desk._load_bars('159516','intraday')):
                        with self.assertRaisesRegex(ValueError,'顺序'):call()
            finally:m.close()
    def test_main_and_spark_reuse_one_successful_provider_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            m=Monitor(Store(tmp),TencentMarket(),Silent())
            try:
                payload=json.dumps({'data':{'sz159516':{'data':{'date':'20261210','data':['0930 1 100','0931 1.02 200']}}}})
                with patch('etfmonitor.market.get_text',return_value=payload) as request:
                    m.desk.bars('159516','intraday');m.desk.intraday('159516')
                    self.assertEqual(request.call_count,1)
            finally:m.close()
    def test_daily_adjustment_fallback_and_validation_are_shared(self):
        with tempfile.TemporaryDirectory() as tmp:
            m=Monitor(Store(tmp),TencentMarket(),Silent())
            try:
                payload={'data':{'sz159516':{'day':[['2026-12-10','1','1.02','1.03','.99','200']]}}}
                def fetch(*args):return json.dumps(payload)
                with patch('etfmonitor.market.get_text',side_effect=fetch),patch('etfmonitor.desk.get_text',side_effect=fetch):
                    history=m.market.history('159516');chart=m.desk._load_bars('159516','day')
                    self.assertEqual(history[0]['price_basis'],'day');self.assertEqual(chart['adjust'],'none')
                    self.assertEqual(history[0]['close'],chart['bars'][0]['close'])
                    payload['data']['sz159516']['day'][0][3]='.5'
                    for call in (lambda:m.market.history('159516'),lambda:m.desk._load_bars('159516','day')):
                        with self.assertRaises(ValueError):call()
            finally:m.close()
