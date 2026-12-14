"""Durable goal allowance, shared across jobs; never replenished by resubmission."""
import json
from .run_limits import validate

def _goal_key(session_id, goal):
    identity=goal.get('createdAt')
    if identity is None:identity=goal.get('objective')
    return session_id+':'+str(identity)

def _owner_command(prompt):
    if prompt.startswith('当前回复渠道：') and '\n用户消息：\n' in prompt:
        prompt=prompt.split('\n用户消息：\n',1)[1]
    return prompt.strip().split(maxsplit=1)[0].lower() if prompt.strip() else ''

def _schema(db):
    db.execute('CREATE TABLE IF NOT EXISTS goal_allowances(session_id TEXT PRIMARY KEY,limits TEXT NOT NULL,anchor TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS goal_job_bindings(job_id TEXT PRIMARY KEY,goal_key TEXT NOT NULL)')
    db.execute('CREATE TABLE IF NOT EXISTS goal_allowance_grants(id TEXT PRIMARY KEY,goal_key TEXT,before_json TEXT,after_json TEXT,authorization TEXT,created REAL)')

def _legacy_usage(db, row):
    """Recover pre-metered Codex execution from explicit native turn receipts."""
    from datetime import datetime
    from .run_limits import RunMeter
    events=[(r['type'],json.loads(r['payload'])) for r in db.execute(
        'SELECT type,payload FROM events WHERE job_id=? ORDER BY id',(row['id'],))]
    if (row['status']=='failed' and row['error']=='ValueError: Native Codex executable not found'
            and all(kind in ('queued','running','finished') for kind,_ in events)):
        return {'turns':0,'elapsed_seconds':0,'usage_units':0}
    if row['status'] not in ('completed','yielded','failed','cancelled','interrupted') or not row['started'] or not row['finished']:
        return None
    turns={e['turn_id'] for _,e in events if e.get('native_type')=='turn/started' and e.get('turn_id')}
    if not turns:return None
    meter=RunMeter()
    observed=set()
    for kind,event in events:
        if kind!='usage':continue
        data=event.get('data')
        turn=data.get('turnId') if isinstance(data,dict) else None
        if turn not in turns:continue
        value=event.get('usage') or {}
        keys=('inputTokens','cachedInputTokens','outputTokens')
        if all(type(value.get(group,{}).get(k)) is int for group in ('total','last') for k in keys):
            meter.observe(value);observed.add(turn)
    seconds=(datetime.fromisoformat(row['finished'])-datetime.fromisoformat(row['started'])).total_seconds()
    return {'turns':len(turns),'elapsed_seconds':seconds,'usage_units':meter.units if observed==turns else None}

def _used(db, session_id, key, current=None):
    bound={r['job_id'] for r in db.execute('SELECT job_id FROM goal_job_bindings WHERE goal_key=?',(key,))}
    recorded={}
    for row in db.execute("SELECT job_id,payload FROM events WHERE session_id=? AND type='goal'",(session_id,)):
        goal=json.loads(row['payload']).get('goal')
        if goal and _goal_key(session_id,goal)==key:
            recorded.setdefault(row['job_id'],set()).add(goal['status'])
    used={'turns':0,'elapsed_seconds':0,'usage_units':0};unknown=False
    for identity in (bound|recorded.keys())-{current}:
        row=db.execute('SELECT * FROM jobs WHERE id=?',(identity,)).fetchone()
        if not row:unknown=True;continue
        run=json.loads(row['usage'] or '{}').get('run')
        if not run:
            # A historical ordinary chat may merely have read an already complete
            # goal. Count missing meters only where there was execution admission.
            if identity not in bound and 'active' not in recorded.get(identity,()) and _owner_command(row['prompt'])!='/goal':
                continue
            run=_legacy_usage(db,row)
        if not run:unknown=True;continue
        for metric in used:
            value=run.get(metric)
            if value is None:unknown=True
            else:used[metric]+=value
    return used,unknown

def prepare(store, session, job, config):
    explicit=_owner_command(job['prompt'])=='/goal' or config.get('goal_intent')=='continue'
    if job.get('context_only') or not (config.get('continue_goals') or explicit):return None
    with store.connect() as db:
        goal_row=db.execute("SELECT payload FROM events WHERE session_id=? AND type='goal' ORDER BY id DESC LIMIT 1",(session['id'],)).fetchone()
        goal=json.loads(goal_row['payload']).get('goal') if goal_row else None
        if not goal or goal.get('status') not in ('active','complete','paused','blocked'):return None
        if goal.get('status')!='active' and not explicit:return None
        key=_goal_key(session['id'],goal);_schema(db)
        row=db.execute('SELECT * FROM goal_allowances WHERE session_id=?',(key,)).fetchone()
        if not row:
            db.execute('INSERT INTO goal_allowances VALUES (?,?,?)',(key,json.dumps(validate(config.get('goal_run_limits'))),job['id']))
            row=db.execute('SELECT * FROM goal_allowances WHERE session_id=?',(key,)).fetchone()
        limits=json.loads(row['limits']);used,unknown=_used(db,session['id'],key,job['id'])
        remaining=dict(limits)
        for limit,metric in [('max_turns','turns'),('max_seconds','elapsed_seconds'),('max_usage_units','usage_units')]:remaining[limit]=int(limits[limit]-used[metric])
        result={'limits':limits,'used':used,'remaining':remaining,'unknown':unknown}
        if unknown or min(remaining.values())<=0:
            if explicit:return result
            # Exhausted research never blocks an unrelated greeting/question.
            # No semantic keyword classifier, implicit grant, or Goal continuation.
            config['continue_goals']=False
            config['instructions']=config.get('instructions','')+'\n既有目标的累计额度已到限或未确认。本轮只回应当前普通对话，不接续该目标、不创建替代目标来绕过额度；确要续接时请使用 /goal，明确追加额度由运行服务记录。'
            return None
        db.execute('INSERT OR IGNORE INTO goal_job_bindings VALUES (?,?)',(job['id'],key))
        config['goal_run_limits']=remaining
        return None

def grant(store, session_id, grant_id, delta, authorization):
    """Trusted control-plane action after explicit owner approval; idempotent."""
    import math,time
    metrics={'max_turns':'turns','max_seconds':'elapsed_seconds','max_usage_units':'usage_units'}
    if not isinstance(delta,dict) or set(delta)!=set(metrics) or any(type(v) is not int or v<=0 for v in delta.values()):raise ValueError('Grant requires positive turns, seconds and usage units')
    if not isinstance(grant_id,str) or not grant_id or not isinstance(authorization,str) or not authorization.strip():raise ValueError('Grant needs a stable id and explicit authorization')
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE');_schema(db)
        goal_row=db.execute("SELECT payload FROM events WHERE session_id=? AND type='goal' ORDER BY id DESC LIMIT 1",(session_id,)).fetchone()
        goal=json.loads(goal_row['payload']).get('goal') if goal_row else None
        if not goal:raise ValueError('No existing goal to extend')
        key=_goal_key(session_id,goal)
        old=db.execute('SELECT * FROM goal_allowance_grants WHERE id=?',(grant_id,)).fetchone()
        if old:
            before=json.loads(old['before_json'])
            if old['goal_key']!=key or before.get('delta')!=delta or old['authorization']!=authorization:raise ValueError('Grant id already used with different authorization or amount')
            return {'goal_key':key,'limits':json.loads(old['after_json']),'reused':True}
        row=db.execute('SELECT * FROM goal_allowances WHERE session_id=?',(key,)).fetchone()
        if not row:raise ValueError('Existing allowance must be initialized before a grant')
        used,unknown=_used(db,session_id,key)
        if unknown:raise ValueError('Reconcile unknown usage before granting more')
        limits=json.loads(row['limits']);updated=dict(limits)
        for limit,metric in metrics.items():updated[limit]=max(limits[limit],math.ceil(used[metric]))+delta[limit]
        db.execute('UPDATE goal_allowances SET limits=? WHERE session_id=?',(json.dumps(updated),key))
        db.execute('INSERT INTO goal_allowance_grants VALUES (?,?,?,?,?,?)',(grant_id,key,json.dumps({'limits':limits,'used':used,'delta':delta}),json.dumps(updated),authorization,time.time()))
        return {'goal_key':key,'limits':updated,'used':used,'reused':False}

def limit_text(value):
    u=value['used'];l=value['limits']
    return f"这项任务的额度用完了，先停在这里。累计 {u['turns']} 轮、{round(u['elapsed_seconds'])} 秒、{u['usage_units']} 用量单位。成果已保存；要继续，需要你明确追加额度。" if not value['unknown'] else '有一段用量还没核清，先暂停这项任务。记录都留着，核清前不会重复计算。'


def deliver_pending(store):
    """Explicit developer-started jobs opt into the owner's durable channel outbox."""
    with store.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS goal_delivery(job_id TEXT PRIMARY KEY,receipt TEXT NOT NULL)')
        rows=db.execute("SELECT id,config,output,status FROM jobs WHERE status IN ('completed','yielded','failed','interrupted','cancelled') AND json_extract(config,'$.result_channels') IS NOT NULL AND id NOT IN (SELECT job_id FROM goal_delivery) ORDER BY rowid LIMIT 10").fetchall()
    if not rows:return
    import notifications
    for row in rows:
        channels=json.loads(row['config'])['result_channels']
        if not isinstance(channels,list) or not channels or any(c not in ('weixin','qq') for c in channels):raise ValueError('Invalid result_channels')
        body=row['output'] or '任务执行中断，记录已保留，需要核对后续接。'
        receipt=notifications.deliver('goal-result:'+row['id'],body,tuple(channels),history_channel='assistant')
        with store.connect() as db:db.execute('INSERT OR IGNORE INTO goal_delivery VALUES (?,?)',(row['id'],json.dumps(receipt)))
