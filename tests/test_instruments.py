import json
import unittest
from unittest.mock import patch
from etfmonitor.market import TencentMarket,symbol_for,instrument_type

class InstrumentTests(unittest.TestCase):
    def test_stock_and_etf_market_mapping(self):
        for code,symbol in [('600487','sh600487'),('601899','sh601899'),('688981','sh688981'),('002384','sz002384'),('300750','sz300750'),('000001','sz000001'),('159516','sz159516'),('518880','sh518880')]:
            self.assertEqual(symbol_for(code),symbol)
        for code in ['00700','900901','200001','830799','399001','600487&x=1']:
            with self.assertRaises(ValueError):symbol_for(code)

    def test_search_keeps_a_shares_but_not_same_code_index_or_hong_kong(self):
        values='sh~600487~亨通光电~htgd~GP-A^sz~002384~东山精密~dsjm~GP-A^hk~02384~东山精密~dsjm~GP^sh~000001~上证指数~szzs~ZS^sz~000001~平安银行~payh~GP-A^sh~512480~半导体ETF~bdt~ETF^sz~160001~普通基金~jj~JJ'
        with patch('etfmonitor.market.get_text',return_value='v_hint='+json.dumps(values)):
            rows=TencentMarket().search('test')
        self.assertEqual([r['code'] for r in rows],['600487','002384','000001','512480'])
        self.assertEqual([r['kind'] for r in rows],['stock','stock','stock','etf'])

    def test_stock_quote_accepted_without_etf_in_name(self):
        fields=['0']*40
        for i,v in {1:'亨通光电',2:'600487',3:'39.42',4:'38.73',5:'39.00',6:'10000',30:'20261210142300',33:'40.00',34:'38.50',37:'39420'}.items():fields[i]=v
        with patch('etfmonitor.market.get_text',return_value='v_sh600487="'+'~'.join(fields)+'"'):
            q=TencentMarket().quote('600487')
        self.assertEqual(q['kind'],'stock');self.assertEqual(q['market'],'sh');self.assertEqual(q['price'],39.42)

    def test_non_etf_fund_not_silently_treated_as_stock(self):
        fields=['0']*40;fields[1]='普通基金';fields[2]='160001'
        with patch('etfmonitor.market.get_text',return_value='v_sz160001="'+'~'.join(fields)+'"'):
            with self.assertRaises(ValueError):TencentMarket().quote('160001')

    def test_stock_support_band_uses_two_stock_ticks(self):
        from datetime import date,timedelta
        from etfmonitor.rules import analyze,DEFAULTS
        bars=[dict(date=(date(2026,1,1)+timedelta(days=i)).isoformat(),open=1,close=1,high=1.001,low=.999,volume=100) for i in range(80)]
        result=analyze(bars,{**DEFAULTS,'price_tick':.01},'both')
        self.assertTrue(result['supports'])
        self.assertTrue(all(s['width']>=.02 for s in result['supports']))


class IndexNamespaceTests(unittest.TestCase):
    def test_index_namespace_is_not_bank_stock(self):
        self.assertEqual(symbol_for('000001'),'sz000001')
        self.assertEqual(instrument_type('000001'),'stock')
        self.assertEqual(symbol_for('sh000001'),'sh000001')
        self.assertEqual(instrument_type('sh000001'),'index')
        for c in ['sz399001','sz399006','sh000300']:self.assertEqual(instrument_type(c),'index')
        with self.assertRaises(ValueError):symbol_for('sz399999')
