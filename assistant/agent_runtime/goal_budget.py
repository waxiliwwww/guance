"""Durable goal allowance, shared across jobs; never replenished by resubmission."""
import json
from .run_limits import validate

def prepare(store, session, job, config):
    if not config.get('continue_goals') or job.get('context_only'):return None
    with store.connect() as db:
        goal_row=db.execute("SELECT payload FROM events WHERE session_id=? AND type='goal' ORDER BY id DESC LIMIT 1",(session['id'],)).fetchone()
        goal=json.loads(goal_row['payload']).get('goal') if goal_row else None
        if not goal or goal.get('status') not in ('active','complete','paused','blocked'):return None
        if goal.get('status')!='active' and '/goal ' not in job['prompt']:return None
        key=session['id']+':'+str(goal.get('createdAt',goal.get('objective')))
        db.execute('CREATE TABLE IF NOT EXISTS goal_allowances(session_id TEXT PRIMARY KEY,limits TEXT NOT NULL,anchor TEXT NOT NULL)')
        row=db.execute('SELECT * FROM goal_allowances WHERE session_id=?',(key,)).fetchone()
        if not row:
            # Import existing jobs rather than grant a fresh allowance on upgrade.
            prior=db.execute("SELECT job_id FROM events WHERE session_id=? AND type='goal' AND json_extract(payload,'$.goal.createdAt')=? ORDER BY id LIMIT 1",(session['id'],goal.get('createdAt'))).fetchone()
            anchor=prior['job_id'] if prior else job['id']
            db.execute('INSERT INTO goal_allowances VALUES (?,?,?)',(key,json.dumps(validate(config.get('goal_run_limits'))),anchor))
            row=db.execute('SELECT * FROM goal_allowances WHERE session_id=?',(key,)).fetchone()
        limits=json.loads(row['limits']);used={'turns':0,'elapsed_seconds':0,'usage_units':0};unknown=False
        for r in db.execute("SELECT usage,status FROM jobs WHERE session_id=? AND rowid >= (SELECT rowid FROM jobs WHERE id=?) AND id!=?",(session['id'],row['anchor'],job['id'])):
            run=json.loads(r['usage'] or '{}').get('run')
            if run:
                for k in used:
                    if run.get(k) is None:unknown=True
                    else:used[k]+=run[k]
            elif r['status'] in ('failed','interrupted'):unknown=True
        remaining=dict(limits)
        for limit,metric in [('max_turns','turns'),('max_seconds','elapsed_seconds'),('max_usage_units','usage_units')]:remaining[limit]=int(limits[limit]-used[metric])
        result={'limits':limits,'used':used,'remaining':remaining,'unknown':unknown}
        if unknown or min(remaining.values())<=0:return result
        config['goal_run_limits']=remaining
        return None

def limit_text(value):
    u=value['used'];l=value['limits']
    return f"这项任务已到执行额度边界，已暂停计算。累计 {u['turns']}/{l['max_turns']} 轮、{round(u['elapsed_seconds'])}/{l['max_seconds']} 秒、{u['usage_units']}/{l['max_usage_units']} 用量单位（非金额）。成果和待办已保留；继续需要明确追加额度，重新发送任务不会重置。" if not value['unknown'] else '这项任务有一段用量未能确认，已保留记录并暂停；核清用量前不会自动重跑。'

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
