import json
import sqlite3
from contextlib import closing
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from etfmonitor.storage import Store
from etfmonitor.market import CN
from etfmonitor import expenses

class ExpenseTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.monitor=SimpleNamespace(store=Store(self.temp.name))
        self.root=Path(self.temp.name)/'assistant/agent-runtime'
        self.root.mkdir(parents=True)
        with closing(sqlite3.connect(self.root/'runtime.sqlite')) as db:
            db.executescript('CREATE TABLE sessions(id,key,provider,model); CREATE TABLE jobs(id,session_id,created,status,usage,context_only);')
            db.execute('INSERT INTO sessions VALUES (?,?,?,?)',('s','guance-monitor','dsh','gpt-6.1-sol'))
            db.commit()
        self.now=datetime(2026,12,14,17,tzinfo=CN)
    def test_missing_ledger_and_unknown_format_block_spend(self):
        self.assertIsNone(expenses._units({'error':'unavailable'}))
        self.monitor.store.set_setting(expenses.SETTING,dict(daily_limit_cny=1))
        (self.root/'runtime.sqlite').rename(self.root/'offline.sqlite')
        self.assertFalse(expenses.allow_automatic(self.monitor,self.now)['allowed'])
    def tearDown(self):self.temp.cleanup()
    def job(self,identity,created,usage,status='completed'):
        with closing(sqlite3.connect(self.root/'runtime.sqlite')) as db:
            db.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?)',(identity,'s',created,status,json.dumps(usage),0))
            db.commit()
    def test_luna_turn_uses_separate_cached_rate_and_no_monitor_budget(self):
        with closing(sqlite3.connect(self.root/'runtime.sqlite')) as db:
            db.execute("UPDATE sessions SET key='owner-default',model='gpt-6.3-astra'")
            db.commit()
        self.job('light',self.now.isoformat(),dict(routed_model='gpt-6-luna',inputTokens=1000000,cacheReadTokens=1000000,outputTokens=1000000))
        value=expenses.snapshot(self.monitor,self.now)
        self.assertEqual(value['recent'][0]['model'],'gpt-6-luna')
        self.assertAlmostEqual(value['recent'][0]['estimated_cny'],.2135)
        self.assertEqual(value['budget']['automatic_today']['jobs'],0)
    def test_local_date_and_cached_cost_are_not_double_counted(self):
        self.job('yesterday','2026-12-13T14:00:00+00:00',dict(inputTokens=1000000,cacheReadTokens=1000000,outputTokens=0))
        self.job('today','2026-12-13T17:00:00+00:00',dict(inputTokens=1000000,cacheReadTokens=1000000,outputTokens=0))
        value=expenses.snapshot(self.monitor,self.now)
        self.assertEqual(value['totals']['today']['jobs'],1)
        self.assertAlmostEqual(value['totals']['today']['estimated_low_cny'],.735)
        self.assertAlmostEqual(value['totals']['month']['estimated_low_cny'],1.47)
    def test_budget_blocks_unknown_or_exhausted_and_never_enables_monitor(self):
        expenses.update(self.monitor,dict(daily_limit_cny=.1))
        self.job('one','2026-12-14T09:00:00+08:00',dict(inputTokens=1000000))
        self.assertFalse(expenses.allow_automatic(self.monitor,self.now)['allowed'])
        self.assertFalse(self.monitor.store.setting('assistant:monitor',{}).get('enabled',False))
        expenses.update(self.monitor,dict(daily_limit_cny=100))
        self.assertTrue(expenses.allow_automatic(self.monitor,self.now)['allowed'])
        self.job('unknown','2026-12-14T10:00:00+08:00',{},'failed')
        self.assertFalse(expenses.allow_automatic(self.monitor,self.now)['allowed'])
    def test_chat_usage_and_unknown_do_not_block_monitor(self):
        expenses.update(self.monitor,dict(daily_limit_cny=1))
        self.job('morning','2026-12-14T09:15:00+08:00',dict(inputTokens=100000))
        with closing(sqlite3.connect(self.root/'runtime.sqlite')) as db:
            db.execute("INSERT INTO sessions VALUES ('c','owner-default','dsh','gpt-6.3-astra')")
            for i,u in enumerate([dict(inputTokens=1000000),{},dict(run={})]):
                db.execute("INSERT INTO jobs VALUES (?,'c','2026-12-14T11:00:00+08:00','completed',?,0)",(str(i),json.dumps(u)))
            db.commit()
        report=expenses.snapshot(self.monitor,self.now)
        self.assertGreater(report['totals']['today']['estimated_high_cny'],4)
        self.assertEqual(report['totals']['today']['unknown'],2)
        self.assertAlmostEqual(report['budget']['remaining_estimated_cny'],.9)
        self.assertTrue(expenses.allow_automatic(self.monitor,self.now)['allowed'])

    def test_astra_switch_keeps_historical_cost(self):
        with closing(sqlite3.connect(self.root/'runtime.sqlite')) as db:
            db.execute("UPDATE sessions SET model='gpt-6.3-astra'")
            db.commit()
        self.monitor.store.set_setting('assistant:price_history',{'guance-monitor':[dict(before='2026-12-14T09:00:00+08:00',model='gpt-6.1-sol')]})
        for hour in ['08','10']:
            self.job(hour,'2026-12-14T'+hour+':00:00+08:00',dict(inputTokens=1000000))
        self.assertAlmostEqual(expenses.snapshot(self.monitor,self.now)['totals']['today']['estimated_low_cny'],3.5)

    def test_invalid_and_cumulative_usage(self):
        for cap in [True,0,-1,float('nan')]:
            with self.assertRaises(ValueError):expenses.update(self.monitor,dict(daily_limit_cny=cap))
        self.job('cumulative','2026-12-14T10:00:00+08:00',dict(total=dict(inputTokens=1000000)))
        value=expenses.snapshot(self.monitor,self.now)
        self.assertEqual(value['totals']['today']['unknown'],1)
        self.assertEqual(value['totals']['today']['estimated_low_cny'],0)
