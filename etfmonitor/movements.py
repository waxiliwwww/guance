"""Watchlist-only quote observations; no order or notification side effects."""
import math
from datetime import datetime
from .market import now_cn

DEFAULTS={'strong':2.,'retreat':1.5,'rebound':1.5}
LABELS={'strong':'今日走强','retreat':'冲高回落','rebound':'低位回升'}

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
    def get(self):
        config=self.config();groups=[];events=[];unknown=[];now=now_cn()
        matches={k:[] for k in config}
        for w in self.store.watches():
            cache=self.store.cache(w['code']);q=cache.get('quote',{})
            values=None if cache.get('quote_error') else evaluate(q,now)
            if values is None:unknown.append(w['code'])
            else:
                for k,t in config.items():
                    if values[k]>=t:matches[k].append(dict(code=w['code'],name=w['name'],value=round(values[k],3)))
            events.extend(self.store.setting('movement:'+now.date().isoformat()+':'+w['code'],{}).values())
        for k,t in config.items():groups.append(dict(id=k,name=LABELS[k],threshold=t,matches=matches[k]))
        return dict(groups=groups,events=sorted(events,key=lambda x:x['time'],reverse=True),unknown=unknown,scope='仅本人自选',config=config)
