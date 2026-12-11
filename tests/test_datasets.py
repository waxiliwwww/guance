import json,tempfile,unittest
from unittest.mock import Mock,patch
from pathlib import Path
from etfmonitor.datasets import DailyDatasets
from etfmonitor.service import Monitor
from etfmonitor.storage import Store
from test_research import bars,Silent

class DatasetTests(unittest.TestCase):
    def test_new_offline_run_auto_fallback_and_strict_online(self):
        with tempfile.TemporaryDirectory() as tmp:
            market=Mock();market.history.side_effect=OSError('network disabled')
            m=Monitor(Store(tmp),market,Silent())
            try:
                m.research.datasets.save('159516',bars(),'受控验收日线')
                first=m.research.compare('159516',data_mode='local');market.history.assert_not_called()
                self.assertEqual(first['data']['mode'],'local');self.assertEqual(len(first['bars']),180)
                second=m.research.compare('159516',data_mode='auto')
                self.assertNotEqual(first['id'],second['id']);self.assertEqual(first['snapshot'],second['snapshot'])
                self.assertIn('network disabled',second['data']['online_error'])
                self.assertEqual(len(m.store.research_list()),2)
                with self.assertRaises(OSError):m.research.compare('159516',data_mode='online')
                self.assertEqual(len(m.store.research_list()),2)
            finally:m.close()
    def test_bad_checksum_or_wrong_code_stops_before_backtest(self):
        with tempfile.TemporaryDirectory() as tmp:
            m=Monitor(Store(tmp),None,Silent())
            try:
                d=m.research.datasets.save('159516',bars(),'test');p=m.research.datasets.path('159516')
                d['bars'][0]['close']+=.001;p.write_text(json.dumps(d),encoding='utf-8')
                with patch('etfmonitor.research.engine_run') as engine:
                    with self.assertRaisesRegex(ValueError,'指纹'):m.research.compare('159516',data_mode='local')
                    engine.assert_not_called()
                d=m.research.datasets.save('159516',bars(),'test');d['code']='518880';p.write_text(json.dumps(d),encoding='utf-8')
                with self.assertRaises(ValueError):m.research.datasets.load('159516')
                with self.assertRaisesRegex(ValueError,'没有'):m.research.compare('518880',data_mode='local')
            finally:m.close()

class NewBenchmarksTests(unittest.TestCase):
    def test_display_four_and_market_total_use_separate_registry(self):
        from etfmonitor.market import INDEXES,BENCHMARKS,instrument_type,symbol_for
        from etfmonitor.market_context import indices
        values={'sh000001':10,'sz399001':20,'sz399006':3,'sh000688':4,'bj899050':5,'sh000300':6}
        chunks=[]
        for code,name in INDEXES.items():
            f=['0']*40
            for i,v in {1:name,3:'100',4:'99',30:'20261211100000',37:str(values[code])}.items():f[i]=v
            chunks.append('v_'+code+'="'+'~'.join(f)+'";')
        with patch('etfmonitor.market_context.get_text',return_value=''.join(chunks)):
            r=indices()
        self.assertEqual([v['symbol'] for v in r['rows']],['sh000001','sz399006','sh000688','bj899050'])
        self.assertEqual(r['amount'],300000)
        for c in BENCHMARKS:self.assertEqual(symbol_for(c),c);self.assertEqual(instrument_type(c),'index')
