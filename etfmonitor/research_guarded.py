"""Eight predeclared risk-control combinations; research only.

The 10% volatility target and 50% sleeve ceiling are model parameters, not the
user's loss budget or a recommended allocation. No parameter search is done.
"""
from pathlib import Path
from . import research_expansion as base
from . import research_expansion_rules as rules
from . import research_protocol as protocol

UNDERLYING={'squeeze_break':'收缩突破','ema10_40':'双均线','kama_swing':'自适应均线','obv_breakout':'量价突破'}
NEW={f'{name}_risk10{suffix}':title+'波动控制'+('冷静期' if suffix else '') for name,title in UNDERLYING.items() for suffix in ('','_cool5')}
_native_freeze=base.freeze;_native_worker=base.run_asset;_native_decide=rules.decide
_configured=False

def guarded_decide(name,bars,i,held,age,entry,extra):
    if name not in NEW:return _native_decide(name,bars,i,held,age,entry,extra)
    underlying=name.split('_risk10')[0];cool=name.endswith('_cool5')
    if cool and extra.get('was_held') and not held:extra['blocked_until']=i+5;extra['inner']={}
    extra['was_held']=held
    if not held and i<extra.get('blocked_until',-1):return 0.
    state=extra.setdefault('inner',{})
    if underlying in ('kama_swing','obv_breakout'):
        target=_native_decide(underlying,bars,i,held,age,entry,state)
    else:
        b=bars[i];c=b['close'];atr=b['atr14']
        if held:state['peak']=max(state.get('peak',entry),c)
        else:state.clear()
        if underlying=='squeeze_break':target=float(b['previous_width']<b['prior_width_median'] and c>b['high20']) if not held else float(not(c<b['ema20'] or age>=20 or c<state.get('peak',c)-3*atr))
        else:target=float(c>b['ema10']>b['ema40']) if not held else float(c>=b['ema40'])
    if not target:return target
    vol=bars[i]['vol60']
    return min(.5,.10/vol)*target if vol>0 else 0.

def freeze(snapshot):
    plan=_native_freeze(snapshot);plan.pop('id')
    plan['version']='profile-guarded-1';plan['source'][Path(__file__).name]=protocol.filehash(Path(__file__))
    plan['guarded_parameters']=dict(annual_volatility_target=.10,maximum_sleeve_fraction=.5,cooldown_bars=5,no_parameter_search=True,not_user_risk_budget=True)
    plan['id']=protocol.digest(plan);return plan

def worker(args):
    configure();return _native_worker(args)

def configure():
    global _configured
    if _configured:return
    rules.RULES.update(NEW);rules.decide=guarded_decide
    base.STRATEGIES=base.STRATEGIES+tuple(NEW);base.freeze=freeze;base.run_asset=worker;_configured=True

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--snapshot',default='datasets/research_v2');p.add_argument('--output',default='data/guarded');p.add_argument('--workers',type=int,default=4);args=p.parse_args()
    configure();base.run(args.snapshot,args.output,args.workers)
