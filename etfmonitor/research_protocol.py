"""Persistent selection and one-time time-holdout claims for local research."""
import hashlib
import json
import os
import re
import sqlite3
from datetime import date
from pathlib import Path

POLICY = 'six-gates-stress-calmar-id-1'

class JobLock:
    """Kernel-owned lock: process death releases it, without deleting evidence."""
    def __init__(self,path):self.path=Path(path);self.file=None
    def acquire(self):
        self.path.parent.mkdir(parents=True,exist_ok=True);f=self.path.open('a+b')
        if f.tell()==0:f.write(b'0');f.flush()
        f.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            f.close();raise ValueError('同一任务已有运行者') from None
        self.file=f
    def release(self):
        if self.file is None:return
        f=self.file;self.file=None
        try:
            f.seek(0)
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
            else:
                import fcntl
                fcntl.flock(f.fileno(),fcntl.LOCK_UN)
        finally:f.close()

def interval(start,end):
    try:
        a,b=date.fromisoformat(start),date.fromisoformat(end)
    except (ValueError,TypeError):raise ValueError('日期须为YYYY-MM-DD') from None
    if a.isoformat()!=start or b.isoformat()!=end or a>b:raise ValueError('日期须为YYYY-MM-DD且开始不晚于结束')
    return a,b

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,
                                     separators=(',',':'),allow_nan=False).encode()).hexdigest()

def load(path):return json.loads(Path(path).read_text(encoding='utf8'))
def filehash(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8');tmp.replace(path)

def default_ledger():
    # A different job/output directory never selects a different production ledger.
    root=Path(os.environ.get('LOCALAPPDATA',Path.home()/'.local/share'))
    return root/'Guance'/'research'/'sample_usage.sqlite'

def connection(path=None):
    path=Path(path or default_ledger());path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path,timeout=30,isolation_level=None)
    db.execute('CREATE TABLE IF NOT EXISTS exposure (asset TEXT, start TEXT, end TEXT, kind TEXT, owner TEXT, PRIMARY KEY(asset,start,end,kind,owner))')
    db.execute('CREATE TABLE IF NOT EXISTS confirmation (selection TEXT PRIMARY KEY, attempt TEXT UNIQUE, fingerprint TEXT, status TEXT)')
    return db

def seed(db,manifest):
    for code,asset in manifest['assets'].items():
        x=asset.get('exposure',{})
        if x.get('through'):
            interval(x.get('start','1900-01-01'),x['through'])
            db.execute('INSERT OR IGNORE INTO exposure VALUES (?,?,?,?,?)',
                       (code,x.get('start','1900-01-01'),x['through'],'legacy_exposed','legacy:'+code))
    for x in manifest.get('legacy_exposures',[]):
        interval(x.get('start','1900-01-01'),x['end'])
        db.execute('INSERT OR IGNORE INTO exposure VALUES (?,?,?,?,?)',
                   (x['code'],x.get('start','1900-01-01'),x['end'],'legacy_exposed','legacy:'+x['code']))

def overlap(db,assets,start,end,owner):
    rows=[]
    for code in assets:
        rows+=db.execute('SELECT asset,start,end,kind,owner FROM exposure WHERE asset=? AND start<=? AND end>=? AND owner<>?',
                         (code,end,start,owner)).fetchall()
    return rows

def reserve(plan,manifest,ledger=None):
    """Atomic reservation; call after data-only validation, before any strategy."""
    db=connection(ledger);assets=plan['exposure_assets'];start=plan['request']['start'];end=plan['request']['end'];owner=plan['id']
    try:
        interval(start,end)
        db.execute('BEGIN IMMEDIATE');seed(db,manifest);db.execute('COMMIT')
        db.execute('BEGIN IMMEDIATE')
        conflicts=overlap(db,assets,start,end,owner)
        active={r[0] for r in db.execute("SELECT attempt FROM confirmation WHERE status IN ('reserved','started','interrupted')")}
        for training in plan.get('training_outcome_reads',[]):
            interval(training['start'],training['end'])
            training_conflicts=overlap(db,training['assets'],training['start'],training['end'],owner)
            if any(r[4] in active for r in training_conflicts):raise ValueError('嵌套训练将读取其他任务预留的确认结果')
        if plan['request']['mode']=='confirmation':
            selection=plan['selection_id']
            previous=db.execute('SELECT attempt,fingerprint,status FROM confirmation WHERE selection=?',(selection,)).fetchone()
            if previous and (previous[0]!=owner or previous[1]!=plan['id']):
                raise ValueError('该封存候选已绑定一次确认；不能换区间、资金、代码或候选重试')
            if conflicts:
                codes=sorted({r[0] for r in conflicts})
                raise ValueError('确认区间已有策略暴露，不能重标未见: '+','.join(codes))
            if previous is None:
                db.execute('INSERT INTO confirmation VALUES (?,?,?,?)',(selection,owner,plan['id'],'reserved'))
            kind='confirmation_reserved'
        else:
            if any(r[4] in active for r in conflicts):
                raise ValueError('样本区间正被其他独立确认预留，不能提前用于探索')
            kind='exploration_started'
        for code in assets:
            db.execute('INSERT OR IGNORE INTO exposure VALUES (?,?,?,?,?)',(code,start,end,kind,owner))
        for training in plan.get('training_outcome_reads',[]):
            for code in training['assets']:
                db.execute('INSERT OR IGNORE INTO exposure VALUES (?,?,?,?,?)',(code,training['start'],training['end'],'nested_training_outcomes',owner))
        db.execute('COMMIT')
    except Exception:
        if db.in_transaction:db.execute('ROLLBACK')
        raise
    finally:db.close()

def started(plan,ledger=None):
    if plan['request']['mode']!='confirmation':return
    db=connection(ledger)
    try:
        db.execute('BEGIN IMMEDIATE')
        for code in plan['exposure_assets']:
            db.execute('INSERT OR IGNORE INTO exposure VALUES (?,?,?,?,?)',(code,plan['request']['start'],plan['request']['end'],'confirmation_started',plan['id']))
        db.execute("UPDATE confirmation SET status='started' WHERE attempt=? AND status NOT IN ('confirmed_pass','confirmed_fail')",(plan['id'],));db.execute('COMMIT')
    except Exception:db.execute('ROLLBACK');raise
    finally:db.close()

def finish(plan,status,ledger=None):
    if plan['request']['mode']!='confirmation':return
    if status not in ('confirmed_pass','confirmed_fail','interrupted'):raise ValueError('无效确认状态')
    db=connection(ledger)
    try:db.execute("UPDATE confirmation SET status=? WHERE attempt=? AND status NOT IN ('confirmed_pass','confirmed_fail')",(status,plan['id']))
    finally:db.close()

def selection_record(plan,report,result_path):
    from .research_workflow import gates
    if plan['request']['mode']!='research':raise ValueError('只有探索任务能产生候选封存')
    if report.get('plan_id')!=plan['id']:raise ValueError('探索结果不属于该计划')
    rows=report['reports'];names=[x['strategy'] for x in rows]
    if len(names)!=len(set(names)) or set(names)!=set(plan['strategies']+plan['benchmark_ids']):raise ValueError('探索候选或对照不完整')
    expected={w['id']+'/'+str(cost) for w in plan['windows'] for cost in ([False,True] if w['id']=='full' else [True])}
    eligible=[]
    for x in rows:
        metrics=x['metrics']
        if set(metrics)!=expected:raise ValueError('探索成本或年度窗口不完整')
        if x['strategy'] in plan['benchmark_ids']:continue
        checks=gates(metrics['full/False'],metrics['full/True'],[metrics[w['id']+'/True'] for w in plan['windows'] if w['id']!='full'])
        if all(checks.values()):eligible.append(x)
    def score(x):
        m=x['metrics']['full/True'];return m['cagr']/abs(m['max_drawdown']) if m['max_drawdown'] else -1e9
    eligible.sort(key=lambda x:(-score(x),x['strategy']))
    record=dict(policy=POLICY,exploration_plan_id=plan['id'],exploration_result_sha256=filehash(result_path),
                source_end=plan['request']['end'],codes=plan['codes'],capital_per_pair=plan['capital_per_pair'],
                execution_identity=plan['execution_identity'],candidate=eligible[0]['strategy'] if eligible else None,
                eligible=[x['strategy'] for x in eligible],state='selection_sealed' if eligible else 'no_candidate')
    record['id']=digest(record)
    return record

def seal(plan,report,result_path,store):
    if plan['request']['mode']!='research':return None
    record=selection_record(plan,report,result_path);path=Path(store)/'selections'/(record['id']+'.json')
    if path.exists():
        if load(path)!=record:raise ValueError('选择封存内容不一致')
        return record
    save(path,record)
    return record

def selected(store,selection_id):
    if not isinstance(selection_id,str) or not re.fullmatch('[0-9a-f]{64}',selection_id):raise ValueError('需要程序生成的选择封存ID')
    s=load(Path(store)/'selections'/(selection_id+'.json'))
    if s.get('id')!=selection_id or digest({k:v for k,v in s.items() if k!='id'})!=selection_id:raise ValueError('选择封存被改写')
    if not re.fullmatch('[0-9a-f]{64}',s.get('exploration_plan_id','')):raise ValueError('探索任务编号无效')
    source=Path(store)/'jobs'/s['exploration_plan_id']/'result.json'
    if filehash(source)!=s['exploration_result_sha256']:raise ValueError('探索结果与封存不一致')
    plan=load(source.with_name('plan.json'))
    if plan.get('id')!=s['exploration_plan_id'] or digest({k:v for k,v in plan.items() if k!='id'})!=plan['id']:
        raise ValueError('探索计划身份不一致')
    if selection_record(plan,load(source),source)!=s:raise ValueError('封存候选不等于探索结果按固定规则选出的唯一候选')
    if not s['candidate']:raise ValueError('探索没有合格候选，不启动确认')
    return s
