"""Host-neutral affected-check planning, durable evidence reuse and task budgets.

Only declared, trusted repository commands are run, without a shell. A cache hit
needs the same command/environment/input bytes AND an intact result artifact.
Failed or unknown work is evidence too: it is not automatically tried again.
"""
import argparse,fnmatch,hashlib,json,os,platform,sqlite3,subprocess,sys,time,uuid,shutil
from importlib import metadata
from pathlib import Path
from contextlib import contextmanager

POLICY={'max_commands':12,'max_seconds':600,'max_model_trials':1}
def encode(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def digest(x):return hashlib.sha256(encode(x).encode()).hexdigest()
def directory():
    from instance import discover
    return Path(discover(required=True)['data_root'])/'verification'
@contextmanager
def connection(root):
    root=Path(root);root.mkdir(parents=True,exist_ok=True);db=sqlite3.connect(root/'evidence.sqlite',timeout=20);db.row_factory=sqlite3.Row
    try:
        db.executescript('CREATE TABLE IF NOT EXISTS evidence(fingerprint TEXT PRIMARY KEY,check_id TEXT,status TEXT,metadata TEXT,artifact TEXT,sha256 TEXT,exit_code INTEGER,seconds REAL);CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,policy TEXT,commands INTEGER,models INTEGER,seconds REAL);CREATE TABLE IF NOT EXISTS task_running(id TEXT PRIMARY KEY,fingerprint TEXT);')
        yield db;db.commit()
    except Exception:db.rollback();raise
    finally:db.close()
def git(repo,*args):return subprocess.run(['git',*args],cwd=repo,capture_output=True,text=True,check=True).stdout
def specification(repo):
    value=json.loads((Path(repo)/'verification-map.json').read_text(encoding='utf8'))
    if value.get('version')!=1 or not value.get('project_id'):raise ValueError('Unsupported verification map')
    ids=set()
    for check in value['checks']:
        if check['id'] in ids or check.get('kind','unit') not in ('unit','model') or not check.get('inputs') or not check.get('command'):raise ValueError('Invalid or duplicate check')
        if any(not isinstance(a,str) for a in check['command']):raise ValueError('Commands must be argv strings')
        if any(Path(p).is_absolute() or '..' in Path(p).parts for p in check['inputs']):raise ValueError('Input patterns must remain in the repository')
        ids.add(check['id'])
    return value
def freeze(repo,spec,check):
    repo=Path(repo).resolve();inputs={}
    for pattern in check['inputs']+spec.get('common_inputs',[]):
        found=False
        for path in sorted(repo.glob(pattern)):
            if not path.is_file():continue
            if not path.resolve().is_relative_to(repo):raise ValueError('Input symlink outside repository')
            inputs[path.relative_to(repo).as_posix()]=hashlib.sha256(path.read_bytes()).hexdigest();found=True
        if not found:inputs['missing:'+pattern]=None
    value={'protocol':1,'project_id':spec['project_id'],'check':check,'inputs':inputs,'python':sys.version,'platform':platform.platform()}
    if check.get('packages'):
        versions={}
        for name in check['packages']:
            try:versions[name]=metadata.version(name)
            except metadata.PackageNotFoundError:versions[name]='missing'
        value['packages']=versions
    if check.get('tools'):
        value['tools']={name:hashlib.sha256(Path(path).read_bytes()).hexdigest() if (path:=shutil.which(name)) else None for name in check['tools']}
    return digest(value),value
def evidence(db,key,root):
    row=db.execute('SELECT * FROM evidence WHERE fingerprint=?',(key,)).fetchone()
    if not row:return None
    row=dict(row)
    if row['status'] in ('passed','failed'):
        artifact=Path(row['artifact']);artifact=artifact if artifact.is_absolute() else Path(root)/artifact;row['artifact']=str(artifact)
        if not artifact.is_file() or hashlib.sha256(artifact.read_bytes()).hexdigest()!=row['sha256']:row['status']='evidence_missing'
    return row
def plan(repository,base,task_id,ledger=None):
    if not isinstance(task_id,str) or not 1<=len(task_id)<=160:raise ValueError('A stable task_id is required')
    repo=Path(repository).resolve();spec=specification(repo);root=Path(ledger or directory())
    changed=set(git(repo,'diff','--name-only',base,'--').splitlines())|set(git(repo,'ls-files','--others','--exclude-standard').splitlines())
    selected=[];covered=set()
    with connection(root) as db:
        for check in spec['checks']:
            hits={p for p in changed if any(fnmatch.fnmatchcase(p,pattern) for pattern in check['inputs']+spec.get('common_inputs',[]))}
            if not hits:continue
            covered|=hits;key,frozen=freeze(repo,spec,check);old=evidence(db,key,root)
            selected.append({'id':check['id'],'kind':check.get('kind','unit'),'fingerprint':key,'reason':sorted(hits),'check':check,'frozen':frozen,'evidence':old['status'] if old else 'missing'})
    unknown=[p for p in sorted(changed-covered) if not any(fnmatch.fnmatchcase(p,pattern) for pattern in spec.get('non_executable',[]))]
    value={'version':1,'repository':str(repo),'base':base,'task_id':task_id,'policy':POLICY,'changed':sorted(changed),'unmapped':unknown,'checks':selected}
    value['id']=digest(value);path=root/'plans'/(value['id']+'.json');path.parent.mkdir(exist_ok=True);path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
    return value
def run(plan_id,task_id,allow_model=False,ledger=None):
    root=Path(ledger or directory());value=json.loads((root/'plans'/(plan_id+'.json')).read_text(encoding='utf8'))
    if value['task_id']!=task_id:raise ValueError('Plan belongs to another task')
    if value['unmapped']:return {'status':'needs_scope_review','unmapped':value['unmapped'],'executed':[],'reused':[]}
    repo=Path(value['repository']);spec=specification(repo);report={'plan':plan_id,'status':'passed','executed':[],'reused':[],'deferred':[]}
    for step in value['checks']:
        current=next((c for c in spec['checks'] if c['id']==step['id']),None)
        if current is None or freeze(repo,spec,current)[0]!=step['fingerprint']:report.update(status='stale_plan');break
        key=step['fingerprint'];kind=step['kind']
        with connection(root) as db:
            db.execute('BEGIN IMMEDIATE');old=evidence(db,key,root)
            if old:
                report['reused'].append({'id':step['id'],'status':old['status'],'artifact':old['artifact']})
                if old['status']!='passed':report['status']='needs_changes';break
                continue
            if kind=='model' and not allow_model:report['deferred'].append(step['id']);continue
            policy=encode(value['policy']);db.execute('INSERT OR IGNORE INTO tasks VALUES (?,?,0,0,0)',(task_id,policy));budget=db.execute('SELECT * FROM tasks WHERE id=?',(task_id,)).fetchone()
            if budget['policy']!=policy:raise ValueError('Existing task budget cannot be silently replaced')
            if db.execute('SELECT 1 FROM task_running WHERE id=?',(task_id,)).fetchone():report['status']='task_busy_or_unknown';break
            if budget['commands']>=value['policy']['max_commands'] or budget['seconds']>=value['policy']['max_seconds'] or kind=='model' and budget['models']>=value['policy']['max_model_trials']:
                report['status']='budget_reached';break
            remaining=value['policy']['max_seconds']-budget['seconds'];timeout=min(current.get('timeout',120),remaining)
            db.execute('UPDATE tasks SET commands=commands+1,models=models+? WHERE id=?',(int(kind=='model'),task_id))
            db.execute('INSERT INTO task_running VALUES (?,?)',(task_id,key))
            artifact=root/'logs'/(key+'.log');artifact.parent.mkdir(exist_ok=True)
            db.execute('INSERT INTO evidence VALUES (?,?,?,?,?,?,?,?)',(key,step['id'],'running',encode({'task_id':task_id,'recorded_at':time.time(),'frozen':step['frozen']}),artifact.relative_to(root).as_posix(),'',None,0))
        started=time.monotonic();status='unknown';exit_code=None;owner=None
        command=[sys.executable if a=='{python}' else a for a in current['command']]
        try:
            with artifact.open('wb') as stream:
                flags=0
                if os.name=='nt':
                    from agent_runtime.windows_job import WindowsJob,CREATE_SUSPENDED
                    owner=WindowsJob();flags=subprocess.CREATE_NO_WINDOW|CREATE_SUSPENDED
                child=subprocess.Popen(command,cwd=repo,stdout=stream,stderr=subprocess.STDOUT,creationflags=flags)
                if owner:owner.assign_and_resume(child)
                try:exit_code=child.wait(timeout=timeout);status='passed' if exit_code==0 else 'failed'
                except subprocess.TimeoutExpired:
                    if os.name=='nt':subprocess.run(['taskkill','/PID',str(child.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                    else:child.kill()
                    child.wait();status='unknown'
        except Exception as exc:artifact.write_text(type(exc).__name__+': '+str(exc),encoding='utf8')
        finally:
            if owner:owner.close()
        seconds=time.monotonic()-started
        with connection(root) as db:
            db.execute('UPDATE evidence SET status=?,sha256=?,exit_code=?,seconds=? WHERE fingerprint=?',(status,hashlib.sha256(artifact.read_bytes()).hexdigest(),exit_code,seconds,key));db.execute('UPDATE tasks SET seconds=seconds+? WHERE id=?',(seconds,task_id))
            db.execute('DELETE FROM task_running WHERE id=? AND fingerprint=?',(task_id,key))
        report['executed'].append({'id':step['id'],'status':status,'seconds':round(seconds,3),'artifact':str(artifact)})
        if status!='passed':report['status']='needs_changes';break
    if report['status']=='passed' and report['deferred']:report['status']='model_permission_required'
    with connection(root) as db:
        budget=db.execute('SELECT * FROM tasks WHERE id=?',(task_id,)).fetchone();report['budget']=dict(budget) if budget else {'commands':0,'models':0,'seconds':0}
    (root/'plans'/(plan_id+'-result.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8');return report
def summary(value):return {'plan':value['id'],'task_id':value['task_id'],'policy':value['policy'],'unmapped':value['unmapped'],'checks':[{k:c[k] for k in ('id','kind','reason','evidence')} for c in value['checks']]}
def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['plan','run']);p.add_argument('--repo',default='.');p.add_argument('--base',default='HEAD');p.add_argument('--task',required=True);p.add_argument('--plan');p.add_argument('--allow-model',action='store_true');args=p.parse_args()
    result=plan(args.repo,args.base,args.task) if args.action=='plan' else run(args.plan,args.task,args.allow_model)
    print(json.dumps(summary(result) if args.action=='plan' else result,ensure_ascii=False,indent=2))
    if args.action=='run' and result['status'] not in ('passed','model_permission_required'):raise SystemExit(1)
if __name__=='__main__':main()
