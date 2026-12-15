import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace
from etfmonitor.storage import Store
from etfmonitor.market import CN
from etfmonitor.verdicts import capture, snapshot


class VerdictTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(self.temp.name)
        self.monitor = SimpleNamespace(store=self.store)
        self.payload = dict(price=1., value=.99, width=.02, date='2026-12-08',
                            basis_date='2026-12-07', basis_close=1., rule_version='fixture')
        self.episode, self.event = self.store.open_observation(
            '159516','2026-12-08',self.payload,'2026-12-08T10:00:00+08:00','原始观察')
        self.bars = [dict(date=day,close=value) for day,value in
                     [('2026-12-07',1.),('2026-12-08',1.),
                      ('2026-12-09',1.01),('2026-12-10',.99),
                      ('2026-12-11',1.03),('2026-12-14',1.02),('2026-12-15',1.05)]]
        self.store.put_cache('159516',dict(bars=self.bars))

    def tearDown(self):
        self.temp.cleanup()

    def test_causal_trading_sessions_and_original_remain_frozen(self):
        clock=datetime(2026,12,11,14,30,tzinfo=CN)
        capture(self.monitor,clock)
        first=snapshot(self.monitor,clock)['records'][0]
        self.assertEqual(set(first['returns']),{'1'})
        self.assertAlmostEqual(first['returns']['1']['change'],.01)
        capture(self.monitor,clock.replace(hour=15,minute=11))
        self.assertEqual(set(snapshot(self.monitor,clock.replace(hour=15,minute=11))['records'][0]['returns']),{'1','3'})
        self.store.finish(self.episode,'确认')
        self.store.put_cache('159516',dict(bars=self.bars[:-1]+[dict(date='2026-12-15',close=2.)]))
        capture(self.monitor,datetime(2026,12,15,15,11,tzinfo=CN))
        frozen=snapshot(self.monitor,datetime(2026,12,15,15,11,tzinfo=CN))
        self.assertEqual(frozen['summary']['counts']['确认'],1)
        self.assertAlmostEqual(frozen['records'][0]['returns']['3']['change'],.03)
        self.assertEqual(frozen['records'][0]['body'],'原始观察')
        capture(self.monitor,clock)
        self.assertEqual(len(snapshot(self.monitor,clock)['records']),1)

    def test_weekly_only_uses_outcomes_this_week(self):
        self.store.close_observation(self.episode,'失效','2026-12-14T15:10:00+08:00','触发')
        self.assertEqual(snapshot(self.monitor,datetime(2026,12,11,16,tzinfo=CN))['weekly']['highlights'],[])
        lines=snapshot(self.monitor,datetime(2026,12,15,9,tzinfo=CN))['weekly']['highlights']
        self.assertIn('取消原观察',lines[0])

    def test_basis_drift_stops_new_measurements_and_keeps_existing(self):
        clock=datetime(2026,12,10,15,11,tzinfo=CN)
        capture(self.monitor,clock)
        self.store.put_cache('159516',dict(bars=[{**b,'close':2.} if b['date']=='2026-12-07' else b for b in self.bars]))
        later=datetime(2026,12,15,15,11,tzinfo=CN)
        capture(self.monitor,later)
        record=snapshot(self.monitor,later)['records'][0]
        self.assertEqual(record['evaluation'],'复权基准待核对')
        self.assertEqual(set(record['returns']),{'1'})

    def test_plain_prose_has_no_invented_direction_or_score(self):
        self.store.event('159516','智能体研判','2026-12-08T14:00:00+08:00','继续观察','model-one','仅记录')
        clock=datetime(2026,12,10,15,11,tzinfo=CN)
        capture(self.monitor,clock)
        record=next(r for r in snapshot(self.monitor,clock)['records'] if r['kind']=='智能体研判')
        self.assertEqual(record['evaluation'],'原始记录')
        self.assertEqual(record['returns'],{})


if __name__=='__main__':
    unittest.main()
