"""Read-only delivery of cross-instrument evidence and a prospective seal."""
import shutil,tempfile,re
from pathlib import Path
from . import research_protocol as p

def read(directory):
    root=Path(directory)/'independent_research';pointer=root/'latest.json'
    if not pointer.exists():return dict(available=False,execution_allowed=False)
    identity=p.load(pointer)['id']
    if not re.fullmatch('[0-9a-f]{64}',identity):raise ValueError('独立验证包标识无效')
    folder=root/identity;manifest=p.load(folder/'manifest.json')
    if p.digest(manifest)!=identity:raise ValueError('独立验证包清单变化')
    for name,expected in manifest['files'].items():
        target=(folder/name).resolve()
        if not target.is_relative_to(folder.resolve()) or p.filehash(target)!=expected:raise ValueError('独立验证包校验失败')
    cross=p.load(folder/'cross-result.json');plan=p.load(folder/'cross-plan.json');future=p.load(folder/'future-plan.json')
    for frozen in (plan,future):
        if p.digest({k:v for k,v in frozen.items() if k!='id'})!=frozen['id']:raise ValueError('验证封存内容变化')
    if cross['plan_id']!=plan['id'] or cross['execution_allowed'] is not False or future['execution_allowed'] is not False:raise ValueError('验证包不允许实盘启用')
    revision=p.load(folder/'future-revision.json') if (folder/'future-revision.json').exists() else None
    return dict(available=True,id=identity,cross=cross,sample_names=plan['sample_plan']['codes'],future=future,future_prestart_revision=revision,uncertainty=p.load(folder/'uncertainty.json'),execution_allowed=False)

def publish(directory,cross_folder,future_folder,uncertainty):
    root=Path(directory)/'independent_research';root.mkdir(parents=True,exist_ok=True)
    cross_folder=Path(cross_folder);future_folder=Path(future_folder)
    if p.load(cross_folder/'status.json')['result_sha256']!=p.filehash(cross_folder/'result.json'):raise ValueError('跨标的验证未完成')
    with tempfile.TemporaryDirectory(dir=root) as temp:
        staged=Path(temp)/'package';staged.mkdir()
        for source,name in [(cross_folder/'result.json','cross-result.json'),(cross_folder/'plan.json','cross-plan.json'),(future_folder/'plan.json','future-plan.json'),(Path(uncertainty),'uncertainty.json')]:shutil.copyfile(source,staged/name)
        revision=future_folder.parent.parent/'forward-prestart-revision.json'
        if revision.exists():
            if p.load(revision)['new_id']!=p.load(future_folder/'plan.json')['id']:raise ValueError('前向修订记录与当前封存不符')
            shutil.copyfile(revision,staged/'future-revision.json')
        manifest=dict(version=1,files={f.name:p.filehash(f) for f in staged.iterdir()})
        identity=p.digest(manifest);p.save(staged/'manifest.json',manifest)
        target=root/identity
        if not target.exists():staged.rename(target)
        p.save(root/'latest.json',dict(id=identity))
    return read(directory)

if __name__=='__main__':
    import argparse,json
    cli=argparse.ArgumentParser();cli.add_argument('--data',required=True);cli.add_argument('--cross',required=True);cli.add_argument('--future',required=True);cli.add_argument('--uncertainty',required=True)
    a=cli.parse_args();print(json.dumps(dict(id=publish(a.data,a.cross,a.future,a.uncertainty)['id'],execution_allowed=False)))
