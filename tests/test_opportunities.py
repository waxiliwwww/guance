import json, tempfile, unittest
from types import SimpleNamespace as N
from datetime import datetime
from unittest.mock import patch
from etfmonitor import opportunities as o, verdicts
from etfmonitor.storage import Store
from etfmonitor.market import CN

class Checks(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s=Store(tmp.name)
        self.m=N(store=self.s)
        self.now=datetime(2026,12,15,13,35,tzinfo=CN)

    def test_once_and_theme(self):
        picks=[dict(name='机器人ETF'+name,code=code) for name,code in [('甲','159278'),('乙','562500')]]
        with patch.object(o,'scan',return_value=dict(date='2026-12-15',slot='intraday',partial=True,picks=picks)) as scan:
            o.collect(self.m,self.now)
            o.collect(self.m,self.now)
            self.assertEqual(scan.call_count,1)
        self.assertEqual(len(o.calls(self.s)),1)
        self.assertEqual(o.calls(self.s)[0][1]['source'],'partial')
        self.assertEqual(len(o.latest(self.s,self.now)['picks']),1)

    def test_only_matched_days(self):
        bars=[dict(date=str(i),close=1) for i in range(21)]
        q=dict(name='ETF',code='159516',price=1.1,date='20',low=1,timestamp='x')
        self.assertTrue(o.rank(q,bars[:-1]+[dict(date='20',close=1.1)],bars))
        self.assertIsNone(o.rank(q,bars[1:],bars))

    def test_event_freezes_first_only(self):
        with self.s.connect() as db:
            db.execute('create table assistant_jobs(id,kind,status,finished,created,payload,result)')
            for i,forecast in enumerate(['513120:weak','159516:weak','159516:strong','']):
                stamp=self.now.replace(minute=30+i).isoformat()
                db.execute("insert into assistant_jobs values (?,'event','complete',?,?,?,?)",
                    (str(i),stamp,stamp,json.dumps({'event':{'code':'159516'}}),json.dumps(dict(analysis='159516',forecast=forecast))))
        verdicts.capture(self.m,self.now)
        verdicts.capture(self.m,self.now)
        report=verdicts.snapshot(self.m,self.now)['discovery']
        self.assertEqual(report['stats']['agent']['pending'],1)
        self.assertEqual(report['calls'][0]['side'],'weak')

    def test_no_lookahead(self):
        bars=[dict(date='2026-12-'+str(i),volume=10,open=10,close=11,price_basis='qfqday') for i in (15,16,17,18,21,22)]
        r=dict(created=self.now.isoformat(),side='weak')
        self.assertIsNone(o.evaluate(r,bars,bars[:-1]))
        self.assertIsNone(o.evaluate(r,bars[:-1],bars))
        result=o.evaluate(r,bars,bars[:-1]+[dict(bars[-1],close=9)])
        self.assertTrue(result['correct'])
        self.assertAlmostEqual(result['directional_edge'],.2)
        self.assertEqual(result['start'],'2026-12-16')
