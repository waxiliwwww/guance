"""One owner control surface for explicit and evaluated learning."""
import json,sqlite3,time
from pathlib import Path
from contextlib import closing
import evolution,evolution_cycle_store as cycles

def status(root):
    return {'preferences':evolution.status(root),'automatic':cycles.status(root)}

def rollback(root,request_id,automatic_only=False):
    cycles.request_cancel_pending(root,request_id,'owner_rollback')
    folder=Path(root)/'evolution';folder.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(folder/'control.sqlite')) as db:
        db.execute('CREATE TABLE IF NOT EXISTS undo(id TEXT PRIMARY KEY,route TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS cancellations(id TEXT PRIMARY KEY,created REAL NOT NULL)')
        db.execute('BEGIN IMMEDIATE');old=db.execute('SELECT route FROM undo WHERE id=?',(request_id,)).fetchone()
        if old:route=old[0]
        else:
            choices=[]
            for route,name,column in [('automatic','cycles.sqlite','rules'),('preferences','state.sqlite','rules_json')]:
                path=folder/name
                if not path.exists() or automatic_only and route!='automatic':continue
                with closing(sqlite3.connect(path)) as source:
                    source.row_factory=sqlite3.Row
                    row=source.execute('SELECT * FROM versions WHERE id=(SELECT version_id FROM current WHERE id=1)').fetchone()
                    while row and row['action']=='rollback':
                        meta=json.loads(row['validation' if route=='automatic' else 'evidence_json'])
                        undone=source.execute('SELECT parent_id FROM versions WHERE id=?',(meta['rollback_of'],)).fetchone()
                        row=source.execute('SELECT * FROM versions WHERE id=?',(undone['parent_id'],)).fetchone() if undone else None
                    if row and json.loads(row[column]):choices.append((row['created'],route))
            route=max(choices)[1] if choices else 'automatic' if automatic_only else 'preferences'
            db.execute('INSERT INTO undo VALUES (?,?)',(request_id,route))
        db.execute('INSERT OR IGNORE INTO cancellations VALUES (?,?)',(request_id,time.time()))
        db.commit()
    result=(cycles.rollback if route=='automatic' else evolution.rollback)(root,request_id=request_id)
    return {**result,'route':route}

def describe(root):
    state=status(root);auto=state['automatic'];budget=auto['budget'];prefs=state['preferences']
    rules=[r['text'] for r in prefs['rules']]
    if auto['rules']:rules.append(auto['rules']['instruction'])
    last=auto['cycles'][0] if auto['cycles'] else None
    return ('自动学习：'+('开启' if prefs['enabled'] else '关闭')+'。\n'+
        ('当前生效 '+str(len(rules))+' 条。\n'+'\n'.join('· '+r for r in rules) if rules else '目前没有启用的新规则。')+'\n'+
        ('最近一次改进：'+last['status']+'。\n' if last else '')+
        '累计模型调用 '+str(budget['used']['calls'])+'/'+str(budget['limits']['calls'])+'，用量 '+str(budget['used']['usage_units'])+'/'+str(budget['limits']['usage_units'])+'。\n发送“撤销上次学习”可撤回最新生效的改进。')


def cancelled_before(root):
    path=Path(root)/'evolution/control.sqlite'
    if not path.exists():return 0
    with closing(sqlite3.connect(path)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='cancellations'").fetchone():return 0
        return db.execute('SELECT COALESCE(MAX(created),0) FROM cancellations').fetchone()[0]
