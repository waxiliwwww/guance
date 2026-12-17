from datetime import datetime,timedelta
import tempfile
import json
from unittest import TestCase
from unittest.mock import patch
from etfmonitor.storage import Store
from etfmonitor import live_advice as live, tail, portfolio


class AdviceTests(TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s=Store(tmp.name)
        self.s.add('159516','半导体设备ETF国泰',True)
        self.now=datetime.fromisoformat('2026-12-16T09:30:10+08:00')
        self.owner=dict(cash=10000,positions=[],updated=self.now.isoformat(),previous_session='2026-12-15')
        self.s.set_setting(portfolio.KEY,self.owner)
        self.q=dict(code='159516',price=1.,open=1.,previous=.99,date='2026-12-16',timestamp=self.now.isoformat())
        self.s.put_cache('159516',dict(quote=self.q))
        self.cfg=dict(capital=10000,trade_limit=100,loss_limit=500,loss_fraction=.05,strategy='kama_swing_risk10')
        self.stress=dict(max_drawdown=-.1,max_consecutive_losses=4,loss_return_p95=.04)

    def advice(self):
        return live.decisions(self.s,self.s.watches(),self.now)['159516']

    def test_research_alone_never_triggers(self):
        self.assertEqual(self.advice()['buy'],0)
        with patch.object(live,'signal') as engine:
            self.assertIsNone(tail.decision(self.s,self.now))
            engine.assert_not_called()

    def test_release_bound_to_result_and_risk(self):
        import hashlib
        plan=dict(id='abc',source={'live_advice.py':hashlib.sha256(live.Path(live.__file__).read_bytes()).hexdigest()},candidate_by_asset={'159516':'kama_swing_risk10'},request=dict(end='2026-12-14'),minimum_completed_trades=30)
        root=self.s.directory/'research-maintenance'
        folder=root/'forward/abc'
        folder.mkdir(parents=True)
        def write(path,value):path.write_text(json.dumps(value),encoding='utf8')
        write(root/'status.json',dict(forward=dict(status='ready',plan_id='abc',candidate_by_asset=plan['candidate_by_asset'],
            required_through='2026-12-14',observed_through='2026-12-15')))
        checks=dict.fromkeys('positive_base_net positive_stress_net stress_profit_factor_gt1 majority_calendar_folds_positive at_least_30_completed_trades holding_days_to_weeks average_win_exceeds_loss beats_bond'.split(),True)
        row=dict(code='159516',strategy=self.cfg['strategy'],checks=checks,statistical_pass=True,metrics={'full/True':dict(self.stress,trades_count=30)})
        write(folder/'result.json',dict(plan_id='abc',claim='prospective_time_test',per_asset=[row]))
        digest=hashlib.sha256((folder/'result.json').read_bytes()).hexdigest()
        write(folder/'status.json',dict(status='completed',result_sha256=digest))
        with patch.dict('os.environ',PERSONAL_AGENT_DATA_DIR=str(self.s.directory)),patch('etfmonitor.independent_research.read',return_value=dict(future=plan)):
            self.assertIsNone(live.release(self.s,'159516','2026-12-16')[0])
            review=dict(plan_id='abc',approved_on='2026-12-15',valid_through='2026-12-17',result_sha256=digest,remaining_loss_budget=500,
                        assets={'159516':dict(self.cfg,execution_allowed=True,slippage_verified=True,profile_verified=True)})
            write(folder/'live-review.json',review)
            self.assertIsNotNone(live.release(self.s,'159516','2026-12-16')[0])
            write(folder/'result.json',{})
            self.assertIsNone(live.release(self.s,'159516','2026-12-16')[0])

    def test_approved_open_and_rejections(self):
        with patch.object(live,'release',return_value=((self.cfg,self.stress),'')),patch.object(live,'signal',return_value=(.5,'测试策略')):
            a=self.advice()
            self.assertEqual(a['buy'],1900)
            self.assertEqual(a['risk_cny'],95)
            self.assertIn('较昨收 +1.01%',tail.decision(self.s,self.now)['text'])
            self.assertIn('限价买入1.9成仓，约 1,900 元（1,900 份）',tail.decision(self.s,self.now)['text'])
            for change in [dict(price=1.01),dict(stale=True),dict(timestamp=(self.now-timedelta(minutes=5)).isoformat())]:
                self.s.put_cache('159516',dict(quote={**self.q,**change}))
                self.assertEqual(self.advice()['buy'],0)
            self.s.put_cache('159516',dict(quote=self.q))
            self.s.set_setting(portfolio.KEY,{**self.owner,'cash':100})
            self.assertEqual(self.advice()['buy'],0)
            self.s.set_setting(portfolio.KEY,{**self.owner,'updated':'2026-12-15'})
            self.assertEqual(self.advice()['buy'],0)

    def test_account_weight_and_no_unpriced_position(self):
        pos=dict(code='513120',quantity=10000)
        account={**self.owner,'positions':[pos]}
        self.assertIsNone(live.account_equity(self.s,account,self.now))
        self.s.put_cache('513120',dict(quote={**self.q,'code':'513120'}))
        self.assertEqual(live.account_equity(self.s,account,self.now),20000)

    def test_exit_only_sellable(self):
        pos=portfolio.positions([dict(code='159516',cost=1,quantity=300,available=200,entry_day='2026-12-10')])
        self.s.set_setting(portfolio.KEY,{**self.owner,'positions':pos})
        with patch.object(live,'release',return_value=((self.cfg,self.stress),'')),patch.object(live,'signal',return_value=(0.,'测试策略')):
            self.assertEqual(self.advice()['sell'],200)
            self.assertIn('减仓 66.7%，约 200 元（200 份）',tail.decision(self.s,self.now)['text'])
        with self.assertRaises(ValueError):
            portfolio.positions([{**pos[0],'available':400}])
