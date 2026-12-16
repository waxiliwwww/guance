"""Read-only model usage accounting and opt-in automatic-monitor spending limits."""
import json
import math
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from .market import CN, now_cn

SETTING='assistant:expense_budget'
RATES={'input':.70,'cached':.035,'output':3.50}
LUNA_RATES={'input':.035,'cached':.0035,'output':.175}
GROUP_MULTIPLIER=.5/.35
ACTIVE={'queued','running'}
MODEL_FACTORS={'gpt-6.1-sol':1,'gpt-6.2-sol':1,'gpt-6.3-astra':4}

def _root(monitor):
    return Path(os.environ.get('PERSONAL_AGENT_DATA_DIR') or os.environ.get('GUANCE_ASSISTANT_DATA_DIR') or monitor.store.directory/'assistant')

def _read_jobs(monitor):
    path=_root(monitor)/'agent-runtime/runtime.sqlite'
    if not path.exists():raise FileNotFoundError('usage ledger')
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)) as db:
        db.row_factory=sqlite3.Row
        jobs=[dict(row) for row in db.execute(
            'SELECT j.id,j.created,j.status,j.usage,s.key,s.provider,s.model,j.context_only '
            'FROM jobs j JOIN sessions s ON s.id=j.session_id ORDER BY j.created')]
        names={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        goals=[]
        if {'goal_allowances','goal_job_bindings'}<=names:
            for row in db.execute('SELECT session_id,limits FROM goal_allowances'):
                limits=json.loads(row['limits'])
                used=0
                unknown=0
                for job in db.execute(
                    'SELECT j.usage FROM goal_job_bindings b JOIN jobs j ON j.id=b.job_id WHERE b.goal_key=?',
                    (row['session_id'],)):
                    amount=json.loads(job['usage'] or '{}').get('run',{}).get('usage_units')
                    if amount is None:unknown+=1
                    else:used+=amount
                goals.append(dict(limits=limits,recorded_units=used,unknown_jobs=unknown,
                                  remaining_units=max(0,limits.get('max_usage_units',0)-used) if not unknown else None))
    return jobs,goals

def _category(key):
    if key.startswith('guance-monitor'):return '盯盘研判'
    if key=='owner-default':return '聊天与长任务'
    if key.startswith('evolution-'):return '自动学习'
    if key.startswith('acceptance-'):return '验收'
    return '其他'

def _units(usage):
    if not usage:return None
    if isinstance(usage.get('run'),dict):return None
    if 'total' in usage:
        # A final session total can span earlier jobs. Expose tokens, avoid charging it again.
        return None
    keys=('inputTokens','cacheReadTokens','outputTokens')
    if not any(k in usage for k in keys):return None
    if not all(type(usage.get(key,0)) is int and usage.get(key,0)>=0 for key in keys):return None
    return dict(zip(('input','cached','output'),(usage.get(key,0) for key in keys)))

def snapshot(monitor,now=None):
    now=now or now_cn()
    today=now.astimezone(CN).date().isoformat()
    month=today[:7]
    error=None
    try:jobs,goals=_read_jobs(monitor)
    except (sqlite3.Error,ValueError,KeyError,TypeError,OSError):
        jobs,goals=[],[]
        error='用量账本暂不可读'
    groups={}
    records=[]
    history=monitor.store.setting('assistant:price_history',{})
    for row in jobs:
        try:day=datetime.fromisoformat(row['created']).astimezone(CN).date().isoformat()
        except (ValueError,TypeError):continue
        if not day.startswith(month):continue
        category=_category(row['key'])
        try:usage=json.loads(row['usage'] or '{}')
        except (ValueError,TypeError):usage={}
        if not isinstance(usage,dict):usage={}
        units=_units(usage)
        for change in history.get(row['key'],[]):
            if datetime.fromisoformat(row['created'])<datetime.fromisoformat(change['before']):
                row['model']=change['model'];break
        if usage.get('routed_model')=='gpt-6-luna':
            row['model']='gpt-6-luna'
        rates=LUNA_RATES if row['model']=='gpt-6-luna' else RATES
        known=units is not None and (rates is LUNA_RATES or row['model'] in MODEL_FACTORS) and 'total' not in usage
        route='dsh' if units is not None else row['provider']
        cost=sum(units[k]*rates[k] for k in rates)*MODEL_FACTORS.get(row["model"],1)/1e6 if known else None
        current=row['status'] in ACTIVE
        reason='固定节点或事件研判' if category=='盯盘研判' else category
        records.append(dict(id=row['id'],time=row['created'],category=category,reason=reason,
                            provider=route,model=row['model'],status=row['status'],units=units,
                            estimated_cny=round(cost,6) if cost is not None else None,
                            in_today=day==today,active=current))
        for period in ('month','today') if day==today else ('month',):
            key=(period,category)
            summary=groups.setdefault(key,dict(period=period,category=category,jobs=0,unknown=0,
                                              estimated_low_cny=0.,estimated_high_cny=0.,active=0))
            summary['jobs']+=1
            summary['active']+=current
            if cost is None and not row.get('context_only'):summary['unknown']+=1
            elif cost is not None:
                summary['estimated_low_cny']+=cost
                summary['estimated_high_cny']+=cost*GROUP_MULTIPLIER
    totals={}
    for period in ('today','month'):
        data=[v for (p,_),v in groups.items() if p==period]
        totals[period]={key:sum(d[key] for d in data) for key in
                        ('jobs','unknown','estimated_low_cny','estimated_high_cny','active')}
    cap=monitor.store.setting(SETTING,{}).get('daily_limit_cny')
    auto=groups.get(('today','盯盘研判'),dict(jobs=0,unknown=0,estimated_high_cny=0.,estimated_low_cny=0.,active=0))
    remaining=max(0,cap-auto['estimated_high_cny']) if cap is not None and not error and not auto['unknown'] else None
    return dict(date=today,totals=totals,categories=list(groups.values()),recent=records[-30:][::-1],
                goals=goals,budget=dict(automatic_today=auto,daily_limit_cny=cap,remaining_estimated_cny=remaining,
                                      scope='仅计盯盘研判，按已记录用量估算上界；运行中的请求会继续计费'),
                monitor_enabled=monitor.store.setting('assistant:monitor',{}).get('enabled',False),
                currency='CNY',kind='estimate',error=error,
                pricing=dict(luna_per_million=LUNA_RATES,luna_reference='https://agentied.work/site/fast.runtoken.ai/',model_factors=MODEL_FACTORS,uncached_per_million=.70,cached_per_million=.035,output_per_million=3.50,
                             group_range=[.35,.5],reference='https://www.runtoken.ai/pricing',
                             checked='2026-12-14'),
                coverage='RunToken 普通上下文参考估算，Luna 使用第三方参考价。Codex 累计会话用量、Goal 无分项及缺失回执单列为未知；金额以供应商账单为准。')

def validated_budget(data):
    if not isinstance(data,dict) or set(data)!={'daily_limit_cny'}:raise ValueError('仅支持 daily_limit_cny')
    cap=data['daily_limit_cny']
    if cap is not None and (type(cap) not in (float,int) or not math.isfinite(cap) or cap<=0 or cap>10000):
        raise ValueError('每日预算须为 0 到 10000 之间的金额，或留空')
    return dict(daily_limit_cny=cap,updated=now_cn().isoformat())

def update(monitor,data):
    monitor.store.set_setting(SETTING,validated_budget(data))
    return snapshot(monitor)

def allow_automatic(monitor,now=None):
    cap=monitor.store.setting(SETTING,{}).get('daily_limit_cny')
    if cap is None:return dict(allowed=True,reason=None)
    value=snapshot(monitor,now)
    total=value['budget']['automatic_today']
    if value['error'] or total['unknown']:
        return dict(allowed=False,reason='今日部分研判用量未核清，预算保护已暂停自动研判')
    if total['estimated_high_cny']>=cap:
        return dict(allowed=False,reason='今日自动研判预算已用完')
    return dict(allowed=True,reason=None,remaining_estimated_cny=value['budget']['remaining_estimated_cny'])
