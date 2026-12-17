import copy
import hashlib
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from etfmonitor import research_snapshot as s


class SnapshotUpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'frozen'; self.root.mkdir()
        self.versions = Path(self.tmp.name) / 'versions'
        self.codes = ['510300', '511010']
        self.now = datetime(2026, 12, 11, 16, 1, tzinfo=s.CN)
        self.rows = [self.bar(d) for d in ['2026-12-08', '2026-12-09', '2026-12-10']]
        self.actions = {c:dict(dividends=[], splits=[], source='old-reviewed') for c in self.codes}
        self.create_source()

    @staticmethod
    def bar(d):
        return dict(date=d, open=10., high=10.5, low=9.5, close=10., volume=1000., price_basis='day')

    def write(self, name, value):
        path = self.root / name; path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(s._json(value))

    def create_source(self, halts=None):
        for c in self.codes:
            self.write('data/' + c + '.json', dict(code=c, series={'raw':self.rows}))
        self.write('actions.json', self.actions)
        for name, raw in [('evidence/original.pdf', b'%PDF\x00\xff\x80\n'), ('runtime/engine.py', b'# engine\r\n'), ('runtime/protocol.json', b'{"fixed":1}\r\n')]:
            path=self.root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
        self.write('manifest.json', dict(version='fixture-v1',cutoff='2026-12-10',closed_through='2026-12-10',bond='511010',actions='actions.json',
            assets={c:dict(type='ETF',name=c,file='data/'+c+'.json',first='2026-12-08',last='2026-12-10',verified_halts=(halts or {}).get(c,[]),
                           exposure={'state':'previously_exposed','through':'2026-12-10','custom':['retain',1]}) for c in self.codes},
            profiles={'representative':['510300']},legacy_exposures=[dict(code='old-excluded',through='2026-12-10')],
            files={str(p.relative_to(self.root)).replace('\\','/'):s._hash(p.read_bytes()) for p in self.root.rglob('*') if p.is_file() and p.name!='manifest.json'}))

    def provider(self, code, **kwargs):
        self.assertEqual(kwargs,dict(adjust='none',count=640))
        return copy.deepcopy(self.rows+[self.bar('2026-12-11')])

    def action_provider(self, code, **kwargs):
        return dict(complete=True,source='https://public.example/'+code,content='original action source '+code,
                    dividends=copy.deepcopy(self.actions[code]['dividends']),splits=copy.deepcopy(self.actions[code]['splits']))

    def update(self, **kwargs):
        return s.update_snapshot(self.root,self.versions,now=kwargs.pop('now',self.now),provider=kwargs.pop('provider',self.provider),
                                 action_provider=kwargs.pop('action_provider',self.action_provider),**kwargs)

    def test_version_path_stays_bounded(self):
        path=self.root/'manifest.json'
        m=json.loads(path.read_text('utf8'))
        m['version']+='.update-2026-12-10-12345678'*6
        self.write('manifest.json',m)
        self.assertEqual(Path(self.update()['snapshot_path']).name.count('.update-'),1)

    def source_bytes(self):
        return {str(p.relative_to(self.root)).replace('\\','/'):p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

    def assert_not_published(self, result):
        self.assertIsNone(result['snapshot_path'])
        self.assertEqual(list(self.versions.glob('*/manifest.json')),[])
        self.assertTrue(Path(result['evidence_path']).exists())

    def test_append_new_version_preserves_binary_runtime_and_exposure(self):
        before=self.source_bytes();result=self.update();self.assertEqual(result['status'],'updated')
        dest=Path(result['snapshot_path']);m=json.loads((dest/'manifest.json').read_text(encoding='utf8'))
        self.assertEqual(before,self.source_bytes());self.assertEqual(m['cutoff'],'2026-12-11')
        old=json.loads(before['manifest.json'])
        self.assertEqual(m['legacy_exposures'],old['legacy_exposures'])
        for c in self.codes:
            self.assertEqual(m['assets'][c]['exposure'],old['assets'][c]['exposure'])
            rows=json.loads((dest/m['assets'][c]['file']).read_text())['series']['raw']
            self.assertEqual(rows[:3],self.rows);self.assertEqual(rows[-1]['date'],'2026-12-11')
        for f in ['actions.json','evidence/original.pdf','runtime/engine.py','runtime/protocol.json']:
            self.assertEqual((dest/f).read_bytes(),before[f])
        for f,h in m['files'].items():self.assertEqual(s._hash((dest/f).read_bytes()),h)
        self.assertIn('evidence/original.pdf',m['files'])

    def test_intraday_bar_never_enters_snapshot_or_staged_quote_rows(self):
        result=self.update(now=datetime(2026,12,11,14,30,tzinfo=s.CN));self.assertEqual(result['status'],'no_completed_bars');self.assert_not_published(result)
        evidence=json.loads(Path(result['evidence_path']).with_name('sources.json').read_text(encoding='utf8'))
        for c in self.codes:self.assertTrue(all(r['date']!='2026-12-11' for r in evidence[c]['quotes']['rows']))

    def test_network_failure_is_failure_and_old_snapshot_stays_intact(self):
        before=self.source_bytes()
        def broken(*a,**k):raise OSError('source offline')
        r=self.update(provider=broken);self.assertEqual(r['status'],'source_unavailable');self.assert_not_published(r);self.assertEqual(before,self.source_bytes())

    def test_duplicates_rejected(self):
        def duplicate(c,**k):return self.provider(c,**k)+[self.bar('2026-12-11')]
        r=self.update(provider=duplicate);self.assertEqual(r['status'],'invalid_data');self.assert_not_published(r)

    def test_history_revision_is_not_silently_replaced(self):
        def revision(c,**k):
            rows=self.provider(c,**k);rows[1]['close']=10.2;return rows
        r=self.update(provider=revision);self.assertEqual(r['status'],'history_revision');self.assert_not_published(r)

    def test_late_backfill_inside_old_history_requires_review(self):
        old_rows=self.rows;self.rows=[old_rows[0],old_rows[-1]];self.create_source();self.rows=old_rows
        r=self.update();self.assertEqual(r['status'],'history_revision');self.assert_not_published(r)

    def test_new_action_requires_review_even_if_source_calls_it_verified(self):
        def event(c,**k):
            a=self.action_provider(c,**k);a['splits']=[dict(date='2026-12-11',ratio=.3581,verified=True)];return a
        r=self.update(action_provider=event);self.assertEqual(r['status'],'needs_action_review');self.assert_not_published(r)
        text=Path(r['evidence_path']).with_name('sources.json').read_text(encoding='utf8');self.assertIn('original action source',text);self.assertIn('.3581',text)

    def test_exact_old_actions_are_not_replaced_by_rounded_source(self):
        self.actions['510300']['splits']=[dict(date='2024-08-09',ratio=.3580626,rounding='ceil',precision='official8digits')];self.create_source()
        before=(self.root/'actions.json').read_bytes()
        def rounded(c,**k):
            a=self.action_provider(c,**k)
            if c=='510300':a['splits']=[dict(date='2024-08-09',ratio=.3581,ratio_text='1:0.3581')]
            return a
        r=self.update(action_provider=rounded);self.assertEqual(r['status'],'updated');self.assertEqual((Path(r['snapshot_path'])/'actions.json').read_bytes(),before)

    def test_action_source_failure_is_not_no_new_event(self):
        def broken(*a,**k):raise OSError('action source offline')
        r=self.update(action_provider=broken);self.assertEqual(r['status'],'needs_action_review');self.assert_not_published(r)

    def test_new_cash_dividend_not_automatically_imported(self):
        def dividend(c,**k):
            a=self.action_provider(c,**k);a['dividends']=[dict(record='2026-12-10',ex='2026-12-11',pay='2026-12-14',cash_per_share=.1)];return a
        r=self.update(action_provider=dividend);self.assertEqual(r['status'],'needs_action_review');self.assert_not_published(r)

    def test_nonfinite_known_action_source_cannot_bypass_review(self):
        self.actions['510300']['splits']=[dict(date='2024-08-09',ratio=.3580626,rounding='ceil')];self.create_source()
        def broken(c,**k):
            a=self.action_provider(c,**k)
            if c=='510300':a['splits'][0]['ratio']=float('nan')
            return a
        r=self.update(action_provider=broken);self.assertEqual(r['status'],'needs_action_review');self.assert_not_published(r)

    def test_incomplete_action_source_is_not_accepted(self):
        def incomplete(c,**k):return dict(source='source',content='unknown',complete=False,dividends=[],splits=[])
        r=self.update(action_provider=incomplete);self.assertEqual(r['status'],'needs_action_review');self.assert_not_published(r)

    def test_partial_asset_update_can_only_stage(self):
        r=self.update(codes=['510300']);self.assertEqual(r['status'],'staged');self.assertFalse(r['full_asset_update']);self.assert_not_published(r)

    def test_full_update_requires_every_asset_new_session(self):
        def lagging(c,**k):return copy.deepcopy(self.rows) if c=='511010' else self.provider(c,**k)
        r=self.update(provider=lagging);self.assertEqual(r['status'],'incomplete_coverage');self.assert_not_published(r)

    def test_verified_halt_preserves_actual_asset_calendar(self):
        self.create_source(halts={'510300':['2026-12-11']})
        def halted(c,**k):return copy.deepcopy(self.rows) if c=='510300' else self.provider(c,**k)
        r=self.update(provider=halted);self.assertEqual(r['status'],'updated');dest=Path(r['snapshot_path'])
        m=json.loads((dest/'manifest.json').read_text());rows=json.loads((dest/'data/510300.json').read_text())['series']['raw']
        self.assertEqual(len(rows),3);self.assertEqual(m['cutoff'],'2026-12-11');self.assertEqual(m['assets']['510300']['last'],'2026-12-10')

    def test_dry_run_does_not_write(self):
        before=self.source_bytes();r=self.update(dry_run=True);self.assertEqual(r['status'],'ready');self.assertFalse(self.versions.exists());self.assertEqual(before,self.source_bytes());self.assertIn('evidence',r)

    def test_hash_mutation_rejected_before_any_output(self):
        (self.root/'runtime/engine.py').write_bytes(b'changed')
        with self.assertRaises(ValueError):self.update()
        self.assertFalse(self.versions.exists())

    def test_never_copies_unlisted_pycache(self):
        p=self.root/'runtime/__pycache__/generated.pyc';p.parent.mkdir();p.write_bytes(b'cache')
        r=self.update();self.assertEqual(r['status'],'updated');self.assertFalse(any(Path(r['snapshot_path']).rglob('*.pyc')))

    def test_adjusted_and_future_rows_rejected(self):
        def adjusted(c,**k):
            rows=self.provider(c,**k);rows[-1]['price_basis']='hfqday';return rows
        self.assertEqual(self.update(provider=adjusted)['status'],'invalid_data')
        def future(c,**k):return self.provider(c,**k)+[self.bar('2026-12-14')]
        self.assertEqual(self.update(provider=future)['status'],'invalid_data')

    def test_unexplained_price_discontinuity_does_not_guess_split(self):
        def jump(c,**k):
            rows=self.provider(c,**k);rows[-1].update(open=5.,close=5.,high=5.,low=5.);return rows
        r=self.update(provider=jump);self.assertEqual(r['status'],'needs_action_review');self.assert_not_published(r)

    def test_action_parser_requires_recognizable_tables(self):
        self.assertFalse(s.parse_action_page('510300','510300 权益登记日 除息日 暂无分红 暂无拆分','public')['complete'])
        page='510300<table><tr><td>权益登记日 除息日 暂无分红信息!</td></tr></table><table><tr><td>暂无拆分信息!</td></tr></table>'
        self.assertTrue(s.parse_action_page('510300',page,'public')['complete'])

    def test_new_version_cannot_be_nested_inside_old_snapshot(self):
        with self.assertRaises(ValueError):s.update_snapshot(self.root,self.root/'versions',now=self.now,provider=self.provider,action_provider=self.action_provider)


if __name__=='__main__':unittest.main()
