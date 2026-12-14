import tempfile
import unittest
from types import SimpleNamespace
from etfmonitor.storage import Store
from etfmonitor.portfolio import snapshot, update


class PortfolioTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.m=SimpleNamespace(store=Store(self.temp.name))

    def tearDown(self):
        self.temp.cleanup()

    def trade(self,request='one',**changes):
        return update(self.m,dict(action='paper_trade',request_id=request,code='518850',
                                 side='buy',quantity=100,price=10.,reason='固定情景',**changes))

    def test_owner_empty_then_marked_and_missing_price(self):
        self.assertIsNone(snapshot(self.m)['owner'])
        update(self.m,dict(action='save_owner',cash=1000.,positions=[dict(code='518850',quantity=100,cost=9.)]))
        self.assertIsNone(snapshot(self.m)['owner']['equity'])
        self.m.store.put_cache('518850',dict(quote=dict(price=10.,timestamp='2026-12-14T15:00:00+08:00')))
        owner=snapshot(self.m)['owner']
        self.assertEqual(owner['equity'],2000.)
        self.assertEqual(owner['largest_weight'],.5)

    def test_paper_charge_dedup_and_failed_order_preserve_cash(self):
        update(self.m,dict(action='open_paper',cash=2000.))
        one=self.trade()['paper']
        again=self.trade()['paper']
        self.assertEqual(one['cash'],again['cash'])
        self.assertEqual(len(again['executions']),1)
        self.assertAlmostEqual(one['cash'],999.915)
        with self.assertRaises(ValueError):
            self.trade('two')
        self.assertAlmostEqual(snapshot(self.m)['paper']['cash'],999.915)
        with self.assertRaises(ValueError):
            update(self.m,dict(action='open_paper',cash=1000000.))

    def test_sale_costs_and_realized_profit(self):
        update(self.m,dict(action='open_paper',cash=2000.))
        self.trade()
        result=update(self.m,dict(action='paper_trade',request_id='sale',code='518850',
                                 side='sell',quantity=100,price=11.,reason='退出情景'))['paper']
        self.assertEqual(result['positions'],[])
        self.assertAlmostEqual(result['executions'][-1]['realized'],99.8215)
        self.assertAlmostEqual(result['cash'],2099.8215)

    def test_immutable_request_parameters(self):
        update(self.m,dict(action='open_paper',cash=2000.))
        self.trade()
        with self.assertRaises(ValueError):
            update(self.m,dict(action='paper_trade',request_id='one',code='518850',
                              side='buy',quantity=100,price=9.,reason='固定情景'))

if __name__=='__main__':
    unittest.main()
