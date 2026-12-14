"""Bounded, deterministic preference learning from authenticated owner feedback.

Callers must establish owner identity before ingest(). No model or network calls.
Only short whole-message corrections in the fixed catalogue auto-apply; quoted,
external, mixed or inferred material remains reviewable evidence/candidates.
"""
from contextlib import contextmanager
from pathlib import Path
import hashlib,json,re,sqlite3,time

CATALOG={
 'concise':'日常回答简短直接，先给结论；必要依据保留，细节按需要展开。',
 'no_self_intro':'日常接话不自我介绍、不自报角色标签；本人明确询问身份时如实回答。',
 'no_profile_recital':'资料用于理解本人，不默认复述个人档案；本人明确询问相关资料时再回答。',
 'no_step_receipts':'不播报收件、处理步骤或机械回执；有可用结果、重要变化或本人必须决定时再说。',
}
PATTERNS={
 'concise':r'(?:回复|回答|说话)?(?:简短(?:一点|点|些)?|短一点|少说一点|别太长|不要太长|别长篇大论|不要长篇大论)(?:就好|就行)?',
 'no_self_intro':r'(?:别|不要|不用|不必|别再)(?:再)?(?:每次都)?(?:自我介绍|介绍自己|自报角色(?:标签)?)(?:了)?',
 'no_profile_recital':r'(?:别|不要|不用|不必|别再)(?:再)?(?:每次都)?(?:背|复述|念|重复)(?:我的|个人|用户)?(?:资料|档案|profile)(?:了)?',
 'no_step_receipts':r'(?:别|不要|不用|不必|别再)(?:再)?(?:每次都)?(?:播报|说|发|发送)?(?:处理步骤|操作步骤|处理过程|步骤回执|收件回执|机械回执|已收到|任务已接收)(?:了)?',
}
CHANNELS={'qq','weixin','owner'}

def _path(root):return Path(root).expanduser().resolve()/'evolution/state.sqlite'

@contextmanager
def _db(root):
 path=_path(root);path.parent.mkdir(parents=True,exist_ok=True)
 db=sqlite3.connect(path,timeout=20);db.row_factory=sqlite3.Row
 try:
  db.executescript('''PRAGMA journal_mode=WAL;
   CREATE TABLE IF NOT EXISTS records(id INTEGER PRIMARY KEY,source TEXT NOT NULL,message_id TEXT NOT NULL,sha256 TEXT NOT NULL,text TEXT NOT NULL,kind TEXT NOT NULL,classification TEXT NOT NULL,keys_json TEXT NOT NULL,version_id INTEGER,created REAL NOT NULL,UNIQUE(source,message_id));
   CREATE TABLE IF NOT EXISTS versions(id INTEGER PRIMARY KEY,parent_id INTEGER,rules_json TEXT NOT NULL,evidence_json TEXT NOT NULL,action TEXT NOT NULL,created REAL NOT NULL);
   CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY CHECK(id=1),enabled INTEGER NOT NULL);
   INSERT OR IGNORE INTO settings VALUES(1,1);
   CREATE TABLE IF NOT EXISTS switches(id TEXT PRIMARY KEY,enabled INTEGER NOT NULL,result TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS rollbacks(id TEXT PRIMARY KEY,result TEXT NOT NULL);
   CREATE TABLE IF NOT EXISTS current(id INTEGER PRIMARY KEY CHECK(id=1),version_id INTEGER);
   INSERT OR IGNORE INTO current VALUES(1,NULL);''')
  db.execute('BEGIN IMMEDIATE');yield db;db.commit()
 except Exception:db.rollback();raise
 finally:db.close()

def _current(db):
 identity=db.execute('SELECT version_id FROM current WHERE id=1').fetchone()[0]
 return db.execute('SELECT * FROM versions WHERE id=?',(identity,)).fetchone() if identity else None

def _classify(text):
 # Whole-message allowlist: a correction beside a permission/trading request is
 # a candidate too. No substring extraction from quoted or external material.
 if len(text)>240 or re.search(r'["\'“”「」『』《》`<>]|https?://|(?:用户|助手|角色|示例|网页|引用)[:：]',text):return []
 clauses=[x.strip() for x in re.split(r'[，,。；;！!\n]+',text.strip()) if x.strip()]
 if not 1<=len(clauses)<=4:return []
 found=[]
 for clause in clauses:
  clause=re.sub(r'^(?:(?:以后|今后|默认|请|麻烦|我希望你|记住|还有|而且|并且|也)(?:都|要)?[：:\s]*)+','',clause)
  key=next((key for key,pattern in PATTERNS.items() if re.fullmatch(pattern,clause,re.I)),None)
  if not key:return []
  found.append(key)
 return sorted(set(found))

def _record(root,source,message_id,text,kind,allow_apply):
 if not isinstance(message_id,str) or not 1<=len(message_id)<=500:raise ValueError('Stable message_id required')
 if not isinstance(text,str) or not text.strip():raise ValueError('Nonempty authentic feedback/evidence required')
 sha=hashlib.sha256(text.encode()).hexdigest();keys=_classify(text) if allow_apply else []
 with _db(root) as db:
  previous=db.execute('SELECT * FROM records WHERE source=? AND message_id=?',(source,message_id)).fetchone()
  if previous:
   if previous['sha256']!=sha:raise ValueError('Message id already refers to different content')
   return {**dict(previous),'reused':True}
  current=_current(db);rules=json.loads(current['rules_json']) if current else {};version=current['id'] if current else None
  enabled=bool(db.execute('SELECT enabled FROM settings WHERE id=1').fetchone()[0])
  if allow_apply and not enabled:keys=[]
  classification='ignored_disabled' if allow_apply and not enabled else 'candidate';new_rules={**rules,**{key:CATALOG[key] for key in keys}}
  if keys:
   classification='applied' if new_rules!=rules else 'already_active'
   if new_rules!=rules:
    cursor=db.execute('INSERT INTO versions(parent_id,rules_json,evidence_json,action,created) VALUES (?,?,?,?,?)',(version,json.dumps(new_rules,ensure_ascii=False),json.dumps({'source':source,'message_id':message_id,'sha256':sha}),'apply',time.time()))
    version=cursor.lastrowid;db.execute('UPDATE current SET version_id=? WHERE id=1',(version,))
  cursor=db.execute('INSERT INTO records(source,message_id,sha256,text,kind,classification,keys_json,version_id,created) VALUES (?,?,?,?,?,?,?,?,?)',(source,message_id,sha,'' if classification=='ignored_disabled' else text[:4000],kind,classification,json.dumps(keys),version,time.time()))
  return {**dict(db.execute('SELECT * FROM records WHERE id=?',(cursor.lastrowid,)).fetchone()),'reused':False}

def ingest(root,channel,message_id,text):
 if channel not in CHANNELS:raise ValueError('Only authenticated owner channels can supply feedback')
 if not isinstance(message_id,str) or not 1<=len(message_id)<=500:raise ValueError('Stable message_id required')
 if not isinstance(text,str) or not text.strip():raise ValueError('Nonempty authentic feedback/evidence required')
 # Learning candidates are feedback, not a second transcript of every greeting.
 # Cues only determine whether to retain a candidate; they never authorize rules.
 cue=r'别|不要|不用|不必|我希望|我喜欢|我不喜欢|偏好|纠正|不对|错了|说过|机械|生硬|AI味|人设|直白|谁懂|停在|太长|啰嗦|以后|今后|默认|记住|自我介绍|步骤回执|收件回执|(?:回复|回答|说话).{0,20}(?:长|短|风格|语气|口吻|自然)'
 if not _classify(text) and not re.search(cue,text,re.I):
  return {'classification':'ignored_not_feedback','reused':False}
 return _record(root,channel,message_id,text,'owner_feedback',True)

def record_evidence(root,source,event_id,text,kind='error'):
 if kind not in ('error','verification','inference','code','strategy'):raise ValueError('Unsupported evidence kind')
 if not isinstance(source,str) or not 1<=len(source)<=100:raise ValueError('Evidence source required')
 return _record(root,'evidence:'+source,event_id,text,kind,False)

def context(root):
 if not _path(root).exists():return ''
 with _db(root) as db:
  row=_current(db);rules=json.loads(row['rules_json']) if row else {}
  if not rules:return ''
  return '已从本人明确纠正中启用的表达偏好（只影响表达，不改变事实、权限、预算或策略门槛）：\n'+'\n'.join(CATALOG[key] for key in CATALOG if key in rules)

def status(root):
 if not _path(root).exists():return {'enabled':True,'active_version':None,'rules':[],'records':[],'versions':[]}
 with _db(root) as db:
  row=_current(db);rules=json.loads(row['rules_json']) if row else {}
  records=[dict(r) for r in db.execute('SELECT * FROM records ORDER BY id DESC LIMIT 20')]
  versions=[dict(r) for r in db.execute('SELECT * FROM versions ORDER BY id DESC LIMIT 10')]
  return {'enabled':bool(db.execute('SELECT enabled FROM settings WHERE id=1').fetchone()[0]),'active_version':row['id'] if row else None,'rules':[{'key':k,'text':CATALOG[k]} for k in CATALOG if k in rules],'records':records,'versions':versions}

def rollback(root,request_id=None):
 with _db(root) as db:
  if request_id is not None:
   if not isinstance(request_id,str) or not 1<=len(request_id)<=600:raise ValueError('Invalid rollback request id')
   prior=db.execute('SELECT result FROM rollbacks WHERE id=?',(request_id,)).fetchone()
   if prior:return {**json.loads(prior['result']),'reused':True}
  row=_current(db)
  if not row or not json.loads(row['rules_json']):
   result={'rolled_back':False,'active_version':row['id'] if row else None}
   if request_id is not None:db.execute('INSERT INTO rollbacks VALUES (?,?)',(request_id,json.dumps(result)))
   return result
  parent=db.execute('SELECT * FROM versions WHERE id=?',(row['parent_id'],)).fetchone() if row['parent_id'] else None
  rules=parent['rules_json'] if parent else '{}';parent_id=parent['parent_id'] if parent else None
  cursor=db.execute('INSERT INTO versions(parent_id,rules_json,evidence_json,action,created) VALUES (?,?,?,?,?)',(parent_id,rules,json.dumps({'rollback_of':row['id']}),'rollback',time.time()))
  db.execute('UPDATE current SET version_id=? WHERE id=1',(cursor.lastrowid,))
  result={'rolled_back':True,'active_version':cursor.lastrowid,'rollback_of':row['id']}
  if request_id is not None:db.execute('INSERT INTO rollbacks VALUES (?,?)',(request_id,json.dumps(result)))
  return result

def set_enabled(root,enabled,request_id):
 if type(enabled) is not bool or not isinstance(request_id,str) or not 1<=len(request_id)<=600:raise ValueError('Boolean switch and stable request id required')
 with _db(root) as db:
  previous=db.execute('SELECT * FROM switches WHERE id=?',(request_id,)).fetchone()
  if previous:
   if bool(previous['enabled'])!=enabled:raise ValueError('Switch id already used for different setting')
   return {**json.loads(previous['result']),'reused':True}
  db.execute('UPDATE settings SET enabled=? WHERE id=1',(int(enabled),))
  result={'enabled':enabled,'reused':False}
  db.execute('INSERT INTO switches VALUES (?,?,?)',(request_id,int(enabled),json.dumps(result)))
  return result
