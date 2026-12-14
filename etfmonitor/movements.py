"""Watchlist-only quote observations; no order or notification side effects."""
import json,math,re
from datetime import datetime
from .market import now_cn,session

DEFAULTS={'strong':2.,'retreat':1.5,'rebound':1.5}
LABELS={'strong':'今日走强','retreat':'冲高回落','rebound':'低位回升'}

FOLLOWUP={
    'strong':('较昨收上涨','看后续有效报价能否守住相对昨收的涨幅门槛','较昨收涨幅'),
    'retreat':('较日内高点回落','看后续有效报价的回落幅度是收窄还是继续扩大','较日内高点的回落幅度'),
    'rebound':('较日内低点回升','看后续有效报价能否守住相对日内低点的回升幅度','较日内低点的回升幅度'),
}
LEGACY_TRIGGER=re.compile(r'(?P<value>[0-9.]+)% 达到 (?P<threshold>[0-9.]+)% 观察阈值。(?P<quote>.+)')

def observation_body(rule,title,value,threshold,quote):
    basis,wait,metric=FOLLOWUP[rule]
    return '\n'.join((
        title,
        f'为什么看：{basis} {value}%，达到 {threshold}% 的观察阈值。{quote}',
        f'接下来等：{wait}。',
        f'停止跟踪：{metric}低于 {threshold}% 时结束，收盘结束当日跟踪。报价失效时暂停判断。',
    ))

def explain_observation(event):
    """Present old crossings using their saved facts without rewriting them."""
    if event['kind']!='观察条件':return event
    key=event.get('unique_key') or ''
    rule=key.rsplit(':',1)[-1]
    lines=event['body'].splitlines()
    if key.startswith('movement-crossing:') and rule in FOLLOWUP and len(lines)>=2:
        match=LEGACY_TRIGGER.fullmatch(lines[1])
        if match:return {**event,'body':observation_body(rule,lines[0],**match.groupdict())}
    return event

def evaluate(q, now=None):
    now=now or now_cn()
    try:
        stamp=datetime.fromisoformat(q['timestamp']); age=(now-stamp).total_seconds()
        if stamp.date()!=now.date() or age < -60 or (age>180 and not(now.hour>=15 and stamp.hour>=15)):return None
        p,prev,high,low=(float(q[k]) for k in ('price','previous','high','low'))
        if not all(math.isfinite(x) and x>0 for x in (p,prev,high,low)) or not low<=p<=high:return None
        return {'strong':(p/prev-1)*100,'retreat':(1-p/high)*100,'rebound':(p/low-1)*100}
    except (KeyError,ValueError,TypeError):return None

class Movements:
    def __init__(self,store):self.store=store
    def config(self):return {**DEFAULTS,**self.store.setting('movement_config',{})}
    def configure(self,data):
        if set(data)!=set(DEFAULTS) or any(type(v) not in (int,float) or not math.isfinite(v) or not .1<=v<=30 for v in data.values()):raise ValueError('三个阈值需为0.1至30之间的百分数')
        self.store.set_setting('movement_config',data)
    def observe(self,code,q,now=None):
        values=evaluate(q,now)
        if values is None:return
        config=self.config();date=q['timestamp'][:10];key='movement:'+date+':'+code
        record=self.store.setting(key,{});changed=False
        for rule,threshold in config.items():
            # First observation is explicitly not a crossing. One record per rule/day;
            # subsequent observations merge into the same event and preserve first time.
            if values[rule]<threshold:continue
            e=record.get(rule)
            if e and (e['time']>=q['timestamp'] or values[rule]<e['threshold']):continue
            record[rule]=dict(id=date+':'+code+':'+rule,code=code,rule=rule,title=LABELS[rule],
                first_time=e['first_time'] if e else q['timestamp'],time=q['timestamp'],value=round(values[rule],3),
                threshold=e['threshold'] if e else threshold,first_price=e.get('first_price',e['price']) if e else q['price'],price=q['price'],source=q.get('source','腾讯公开行情'),
                initial=True if not e else e['initial'])
            changed=True
        if changed:self.store.set_setting(key,record)
    def track_crossings(self,code,q,now):
        """Record the first observed threshold crossing per rule and trading day."""
        if not self.store.setting('assistant:monitor',{}).get('enabled') or session(now)!='intraday':return
        watch=next((w for w in self.store.watches() if w['code']==code),None)
        values=evaluate(q,now)
        if watch is None or values is None:return
        stamp=datetime.fromisoformat(q['timestamp'])
        if session(stamp)!='intraday':return
        day=stamp.date().isoformat()
        settings=self.store.setting('assistant:monitor',{})
        config=self.config()
        key=f'movement-scan:{code}'
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            old=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
            previous=json.loads(old['value']) if old else {}
            if previous.get('time') and datetime.fromisoformat(previous['time'])>=stamp:return
            current=dict(time=stamp.isoformat(),values=values,config=config,enabled_at=settings.get('updated'))
            db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)',(key,json.dumps(current,allow_nan=False)))
            if not previous or previous.get('config')!=config or previous.get('enabled_at')!=current['enabled_at']:return
            last=datetime.fromisoformat(previous['time'])
            if last.date()!=stamp.date() or not 0<(stamp-last).total_seconds()<=180:return
            for rule,threshold in config.items():
                if not previous['values'][rule]<threshold<=values[rule]:continue
                title=f"{LABELS[rule]} · {watch['name']} {code}"
                quote=f"记录价 {float(q['price']):.3f}，报价 {stamp:%H:%M:%S}。"
                body=observation_body(rule,title,f'{values[rule]:.2f}',f'{threshold:g}',quote)
                db.execute("INSERT OR IGNORE INTO events(code,kind,created,body,delivery,unique_key) VALUES (?,?,?,?,?,?)",
                           (code,'观察条件',stamp.isoformat(),body,'仅记录',f'movement-crossing:{day}:{code}:{rule}'))

    def get(self):
        config=self.config();groups=[];events=[];unknown=[];tracking={};now=now_cn()
        matches={k:[] for k in config}
        for w in self.store.watches():
            cache=self.store.cache(w['code']);q=cache.get('quote',{})
            values=None if cache.get('quote_error') else evaluate(q,now)
            tracking[w['code']]=dict(time=q.get('timestamp') if values is not None else None,conditions=[dict(id=k,name=LABELS[k],threshold=t,value=round(values[k],3) if values is not None else None,met=values[k]>=t if values is not None else None) for k,t in config.items()])
            if values is None:unknown.append(w['code'])
            else:
                for k,t in config.items():
                    if values[k]>=t:matches[k].append(dict(code=w['code'],name=w['name'],value=round(values[k],3)))
            events.extend(self.store.setting('movement:'+now.date().isoformat()+':'+w['code'],{}).values())
        for k,t in config.items():groups.append(dict(id=k,name=LABELS[k],threshold=t,matches=matches[k]))
        return dict(groups=groups,events=sorted(events,key=lambda x:x['time'],reverse=True),unknown=unknown,tracking=tracking,scope='仅本人自选',config=config)
