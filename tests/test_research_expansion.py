import copy,json,tempfile,unittest
from pathlib import Path
import numpy as np
from etfmonitor import research_expansion as x
from etfmonitor import research_expansion_rules as rules
from etfmonitor import research_single_adapter as single
from etfmonitor import research_workflow as w
from etfmonitor import profile_research as published

ROOT=Path(__file__).resolve().parents[1]/'datasets/research_v2'

class ExpansionTests(unittest.TestCase):
 def load(self):
  m=w.snapshot(ROOT);bt=single.runtime(ROOT,m);code='512690';data=w.frozen_json(ROOT,m,m['assets'][code]['file']);acts=w.frozen_json(ROOT,m,m['actions'])
  temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);d=Path(temp.name);(d/'data').mkdir();w.write(d/'data'/(code+'.json'),data);w.write(d/'corporate-actions.json',{code:acts[code]});bt.ROOT=d;bt._CODE=code
  return bt,bt.load(code)
 def test_added_features_do_not_read_future(self):
  bt,bars=self.load();past=rules.features(bars[:450]);future=copy.deepcopy(bars)
  for b in future[450:]:
   for k in ['open','close','high','low']:b[k]*=3
  full=rules.features(future)
  for name in ['macd','macd_signal','stoch','cci','wr','obv','obv_high20','kama','atr_trend_up','nr7_previous']:
   np.testing.assert_allclose([b[name] for b in past],[b[name] for b in full[:450]],equal_nan=True,err_msg=name)
 def test_baseline_ledger_unchanged_by_extra_features(self):
  bt,bars=self.load();original=bt.simulate(bars,'squeeze_break','2024-01-01','2026-12-10',stress=True)
  extra=bt.simulate(rules.features(bars),'squeeze_break','2024-01-01','2026-12-10',stress=True)
  self.assertEqual(original,extra)
 def test_training_selector_does_not_accept_low_samples_or_short_holding(self):
  valid=dict(trades_count=30,net_return=.2,profit_factor=2,payoff=2,median_holding_bars=10,cagr=.06,max_drawdown=-.1)
  def choose(values,folds=None):return x.choose(values,values,{k:folds or [valid]*3 for k in values},dict(net_return=.01))
  self.assertIsNone(choose({'too_few':dict(valid,trades_count=29),'intraday':dict(valid,median_holding_bars=1)}))
  self.assertEqual(choose({'b':valid,'a':valid}),'a')
  self.assertEqual(choose({'good':valid,'bad':dict(valid,net_return=-.1)}),'good')
  self.assertIsNone(choose({'lucky_year':valid},[valid,dict(valid,net_return=-.01),dict(valid,net_return=-.02)]))
 def test_no_lookahead_split_and_no_execution_claim(self):
  p=x.freeze(ROOT);self.assertEqual(len(p['strategies']),41);self.assertFalse(p['independent_oos']);self.assertFalse(p['execution_allowed'])
  for year in [2024,2025,2026]:
   train=next(t for t in p['windows'] if t['id']==f'train{year}');test=next(t for t in p['windows'] if t['id']==str(year));self.assertLess(train['end'],test['start'])
 def test_underwater_duration_and_losing_window(self):
  eq=[dict(date=str(i),value=v) for i,v in enumerate([1.1,1,.95,1.05,1.2,1.1])]
  m=x.diagnostics(eq,[]);self.assertEqual(m['longest_underwater_sessions'],3);self.assertEqual(m['currently_underwater_sessions'],1);self.assertLess(m['worst_day'],0)
 def test_every_new_rule_has_bounded_exit_and_valid_next_target(self):
  bt,bars=self.load();bars=rules.features(bars);i=len(bars)-1
  for name in rules.RULES:
   target=rules.decide(name,bars,i,False,0,0,{})
   self.assertTrue(target is None or 0<=target<=1,name)
   self.assertEqual(rules.decide(name,bars,i,True,40,bars[i]['close'],{}),0.,name)
 def test_reader_rejects_modified_results_and_execution_claim(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);plan=dict(version='test');plan['id']=x.protocol.digest(plan);d=root/'profile_research'/plan['id'];d.mkdir(parents=True)
   w.write(d/'plan.json',plan);w.write(root/'profile_research/latest.json',dict(id=plan['id']))
   r=dict(plan_id=plan['id'],execution_allowed=False,independent_oos=False);w.write(d/'result.json',r)
   w.write(d/'status.json',dict(status='completed',result_sha256=x.protocol.filehash(d/'result.json')))
   self.assertTrue(published.read(root)['available'])
   w.write(d/'result.json',dict(r,execution_allowed=True))
   with self.assertRaises(ValueError):published.read(root)
   w.write(d/'status.json',dict(status='completed',result_sha256=x.protocol.filehash(d/'result.json')))
   with self.assertRaises(ValueError):published.read(root)
 def test_calendar_padding_uses_cash_without_dropping_asset(self):
  bt,bars=self.load();r=x.pad_result(bt,None,['2024-01-02','2024-01-03'],set(),set())
  self.assertEqual(r['net_return'],0);self.assertEqual(len(r['equity']),2);self.assertEqual(r['trades_count'],0)
  result=dict(equity=[dict(date='2024-01-02',value=1)],trades=[],fees=0,slippage_cost=0)
  with self.assertRaises(ValueError):x.pad_result(bt,result,['2024-01-02','2024-01-03'],set(),set())

if __name__=='__main__':unittest.main()
