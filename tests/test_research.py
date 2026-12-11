import json
import math
import tempfile
import unittest
from datetime import datetime,timedelta
from pathlib import Path
from etfmonitor.market import CN
from etfmonitor.strategy import specification,replay,advance
from etfmonitor.research import Research,engine_run,checked_bars
from etfmonitor.storage import Store
from etfmonitor.service import Monitor

def bars():
    result=[];day=datetime(2025,1,1)
    for i in range(180):
        while day.weekday()>4:day+=timedelta(days=1)
        close=1+i*.001+math.sin(i*.24)*.035
        result.append(dict(date=day.date().isoformat(),open=close+.002,close=close,
                           high=close+.012,low=close-.012,volume=100000.,price_basis='qfqday'))
        day+=timedelta(days=1)
    return result

class Silent:
    def configured(self):return False
    def send(self,*args):raise AssertionError('unexpected external send')

class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(self.tmp.name)
        self.monitor=Monitor(self.store,None,Silent());self.bars=bars()
        self.config=specification({'entry':'near','band_atr':1.5,'mode':'both'})
    def tearDown(self):self.monitor.close();self.tmp.cleanup()
    def test_prefix_replay_never_changes_past_signals(self):
        full=replay(self.bars,self.config)[1]
        self.assertGreater(len(full),2)
        for end in (90,120,150):
            prefix=replay(self.bars[:end],self.config)[1]
            self.assertEqual(prefix,[s for s in full if s['date']<=self.bars[end-1]['date']])
    def test_next_open_and_costs_are_engine_fills(self):
        result=engine_run(self.bars,self.config,'159516',60)
        self.assertGreater(result['count'],1)
        for t in result['trades']:
            i=next(i for i,b in enumerate(self.bars) if b['date']==t['entry'])
            self.assertTrue(any(s['date']==self.bars[i-1]['date'] and s['action']=='entry' for s in result['signals']))
            self.assertAlmostEqual(t['entry_price'],self.bars[i]['open']*(1+self.config['slippage']),places=6)
            self.assertGreater(t['commission'],0)
    def test_forward_replay_restart_dedup_and_paused_remove(self):
        self.store.add('159516','ETF',enabled=True)
        sub=dict(run_id='test',variant='near',config=self.config,enabled=True,state={},
                 activated=self.bars[60]['date']+'T09:00:00+08:00',cursor=self.bars[59]['date'],basis_close=self.bars[59]['close'])
        self.store.set_setting('strategy:159516',sub)
        for end in range(61,len(self.bars)+1):
            b=self.bars[end-1];clock=datetime.fromisoformat(b['date']+'T15:15:00+08:00')
            self.monitor.research.forward('159516',self.bars[:end],clock)
        events=self.store.events();self.assertGreater(len(events),2)
        self.assertEqual(len(events),len(replay(self.bars,self.config)[1]))
        saved=self.store.setting('strategy:159516')
        self.assertEqual(saved['state'],replay(self.bars,self.config)[0])
        self.monitor.research.forward('159516',self.bars,clock)
        self.assertEqual(len(self.store.events()),len(events))
        self.assertEqual(Store(self.tmp.name).setting('strategy:159516')['state'],saved['state'])
        self.store.remove('159516');self.assertIsNone(self.store.setting('strategy:159516'))
        self.assertFalse(any(e['delivery']=='等待发送' for e in self.store.events()))
    def test_bad_data_and_parameters_rejected(self):
        for values in ({'band_atr':float('nan')},{'mode':'anything'},{'hold_days':True},{'unknown':1}):
            with self.assertRaises(ValueError):specification(values)
        with self.assertRaises(ValueError):checked_bars(self.bars[:60])
        with self.assertRaises(ValueError):checked_bars(self.bars+[self.bars[-1]])
    def test_capabilities_read_saved_data_offline_without_starting_research(self):
        self.store.put_cache('159516',dict(bars=self.bars))
        self.monitor.desk.display.save('chart:159516:day:qfq',dict(bars=self.bars,adjust='qfq'))
        self.store.save_research(dict(id='saved',code='159516',created='2026-01-01',bars=self.bars))
        d=self.monitor.research.capabilities()
        self.assertEqual(len(d['instruments']),4)
        self.assertEqual(d['new_run_data'],'online_complete_daily_only')
        self.assertEqual([r['count'] for r in d['local_datasets']],[180,180])
        self.assertEqual(d['saved_runs'][0]['id'],'saved')
        self.assertEqual(len(self.store.research_list()),1)
        self.assertFalse(d['arbitrary_strategy_code'])
    def test_snapshot_immutable_and_activation_flat(self):
        self.store.add('159516','ETF',enabled=True)
        run=dict(id='example',code='159516',created='now',bars=self.bars,
                 variants=[dict(id='near',config=self.config)])
        self.store.save_research(run);run['variants'][0]['config']['hold_days']=60
        self.monitor.research.activate('example','near')
        sub=self.store.setting('strategy:159516');self.assertEqual(sub['config']['hold_days'],10)
        self.assertEqual(sub['state'],{});self.assertEqual(len(self.store.events()),0)
        changed=[dict(b) for b in self.bars];changed[-1]['close']+=.02
        self.monitor.research.forward('159516',changed,datetime.now(CN))
        self.assertFalse(self.store.setting('strategy:159516')['enabled'])

if __name__=='__main__':unittest.main()
