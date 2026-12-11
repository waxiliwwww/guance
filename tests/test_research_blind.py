import copy,tempfile,unittest
from pathlib import Path
from etfmonitor import research_protocol as p
from etfmonitor import research_blind as b
from etfmonitor import research_guarded as g
from etfmonitor import research_forward as forward
from unittest.mock import patch

class BlindTests(unittest.TestCase):
 def test_global_reservation_rejects_relabeling_and_competing_candidates(self):
  with tempfile.TemporaryDirectory() as tmp:
   ledger=Path(tmp)/'ledger.sqlite';manifest={'assets':{}}
   plan=dict(id='candidate-a',selection_id='selector',request=dict(mode='confirmation',start='2024-01-01',end='2026-12-10'),exposure_assets=['TEST'],training_outcome_reads=[dict(assets=['TEST'],start='2021-01-01',end='2023-12-31')])
   p.reserve(plan,manifest,ledger);p.reserve(plan,manifest,ledger)
   with self.assertRaises(ValueError):p.reserve(dict(plan,id='candidate-b'),manifest,ledger)
   with self.assertRaises(ValueError):p.reserve(dict(plan,id='explorer',request=dict(plan['request'],mode='research')),manifest,ledger)
   p.started(plan,ledger);p.finish(plan,'confirmed_fail',ledger)
   with self.assertRaises(ValueError):p.reserve(dict(plan,id='retry',selection_id='new-selector'),manifest,ledger)
 def test_individual_gates_do_not_waive_missing_trades_or_cash(self):
  good=dict(net_return=.1,trades_count=30,profit_factor=1.5,payoff=2,median_holding_bars=8)
  self.assertTrue(all(b.checks(good,good,[good]*3,dict(net_return=.02)).values()))
  bad=dict(good,trades_count=29)
  self.assertFalse(all(b.checks(good,bad,[good]*3,dict(net_return=.02)).values()))
  bad=dict(good,payoff=.9)
  self.assertFalse(all(b.checks(good,bad,[good]*3,dict(net_return=.02)).values()))
  self.assertFalse(all(b.checks(good,good,[good,dict(net_return=-.1),dict(net_return=-.1)],dict(net_return=.02)).values()))
 def test_guarded_target_caps_and_cooldown(self):
  row=dict(close=3,ema10=2,ema40=1,atr14=.1,vol60=.4);bars=[row]*20
  self.assertEqual(g.guarded_decide('ema10_40_risk10',bars,0,False,0,0,{}),.25)
  row['vol60']=.1;self.assertEqual(g.guarded_decide('ema10_40_risk10',bars,0,False,0,0,{}),.5)
  state={'was_held':True}
  self.assertEqual(g.guarded_decide('ema10_40_risk10_cool5',bars,2,False,0,0,state),0)
  self.assertEqual(g.guarded_decide('ema10_40_risk10_cool5',bars,6,False,0,0,state),0)
  self.assertEqual(g.guarded_decide('ema10_40_risk10_cool5',bars,7,False,0,0,state),.5)
 def test_guarded_decision_uses_only_current_row(self):
  row=dict(close=3,ema10=2,ema40=1,atr14=.1,vol60=.4);bars=[row,dict(row,close=10000)]
  self.assertEqual(g.guarded_decide('ema10_40_risk10',bars,0,False,0,0,{}),g.guarded_decide('ema10_40_risk10',bars[:1],0,False,0,0,{}))
 def test_forward_pending_does_not_open_outcomes(self):
  pending=dict(status='awaiting_future_data',required_through='2027-12-31',execution_allowed=False)
  with patch.object(forward,'readiness',return_value=pending),patch.object(p,'started') as started,patch.object(g,'configure') as configure:
   self.assertEqual(forward.evaluate({},'unused','unused'),pending)
   started.assert_not_called();configure.assert_not_called()
 def test_future_plan_edit_is_rejected_before_loading_prices(self):
  plan=dict(source={},historical_inputs={},request=dict(end='2027-12-31'));plan['id']=p.digest(plan)
  plan['request']['end']='2026-12-10'
  with patch.object(forward.w,'snapshot') as snapshot:
   with self.assertRaises(ValueError):forward.readiness(plan,'unused')
   snapshot.assert_not_called()
 def test_short_first_calendar_year_uses_real_continuous_path(self):
  path=[dict(date='2026-12-14',value=1.),dict(date='2026-12-31',value=1.02),dict(date='2027-12-31',value=1.01)]
  years=forward.annual_returns(path)
  self.assertAlmostEqual(years[0]['net_return'],.02)
  self.assertAlmostEqual(years[1]['net_return'],1.01/1.02-1)
  self.assertLess(years[1]['net_return'],0)

if __name__=='__main__':unittest.main()
