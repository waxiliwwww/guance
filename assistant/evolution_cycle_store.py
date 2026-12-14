"""Durable automatic-improvement cycles. No model calls, secrets, or grants by model.

Control-plane grant() requires a separately obtained explicit owner authorization.
The loop reserves before submitting jobs and only polls a bound job on restart.
"""
from contextlib import contextmanager
from pathlib import Path
import hashlib,importlib,json,math,re,sqlite3,time

STAGES=('propose','baseline','candidate','judge')
DEFAULTS={'calls':4,'seconds':600,'usage_units':100000}

def _json(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False)
def _path(root):return Path(root).resolve()/'evolution/cycles.sqlite'

@contextmanager
def _db(root):
 path=_path(root);path.parent.mkdir(parents=True,exist_ok=True)
 db=sqlite3.connect(path,timeout=20,isolation_level=None);db.row_factory=sqlite3.Row
 try:
  db.executescript('''PRAGMA journal_mode=WAL;
 CREATE TABLE IF NOT EXISTS cycles(id TEXT PRIMARY KEY,source_digest TEXT UNIQUE NOT NULL,evidence TEXT NOT NULL,status TEXT NOT NULL,reason TEXT,version_id INTEGER,created REAL NOT NULL);
 CREATE TABLE IF NOT EXISTS stages(cycle_id TEXT,stage TEXT,request_id TEXT UNIQUE NOT NULL,job_id TEXT UNIQUE,status TEXT NOT NULL,seconds REAL,usage_units INTEGER,result TEXT,PRIMARY KEY(cycle_id,stage));
 CREATE TABLE IF NOT EXISTS allowance(id INTEGER PRIMARY KEY CHECK(id=1),limits TEXT NOT NULL,calls INTEGER NOT NULL,seconds REAL NOT NULL,usage_units INTEGER NOT NULL);
 CREATE TABLE IF NOT EXISTS grants(id TEXT PRIMARY KEY,delta TEXT NOT NULL,authorization TEXT NOT NULL,result TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS versions(id INTEGER PRIMARY KEY,parent_id INTEGER,cycle_id TEXT,rules TEXT NOT NULL,validation TEXT NOT NULL,action TEXT NOT NULL,created REAL NOT NULL);
 CREATE TABLE IF NOT EXISTS current(id INTEGER PRIMARY KEY CHECK(id=1),version_id INTEGER);
 CREATE TABLE IF NOT EXISTS cancellations(cycle_id TEXT PRIMARY KEY,request_id TEXT NOT NULL,reason TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS cancel_requests(id TEXT PRIMARY KEY,reason TEXT NOT NULL,cycles TEXT NOT NULL);
 CREATE TABLE IF NOT EXISTS rollbacks(id TEXT PRIMARY KEY,result TEXT NOT NULL);
 INSERT OR IGNORE INTO current VALUES(1,NULL);''')
  db.execute('INSERT OR IGNORE INTO allowance VALUES(1,?,0,0,0)',(_json(DEFAULTS),))
  db.execute('BEGIN IMMEDIATE');yield db;db.commit()
 except Exception:db.rollback();raise
 finally:db.close()

def _stage(row):
 if not row:return None
 value=dict(row);value['result']=json.loads(value['result']) if value['result'] is not None else None;return value

def _cycle(db,identity):
 row=db.execute('SELECT * FROM cycles WHERE id=?',(identity,)).fetchone()
 if not row:raise ValueError('Unknown evolution cycle')
 value=dict(row);value['evidence']=json.loads(value['evidence']);value['stages']={r['stage']:_stage(r) for r in db.execute('SELECT * FROM stages WHERE cycle_id=?',(identity,))}
 cancelled=db.execute('SELECT reason FROM cancellations WHERE cycle_id=?',(identity,)).fetchone()
 value['cancel_requested']=bool(cancelled);value['cancel_reason']=cancelled['reason'] if cancelled else None;return value

def _budget(db):
 row=db.execute('SELECT * FROM allowance WHERE id=1').fetchone();limits=json.loads(row['limits']);used={k:row[k] for k in DEFAULTS}
 return {'limits':limits,'used':used,'remaining':{k:max(0,limits[k]-used[k]) for k in DEFAULTS},'frozen':bool(db.execute("SELECT 1 FROM stages WHERE status='unknown' LIMIT 1").fetchone())}

def ensure_cycle(root,cycle_id,source_digest,evidence):
 if not isinstance(cycle_id,str) or not 1<=len(cycle_id)<=200 or not isinstance(source_digest,str) or not re.fullmatch('[0-9a-f]{64}',source_digest):raise ValueError('Stable cycle id and SHA256 source digest required')
 if not isinstance(evidence,list) or not evidence or len(_json(evidence))>100000:raise ValueError('Finite source evidence list required')
 encoded=_json(evidence)
 with _db(root) as db:
  row=db.execute('SELECT * FROM cycles WHERE id=? OR source_digest=?',(cycle_id,source_digest)).fetchone()
  if row:
   if row['source_digest']!=source_digest or row['evidence']!=encoded:raise ValueError('Cycle id/source already refers to different evidence')
   result=_cycle(db,row['id']);result['reused']=True;return result
  db.execute('INSERT INTO cycles VALUES(?,?,?,\'candidate\',NULL,NULL,?)',(cycle_id,source_digest,encoded,time.time()))
  result=_cycle(db,cycle_id);result['reused']=False;return result

def get_cycle(root,cycle_id):
 with _db(root) as db:return _cycle(db,cycle_id)

def list_cycles(root):
 with _db(root) as db:return [_cycle(db,r['id']) for r in db.execute('SELECT id FROM cycles ORDER BY created DESC LIMIT 50').fetchall()]

def reserve_stage(root,cycle_id,stage,request_id):
 if stage not in STAGES or not isinstance(request_id,str) or not 1<=len(request_id)<=500:raise ValueError('Invalid stage/request id')
 with _db(root) as db:
  cycle=_cycle(db,cycle_id);old=cycle['stages'].get(stage)
  if cycle['cancel_requested']:return {'status':'blocked','reason':'cancel_requested','reused':False,'job_id':old['job_id'] if old else None,'remaining':_budget(db)['remaining']}
  if old:
   if old['request_id']!=request_id:raise ValueError('Stage already reserved with another request id')
   return {**old,'reused':True,'remaining':_budget(db)['remaining']}
  budget=_budget(db);reason=None
  if cycle['status'] not in ('candidate','running'):reason='cycle_terminal'
  elif budget['frozen']:reason='unknown_usage_or_delivery'
  elif any(v<=0 for v in budget['remaining'].values()):reason='budget_exhausted'
  elif db.execute("SELECT 1 FROM stages WHERE status='reserved' LIMIT 1").fetchone():reason='stage_in_flight'
  elif any(cycle['stages'].get(prior,{}).get('status')!='completed' for prior in STAGES[:STAGES.index(stage)]):reason='prerequisite_incomplete'
  if reason:return {'status':'blocked','reason':reason,'reused':False,'job_id':None,'remaining':budget['remaining']}
  db.execute("INSERT INTO stages VALUES(?,?,?,NULL,'reserved',NULL,NULL,NULL)",(cycle_id,stage,request_id))
  db.execute('UPDATE allowance SET calls=calls+1 WHERE id=1');db.execute("UPDATE cycles SET status='running' WHERE id=?",(cycle_id,))
  return {**_stage(db.execute('SELECT * FROM stages WHERE cycle_id=? AND stage=?',(cycle_id,stage)).fetchone()),'reused':False,'remaining':_budget(db)['remaining']}

def bind_job(root,cycle_id,stage,job_id):
 if not isinstance(job_id,str) or not 1<=len(job_id)<=500:raise ValueError('Actual runtime job id required')
 with _db(root) as db:
  row=db.execute('SELECT * FROM stages WHERE cycle_id=? AND stage=?',(cycle_id,stage)).fetchone()
  if not row or row['status']!='reserved':raise ValueError('Stage is not an active reservation')
  if row['job_id'] and row['job_id']!=job_id:raise ValueError('Reservation already bound to another job')
  db.execute('UPDATE stages SET job_id=? WHERE cycle_id=? AND stage=?',(job_id,cycle_id,stage));return _stage(db.execute('SELECT * FROM stages WHERE cycle_id=? AND stage=?',(cycle_id,stage)).fetchone())

def finish_stage(root,cycle_id,stage,status,seconds,usage_units,result=None):
 if status not in ('completed','failed','unknown'):raise ValueError('Invalid stage result status')
 if seconds is not None and (type(seconds) not in (int,float) or not math.isfinite(seconds) or seconds<0):raise ValueError('Invalid seconds')
 if usage_units is not None and (type(usage_units) is not int or usage_units<0):raise ValueError('Invalid usage units')
 if seconds is None or usage_units is None:status='unknown'
 encoded=_json(result)
 with _db(root) as db:
  row=db.execute('SELECT * FROM stages WHERE cycle_id=? AND stage=?',(cycle_id,stage)).fetchone()
  if not row:raise ValueError('No stage reservation')
  if row['status']!='reserved':
   if (row['status'],row['seconds'],row['usage_units'],row['result'])!=(status,seconds,usage_units,encoded):raise ValueError('Terminal/unknown stage cannot be silently rerun or replaced')
   return {**_stage(row),'reused':True}
  if not row['job_id'] and status!='unknown':raise ValueError('Known result requires an actual bound job')
  db.execute('UPDATE stages SET status=?,seconds=?,usage_units=?,result=? WHERE cycle_id=? AND stage=?',(status,seconds,usage_units,encoded,cycle_id,stage))
  db.execute('UPDATE allowance SET seconds=seconds+?,usage_units=usage_units+? WHERE id=1',(seconds or 0,usage_units or 0))
  if status!='completed':db.execute('UPDATE cycles SET status=?,reason=? WHERE id=?',('frozen' if status=='unknown' else 'failed',stage+':'+status,cycle_id))
  return {**_stage(db.execute('SELECT * FROM stages WHERE cycle_id=? AND stage=?',(cycle_id,stage)).fetchone()),'reused':False}

def recover(root):
 # Caller first reconciles reservation IDs with actual runtime idempotency keys.
 with _db(root) as db:
  rows=db.execute("SELECT cycle_id,stage FROM stages WHERE status='reserved' AND job_id IS NULL").fetchall()
  for row in rows:
   db.execute("UPDATE stages SET status='unknown' WHERE cycle_id=? AND stage=?",(row['cycle_id'],row['stage']))
   db.execute("UPDATE cycles SET status='frozen',reason='restart_without_job_receipt' WHERE id=?",(row['cycle_id'],))
  return {'unknown_stages':[dict(r) for r in rows],'budget':_budget(db)}

def reject(root,cycle_id,reason):
 if not isinstance(reason,str) or not reason.strip() or len(reason)>4000:raise ValueError('Finite rejection reason required')
 with _db(root) as db:
  cycle=_cycle(db,cycle_id)
  if cycle['status']=='applied':raise ValueError('Applied versions must be rolled back, not rewritten')
  db.execute("UPDATE cycles SET status='rejected',reason=? WHERE id=?",(reason,cycle_id));return _cycle(db,cycle_id)

def _active_instructions(db, version_id):
 instructions=[]
 while version_id:
  row=db.execute('SELECT parent_id,rules FROM versions WHERE id=?',(version_id,)).fetchone()
  rule=json.loads(row['rules'])
  if rule:instructions.append(rule['instruction'])
  version_id=row['parent_id']
 return list(dict.fromkeys(reversed(instructions)))

def activate(root,cycle_id,rules,validation):
 # Full evaluation contract is recomputed from frozen baseline/candidate/judge
 # evidence. Boolean assertions from the proposer never authorize activation.
 if not isinstance(rules,dict) or rules.get('scope') not in ('dialogue','task_method') or not isinstance(rules.get('instruction'),str) or not 1<=len(rules['instruction'])<=1200:raise ValueError('Only bounded expression/task-method overlays can activate')
 encoded=_json(rules)
 with _db(root) as db:
  cycle=_cycle(db,cycle_id)
  if cycle['cancel_requested']:raise ValueError('Owner cancelled this pending evolution cycle')
  if cycle['status']=='applied':
   old=db.execute('SELECT * FROM versions WHERE id=?',(cycle['version_id'],)).fetchone()
   if old['rules']!=encoded or old['validation']!=_json(validation):raise ValueError('Applied evidence cannot change')
   return {'version_id':old['id'],'reused':True}
  if cycle['status'] not in ('candidate','running'):raise ValueError('Terminal cycle cannot activate')
  if any(cycle['stages'].get(s,{}).get('status')!='completed' for s in STAGES):raise ValueError('All four model stages must complete')
  judge=cycle['stages']['judge']['result']
  if not isinstance(judge,dict) or judge.get('validation')!=validation:raise ValueError('Activation proof differs from retained judge evidence')
  validator=importlib.import_module('evolution_evaluation').validate_activation
  if validator(cycle,rules,validation) is not True:raise ValueError('Evaluation proof did not pass')
  parent=db.execute('SELECT version_id FROM current WHERE id=1').fetchone()[0]
  active=_active_instructions(db,parent)
  if rules['instruction'] in active or len('\n'.join(active+[rules['instruction']]))>4800:
   raise ValueError('Duplicate rule or combined rule size limit reached')
  cursor=db.execute("INSERT INTO versions(parent_id,cycle_id,rules,validation,action,created) VALUES(?,?,?,?, 'apply',?)",(parent,cycle_id,encoded,_json(validation),time.time()))
  version=cursor.lastrowid;db.execute('UPDATE current SET version_id=? WHERE id=1',(version,));db.execute("UPDATE cycles SET status='applied',version_id=? WHERE id=?",(version,cycle_id))
  return {'version_id':version,'reused':False}

def context(root):
 if not _path(root).exists():return ''
 with _db(root) as db:
  version=db.execute('SELECT version_id FROM current WHERE id=1').fetchone()[0]
  rules=_active_instructions(db,version)
  return ('经对照验证启用的方法（可撤销，不修改用户事实、权限、预算或投资门槛）：\n'+'\n'.join(rules)) if rules else ''


def rollback(root,request_id):
 if not isinstance(request_id,str) or not 1<=len(request_id)<=600:raise ValueError('Stable rollback request id required')
 with _db(root) as db:
  old=db.execute('SELECT result FROM rollbacks WHERE id=?',(request_id,)).fetchone()
  if old:return {**json.loads(old['result']),'reused':True}
  current=db.execute('SELECT * FROM versions WHERE id=(SELECT version_id FROM current WHERE id=1)').fetchone()
  if not current or json.loads(current['rules'])=={}:result={'rolled_back':False,'active_version':current['id'] if current else None}
  else:
   parent=db.execute('SELECT * FROM versions WHERE id=?',(current['parent_id'],)).fetchone() if current['parent_id'] else None
   cursor=db.execute("INSERT INTO versions(parent_id,cycle_id,rules,validation,action,created) VALUES(?,?,?,?, 'rollback',?)",(parent['parent_id'] if parent else None,current['cycle_id'],parent['rules'] if parent else '{}',_json({'rollback_of':current['id']}),time.time()))
   db.execute('UPDATE current SET version_id=? WHERE id=1',(cursor.lastrowid,));result={'rolled_back':True,'active_version':cursor.lastrowid,'rollback_of':current['id']}
  db.execute('INSERT INTO rollbacks VALUES(?,?)',(request_id,_json(result)));return {**result,'reused':False}

def status(root):
 with _db(root) as db:
  current=db.execute('SELECT * FROM versions WHERE id=(SELECT version_id FROM current WHERE id=1)').fetchone()
  return {'budget':_budget(db),'active_version':current['id'] if current else None,'rules':json.loads(current['rules']) if current else {},'active_rules':json.loads(current['rules']) if current else {},'cycles':[_cycle(db,r['id']) for r in db.execute('SELECT id FROM cycles ORDER BY created DESC LIMIT 20').fetchall()]}

def grant(root,grant_id,delta,authorization):
 if not isinstance(grant_id,str) or not grant_id or not isinstance(authorization,str) or not authorization.strip():raise ValueError('Explicit owner authorization and stable grant id required')
 if not isinstance(delta,dict) or set(delta)!=set(DEFAULTS) or any(type(v) is not int or v<0 for v in delta.values()) or not any(delta.values()):raise ValueError('Invalid allowance increment')
 with _db(root) as db:
  old=db.execute('SELECT * FROM grants WHERE id=?',(grant_id,)).fetchone()
  if old:
   if old['delta']!=_json(delta) or old['authorization']!=authorization:raise ValueError('Grant id cannot change amount/authorization')
   return {**json.loads(old['result']),'reused':True}
  budget=_budget(db)
  if budget['frozen']:raise ValueError('Unknown usage must be reconciled before any grant')
  limits={k:max(budget['limits'][k],math.ceil(budget['used'][k]))+delta[k] for k in DEFAULTS}
  db.execute('UPDATE allowance SET limits=? WHERE id=1',(_json(limits),));result={'limits':limits,'used':budget['used'],'reused':False}
  db.execute('INSERT INTO grants VALUES(?,?,?,?)',(grant_id,_json(delta),authorization,_json(result)));return result

def request_cancel_pending(root,request_id,reason='Owner rolled back learning'):
    """Owner control action: atomically veto pending reservations/activation.

    Existing jobs are not erased or marked completed: the loop cancels/polls
    their bound IDs and records actual terminal usage before rejecting them.
    """
    if not isinstance(request_id,str) or not 1<=len(request_id)<=600 or not isinstance(reason,str) or not 1<=len(reason)<=4000:raise ValueError('Stable cancellation request and reason required')
    with _db(root) as db:
        old=db.execute('SELECT * FROM cancel_requests WHERE id=?',(request_id,)).fetchone()
        if old:
            if old['reason']!=reason:raise ValueError('Cancellation id refers to another reason')
            return {'cycles':json.loads(old['cycles']),'reused':True}
        rows=db.execute("SELECT id FROM cycles WHERE status IN ('candidate','running','frozen') OR EXISTS (SELECT 1 FROM stages WHERE cycle_id=cycles.id AND status='reserved') ORDER BY created").fetchall()
        identities=[row['id'] for row in rows]
        for identity in identities:db.execute('INSERT OR IGNORE INTO cancellations VALUES (?,?,?)',(identity,request_id,reason))
        db.execute('INSERT INTO cancel_requests VALUES (?,?,?)',(request_id,reason,_json(identities)))
        return {'cycles':identities,'reused':False}
