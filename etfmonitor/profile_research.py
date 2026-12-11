"""Read-only delivery of a verified research result. Never activates rules."""
import re
import json
import shutil
import tempfile
from pathlib import Path
from . import research_protocol as p

def read(directory):
    root=Path(directory)/'profile_research';pointer=root/'latest.json'
    if not pointer.exists():return dict(available=False,execution_allowed=False,message='尚无已完成的个人适配研究结果')
    identity=p.load(pointer).get('id','')
    if not re.fullmatch('[a-f0-9]{64}',identity):raise ValueError('研究版本标识无效')
    folder=root/identity;plan=p.load(folder/'plan.json');status=p.load(folder/'status.json')
    if plan.get('id')!=identity or p.digest({k:v for k,v in plan.items() if k!='id'})!=identity:raise ValueError('冻结计划校验失败')
    if status.get('status')!='completed' or p.filehash(folder/'result.json')!=status.get('result_sha256'):raise ValueError('研究结果未完成或校验失败')
    result=p.load(folder/'result.json')
    if result.get('plan_id')!=identity or result.get('execution_allowed') is not False or result.get('independent_oos') is not False:raise ValueError('研究声明与本入口不一致')
    from .independent_research import read as read_independent
    return dict(available=True,plan=plan,result=result,independent=read_independent(directory),execution_allowed=False)

def publish(directory,source):
    source=Path(source);plan=p.load(source/'plan.json');identity=plan['id']
    if not re.fullmatch('[a-f0-9]{64}',identity):raise ValueError('无效任务')
    root=Path(directory)/'profile_research';root.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as temp:
        staged=Path(temp)/identity;shutil.copytree(source,staged)
        for code in plan['core_plan']['codes']:
            if p.filehash(staged/(code+'.json.gz'))!=(staged/(code+'.sha256')).read_text():raise ValueError('逐标的账本校验失败 '+code)
        p.save(Path(temp)/'latest.json',dict(id=identity))
        # Reader expects a profile_research subdirectory; verify through exactly that reader.
        check=Path(temp)/'check';check.mkdir();(check/'profile_research').mkdir()
        shutil.copytree(staged,check/'profile_research'/identity)
        p.save(check/'profile_research/latest.json',dict(id=identity));read(check)
        target=root/identity
        if target.exists():
            if p.filehash(target/'result.json')!=p.filehash(staged/'result.json'):raise ValueError('同一任务结果冲突')
        else:staged.rename(target)
        p.save(root/'latest.json',dict(id=identity))
    return read(directory)

def compact(value,code='holdings'):
    if not value.get('available'):return value
    r=value['result'];codes=value['plan']['core_plan']['codes']
    if code not in codes and code not in r['groups']:raise ValueError('未知比较范围')
    common=dict(available=True,plan_id=r['plan_id'],claim=r['claim'],execution_allowed=False,independent_oos=False,total_strategies=r['total_strategies'],new_count=r['new_count'],risk_sizing=r['risk_sizing'],independent=value.get('independent',dict(available=False)))
    if code in codes:return dict(common,code=code,rows=[x for x in r['per_asset'] if x['code']==code],walk_forward=r['walk_forward']['per_asset'][code],selections=[x for x in r['walk_forward']['selections'] if x['code']==code])
    return dict(common,scope=code,rows=[dict(strategy=x['strategy'],new=x['new'],control=x['control'],checks=x['checks'],metrics=x['metrics']['full/True']) for x in r['groups'][code]])

if __name__=='__main__':
    import argparse
    cli=argparse.ArgumentParser();cli.add_argument('--publish',required=True);cli.add_argument('--data',default='data');args=cli.parse_args()
    result=publish(args.data,args.publish);print(json.dumps(dict(published=result['plan']['id'],execution_allowed=False)))
