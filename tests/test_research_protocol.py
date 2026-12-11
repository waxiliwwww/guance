import copy
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from etfmonitor import research_protocol as p

class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.ledger=self.root/'global.sqlite'
        self.manifest={'assets':{c:{'exposure':{'state':'quality_only'}} for c in ['510300','511010']}}
        self.plan=dict(id='a'*64,selection_id='s'*64,exposure_assets=['510300','511010'],request=dict(mode='confirmation',start='2027-01-01',end='2027-12-31'))

    def test_atomic_competing_confirmations_only_one_claims_all_assets(self):
        def attempt(letter):
            plan=copy.deepcopy(self.plan);plan['id']=letter*64;plan['selection_id']=letter*64
            try:p.reserve(plan,self.manifest,self.ledger);return True
            except ValueError:return False
        with ThreadPoolExecutor(max_workers=2) as pool:out=list(pool.map(attempt,['a','b']))
        self.assertEqual(sum(out),1)
        db=p.connection(self.ledger);self.assertEqual(db.execute('SELECT count(*) FROM exposure').fetchone()[0],2);db.close()

    def test_existing_legacy_or_bond_exposure_blocks_before_strategy(self):
        self.manifest['assets']['511010']['exposure']={'through':'2027-06-30','start':'2013-01-01'}
        with self.assertRaisesRegex(ValueError,'已有策略暴露'):p.reserve(self.plan,self.manifest,self.ledger)
        db=p.connection(self.ledger);self.assertEqual(db.execute('SELECT count(*) FROM confirmation').fetchone()[0],0)
        self.assertEqual(db.execute('SELECT count(*) FROM exposure').fetchone()[0],1);db.close()

    def test_interruption_retains_use_same_attempt_resumes_new_one_cannot(self):
        p.reserve(self.plan,self.manifest,self.ledger);p.started(self.plan,self.ledger);p.finish(self.plan,'interrupted',self.ledger)
        p.reserve(self.plan,self.manifest,self.ledger)
        replacement=copy.deepcopy(self.plan);replacement['id']='b'*64
        with self.assertRaisesRegex(ValueError,'绑定一次确认'):p.reserve(replacement,self.manifest,self.ledger)

    def test_failed_final_confirmation_cannot_turn_back_to_unseen_or_interrupted(self):
        p.reserve(self.plan,self.manifest,self.ledger);p.started(self.plan,self.ledger);p.finish(self.plan,'confirmed_fail',self.ledger);p.finish(self.plan,'interrupted',self.ledger)
        db=p.connection(self.ledger);self.assertEqual(db.execute('SELECT status FROM confirmation').fetchone()[0],'confirmed_fail');db.close()
        replacement=copy.deepcopy(self.plan);replacement['id']='c'*64;replacement['selection_id']='other'
        with self.assertRaisesRegex(ValueError,'已有策略暴露'):p.reserve(replacement,self.manifest,self.ledger)

    def test_exploration_cannot_peek_reserved_confirmation(self):
        p.reserve(self.plan,self.manifest,self.ledger)
        plan=copy.deepcopy(self.plan);plan['id']='x'*64;plan['request']['mode']='research'
        with self.assertRaisesRegex(ValueError,'正在|正被'):p.reserve(plan,self.manifest,self.ledger)

    def test_new_output_store_does_not_change_global_ledger(self):
        plan=copy.deepcopy(self.plan);plan['request']['mode']='research'
        p.reserve(plan,self.manifest,self.ledger)
        confirm=copy.deepcopy(self.plan);confirm['id']='b'*64
        # There is no output/store argument in exposure identity or reservation.
        with self.assertRaisesRegex(ValueError,'已有策略暴露'):p.reserve(confirm,self.manifest,self.ledger)

    def test_program_seals_only_eligible_candidate_with_fixed_tiebreak(self):
        plan,report,path=self.research_fixture()
        seal=p.seal(plan,report,path,self.root);self.assertEqual(seal['candidate'],'a');self.assertEqual(seal['eligible'],['a','z'])
        self.assertEqual(p.selected(self.root,seal['id']),seal)
        p.save(path,{'reports':[]})
        with self.assertRaisesRegex(ValueError,'探索结果'):p.selected(self.root,seal['id'])

    def test_no_candidate_does_not_start_confirmation(self):
        plan,report,path=self.research_fixture(False);seal=p.seal(plan,report,path,self.root)
        self.assertEqual(seal['state'],'no_candidate')
        with self.assertRaisesRegex(ValueError,'没有合格'):p.selected(self.root,seal['id'])

    def research_fixture(self,positive=True):
        plan=dict(request={'mode':'research','end':'2026-12-10'},codes=['510300'],strategies=['z','a','failed'],benchmark_ids=['control'],windows=[{'id':'full'},{'id':'2026'}],capital_per_pair=100000,execution_identity={'version':1})
        plan['id']=p.digest(plan)
        def row(name,passed,control=False):
            metric=dict(net_return=.1 if passed else -.1,cagr=.1,max_drawdown=-.1,profit_factor_infinite=False,profit_factor=2,positive_instruments=1,instruments=1,trades_count=40)
            return dict(strategy=name,is_control=control,historical_gates_passed=True,checks={'self_report':True},metrics={k:dict(metric) for k in ['full/False','full/True','2026/True']})
        report={'plan_id':plan['id'],'reports':[row('z',positive),row('a',positive),row('control',True,True),row('failed',False)]}
        path=self.root/'jobs'/plan['id']/'result.json';p.save(path,report);p.save(path.with_name('plan.json'),plan)
        return plan,report,path

    def test_rehashing_an_alternative_candidate_does_not_forge_selection(self):
        plan,report,path=self.research_fixture();seal=p.seal(plan,report,path,self.root)
        seal['candidate']='z';seal.pop('id');seal['id']=p.digest(seal);p.save(self.root/'selections'/(seal['id']+'.json'),seal)
        with self.assertRaisesRegex(ValueError,'唯一候选'):p.selected(self.root,seal['id'])

    def test_compact_dates_cannot_bypass_exposure_interval_comparison(self):
        self.manifest['assets']['510300']['exposure']={'start':'2013-01-01','through':'2027-12-31'}
        self.plan['request']['start']='20270101'
        with self.assertRaisesRegex(ValueError,'YYYY-MM-DD'):p.reserve(self.plan,self.manifest,self.ledger)

    def test_nested_training_cannot_peek_other_live_confirmation(self):
        self.plan['request']['end']='2029-12-31';p.reserve(self.plan,self.manifest,self.ledger)
        research=copy.deepcopy(self.plan);research['id']='r'*64;research['request']={'mode':'research','start':'2030-01-01','end':'2030-12-31'}
        research['training_outcome_reads']=[{'assets':['510300'],'start':'2027-01-01','end':'2029-12-31'}]
        with self.assertRaisesRegex(ValueError,'嵌套训练'):p.reserve(research,self.manifest,self.ledger)

    def test_nested_training_exposure_is_retained(self):
        research=copy.deepcopy(self.plan);research['request']['mode']='research'
        research['training_outcome_reads']=[{'assets':['510300'],'start':'2024-01-01','end':'2026-12-31'}]
        p.reserve(research,self.manifest,self.ledger)
        db=p.connection(self.ledger);row=db.execute("SELECT asset,start,end FROM exposure WHERE kind='nested_training_outcomes'").fetchone();db.close()
        self.assertEqual(row,('510300','2024-01-01','2026-12-31'))

    def test_job_lock_excludes_second_runner_and_releases(self):
        a=p.JobLock(self.root/'job.lock');b=p.JobLock(self.root/'job.lock');a.acquire()
        try:
            with self.assertRaisesRegex(ValueError,'已有运行者'):b.acquire()
        finally:a.release()
        b.acquire();b.release()

if __name__=='__main__':unittest.main()
