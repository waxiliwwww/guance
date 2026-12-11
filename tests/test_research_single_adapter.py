"""Executable single-rule coverage and frozen-ledger order equivalence."""
import copy
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date,timedelta
from pathlib import Path
from unittest.mock import patch
from etfmonitor import research_single_adapter as a
from etfmonitor import strategy as live_strategy


def raw_bars(count=660,begin=date(2020,1,1)):
    rows=[];day=begin
    for i in range(count):
        while day.weekday()>4:day+=timedelta(days=1)
        close=1+i*.0006+math.sin(i*.22)*.09+math.sin(i*.037)*.18
        rows.append(dict(date=day.isoformat(),open=close+.002,close=close,
            high=close+.017,low=close-.017,volume=100000.,price_basis='day'))
        day+=timedelta(days=1)
    return rows


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False),encoding='utf-8')


def snapshot(root,stock,master,actions=None,halts=()):
    actions=actions or {c:dict(splits=[],dividends=[]) for c in ('512690','511010')}
    files=a.install_runtime(root)
    for name,value in [('data/512690.json',dict(code='512690',series=dict(raw=stock))),
                       ('data/511010.json',dict(code='511010',series=dict(raw=master))),('actions.json',actions)]:
        write(root/name,value);files[name]=a.hashlib.sha256((root/name).read_bytes()).hexdigest()
    manifest=dict(files=files,cutoff=master[-1]['date'],bond='511010',actions='actions.json',
        assets={c:dict(file='data/'+c+'.json',type='ETF',verified_halts=list(halts) if c=='512690' else []) for c in ('512690','511010')})
    write(root/'manifest.json',manifest)
    plan=dict(id='isolated-single-cell',snapshot_sha256=a.digest(manifest),capital_per_pair=100000.)
    cell=dict(strategy='rsi14_rebound',code='512690',stress=False,
              window=dict(id='full',start=master[0]['date'],end=master[-1]['date']))
    return manifest,plan,cell


class SingleAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.raw=raw_bars();self.manifest,self.plan,self.cell=snapshot(self.root,self.raw,self.raw)
    def tearDown(self):self.tmp.cleanup()

    def test_all_24_rules_execute_without_mutating_app_imports(self):
        before_path=list(sys.path);before_analyze=live_strategy.analyze
        before_modules={n:sys.modules.get(n) for n in ('backtest','rules','extensions')}
        self.assertEqual(len(a.SINGLE_RULES),24)
        for strategy in a.SINGLE_RULES:
            with self.subTest(strategy=strategy):
                payload=a.compute(self.root,self.plan,dict(self.cell,strategy=strategy));r=payload['result']
                self.assertEqual(payload['plan_id'],self.plan['id'])
                self.assertEqual(len(r['equity']),len(self.raw))
                self.assertEqual(r['cash_prefix_days'],200)
                self.assertEqual(r['calculation_status'],'computed')
                self.assertTrue(math.isfinite(r['net_return']))
                self.assertTrue(all(t['asset']=='stock' and not t['forced'] for t in r['trades']))
                self.assertEqual(r['trades_count'],len(r['trades']))
                self.assertEqual(r['gross_profits'],r['gross_profit'])
        self.assertEqual(sys.path,before_path);self.assertIs(live_strategy.analyze,before_analyze)
        self.assertEqual({n:sys.modules.get(n) for n in before_modules},before_modules)

    def test_annual_capital_and_cost_are_passed_to_original_ledger(self):
        plan=dict(self.plan,capital_per_pair=16000.)
        cell=dict(self.cell,strategy='buy_hold',stress=True,
                  window=dict(id='2021',start='2021-01-01',end='2021-12-31'))
        result=a.compute(self.root,plan,cell)['result']
        self.assertGreater(result['fees'],0);self.assertGreater(result['slippage_cost'],0)
        self.assertTrue(all('2021-01-01'<=o['date']<='2021-12-31' for o in result['order_log']))
        self.assertEqual(result['trades'],[])
        self.assertEqual(len(result['terminal_valuations']),1)
        self.assertEqual(result['terminal_open_episodes'],1)
        self.assertEqual(result['terminal_provision'],result['closing_cost_provision'])
        self.assertAlmostEqual(result['net_profit'],result['net_return']*16000.)
        large=a.compute(self.root,self.plan,dict(cell,stress=False))['result']
        self.assertGreater(large['order_log'][0]['raw_equivalent_units'],result['order_log'][0]['raw_equivalent_units'])

    def test_missing_data_or_actions_stops_and_verified_halt_keeps_calendar(self):
        stock=[r for i,r in enumerate(self.raw) if i!=400]
        m,p,c=snapshot(self.root,stock,self.raw)
        with self.assertRaisesRegex(ValueError,'未核实的缺失日线'):a.compute(self.root,p,c)
        m,p,c=snapshot(self.root,stock,self.raw,halts=[self.raw[400]['date']])
        r=a.compute(self.root,p,c)['result']
        self.assertEqual(len(r['equity']),len(self.raw))
        self.assertTrue(r['equity'][400]['verified_halt'])
        self.assertEqual(r['equity'][400]['value'],r['equity'][399]['value'])
        m,p,c=snapshot(self.root,self.raw,self.raw,actions={'511010':dict(splits=[],dividends=[])})
        with self.assertRaisesRegex(ValueError,'缺少公司行动'):a.compute(self.root,p,c)

    def test_pre_listing_cash_and_short_computable_window_are_distinguished(self):
        m,p,c=snapshot(self.root,self.raw[-150:],self.raw)
        r=a.compute(self.root,p,c)['result']
        self.assertEqual(r['cash_prefix_days'],len(self.raw));self.assertEqual(r['calculation_status'],'cash_only_warmup')
        self.assertEqual(r['net_return'],0);self.assertEqual(r['order_log'],[])
        m,p,c=snapshot(self.root,self.raw,self.raw)
        c['window']['start']=self.raw[-20]['date']
        with self.assertRaisesRegex(ValueError,'30根'):a.compute(self.root,p,c)

    def test_same_effective_window_split_and_dividend_reject_before_calculation(self):
        action=dict(splits=[dict(date=self.raw[249]['date'],ratio=2)],
            dividends=[dict(ex=self.raw[250]['date'],pay=self.raw[253]['date'],cash_per_share=.1)])
        with self.assertRaisesRegex(ValueError,'同生效区间拆并与现金分红'):
            a.validate_actions(self.raw,action,'512690')
        actions={c:dict(splits=[],dividends=[]) for c in ('512690','511010')};actions['512690']=action
        _,plan,cell=snapshot(self.root,self.raw,self.raw,actions)
        with self.assertRaisesRegex(ValueError,'同生效区间拆并与现金分红'):
            a.compute(self.root,plan,cell)
        # Adjacent but different effective windows remain supported.
        action['dividends'][0]['ex']=self.raw[251]['date']
        a.validate_actions(self.raw,action,'512690')

    def test_changed_runtime_protocol_data_and_dependency_fail_closed(self):
        original=self.root/'runtime/single/rules.py';original.write_bytes(original.read_bytes()+b'\n')
        with self.assertRaisesRegex(ValueError,'快照文件变化'):a.compute(self.root,self.plan,self.cell)
        self.manifest,self.plan,self.cell=snapshot(Path(self.tmp.name)/'other',self.raw,self.raw)
        other=Path(self.tmp.name)/'other'
        data=other/'data/512690.json';data.write_bytes(data.read_bytes()+b' ')
        with self.assertRaisesRegex(ValueError,'快照文件变化'):a.compute(other,self.plan,self.cell)
        import numpy
        with patch.object(numpy,'__version__','unfrozen'):
            with self.assertRaisesRegex(ValueError,'依赖版本'):a.compute(other,self.plan,self.cell)
        bad=copy.deepcopy(self.manifest);bad['files']['runtime/single/rules.py']='0'*64
        with self.assertRaisesRegex(ValueError,'未注册'):a.validate_runtime(other,bad)

    @unittest.skipUnless(os.environ.get('GUANCE_FROZEN_SINGLE_SOURCE'),'set GUANCE_FROZEN_SINGLE_SOURCE for real frozen ledger equivalence')
    def test_real_new_entry_equals_original_ledger_order_for_order(self):
        source=Path(os.environ['GUANCE_FROZEN_SINGLE_SOURCE']).resolve()
        for name,expected in a.RUNTIME_HASHES.items():
            self.assertEqual(a.hashlib.sha256((source/name).read_bytes()).hexdigest(),expected,name)
        allocation=Path(os.environ.get('GUANCE_ALLOCATION_SOURCE',str(source.parent/'allocation_pool')))
        reference=Path(os.environ.get('GUANCE_REFERENCE_SNAPSHOT',str(source.parent/'workflow_delivery/snapshot')))
        verified_halts=json.loads((reference/'manifest.json').read_text())['assets']['512690']['verified_halts']
        stock=json.loads((source/'data/512690.json').read_text())['series']['raw']
        master=json.loads((allocation/'data/511010.json').read_text())['series']['raw']
        actions=json.loads((source/'corporate-actions.json').read_text());actions['511010']=json.loads((allocation/'bond-actions.json').read_text())
        _,plan,cell=snapshot(Path(self.tmp.name)/'real',stock,master,actions,halts=verified_halts)
        cell['window']['start']='2021-01-01'
        actual=a.compute(Path(self.tmp.name)/'real',plan,cell)['result']
        script="""import json,sys
sys.path.insert(0,sys.argv[1])
import extensions
bt=extensions.bt;bt._CODE='512690'
r=bt.simulate(bt.load('512690'),'rsi14_rebound','2021-01-01','2026-12-10',capital=100000.,stress=False)
print(json.dumps(r,allow_nan=False))
"""
        output=subprocess.check_output([sys.executable,'-X','utf8','-B','-c',script,str(source)],cwd=source,text=True,encoding='utf-8')
        original=json.loads(output)
        self.assertEqual(actual['order_log'],original['order_log'])
        self.assertEqual([{k:v for k,v in t.items() if k!='asset'} for t in actual['trades']],
                         [t for t in original['trades'] if not t['forced']])
        observed={row['date'] for row in original['equity']}
        self.assertEqual([row for row in actual['equity'] if row['date'] in observed],original['equity'])
        self.assertEqual([row['date'] for row in actual['equity']],
                         [row['date'] for row in master if '2021-01-01'<=row['date']<='2026-12-10'])
        for key in ('net_return','max_drawdown','fees','slippage_cost','trades_count','gross_profit','gross_loss','closing_cost_provision'):
            self.assertEqual(actual[key],original[key],key)
        self.assertGreater(len(actual['order_log']),0)


if __name__=='__main__':unittest.main()
