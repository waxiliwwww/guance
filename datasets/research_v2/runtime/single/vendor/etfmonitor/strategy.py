"""Causal daily strategy shared by research and forward monitoring."""
from copy import deepcopy
from .rules import analyze, nearby, resolve_episode

VERSION = 'daily-support-1'
DEFAULT = dict(version=VERSION, band_atr=.5, confirm_days=3, mode='pullback',
               entry='confirmed', hold_days=10, target_atr=2., commission=.0003, slippage=.0002)

def specification(values=None):
    p = {**DEFAULT, **(values or {})}
    if set(p) != set(DEFAULT) or p['version'] != VERSION:
        raise ValueError('策略版本或字段不支持。')
    if p['mode'] not in ('pullback','range','both') or p['entry'] not in ('near','confirmed'):
        raise ValueError('形态或入场方式无效。')
    for key,lo,hi in [('band_atr',.1,2),('target_atr',.5,5),('commission',0,.01),('slippage',0,.01)]:
        if type(p[key]) not in (int,float) or not lo <= p[key] <= hi:
            raise ValueError('参数超出范围：'+key)
    for key,lo,hi in [('confirm_days',1,10),('hold_days',1,60)]:
        if type(p[key]) is not int or not lo <= p[key] <= hi:
            raise ValueError('参数超出范围：'+key)
    return p

def advance(history,state,config):
    """Completed bar -> next-open plan. Position is simulated, never brokerage state."""
    p=specification(config);s=deepcopy(state);b=history[-1];signals=[]
    if len(history)<61:return s,signals
    pending=s.pop('pending',None)
    if pending:
        if pending['action']=='entry':
            s['position']={**pending,'price':b['open']*(1+p['slippage']),'fill_date':b['date'],'age':0}
        else:s.pop('position',None)
    pos=s.get('position')
    if pos:
        pos['age']+=1
        reason=('收盘跌破冻结支撑带' if b['close']<pos['stop'] else
                '收盘达到参考目标' if b['close']>=pos['price']+pos['atr']*p['target_atr'] else
                '达到最长观察持有期' if pos['age']>=p['hold_days'] else None)
        if reason:
            signal=dict(action='exit',date=b['date'],reason=reason,support=pos['support'],stop=pos['stop'],atr=pos['atr'])
            signals.append(signal);s['pending']=signal
        return s,signals
    analysis=analyze(history[:-1],p,p['mode']);episode=s.get('episode')
    if not episode:
        support=nearby(analysis,b['close'])
        if support:
            episode={**support,'date':b['date'],'atr':analysis['atr']};s['episode']=episode
    if episode:
        result=resolve_episode(episode,history,p['confirm_days'])
        enter=((p['entry']=='near' and episode['date']==b['date']) or
               (p['entry']=='confirmed' and result and result[0]=='确认'))
        if enter:
            signal=dict(action='entry',date=b['date'],support=episode['value'],stop=episode['value']-episode['width'],
                        atr=episode['atr'],reason=('收盘接近支撑' if p['entry']=='near' else '收盘企稳确认')+'：'+'、'.join(episode['labels']))
            signals.append(signal);s['pending']=signal;s.pop('episode',None)
        elif result:s.pop('episode',None)
    return s,signals

def replay(bars,config,start=60):
    state,signals={},[]
    for i in range(max(60,start),len(bars)):
        state,emitted=advance(bars[:i+1],state,config);signals.extend(emitted)
    return state,signals
