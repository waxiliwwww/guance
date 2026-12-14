"""Last successful display data, persisted separately from signal inputs."""
import copy,json,threading,time
from .market import now_cn

class ReadCache:
    def __init__(self,store=None):
        self.store=store if hasattr(store,'connect') else None;store=self.store;self.memory={};self.locks={};self.lock=threading.Lock()
        if store:
            with store.connect() as db:db.execute('CREATE TABLE IF NOT EXISTS display_cache(key TEXT PRIMARY KEY,payload TEXT NOT NULL)')
    def peek(self,key):
        if self.store:
            with self.store.connect() as db:r=db.execute('SELECT payload FROM display_cache WHERE key=?',(key,)).fetchone()
            if r:
                try:return json.loads(r[0])
                except (ValueError,TypeError):return None
        return copy.deepcopy(self.memory.get(key,{}).get('data'))
    def save(self,key,data):
        data=copy.deepcopy(data)
        for field in ('stale','refresh_error','last_attempt_at'):data.pop(field,None)
        data.setdefault('cached_at',now_cn().isoformat())
        if self.store:
            with self.store.connect() as db:db.execute('INSERT OR REPLACE INTO display_cache VALUES (?,?)',(key,json.dumps(data,ensure_ascii=False,allow_nan=False)))
        return data
    def fetch(self,key,load,ttl=30,fallback=None,accept_cached=None):
        with self.lock:lock=self.locks.setdefault(key,threading.Lock())
        with lock:
            old=self.memory.get(key)
            if old and time.monotonic()-old['at']<ttl:return copy.deepcopy(old['data'])
            try:
                data=self.save(key,load());data.update(stale=False,refresh_error='')
            except Exception as e:
                data=self.peek(key)
                if data is None and fallback:
                    data=fallback()
                    if data is not None:data=self.save(key,data)
                if data is None or (accept_cached and not accept_cached(data)):raise
                data=copy.deepcopy(data);data.update(stale=True,refresh_error=str(e),last_attempt_at=now_cn().isoformat())
            self.memory[key]=dict(at=time.monotonic(),data=data)
            return copy.deepcopy(data)
