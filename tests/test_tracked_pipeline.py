import tempfile
import unittest
from datetime import datetime,date,timedelta
from unittest.mock import patch
from etfmonitor import tracked_research as tr, tracked_pipeline as pipe, opportunities,live_advice
from etfmonitor.storage import Store
from etfmonitor import research_protocol as p, research_snapshot as snap


class PipelineTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store=Store(tmp.name)
        self.code='512040'
        self.ledger=self.store.directory/'test.sqlite'
        self.root=self.store.directory/'tracked-research'
        self.now=datetime.fromisoformat('2026-12-17T16:17:00+08:00')

    def test_auto_and_restart(self):
        s=self.store
        s.set_setting('fixture',dict(picks=[dict(code=self.code,name='价值ETF富国')]))
        opportunities.register(s,'partial',self.now.isoformat(),self.code,'strong','fixture')
        with patch.object(tr,'evaluate',return_value=dict(status='历史不足',days=97,required=260)) as run:
            pipe.tick(s,self.now.replace(hour=14))
            run.assert_not_called()
            pipe.tick(s,self.now)
            pipe.tick(Store(s.directory),self.now)
            run.assert_called_once_with(s,self.code,'2026-10-31',None)
        self.assertEqual(pipe.summary(pipe.records(s)[0])['reason'],'日线 97/260 根')
        self.assertIsNone(live_advice.release(s,self.code,'2026-12-17')[0])

    def test_halt_and_coverage(self):
        days=['2025-09-10','2025-09-11','2025-09-12']
        data=dict(raw=[dict(date=d,open=1,close=1,low=1,high=1,volume=100,price_basis='day')
                       for d in days[::2]],actions=dict(complete=True,splits=[],dividends=[]))
        self.assertEqual(tr.validate('159583',data,days,days[-1]),days[::2])
        with self.assertRaises(ValueError):tr.validate(self.code,data,days,days[-1])
        self.assertFalse(tr.windows(range(259)))
        self.assertEqual(tr.windows(range(260)),[(200,239),(240,259)])

    def test_exact_dividend_only(self):
        approved=dict(snap.REVIEWED['511010','2026-12-22'][0])
        known={'dividends':[]}
        for code,value in [('511010',dict(approved,cash_per_share=0.1)),('512040',approved)]:
            snap.add_reviewed(code,'2026-12-15',known,dict(dividends=[value]))
        self.assertFalse(known['dividends'])
        snap.add_reviewed('511010','2026-12-15',known,dict(dividends=[approved]))
        self.assertEqual(known['dividends'],[approved])

    def test_seal_and_release(self):
        s=self.store
        c=self.code
        name=tr.RULES[0]
        days=[(date(2024,1,1)+timedelta(days=i)).isoformat() for i in range(450)]
        raw=dict(raw=[dict(date=d) for d in days])
        train,test=tr.windows(days)
        base=self.root/c
        p.save(base/'input.json',dict(digest=p.digest(raw)))
        metric=dict(checks=dict.fromkeys(pipe.GATES|{'beats_hold'},True),net_return=.12,max_drawdown=-.05,
                    trades_count=31,cagr=.08,loss_return_p95=.02,max_consecutive_losses=3)
        def compute(snapshot,m,code,data,calendar,span,names):
            return dict(strategies={name:metric},start=span[0],end=span[1],selected=name),{}
        with patch.object(tr,'run_window',side_effect=compute) as run:
            stats=tr.stage(self.root,None,{},c,raw,days,train,tr.RULES,ledger=self.ledger)
            tr.stage(self.root,None,{},c,raw,days,train,tr.RULES,ledger=self.ledger)
            self.assertEqual(run.call_count,1)
            row=tr.confirm(self.root,None,{},c,raw,days,dict(code=c,training=stats,holdout=test),self.ledger)
            self.assertEqual(row['status'],pipe.REVIEW)
            self.assertEqual(run.call_args.args[-1],[name])
            pipe.register(s,row,'2026-12-17',self.ledger)
            pipe.advance(s,row,None,dict(cutoff='2026-12-17'),days,self.ledger)
            self.assertEqual(run.call_count,2)
            with patch.object(pipe,'aligned',return_value=raw):
                pipe.advance(s,row,None,dict(cutoff=row['through']),days,self.ledger)
            self.assertEqual(row['status'],pipe.PASSED)
            self.assertEqual(run.call_count,3)
        path=base/'prospective'
        with patch.object(p,'default_ledger',return_value=self.ledger):
            day='2028-02-02'
            self.assertIsNone(live_advice.release(s,c,day)[0])
            cfg=dict(strategy=name,capital=10000,trade_limit=100,loss_limit=500,loss_fraction=.05,
                     slippage_verified=True,profile_verified=True,execution_allowed=True)
            p.save(path/'live-review.json',dict(plan_id=row['plan'],result_sha256=p.filehash(path/'result.json'),
                approved_on=day,valid_through=day,assets={c:cfg},remaining_loss_budget=500))
            self.assertEqual(live_advice.release(s,c,day)[0][0],cfg)
            p.save(path/'result.json',{})
            self.assertIsNone(live_advice.release(s,c,day)[0])

    def test_only_unopened_short_history_extended(self):
        base=self.root/self.code
        raw=[dict(date='2026-06-09')]
        old=dict(raw=raw)
        p.save(base/'input.json',dict(data=old,digest=p.digest(old),end='2026-10-31'))
        calendar=[(date(2026,6,9)+timedelta(days=i)).isoformat() for i in range(620)]
        row=dict(code=self.code,days=1,since='2026-12-16')
        with patch.object(tr,'fetch',return_value=old) as get,patch.object(tr,'validate'),patch.object(tr,'evaluate',return_value={'status':'初筛未通过'}):
            self.assertFalse(pipe.mature(self.store,row,'2026-12-17',calendar))
            get.assert_not_called()
            self.assertTrue(pipe.mature(self.store,row,'2027-09-01',calendar))
            self.assertEqual(p.load(base/'initial.json')['data'],old)

    def test_29_rejected(self):
        with self.assertRaises(ValueError):
            pipe.require_pass(dict(checks=dict.fromkeys(pipe.GATES,True),trades_count=29))
