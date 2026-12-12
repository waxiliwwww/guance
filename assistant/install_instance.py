"""Install only an instance locator; private data remains in its owned repository."""
import argparse,json,os,sys,shutil
from pathlib import Path
from instance import locator_path,context,discover

def install(data_root,code_root,runtime_url='http://127.0.0.1:18882'):
 data_root=Path(data_root).resolve();code_root=Path(code_root).resolve()
 target=locator_path();target.parent.mkdir(parents=True,exist_ok=True)
 value={'schema_version':1,'instance_id':'personal-owner','data_root':str(data_root),'code_root':str(code_root),'runtime_url':runtime_url,'default_session':'owner-default'}
 if target.exists():
  previous=json.loads(target.read_text(encoding='utf-8-sig'))
  if previous['data_root']!=value['data_root']:raise ValueError('Existing instance points to another root; explicit migration required')
 from prepare_workspace import prepare
 prepare(data_root,code_root.parent);context(data_root)
 temporary=target.with_suffix('.tmp');temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8');temporary.replace(target)
 if json.loads(target.read_text(encoding='utf8'))!=value:raise ValueError('Locator readback failed')
 client=target.parent/'client';client.mkdir(exist_ok=True)
 for name in ('instance.py','personal_agent.py'):shutil.copy2(code_root/name,client/name)
 launcher=target.parent/'agent.cmd'
 launcher.write_text('@echo off\n"'+getattr(sys,'_base_executable',sys.executable)+'" -X utf8 "'+str(client/'personal_agent.py')+'" %*\n',encoding='utf8')
 return {'entry':str(launcher),'locator':str(target),'instance_id':value['instance_id'],'readback':'matched'}
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--data-root');p.add_argument('--code-root',default=str(Path(__file__).resolve().parent));a=p.parse_args();existing=discover() if not a.data_root else None;root=a.data_root or (existing['data_root'] if existing else Path(a.code_root).resolve().parent/'data/assistant');print(json.dumps(install(root,a.code_root)))
