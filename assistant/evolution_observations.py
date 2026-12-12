"""Public execution outcomes as evidence for improvement, without model calls.

First observation begins at the current event tail. Old evidence is imported
explicitly by immutable file digest, never by replaying old model trajectories.
"""
from contextlib import contextmanager,closing
import hashlib,json,sqlite3,time,uuid
from pathlib import Path


@contextmanager
def connection(root):
    folder=Path(root)/'evolution';folder.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(folder/'observations.sqlite',timeout=20);db.row_factory=sqlite3.Row
    try:
        db.executescript('''
          CREATE TABLE IF NOT EXISTS collector_cursor(name TEXT PRIMARY KEY,event_id INTEGER NOT NULL);
          CREATE TABLE IF NOT EXISTS observations(event_id INTEGER PRIMARY KEY,job_id TEXT NOT NULL,
            session_id TEXT NOT NULL,status TEXT NOT NULL,public_result TEXT NOT NULL,
            error TEXT NOT NULL,usage TEXT NOT NULL,source_created TEXT,recorded REAL NOT NULL);
          CREATE TABLE IF NOT EXISTS imported_evidence(sha256 TEXT PRIMARY KEY,path TEXT NOT NULL,
            label TEXT NOT NULL,recorded REAL NOT NULL);
          CREATE TABLE IF NOT EXISTS lessons(id TEXT PRIMARY KEY,session_id TEXT NOT NULL,
            job_id TEXT NOT NULL,text TEXT NOT NULL,source_status TEXT NOT NULL,
            public_result TEXT NOT NULL,evidence_path TEXT NOT NULL,evidence_sha256 TEXT NOT NULL,
            state TEXT NOT NULL,recorded REAL NOT NULL);
        ''')
        yield db;db.commit()
    except Exception:db.rollback();raise
    finally:db.close()


def public_usage(raw):
    value=json.loads(raw or '{}');run=value.get('run',{})
    return {key:run[key] for key in ('turns','elapsed_seconds','usage_units','unit')
            if key in run and isinstance(run[key],(int,float,str)) and not isinstance(run[key],bool)}


def collector(root):
    root=Path(root).resolve();source=root/'agent-runtime/runtime.sqlite'
    if not source.is_file():return {'state':'unavailable','collected':0}
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True,timeout=20)) as runtime,connection(root) as db:
        runtime.row_factory=sqlite3.Row
        db.execute('BEGIN IMMEDIATE')
        cursor=db.execute("SELECT event_id FROM collector_cursor WHERE name='runtime'").fetchone()
        if cursor is None:
            tail=runtime.execute('SELECT COALESCE(MAX(id),0) FROM events').fetchone()[0]
            db.execute("INSERT INTO collector_cursor VALUES ('runtime',?)",(tail,))
            summary={'state':'initialized_at_tail','cursor':tail,'scanned':0,'collected':0}
        else:
            # Read only public terminal metadata/output. Never load event payload,
            # tools, reasoning, messages, prompts or conversation attachments.
            rows=runtime.execute("SELECT e.id,e.job_id,e.session_id,e.created,j.status,j.output,j.error,j.usage FROM events e JOIN jobs j ON j.id=e.job_id WHERE e.id>? AND e.type IN ('finished','interrupted') ORDER BY e.id LIMIT 50",(cursor[0],)).fetchall()
            count=0
            for row in rows:
                if row['status'] not in ('failed','interrupted','yielded'):continue
                count+=db.execute('INSERT OR IGNORE INTO observations VALUES (?,?,?,?,?,?,?,?,?)',
                    (row['id'],row['job_id'],row['session_id'],row['status'],(row['output'] or '')[:2000],
                     (row['error'] or '')[:500],json.dumps(public_usage(row['usage'])),row['created'],time.time())).rowcount
            last=rows[-1]['id'] if rows else cursor[0]
            db.execute("UPDATE collector_cursor SET event_id=? WHERE name='runtime'",(last,))
            summary={'state':'collected','cursor':last,'scanned':len(rows),'collected':count}
    # SQLite is authoritative; replaceable status file is only a readout.
    path=root/'evolution/observations-status.json';tmp=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    tmp.write_text(json.dumps({**summary,'updated':time.time(),'verification_status':'not_inferred'},ensure_ascii=False,indent=2),encoding='utf8');tmp.replace(path)
    return summary


def read_recent(root,limit=10):
    if type(limit) is not int or not 1<=limit<=50:raise ValueError('limit must be 1..50')
    with connection(root) as db:
        return [{**dict(row),'usage':json.loads(row['usage']),'verification_status':'not_inferred'}
                for row in db.execute('SELECT * FROM observations ORDER BY event_id DESC LIMIT ?',(limit,))]


def read_lessons(root,limit=10):
    if type(limit) is not int or not 1<=limit<=50:raise ValueError('limit must be 1..50')
    with connection(root) as db:
        return [{**dict(row),'verification_status':'not_inferred'}
                for row in db.execute('SELECT * FROM lessons ORDER BY recorded DESC,id LIMIT ?',(limit,))]


def read_imported_evidence(root,limit=10):
    if type(limit) is not int or not 1<=limit<=50:raise ValueError('limit must be 1..50')
    with connection(root) as db:
        return [{**dict(row),'verification_status':'not_inferred'}
                for row in db.execute('SELECT * FROM imported_evidence ORDER BY recorded DESC,sha256 LIMIT ?',(limit,))]


def read_state(root,limit=10):
    return {'observations':read_recent(root,limit),'lessons':read_lessons(root,limit),
            'evidence':read_imported_evidence(root,limit),'promotion':'none'}


def import_evidence(root,path,sha256,label='existing verification evidence'):
    root=Path(root).resolve();path=(root/path).resolve()
    if not path.is_relative_to(root) or not path.is_file():raise ValueError('Evidence must exist within private instance')
    actual=hashlib.sha256(path.read_bytes()).hexdigest()
    if actual!=sha256:raise ValueError('Evidence digest mismatch')
    if not isinstance(label,str) or not 1<=len(label)<=300:raise ValueError('Invalid evidence label')
    with connection(root) as db:
        inserted=db.execute('INSERT OR IGNORE INTO imported_evidence VALUES (?,?,?,?)',
                            (actual,path.relative_to(root).as_posix(),label,time.time())).rowcount
    return {'sha256':actual,'reused':not bool(inserted),'verification_status':'not_inferred'}


def record_lesson(root,session_id,job_id,text,evidence_path=''):
    """Untrusted candidate only. A model's reflection is never verification."""
    if not isinstance(session_id,str) or not session_id.strip():raise ValueError('Explicit session_id required')
    if not isinstance(text,str) or not 1<=len(text.strip())<=1500:raise ValueError('Lesson must be 1..1500 characters')
    root=Path(root).resolve();source=root/'agent-runtime/runtime.sqlite'
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True,timeout=20)) as runtime:
        runtime.row_factory=sqlite3.Row
        row=runtime.execute('SELECT session_id,status,output FROM jobs WHERE id=?',(job_id,)).fetchone()
    if not row or row['session_id']!=session_id:raise ValueError('Source job does not belong to this session')
    if row['status'] not in ('completed','failed','interrupted','cancelled','yielded'):raise ValueError('Source job must have ended')
    relative='';sha=''
    if evidence_path:
        path=(root/evidence_path).resolve()
        if not path.is_relative_to(root) or not path.is_file():raise ValueError('Evidence must exist within private instance')
        relative=path.relative_to(root).as_posix();sha=hashlib.sha256(path.read_bytes()).hexdigest()
    identity=hashlib.sha256(json.dumps([session_id,job_id,text.strip()],ensure_ascii=False).encode()).hexdigest()
    with connection(root) as db:
        previous=db.execute('SELECT evidence_path,evidence_sha256 FROM lessons WHERE id=?',(identity,)).fetchone()
        if previous and tuple(previous)!=(relative,sha):raise ValueError('Same lesson references changed evidence; inspect original receipt')
        inserted=db.execute('INSERT OR IGNORE INTO lessons VALUES (?,?,?,?,?,?,?,?,?,?)',
                            (identity,session_id,job_id,text.strip(),row['status'],(row['output'] or '')[:2000],relative,sha,'candidate',time.time())).rowcount
    return {'id':identity,'state':'candidate','reused':not bool(inserted),'verification_status':'not_inferred','source_job_id':job_id}
