"""Read only a frozen stage_A artifact, import it into a temporary HTTP store.

This acceptance bridge never opens stage B, never executes a research program,
and never changes the input directory. It is not an execution adapter.
"""
import argparse
import hashlib
import json
import sys
import tempfile
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from etfmonitor.server import make_server
from etfmonitor.service import Monitor
from etfmonitor.storage import Store
from etfmonitor.strategy_pool import SCHEMA, digest
from test_research import Silent

def file_hash(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def convert(directory, strategy):
    # Fixed filenames are intentional: no stage selector or discovery can open B.
    stage_path=directory/'stage_A.json';stage=json.loads(stage_path.read_text(encoding='utf-8'))
    protocol_path=directory/'protocol.json';protocol=json.loads(protocol_path.read_text(encoding='utf-8'))
    assert stage['stage']=='A'
    assert file_hash(protocol_path)==(directory/'protocol.sha256').read_text(encoding='utf-8').strip()
    frozen=json.loads((directory/'input-freeze.json').read_text(encoding='utf-8'))
    source_hashes=json.loads((directory/'code-freeze.json').read_text(encoding='utf-8'))
    for name,expected in source_hashes.items():
        assert name.endswith('.py') and Path(name).name==name
        assert file_hash(directory/name)==expected,name
    input_hashes={name:frozen[name] for name in ['corporate-actions.json']+['data/'+c+'.json' for c in stage['codes']]}
    for name,expected in input_hashes.items():assert file_hash(directory/name)==expected,name
    indices={m['stress']:i for i,m in enumerate(stage['results']) if m['strategy']==strategy}
    assert set(indices)=={False,True}
    scenarios={name:stage['results'][indices[stress]] for name,stress in [('base',False),('stress',True)]}
    original=stage['qualification'][strategy]
    references=dict(base_return='/results/'+str(indices[False]),stress_return='/results/'+str(indices[True]),
        stress_profit_factor='/results/'+str(indices[True]),positive_instruments='/results/'+str(indices[True]),
        positive_folds='/qualification/'+strategy+'/folds',natural_trades='/results/'+str(indices[True]))
    record=dict(schema=SCHEMA,title=strategy+' / 真实A段记录（B未评估）',
        rule=dict(id=strategy,version=protocol['version'],sha256=digest(source_hashes),source_hashes=source_hashes,
            parameters=dict(definition=protocol['strategies'][strategy],execution=protocol['execution'],commission_each_side=protocol['commission_each_side'])),
        producer=dict(name='expanded-pool-frozen-stage-A',version=protocol['version']),
        protocol_sha256=file_hash(protocol_path),producer_reported_checks=original['checks'],
        stages=dict(A=dict(sample=dict(start=stage['start'],end=stage['end'],codes=stage['codes'],
            data_sha256=digest(input_hashes),input_hashes=input_hashes),scenarios=scenarios,
            folds=[dict(year=f['year'],eligible=True,stress_net_return=f['net_return']) for f in original['folds']],
            evidence={key:dict(source='stage_A.json#'+ref,sha256=file_hash(stage_path)) for key,ref in references.items()}),B=None))
    record['rule']['parameters_sha256']=digest(record['rule']['parameters'])
    return record,original

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--research-dir',type=Path,required=True)
    parser.add_argument('--strategy',default='rsi14_rebound');parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();directory=args.research_dir.resolve();out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    watched=['stage_A.json','protocol.json','input-freeze.json','code-freeze.json']
    before={name:file_hash(directory/name) for name in watched}
    record,original=convert(directory,args.strategy)
    with tempfile.TemporaryDirectory() as temporary:
        monitor=Monitor(Store(temporary),None,Silent());server=make_server(monitor,0)
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        base='http://127.0.0.1:'+str(server.server_port)
        def request(path,data=None):
            headers={}
            if data is not None:
                headers={'Content-Type':'application/json','X-App-Token':request('/api/state')['csrf']}
            with urlopen(Request(base+path,data=json.dumps(data).encode() if data is not None else None,headers=headers)) as response:return json.load(response)
        try:
            existing=dict(enabled=True,version='unchanged-original-subscription')
            monitor.store.set_setting('strategy:159516',existing)
            saved=request('/api/research/pool/import',dict(record=record))
            assert saved==request('/api/research/pool?id='+saved['id'])
            assert saved==request('/api/research/pool/import',dict(record=record))
            names=['positive_base_net','positive_stress_net','stress_profit_factor_gt1','majority_funds_positive','majority_calendar_folds_positive','at_least_30_completed_trades']
            actual={name:g['status']=='passed' for name,g in zip(names,saved['stages']['A']['gates'])}
            assert actual==original['checks'],(actual,original['checks'])
            assert saved['stages']['A']['status']=='failed'
            assert saved['stages']['B']['status']=='not_evaluated'
            assert not saved['activatable'] and saved['signals'] is None
            try:request('/api/research/pool/activate',dict(record_id=saved['id']))
            except HTTPError as error:assert error.code==400
            else:raise AssertionError('unsupported strategy activated')
            assert monitor.store.setting('strategy:159516')==existing
            assert monitor.store.events()==[]
            after={name:file_hash(directory/name) for name in watched};assert before==after
            (out/'normalized-record.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
            (out/'readback.json').write_text(json.dumps(saved,ensure_ascii=False,indent=2),encoding='utf-8')
            result=dict(strategy=args.strategy,source_hashes_unchanged=before,source_checks=original['checks'],
                pool_checks=actual,record_id=saved['id'],A=saved['stages']['A']['status'],B=saved['stages']['B']['status'],
                activatable=saved['activatable'],original_subscription_unchanged=True,events=0)
            (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            print(json.dumps(result,ensure_ascii=False))
        finally:server.shutdown();server.server_close();worker.join();monitor.close()

if __name__=='__main__':main()
