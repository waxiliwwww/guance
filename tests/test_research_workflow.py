import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from etfmonitor import research_workflow as w

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.m=dict(cutoff='2026-12-10',bond='511010',files={},profiles={'holdings':['513120','518850','515880','159516']},
                    assets={c:dict(type='ETF',exposure={'state':'used','through':'2026-12-10'}) for c in ['513120','518850','515880','159516','511010']})
        self.q=dict(mode='applicability',profile='holdings',strategies=list(w.RULES),start='2024-01-01',end='2026-12-10',capital_per_pair=100000)

    def plan(self, q=None):
        with patch.object(w,'snapshot',return_value=self.m):return w.make_plan('.',q or self.q)

    def test_matrix_includes_every_asset_cost_year_and_control(self):
        p=self.plan();self.assertEqual(len(p['cells']),160)
        self.assertEqual({c['code'] for c in p['cells']},set(self.m['profiles']['holdings']))
        self.assertEqual({c['strategy'] for c in p['cells']},set(w.RULES+w.CONTROLS))
        self.assertFalse(p['supports_execution']);self.assertTrue(p['supports_confirmation'])

    def test_same_input_same_id_but_capital_and_source_change_identity(self):
        p=self.plan();self.assertEqual(p,self.plan())
        q=dict(self.q,capital_per_pair=16000);self.assertNotEqual(p['id'],self.plan(q)['id'])
        with patch.object(w,'sha',return_value='f'*64):self.assertNotEqual(p['id'],self.plan()['id'])

    def test_confirmation_cannot_relabel_old_holdout(self):
        with self.assertRaisesRegex(ValueError,'新样本确认'):self.plan(dict(self.q,mode='confirmation'))

    def test_unknown_params_and_rules_are_rejected(self):
        with self.assertRaises(ValueError):self.plan(dict(self.q,commission=0))
        with self.assertRaises(ValueError):self.plan(dict(self.q,strategies=['unregistered']))

    def test_equity_and_unknown_exposure_not_silently_accepted(self):
        self.m['assets']['513120']['type']='stock'
        with self.assertRaisesRegex(ValueError,'个股'):self.plan()
        self.m['assets']['513120']['type']='ETF';self.m['assets']['513120']['exposure']={}
        with self.assertRaisesRegex(ValueError,'样本使用状态'):self.plan()

    def test_future_cutoff_invalid_capital_and_duplicate_assets_rejected(self):
        with self.assertRaisesRegex(ValueError,'YYYY-MM-DD'):self.plan(dict(self.q,start='20240101'))
        with self.assertRaises(ValueError):self.plan(dict(self.q,end='2026-12-11'))
        for x in (float('nan'),float('inf'),-1,True):
            with self.assertRaises(ValueError):self.plan(dict(self.q,capital_per_pair=x))
        self.m['profiles']['holdings'].append('513120')
        with self.assertRaises(ValueError):self.plan()

    def test_missing_denominator_does_not_pass(self):
        b={'net_return':.1};s=dict(b,profit_factor_infinite=False,profit_factor=2,positive_instruments=3,instruments=6,trades_count=40)
        checks=w.gates(b,s,[dict(net_return=.1),dict(net_return=-.1)])
        self.assertFalse(checks['majority_pairs_positive']);self.assertFalse(checks['majority_calendar_folds_positive'])

    def test_changed_plan_rejected_before_ledger_or_computation(self):
        p=self.plan();p['capital_per_pair']=1
        with tempfile.TemporaryDirectory() as tmp,patch.object(w,'snapshot',return_value=self.m):
            with self.assertRaisesRegex(ValueError,'配置变化'):w.run('.',p,tmp)
            self.assertFalse((Path(tmp)/'sample_usage.sqlite').exists())

    def test_corrupt_cache_cannot_be_silently_reused_and_exposure_survives_failure(self):
        p=self.plan();cell=p['cells'][0]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'snapshot';root.mkdir();w.write(root/'manifest.json',self.m)
            store=Path(tmp)/'store';job=store/'jobs'/p['id']
            w.write(job/'cells'/(w.digest(cell)+'.json'),dict(payload={'cell':cell,'result':{}},sha256='0'*64))
            with patch.object(w,'snapshot',return_value=self.m),patch.object(w,'quality',return_value={'status':'passed'}),patch.object(w.protocol,'reserve'):
                with self.assertRaisesRegex(ValueError,'缓存内容不一致'):w.run(root,p,store)
            lock=w.protocol.JobLock(job/'.run.lock');lock.acquire();lock.release()
            self.assertEqual(w.read(job/'status.json')['status'],'failed')

    def test_snapshot_path_cannot_escape_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):w.child(Path(tmp),'../outside')

    def test_valid_old_capital_cache_cannot_be_copied_into_new_job(self):
        old=self.plan();new=self.plan(dict(self.q,capital_per_pair=16000));cell=new['cells'][0]
        payload=dict(plan_id=old['id'],cell=cell,result={'net_profit':999})
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'snapshot';root.mkdir();w.write(root/'manifest.json',self.m)
            store=Path(tmp)/'store';job=store/'jobs'/new['id']
            w.write(job/'cells'/(w.digest(cell)+'.json'),dict(payload=payload,sha256=w.digest(payload)))
            with patch.object(w,'snapshot',return_value=self.m),patch.object(w,'quality',return_value={'status':'passed'}),patch.object(w.protocol,'reserve'):
                with self.assertRaisesRegex(ValueError,'缓存内容不一致'):w.run(root,new,store)

    def test_worker_rejects_data_changed_after_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);p=root/'data.json';w.write(p,{'close':1})
            manifest={'files':{'data.json':w.sha(p)}}
            self.assertEqual(w.frozen_json(root,manifest,'data.json'),{'close':1})
            w.write(p,{'close':2})
            with self.assertRaisesRegex(ValueError,'执行期间快照文件变化'):w.frozen_json(root,manifest,'data.json')

    def test_atomic_publish_retries_only_transient_replace(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination=Path(tmp)/'status.json';real=Path.replace;calls=[]
            def flaky(path,target):
                calls.append(str(path))
                if len(calls)<3:raise PermissionError('sharing violation')
                return real(path,target)
            with patch.object(Path,'replace',flaky):w.write(destination,{'completed':12})
            self.assertEqual(w.read(destination),{'completed':12});self.assertEqual(len(calls),3)

if __name__=='__main__':unittest.main()
