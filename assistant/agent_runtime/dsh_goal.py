"""Resolve DSH Goal starts against the same logical budget used by Codex."""
from .goal_budget import _goal_key, _owner_command, _schema, _used
from .run_limits import validate
import json

def prepare(store, session, job, config):
    config.pop('dsh_goal', None)
    if _owner_command(job['prompt']) != '/goal' or job.get('context_only'):
        return None
    prompt=job['prompt'].split('\n用户消息：\n',1)[-1]
    parts=prompt.strip().split(maxsplit=1)
    requested=parts[1] if len(parts)>1 else ''
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        _schema(db)
        row=db.execute("SELECT payload FROM events WHERE session_id=? AND type='goal' ORDER BY id DESC LIMIT 1",(session['id'],)).fetchone()
        prior=json.loads(row['payload']).get('goal') if row else None
        if requested.lower() in ('','clear','pause','edit','new'):
            return '用 /goal 目标 开始任务，或 /goal resume 续接原目标。停止用“停止当前任务”。'
        resume=requested.lower()=='resume'
        existing=bool(prior and prior.get('status')!='complete')
        if resume and not existing:
            return '当前没有待续接的目标。'
        identity=prior if existing else {'createdAt':'dsh:'+job['id'],'objective':requested}
        # Explicit edits keep the old goal identity and allowance.
        objective=identity['objective']
        if existing and requested.lower().startswith('edit '):
            objective=requested[5:].strip()
            if not objective:return '请写出更新后的目标。'
        elif existing and not resume and requested!=objective:
            return '这个会话还有一个未完成的目标。发送 /goal resume 继续原目标，或用 /goal edit 新目标 修改任务并沿用剩余额度。'
        elif not existing and requested.lower().startswith('edit '):
            return '当前没有可编辑的目标，请用 /goal 目标 开始。'
        key=_goal_key(session['id'],identity)
        default_limits=validate(config.get('goal_run_limits'))
        db.execute('INSERT OR IGNORE INTO goal_allowances VALUES (?,?,?)',(key,json.dumps(default_limits),job['id']))
        limits=json.loads(db.execute('SELECT limits FROM goal_allowances WHERE session_id=?',(key,)).fetchone()['limits'])
        used,unknown=_used(db,session['id'],key,job['id'])
        mapping={'max_turns':'turns','max_seconds':'elapsed_seconds','max_usage_units':'usage_units'}
        remaining={limit:int(limits[limit]-used[metric]) for limit,metric in mapping.items()}
        if unknown or min(remaining.values())<=0:
            return dict(used=used,limits=limits,unknown=unknown)
        db.execute('INSERT OR IGNORE INTO goal_job_bindings VALUES (?,?)',(job['id'],key))
        record={**identity,'objective':objective,'status':'active'}
        store._event(db,job,{'type':'goal','goal':record})
        config['dsh_goal']={'identity':record,'remaining':remaining,'used':used,'limits':limits}
    return None
