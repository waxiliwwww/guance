"""Evidence admission, immutable readback and separate activation boundary."""
import copy
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from etfmonitor.server import make_server
from etfmonitor.service import Monitor
from etfmonitor.storage import Store
from etfmonitor.strategy_pool import StrategyPool, SCHEMA, POLICY, digest
from test_research import Silent

def fixture():
    """Synthetic passing arithmetic, explicitly not an executed backtest."""
    metrics=dict(net_return=.15,cagr=.03,max_drawdown=-.12,win_rate=.55,payoff=1.3,
        profit_factor=1.5,trades_count=40,max_consecutive_losses=4,
        positive_instruments=3,instruments=4,gross_profit=1500,gross_loss=1000)
    stage=dict(sample=dict(start='2021-01-01',end='2025-12-31',
        codes=['159516','518880','518850','513120'],data_sha256='1'*64),
        scenarios=dict(base=copy.deepcopy(metrics),stress=copy.deepcopy(metrics)),
        folds=[dict(year=y,eligible=True,stress_net_return=.02 if y<2024 else -.01) for y in range(2021,2026)],
        evidence={g['id']:dict(source='synthetic-fixture.json#'+g['id'],sha256='2'*64) for g in POLICY['gates']})
    return dict(schema=SCHEMA,title='隔离测试记录（非实际研究）',
        rule=dict(id='synthetic-only',version='test-1',sha256='3'*64,parameters={},parameters_sha256=digest({})),
        producer=dict(name='unittest-fixture',version='1'),protocol_sha256='4'*64,
        stages=dict(A=stage,B=copy.deepcopy(stage)))

class PoolTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(self.tmp.name);self.pool=StrategyPool(self.store)
    def tearDown(self):self.tmp.cleanup()
    def test_immutable_idempotent_restart_and_existing_subscription_untouched(self):
        original=dict(enabled=True,config=dict(version='existing'),cursor='2026-12-10')
        self.store.set_setting('strategy:159516',original)
        record=fixture();first=self.pool.import_record(record)
        self.assertEqual(self.pool.import_record(record),first)
        record['title']='mutated';first['record']['title']='also mutated'
        reopened=StrategyPool(Store(self.tmp.name)).get(first['id'])
        self.assertEqual(reopened['record']['title'],'隔离测试记录（非实际研究）')
        self.assertEqual(reopened['policy'],POLICY)
        self.assertEqual(reopened['policy_sha256'],digest(POLICY))
        self.assertEqual(len(self.pool.list()['records']),1)
        self.assertEqual(self.store.setting('strategy:159516'),original)
        self.assertEqual(self.store.events(),[])
    def test_self_reported_pass_cannot_override_failed_gate(self):
        record=fixture();record['passed']=True
        record['stages']['A']['passed']=True
        record['stages']['A']['scenarios']['stress']['net_return']=-.1
        result=self.pool.import_record(record)
        self.assertEqual(result['stages']['A']['status'],'failed')
        self.assertEqual(result['historical_qualification'],'blocked')
        self.assertIn('压力成本净收益为正未通过',result['blocked_reason'])
        with self.assertRaisesRegex(ValueError,'不能启用'):self.pool.activate(result['id'])
    def test_passing_arithmetic_does_not_register_or_execute_a_rule(self):
        result=self.pool.import_record(fixture())
        self.assertEqual(result['historical_qualification'],'passed')
        self.assertFalse(result['activatable'])
        self.assertEqual(result['provenance_status'],'imported_unverified')
        self.assertEqual(self.pool.capabilities()['executable_adapters'],[])
        with self.assertRaisesRegex(ValueError,'固定执行适配器'):self.pool.activate(result['id'])
        self.assertEqual(self.store.events(),[])
        self.assertIsNone(self.store.setting('strategy:159516'))
    def test_unexamined_B_blocks_even_passing_A(self):
        record=fixture();record['stages']['B']=None
        result=self.pool.import_record(record)
        self.assertEqual(result['stages']['A']['status'],'passed')
        self.assertEqual(result['stages']['B']['status'],'not_evaluated')
        self.assertEqual(result['historical_qualification'],'blocked')
        self.assertIn('B段：未评估',result['blocked_reason'])
    def test_missing_metrics_or_evidence_are_unknown_and_no_signal_is_invented(self):
        record=fixture();del record['stages']['A']['scenarios']['base']['net_return']
        del record['stages']['A']['evidence']['natural_trades']
        result=self.pool.import_record(record)
        self.assertEqual(result['stages']['A']['status'],'unknown')
        self.assertEqual(result['signal_status'],'not_evaluated');self.assertIsNone(result['signals'])
        self.assertIn('缺数据或证据',result['blocked_reason'])
    def test_pf_infinity_requires_positive_profit_zero_loss_and_natural_trades(self):
        record=fixture();stress=record['stages']['A']['scenarios']['stress']
        stress.update(profit_factor=None,profit_factor_infinite=True,gross_loss=0)
        result=self.pool.import_record(record)
        gate=result['stages']['A']['gates'][2]
        self.assertTrue(gate['actual_infinite']);self.assertEqual(gate['status'],'passed')
        del stress['gross_profit']
        self.assertEqual(self.pool.import_record(record)['stages']['A']['gates'][2]['status'],'unknown')
        stress.update(gross_profit=0,gross_loss=0,trades_count=0)
        gate=self.pool.import_record(record)['stages']['A']['gates'][2]
        self.assertFalse(gate['actual_infinite']);self.assertEqual(gate['status'],'unknown')
    def test_pf_uses_raw_sums_instead_of_claimed_factor(self):
        record=fixture();record['stages']['A']['scenarios']['stress'].update(profit_factor=99,gross_profit=10,gross_loss=20)
        gate=self.pool.import_record(record)['stages']['A']['gates'][2]
        self.assertEqual(gate['actual'],.5);self.assertEqual(gate['status'],'failed')
    def test_bad_schema_numbers_and_parameter_hash_reject_without_writing(self):
        for mutation in ('hash','nan','bool','date','count','universe'):
            record=fixture()
            if mutation=='hash':record['rule']['parameters']={'changed':True}
            if mutation=='nan':record['stages']['A']['scenarios']['base']['net_return']=float('nan')
            if mutation=='bool':record['stages']['A']['scenarios']['base']['net_return']=True
            if mutation=='date':record['stages']['A']['sample']['end']='2020-01-01'
            if mutation=='count':record['stages']['A']['scenarios']['stress']['positive_instruments']=5
            if mutation=='universe':record['stages']['A']['scenarios']['stress']['instruments']=10
            with self.assertRaises(ValueError,msg=mutation):self.pool.import_record(record)
        self.assertEqual(self.pool.list()['records'],[])

class PoolAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.monitor=Monitor(Store(self.tmp.name),None,Silent())
        self.server=make_server(self.monitor,0);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base='http://127.0.0.1:'+str(self.server.server_port)
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.monitor.close();self.tmp.cleanup()
    def request(self,path,data=None,token=True):
        headers={}
        if data is not None and token:
            headers={'X-App-Token':self.request('/api/state')['csrf'],'Content-Type':'application/json'}
        with urlopen(Request(self.base+path,data=json.dumps(data).encode() if data is not None else None,headers=headers)) as r:return json.load(r)
    def test_http_same_readback_csrf_and_separate_activation(self):
        self.assertEqual(self.request('/api/research/pool')['records'],[])
        with self.assertRaises(HTTPError) as error:self.request('/api/research/pool/import',dict(record=fixture()),False)
        self.assertEqual(error.exception.code,403)
        saved=self.request('/api/research/pool/import',dict(record=fixture()))
        self.assertEqual(self.request('/api/research/pool?id='+saved['id']),saved)
        with self.assertRaises(HTTPError) as error:self.request('/api/research/pool/activate',dict(record_id=saved['id']))
        self.assertEqual(error.exception.code,400)
        self.assertIn('固定执行适配器',json.load(error.exception)['error'])
        self.assertEqual(self.monitor.store.events(),[])
    def test_real_stdio_mcp_import_and_readback_share_http_store(self):
        import os
        root=Path(__file__).resolve().parents[1]
        commands=[['get_strategy_pool',{}],['import_strategy_pool_record',dict(record=fixture())]]
        result=subprocess.run([sys.executable,'tests/workbench_mcp_driver.py',json.dumps(commands)],
            cwd=root,env={**os.environ,'ETF_BACKEND_PORT':str(self.server.server_port),'PYTHONUTF8':'1'},
            capture_output=True,text=True,encoding='utf-8',timeout=60)
        self.assertEqual(result.returncode,0,result.stderr)
        responses=json.loads(result.stdout);saved=responses[1]
        self.assertEqual(responses[0]['records'],[])
        self.assertEqual(self.request('/api/research/pool?id='+saved['id']),saved)

if __name__=='__main__':unittest.main()
