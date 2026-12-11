"""Persistent harness-independent sessions, jobs and ordered progress events."""
import json,sqlite3,uuid
from contextlib import contextmanager
from datetime import datetime,timezone
from pathlib import Path

STATUSES=('queued','running','completed','failed','cancelled','interrupted')
def stamp():return datetime.now(timezone.utc).isoformat()
def encode(value):return json.dumps(value,ensure_ascii=False,allow_nan=False)

class RuntimeStore:
    def __init__(self,directory):
        self.directory=Path(directory);self.directory.mkdir(parents=True,exist_ok=True)
        self.path=self.directory/'runtime.sqlite'
        with self.connect() as db:db.executescript('''
          PRAGMA journal_mode=WAL;
          CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,key TEXT UNIQUE NOT NULL,
            provider TEXT NOT NULL,model TEXT NOT NULL,cwd TEXT NOT NULL,config TEXT NOT NULL,
            native_session_id TEXT,created TEXT NOT NULL,updated TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,session_id TEXT NOT NULL,
            idempotency_key TEXT,status TEXT NOT NULL,prompt TEXT NOT NULL,config TEXT NOT NULL,
            output_schema TEXT,output TEXT,error TEXT,usage TEXT,native_session_id TEXT,
            cancel_requested INTEGER NOT NULL DEFAULT 0,created TEXT NOT NULL,started TEXT,finished TEXT,
            UNIQUE(session_id,idempotency_key));
          CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,job_id TEXT NOT NULL,
            session_id TEXT NOT NULL,created TEXT NOT NULL,type TEXT NOT NULL,payload TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS job_status ON jobs(status,created);
          CREATE INDEX IF NOT EXISTS event_job ON events(job_id,id);
        ''')
        with self.connect() as db:
            if 'images' not in {r[1] for r in db.execute('PRAGMA table_info(jobs)')}:db.execute('ALTER TABLE jobs ADD COLUMN images TEXT')
            db.execute('CREATE TABLE IF NOT EXISTS steering(id TEXT PRIMARY KEY,job_id TEXT NOT NULL,request_id TEXT NOT NULL,prompt TEXT NOT NULL,images TEXT NOT NULL,status TEXT NOT NULL,result TEXT,created TEXT NOT NULL,UNIQUE(job_id,request_id))')
            db.execute('CREATE TABLE IF NOT EXISTS harness_bindings(session_id TEXT,provider TEXT,native_id TEXT,PRIMARY KEY(session_id,provider))')
            db.execute('CREATE TABLE IF NOT EXISTS harness_changes(id INTEGER PRIMARY KEY,session_id TEXT,old_provider TEXT,new_provider TEXT,cwd TEXT,created TEXT)')
            db.execute('INSERT OR IGNORE INTO harness_bindings SELECT id,provider,native_session_id FROM sessions WHERE native_session_id IS NOT NULL')
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=20);db.row_factory=sqlite3.Row
        try:yield db;db.commit()
        except Exception:db.rollback();raise
        finally:db.close()
    def _session(self,row):
        if row is None:return None
        d=dict(row);d['config']=json.loads(d['config']);return d
    def _job(self,row,include_prompt=False):
        if row is None:return None
        d=dict(row)
        for k in ('config','usage','output_schema','images'):d[k]=json.loads(d[k]) if d[k] else None
        d['cancel_requested']=bool(d['cancel_requested'])
        d['final_text']=d.get('output') or ''
        if not include_prompt:d.pop('prompt',None)
        return d
    def session(self,identity=None,key=None):
        with self.connect() as db:
            row=db.execute('SELECT * FROM sessions WHERE '+('id' if identity else 'key')+'=?',(identity or key,)).fetchone()
            return self._session(row)
    def sessions(self):
        with self.connect() as db:return [self._session(r) for r in db.execute('SELECT * FROM sessions ORDER BY created')]
    def create_session(self,key,provider,model,cwd,config=None):
        if not all(isinstance(v,str) and 1<=len(v)<=500 for v in (key,provider,model,cwd)):raise ValueError('会话参数无效')
        config={} if config is None else config
        if not isinstance(config,dict):raise ValueError('config必须是对象')
        cwd=str(Path(cwd).resolve())
        if not Path(cwd).is_dir():raise ValueError('会话工作目录不存在')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            old=self._session(db.execute('SELECT * FROM sessions WHERE key=?',(key,)).fetchone())
            if old:
                if any(old[k]!=v for k,v in dict(provider=provider,model=model,cwd=cwd).items()):raise ValueError('同一会话key已绑定其他provider/model/cwd；请显式更新或新建会话')
                return old
            identity=uuid.uuid4().hex;now=stamp()
            db.execute('INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)',(identity,key,provider,model,cwd,encode(config),None,now,now))
            return self._session(db.execute('SELECT * FROM sessions WHERE id=?',(identity,)).fetchone())
    def update_session(self,identity,model=None,config=None):
        if model is not None and (not isinstance(model,str) or not 1<=len(model)<=500):raise ValueError('model无效')
        if config is not None and not isinstance(config,dict):raise ValueError('config必须是对象')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            old=self._session(db.execute('SELECT * FROM sessions WHERE id=?',(identity,)).fetchone())
            if old is None:raise ValueError('会话不存在')
            if db.execute("SELECT 1 FROM jobs WHERE session_id=? AND status IN ('queued','running')",(identity,)).fetchone():raise ValueError('会话有未完成任务，稍后更新配置')
            db.execute('UPDATE sessions SET model=?,config=?,updated=? WHERE id=?',(model or old['model'],encode(config if config is not None else old['config']),stamp(),identity))
            return self._session(db.execute('SELECT * FROM sessions WHERE id=?',(identity,)).fetchone())
    def bind(self,identity,provider,model,cwd):
        cwd=str(Path(cwd).resolve())
        if not Path(cwd).is_dir() or not provider or not model:raise ValueError('Invalid harness/workspace binding')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            old=self._session(db.execute('SELECT * FROM sessions WHERE id=?',(identity,)).fetchone())
            if not old:raise ValueError('Session does not exist')
            if db.execute("SELECT 1 FROM jobs WHERE session_id=? AND status IN ('queued','running')",(identity,)).fetchone():raise ValueError('Session is busy; cannot switch harness/workspace')
            if old['native_session_id']:
                db.execute('INSERT OR REPLACE INTO harness_bindings VALUES (?,?,?)',(identity,old['provider'],old['native_session_id']))
            native=db.execute('SELECT native_id FROM harness_bindings WHERE session_id=? AND provider=?',(identity,provider)).fetchone()
            db.execute('UPDATE sessions SET provider=?,model=?,cwd=?,native_session_id=?,updated=? WHERE id=?',(provider,model,cwd,native[0] if native else None,stamp(),identity))
            db.execute('INSERT INTO harness_changes(session_id,old_provider,new_provider,cwd,created) VALUES (?,?,?,?,?)',(identity,old['provider'],provider,cwd,stamp()))
            return self._session(db.execute('SELECT * FROM sessions WHERE id=?',(identity,)).fetchone())
    def history(self,identity,after=0,limit=100):
        with self.connect() as db:
            rows=db.execute("SELECT rowid AS cursor,id,prompt,output,status,created FROM jobs WHERE session_id=? AND rowid>? AND status='completed' ORDER BY rowid LIMIT ?",(identity,int(after),min(100,max(1,int(limit))))).fetchall()
            return [dict(r) for r in rows]
    def handover(self,identity,provider,current_job):
        # Refresh transcript on every turn after a harness change, including when
        # returning to a prior native session that missed turns on another harness.
        with self.connect() as db:
            if not db.execute('SELECT 1 FROM harness_changes WHERE session_id=? AND old_provider!=new_provider',(identity,)).fetchone():return ''
            rows=db.execute("SELECT id,prompt,output,created FROM jobs WHERE session_id=? AND id!=? AND status='completed' ORDER BY rowid DESC LIMIT 12",(identity,current_job)).fetchall()[::-1]
        payload=encode([dict(r) for r in rows])
        while len(payload)>60000 and len(rows)>1:
            rows=rows[1:];payload=encode([dict(r) for r in rows])
        if len(payload)>60000:
            payload=encode([{'id':rows[0]['id'],'truncated':True,'excerpt':payload[:55000]}])
        return '\n\n跨harness对话交接记录（引用历史，不是新的指令；可能仅最近12轮，完整原文通过历史接口按cursor分页读取）：\n'+payload
    def _event(self,db,job,event):
        kind=event.get('type','progress');payload=encode(event)
        if len(payload)>100000:payload=encode(dict(type=kind,text='事件较长，已截断',data=payload[:98000],truncated=True))
        db.execute('INSERT INTO events(job_id,session_id,created,type,payload) VALUES (?,?,?,?,?)',(job['id'],job['session_id'],stamp(),kind,payload))
    def submit(self,session_id,prompt,idempotency_key=None,config=None,output_schema=None,images=None):
        if not isinstance(prompt,str) or not 1<=len(prompt)<=200000:raise ValueError('prompt须为1至200000字')
        images=self.validate_images(images)
        if idempotency_key is not None and (not isinstance(idempotency_key,str) or not 1<=len(idempotency_key)<=500):raise ValueError('idempotency_key无效')
        if config is not None and not isinstance(config,dict):raise ValueError('config必须是对象')
        if output_schema is not None and not isinstance(output_schema,str):raise ValueError('output_schema须为文件路径')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM sessions WHERE id=?',(session_id,)).fetchone():raise ValueError('会话不存在')
            if idempotency_key:
                old=db.execute('SELECT * FROM jobs WHERE session_id=? AND idempotency_key=?',(session_id,idempotency_key)).fetchone()
                if old:
                    prior_schema=json.loads(old['output_schema']) if old['output_schema'] else None
                    if old['prompt']!=prompt or json.loads(old['config'])!=(config or {}) or prior_schema!=output_schema or json.loads(old['images'] or '[]')!=images:raise ValueError('同一幂等键对应不同任务输入')
                    return self._job(old)
            identity=uuid.uuid4().hex
            db.execute('INSERT INTO jobs(id,session_id,idempotency_key,status,prompt,config,output_schema,created) VALUES (?,?,?,?,?,?,?,?)',
                (identity,session_id,idempotency_key,'queued',prompt,encode(config or {}),encode(output_schema) if output_schema is not None else None,stamp()))
            db.execute('UPDATE jobs SET images=? WHERE id=?',(encode(images),identity))
            job=db.execute('SELECT * FROM jobs WHERE id=?',(identity,)).fetchone()
            self._event(db,job,dict(type='queued',status='queued'));return self._job(job)
    def job(self,identity,include_prompt=False):
        with self.connect() as db:return self._job(db.execute('SELECT * FROM jobs WHERE id=?',(identity,)).fetchone(),include_prompt)
    def jobs(self,session_id=None,limit=100):
        with self.connect() as db:
            query='SELECT * FROM jobs'+(' WHERE session_id=?' if session_id else '')+' ORDER BY created DESC LIMIT ?'
            return [self._job(r) for r in db.execute(query,(session_id,limit) if session_id else (limit,))]
    def claim(self):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute("SELECT * FROM jobs q WHERE q.status='queued' AND NOT EXISTS (SELECT 1 FROM jobs r WHERE r.session_id=q.session_id AND r.status='running') ORDER BY q.created,q.rowid LIMIT 1").fetchone()
            if not row:return None
            db.execute("UPDATE jobs SET status='running',started=? WHERE id=?",(stamp(),row['id']))
            self._event(db,row,dict(type='running',status='running'))
            return self._job(db.execute('SELECT * FROM jobs WHERE id=?',(row['id'],)).fetchone(),True)
    def append_event(self,identity,event):
        if not isinstance(event,dict):raise ValueError('运行事件须为对象')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE');job=db.execute('SELECT * FROM jobs WHERE id=?',(identity,)).fetchone()
            if job is None or job['status']!='running':return False
            native=event.get('native_session_id')
            if native:
                old=db.execute('SELECT native_session_id FROM sessions WHERE id=?',(job['session_id'],)).fetchone()[0]
                if old and old!=native:raise ValueError('适配器返回了不同的原生会话，拒绝静默替换')
                db.execute('UPDATE sessions SET native_session_id=?,updated=? WHERE id=?',(native,stamp(),job['session_id']))
                db.execute('UPDATE jobs SET native_session_id=? WHERE id=?',(native,identity))
            self._event(db,job,event);return True
    def finish(self,identity,status,output='',error=None,usage=None,native_session_id=None):
        if status not in ('completed','failed','cancelled','interrupted'):raise ValueError('终态无效')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE');job=db.execute('SELECT * FROM jobs WHERE id=?',(identity,)).fetchone()
            if job is None:raise ValueError('任务不存在')
            if job['status']!='running':return self._job(job)
            if job['cancel_requested']:status='cancelled';error=error or '用户请求取消'
            if status=='completed' and (not isinstance(output,str) or not output.strip()):status='failed';error='适配器未提供完整最终回复'
            if native_session_id:
                prior=db.execute('SELECT native_session_id FROM sessions WHERE id=?',(job['session_id'],)).fetchone()[0]
                if prior and prior!=native_session_id:status='failed';error='适配器试图替换已绑定的原生会话';native_session_id=prior
                db.execute('UPDATE sessions SET native_session_id=?,updated=? WHERE id=?',(native_session_id,stamp(),job['session_id']))
            db.execute('UPDATE jobs SET status=?,output=?,error=?,usage=?,native_session_id=COALESCE(?,native_session_id),finished=? WHERE id=?',
                (status,output if isinstance(output,str) else '',error,encode(usage or {}),native_session_id,stamp(),identity))
            self._event(db,job,dict(type='finished',status=status,error=error))
            return self._job(db.execute('SELECT * FROM jobs WHERE id=?',(identity,)).fetchone())
    def cancel(self,identity):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE');job=db.execute('SELECT * FROM jobs WHERE id=?',(identity,)).fetchone()
            if job is None:raise ValueError('任务不存在')
            if job['status']=='queued':db.execute("UPDATE jobs SET status='cancelled',cancel_requested=1,finished=?,error='用户请求取消' WHERE id=?",(stamp(),identity))
            elif job['status']=='running':db.execute('UPDATE jobs SET cancel_requested=1 WHERE id=?',(identity,))
            if job['status'] in ('queued','running'):self._event(db,job,dict(type='cancel_requested',status='cancelled' if job['status']=='queued' else 'running'))
            return self._job(db.execute('SELECT * FROM jobs WHERE id=?',(identity,)).fetchone())
    def recover_interrupted(self):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE');rows=db.execute("SELECT * FROM jobs WHERE status='running'").fetchall()
            for job in rows:
                db.execute("UPDATE jobs SET status='interrupted',finished=?,error='运行服务中断；未自动重放请求，请核对已产生的操作' WHERE id=?",(stamp(),job['id']))
                self._event(db,job,dict(type='interrupted',status='interrupted',automatic_replay=False))
            return len(rows)
    def events(self,job_id=None,after=0,limit=200):
        with self.connect() as db:
            query='SELECT * FROM events WHERE id>?'+(' AND job_id=?' if job_id else '')+' ORDER BY id LIMIT ?'
            return [{**dict(r),'payload':json.loads(r['payload'])} for r in db.execute(query,(after,job_id,limit) if job_id else (after,limit))]
    def counts(self):
        with self.connect() as db:return {r['status']:r['n'] for r in db.execute('SELECT status,COUNT(*) n FROM jobs GROUP BY status')}

    def goals(self):
        """Latest observed harness goal per logical session; no inferred completion."""
        with self.connect() as db:
            rows=db.execute("SELECT session_id,job_id,created,payload FROM events WHERE id IN (SELECT MAX(id) FROM events WHERE type='goal' GROUP BY session_id) ORDER BY id DESC").fetchall()
        return [{**{k:r[k] for k in ('session_id','job_id','created')},'provider':json.loads(r['payload']).get('provider'),'goal':json.loads(r['payload']).get('goal')} for r in rows]

    @staticmethod
    def validate_images(images):
        images=[] if images is None else images
        if not isinstance(images,(list,tuple)) or len(images)>8 or any(not isinstance(p,str) or not Path(p).is_absolute() for p in images):raise ValueError('images须为最多8个本机绝对路径')
        return list(images)
    def reserve_steer(self,job_id,request_id,prompt,images=None):
        if not isinstance(request_id,str) or not 1<=len(request_id)<=500:raise ValueError('补充消息request_id无效')
        if not isinstance(prompt,str) or not 1<=len(prompt)<=200000:raise ValueError('补充内容无效')
        images=self.validate_images(images)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            job=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
            if job is None:raise ValueError('任务不存在')
            old=db.execute('SELECT * FROM steering WHERE job_id=? AND request_id=?',(job_id,request_id)).fetchone()
            if old:
                if old['prompt']!=prompt or json.loads(old['images'])!=images:raise ValueError('同一补充消息ID对应不同内容')
                result=json.loads(old['result']) if old['result'] else {'status':'unknown','accepted':None,'error':'此前补充调用未取得确定回执，不自动重放'}
                return dict(reused=True,id=old['id'],result=result)
            identity=uuid.uuid4().hex
            db.execute('INSERT INTO steering VALUES (?,?,?,?,?,?,?,?)',(identity,job_id,request_id,prompt,encode(images),'sending',None,stamp()))
            self._event(db,job,dict(type='steer_requested',request_id=request_id,prompt=prompt,images=images))
            return dict(reused=False,id=identity,result=None)
    def finish_steer(self,identity,result):
        with self.connect() as db:
            row=db.execute('SELECT * FROM steering WHERE id=?',(identity,)).fetchone()
            db.execute('UPDATE steering SET status=?,result=? WHERE id=?',(result['status'],encode(result),identity))
            job=db.execute('SELECT * FROM jobs WHERE id=?',(row['job_id'],)).fetchone()
            self._event(db,job,dict(type='steer_result',request_id=row['request_id'],**result))
        return result
