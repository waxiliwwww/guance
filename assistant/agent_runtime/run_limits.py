"""Per-run continuation bounds. Yield preserves the native goal; it is not completion."""
import time
DEFAULTS={'max_turns':3,'max_seconds':600,'max_usage_units':100000,'check_in_seconds':45}
def validate(value=None):
    value={} if value is None else value
    if not isinstance(value,dict) or set(value)-set(DEFAULTS):raise ValueError('Invalid goal_run_limits')
    result={**DEFAULTS,**value}
    if any(type(v) is not int or v<1 for v in result.values()):raise ValueError('Run limits must be positive integers')
    return result

class RunMeter:
    def __init__(self,limits=None):self.limits=validate(limits);self.started=time.monotonic();self.turns=0;self.units=0;self.previous=None;self.known=False
    def observe(self,usage):
        total=usage.get('total',{});last=usage.get('last',{})
        keys=('inputTokens','cachedInputTokens','outputTokens')
        if not all(type(total.get(k)) is int and type(last.get(k)) is int for k in keys):return
        now=tuple(total[k] for k in keys)
        if now==self.previous:return
        if self.previous is None or any(a<b for a,b in zip(now,self.previous)):
            charge=last['inputTokens']-last['cachedInputTokens']+last['outputTokens']
        else:charge=(now[0]-self.previous[0])-(now[1]-self.previous[1])+(now[2]-self.previous[2])
        self.units+=max(0,charge);self.previous=now;self.known=True
    def snapshot(self):return {'turns':self.turns,'elapsed_seconds':round(time.monotonic()-self.started,3),'usage_units':self.units if self.known else None,'unit':'uncached_input_plus_output_tokens_not_currency','limits':self.limits}
    def boundary(self):
        s=self.snapshot()
        if self.turns>=self.limits['max_turns']:return '本轮连续执行轮次已到上限'
        if s['elapsed_seconds']>=self.limits['max_seconds']:return '本轮执行时间已到上限'
        if self.known and self.units>=self.limits['max_usage_units']:return '本轮模型用量已到上限'
        return None
