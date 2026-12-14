"""SQLite persistence. Secrets are not stored in this database or returned by APIs."""
import json
import sqlite3
from uuid import uuid4
from contextlib import contextmanager
from pathlib import Path
from .movements import explain_observation

class Store:
    def __init__(self, directory):
        self.directory=Path(directory); self.directory.mkdir(parents=True,exist_ok=True)
        self.path=self.directory/'monitor.sqlite3'
        with self.connect() as db:
            db.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS watch_groups(name TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS watch_meta(code TEXT PRIMARY KEY,group_name TEXT NOT NULL DEFAULT '',pinned INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS research(id TEXT PRIMARY KEY,created TEXT NOT NULL,code TEXT NOT NULL,payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS strategy_pool(id TEXT PRIMARY KEY,imported_at TEXT NOT NULL,payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS watch(code TEXT PRIMARY KEY,name TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 0,mode TEXT NOT NULL DEFAULT 'both');
            CREATE TABLE IF NOT EXISTS cache(code TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS episodes(id INTEGER PRIMARY KEY,code TEXT NOT NULL,date TEXT NOT NULL,status TEXT NOT NULL,payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,code TEXT,kind TEXT NOT NULL,created TEXT NOT NULL,body TEXT NOT NULL,delivery TEXT NOT NULL,detail TEXT NOT NULL DEFAULT '',unique_key TEXT UNIQUE);
            ''')
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=15);db.row_factory=sqlite3.Row
        try:
            yield db;db.commit()
        except Exception:
            db.rollback();raise
        finally:
            db.close()
    def setting(self,key,default=None):
        with self.connect() as db:
            row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
            return json.loads(row[0]) if row else default
    def set_setting(self,key,value):
        self.set_settings({key:value})
    def set_settings(self,values):
        with self.connect() as db:
            db.executemany('INSERT OR REPLACE INTO settings VALUES (?,?)',[(key,json.dumps(value,ensure_ascii=False,allow_nan=False)) for key,value in values.items()])
    def watches(self):
        with self.connect() as db:return [dict(r) for r in db.execute('SELECT * FROM watch ORDER BY rowid')]
    def save_pool_record(self, record):
        with self.connect() as db:
            db.execute('INSERT OR IGNORE INTO strategy_pool VALUES (?,?,?)',
                (record['id'],record['imported_at'],json.dumps(record,ensure_ascii=False,allow_nan=False)))
    def pool_record(self, record_id):
        with self.connect() as db:
            row=db.execute('SELECT payload FROM strategy_pool WHERE id=?',(record_id,)).fetchone()
            return json.loads(row[0]) if row else None
    def pool_records(self):
        with self.connect() as db:
            return [json.loads(r[0]) for r in db.execute('SELECT payload FROM strategy_pool ORDER BY imported_at DESC')]
    def add(self,code,name,enabled=False,group=None):
        with self.connect() as db:
            if group is not None and (not isinstance(group,str) or (group and not db.execute('SELECT 1 FROM watch_groups WHERE name=?',(group,)).fetchone())):
                raise ValueError('分组不存在或格式无效。')
            if db.execute('SELECT COUNT(*) FROM watch').fetchone()[0]>=30:raise ValueError('首版最多监控 30 只 ETF。')
            added=db.execute('INSERT OR IGNORE INTO watch(code,name,enabled) VALUES (?,?,?)',(code,name,int(enabled))).rowcount
            if added and group is not None:db.execute('INSERT INTO watch_meta VALUES (?,?,0)',(code,group))
    def update_watch(self,code,enabled,mode):
        with self.connect() as db:
            db.execute('UPDATE watch SET enabled=?,mode=? WHERE code=?',(int(enabled),mode,code))
            if not enabled:db.execute("UPDATE events SET delivery='已取消',detail='提醒已关闭' WHERE code=? AND kind!='涨跌幅条件' AND delivery='等待发送'",(code,))
    def groups(self):
        with self.connect() as db:return [r[0] for r in db.execute('SELECT name FROM watch_groups ORDER BY rowid')]
    def metadata(self):
        with self.connect() as db:return {r['code']:dict(r) for r in db.execute('SELECT * FROM watch_meta')}
    def edit_group(self,name,new_name=None,remove=False):
        if type(remove) is not bool:raise ValueError('分组操作无效。')
        if not isinstance(name,str) or not 1<=len(name.strip())<=20:raise ValueError('分组名需为1—20字。')
        name=name.strip()
        with self.connect() as db:
            if remove:
                db.execute("UPDATE watch_meta SET group_name='' WHERE group_name=?",(name,))
                db.execute('DELETE FROM watch_groups WHERE name=?',(name,))
            elif new_name is not None:
                if not isinstance(new_name,str) or not 1<=len(new_name.strip())<=20:raise ValueError('新分组名需为1—20字。')
                new_name=new_name.strip()
                if db.execute('SELECT 1 FROM watch_groups WHERE name=?',(new_name,)).fetchone():raise ValueError('分组已存在。')
                db.execute('UPDATE watch_groups SET name=? WHERE name=?',(new_name,name))
                db.execute('UPDATE watch_meta SET group_name=? WHERE group_name=?',(new_name,name))
            else:db.execute('INSERT OR IGNORE INTO watch_groups VALUES (?)',(name,))
    def organize(self,code,group,pinned):
        if type(pinned) is not bool or not isinstance(group,str):raise ValueError('收藏设置无效。')
        with self.connect() as db:
            if not db.execute('SELECT 1 FROM watch WHERE code=?',(code,)).fetchone():raise ValueError('请先加入自选。')
            if group and not db.execute('SELECT 1 FROM watch_groups WHERE name=?',(group,)).fetchone():raise ValueError('分组不存在。')
            db.execute('INSERT OR REPLACE INTO watch_meta VALUES (?,?,?)',(code,group,int(pinned)))
    def remove(self,code):
        with self.connect() as db:
            if not db.execute('DELETE FROM watch WHERE code=?',(code,)).rowcount:return
            alerts=db.execute("SELECT value FROM settings WHERE key='price_alerts'").fetchone()
            if alerts:
                remaining=[r for r in json.loads(alerts['value']) if r['code']!=code]
                db.execute("UPDATE settings SET value=? WHERE key='price_alerts'",(json.dumps(remaining,ensure_ascii=False),))
            saved=db.execute("SELECT value FROM settings WHERE key='workbench:view'").fetchone()
            view=json.loads(saved['value']) if saved else None
            if view and code in view['codes']:
                view['codes'].remove(code)
                view['instruments']=[q for q in view['instruments'] if q['code']!=code]
                view['id']=uuid4().hex
                if len(view['codes'])==1:view['mode']='single'
                db.execute("UPDATE settings SET value=? WHERE key='workbench:view'",(json.dumps(view if view['codes'] else None,ensure_ascii=False),))
            db.execute('DELETE FROM watch_meta WHERE code=?',(code,))
            db.execute("UPDATE episodes SET status='已移除' WHERE code=? AND status='观察中'",(code,))
            db.execute('DELETE FROM settings WHERE key=?',('strategy:'+code,))
            db.execute("UPDATE events SET delivery='已取消',detail='关注项已移除' WHERE code=? AND delivery='等待发送'",(code,))
    def put_cache(self,code,value):
        with self.connect() as db:db.execute('INSERT OR REPLACE INTO cache VALUES (?,?)',(code,json.dumps(value,ensure_ascii=False)))
    def cache(self,code):
        with self.connect() as db:
            row=db.execute('SELECT value FROM cache WHERE code=?',(code,)).fetchone()
            return json.loads(row[0]) if row else {}
    def episodes(self,code=None):
        with self.connect() as db:
            rows=db.execute('SELECT * FROM episodes'+(' WHERE code=?' if code else '')+' ORDER BY id DESC', (code,) if code else ())
            return [{**dict(r),'payload':json.loads(r['payload'])} for r in rows]
    def create_episode(self,code,date,payload):
        with self.connect() as db:
            cursor=db.execute("INSERT INTO episodes(code,date,status,payload) VALUES (?,?,'观察中',?)",(code,date,json.dumps(payload,ensure_ascii=False)))
            return cursor.lastrowid
    def open_observation(self,code,date,payload,created,body):
        """Observation and its outbox record either both commit, or neither does."""
        with self.connect() as db:
            cur=db.execute("INSERT INTO episodes(code,date,status,payload) VALUES (?,?,'观察中',?)",(code,date,json.dumps(payload,ensure_ascii=False)))
            episode_id=cur.lastrowid
            event=db.execute('INSERT INTO events(code,kind,created,body,delivery,unique_key) VALUES (?,?,?,?,?,?)',
                             (code,'接近支撑',created,body,'等待发送',f'episode:{episode_id}:预警'))
            return episode_id,event.lastrowid
    def close_observation(self,id,status,created,body,push):
        with self.connect() as db:
            row=db.execute('SELECT code,status FROM episodes WHERE id=?',(id,)).fetchone()
            if not row or row['status']!='观察中':return None
            db.execute('UPDATE episodes SET status=? WHERE id=?',(status,id))
            event=db.execute('INSERT INTO events(code,kind,created,body,delivery,unique_key) VALUES (?,?,?,?,?,?)',
                             (row['code'],status,created,body,'等待发送' if push else '仅记录',f'episode:{id}:{status}'))
            return event.lastrowid
    def finish(self,id,status):
        with self.connect() as db:db.execute('UPDATE episodes SET status=? WHERE id=?',(status,id))
    def event(self,code,kind,created,body,key,delivery='待发送'):
        with self.connect() as db:
            cur=db.execute('INSERT OR IGNORE INTO events(code,kind,created,body,delivery,unique_key) VALUES (?,?,?,?,?,?)',(code,kind,created,body,delivery,key))
            return cur.lastrowid if cur.rowcount else None
    def delivery(self,id,status,detail=''):
        with self.connect() as db:db.execute('UPDATE events SET delivery=?,detail=? WHERE id=?',(status,detail,id))
    def claim_delivery(self,id):
        with self.connect() as db:
            return db.execute("UPDATE events SET delivery='发送中' WHERE id=? AND delivery='等待发送'",(id,)).rowcount==1
    def events(self,code=None):
        where,params=(' WHERE code=?',(code,)) if code is not None else ('',())
        with self.connect() as db:return [explain_observation(dict(r)) for r in db.execute('SELECT * FROM events'+where+' ORDER BY id DESC LIMIT 200',params)]
    def pending_deliveries(self):
        with self.connect() as db:return [dict(r) for r in db.execute("SELECT * FROM events WHERE delivery IN ('等待发送','发送中','待发送') ORDER BY id")]

    def save_research(self,run):
        with self.connect() as db:
            db.execute('INSERT INTO research VALUES (?,?,?,?)',(run['id'],run['created'],run['code'],json.dumps(run,ensure_ascii=False,allow_nan=False)))
    def research_run(self,id):
        with self.connect() as db:
            row=db.execute('SELECT payload FROM research WHERE id=?',(id,)).fetchone()
            return json.loads(row[0]) if row else None
    def research_list(self):
        with self.connect() as db:return [dict(r) for r in db.execute('SELECT id,created,code FROM research ORDER BY created DESC LIMIT 30')]
    def commit_strategy(self,code,sub,signals,created,push):
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',('strategy:'+code,json.dumps(sub,ensure_ascii=False,allow_nan=False)))
            for s in signals:
                db.execute('INSERT OR IGNORE INTO events(code,kind,created,body,delivery,unique_key) VALUES (?,?,?,?,?,?)',
                    (code,'策略入场候选' if s['action']=='entry' else '策略退出候选',created,s['body'],
                     '等待发送' if push else '仅记录',f"strategy:{sub['run_id']}:{sub['activated']}:{s['date']}:{s['action']}"))
