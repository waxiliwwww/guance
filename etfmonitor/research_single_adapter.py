"""Frozen 24-rule adapter. The original loader, features and ledger stay intact.

Imports are resolved inside a private module graph: the historical ledger's
sys.path insertion and strategy monkeypatch never affect the running app.
"""
import builtins
import hashlib
import json
import math
import sys
import tempfile
import types
from datetime import date
from pathlib import Path

VERSION = 'single-etf-frozen-1'
SINGLE_RULES = ('ema10_40', 'donchian55_20', 'keltner_break', 'boll_break',
    'rsi2_trend', 'rsi2_unfiltered', 'rsi14_rebound', 'boll20', 'zscore_trend',
    'three_down_trend', 'ibs_reversal', 'range_rsi', 'squeeze_break',
    'dual_momentum', 'trend_pullback', 'adaptive_efficiency', 'wf_select',
    'regime_switch', 'boll_reentry', 'turtle_soup', 'connors_reversal',
    'trend_vote', 'vol_target_trend', 'regression_trend')
SINGLE_CONTROLS = ('buy_hold',)
DEPENDENCIES = {'numpy': '2.5.5', 'pandas': '3.1.2'}
RUNTIME_HASHES = {
    'backtest.py': '1ee73e9e77acdbc660475e83d322d0fbf53e738c4ad9c62f1e94e2bdf6265301',
    'rules.py': 'f32127a7b5fbd80111ae8530c1f39fd5d23ff4a8c8e6582bf470071a4a3c599c',
    'extensions.py': '27e2f6fbc7cfa974f6771c2a3c83ace3ab44f70042815bb334126f80e7d5d825',
    'protocol.json': 'faf76fcadc23345bd09b5c0539309f8428ddebfb855dd0dc178e6e0cd92c80c4',
    'extension-protocol.json': '9d6e6e75e49557cd44249fab5ce7d7941948326980988a52bed00d2a9fae893f',
    'vendor/etfmonitor/strategy.py': '89f366b609197095dcf22ec45bce3871ec47d1db2cb096d34f84908a464acb7d',
    'vendor/etfmonitor/rules.py': '982fd128a671a73d3705ca16c3d427b354d0bc9785c070e152b5dc4dfaad3629',
}
PREFIX = 'runtime/single/'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def child(root, name):
    root = Path(root).resolve(); path = (root / name).resolve()
    if not path.is_relative_to(root):raise ValueError('快照文件不能超出快照目录')
    return path


def frozen_bytes(root, manifest, name):
    content = child(root, name).read_bytes()
    if hashlib.sha256(content).hexdigest() != manifest['files'].get(name):
        raise ValueError('执行期间快照文件变化: ' + name)
    return content


def install_runtime(root):
    """Copy audited original bytes; merge the returned map into manifest.files."""
    bundled = Path(__file__).with_name('research_single_runtime'); files = {}
    for name, expected in RUNTIME_HASHES.items():
        content = (bundled / name).read_bytes()
        if hashlib.sha256(content).hexdigest() != expected:
            raise ValueError('发行包固定源码哈希变化: ' + name)
        relative = PREFIX + name; destination = child(root, relative)
        if destination.exists() and destination.read_bytes() != content:
            raise ValueError('拒绝覆盖不同的快照执行器: ' + relative)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content); files[relative] = expected
    return files


def dependency_versions():
    return {name:builtins.__import__(name).__version__ for name in DEPENDENCIES}


def validate_runtime(root, manifest):
    actual = dependency_versions()
    for name, expected in DEPENDENCIES.items():
        if actual[name] != expected:
            raise ValueError('固定执行器依赖版本不一致: '+name+'=='+expected)
    for name, expected in RUNTIME_HASHES.items():
        relative = PREFIX + name
        if manifest['files'].get(relative) != expected:
            raise ValueError('未注册或未冻结的单标的执行器: ' + relative)
        frozen_bytes(root, manifest, relative)
    return dict(version=VERSION, files={PREFIX+k:v for k,v in RUNTIME_HASHES.items()},
                dependencies=actual)


def runtime(root, manifest):
    """Create an isolated import graph, preserving the reviewed source bytes."""
    validate_runtime(root, manifest)
    real_import = builtins.__import__
    modules = {}
    package = types.ModuleType('_guance_single_vendor')
    private_sys = types.ModuleType('sys'); private_sys.__dict__.update(sys.__dict__)
    private_sys.path = list(sys.path)

    def local_import(name, globals=None, locals=None, fromlist=(), level=0):
        if level == 1 and name == 'rules':return modules['vendor_rules']
        if name == 'sys':return private_sys
        if name in ('backtest', 'rules'):return modules[name]
        if name == 'etfmonitor.strategy':return modules['vendor_strategy'] if fromlist else package
        if name == 'etfmonitor.rules':return modules['vendor_rules'] if fromlist else package
        return real_import(name, globals, locals, fromlist, level)

    def execute(key, filename):
        module = types.ModuleType('_guance_single_' + key)
        module.__file__ = str(child(root, PREFIX+filename))
        module.__package__ = '_guance_single_vendor'
        module.__dict__['__builtins__'] = {**vars(builtins), '__import__':local_import}
        modules[key] = module
        exec(compile(frozen_bytes(root,manifest,PREFIX+filename),module.__file__,'exec'),module.__dict__)
        return module

    package.rules = execute('vendor_rules', 'vendor/etfmonitor/rules.py')
    package.strategy = execute('vendor_strategy', 'vendor/etfmonitor/strategy.py')
    bt = execute('backtest', 'backtest.py')
    if bt.P != json.loads(frozen_bytes(root,manifest,PREFIX+'protocol.json')):
        raise ValueError('执行期间固定协议变化')
    execute('rules', 'rules.py')
    extension = execute('extensions', 'extensions.py')
    protocol = json.loads(frozen_bytes(root,manifest,PREFIX+'extension-protocol.json'))
    if extension.EXT != protocol['new_strategies']:
        raise ValueError('执行期间扩展协议变化')
    if set(SINGLE_RULES) != (set(bt.P['strategies'])-{'buy_hold'}) | set(extension.EXT):
        raise ValueError('固定规则目录与原协议不一致')
    return bt


def _raw(root, manifest, code):
    asset = manifest['assets'][code]
    if asset.get('type') != 'ETF':raise ValueError('此固定执行器只支持ETF: '+code)
    data = json.loads(frozen_bytes(root,manifest,asset['file']))
    raw = data['series']['raw']
    if data.get('code') != code or not raw:raise ValueError('原始日线代码不匹配或为空: '+code)
    dates = [r['date'] for r in raw]
    if dates != sorted(set(dates)):raise ValueError('原始日线重复或乱序: '+code)
    for row in raw:
        date.fromisoformat(row['date'])
        if row.get('price_basis') != 'day' or row['date'] > manifest['cutoff']:
            raise ValueError('必须使用截止日内的完整未复权日线: '+code)
        if any(type(row[k]) not in (int,float) or not math.isfinite(row[k]) or row[k]<=0 for k in ('open','close','high','low')):
            raise ValueError('原始价格无效: '+code)
        if row['high']<max(row['open'],row['close']) or row['low']>min(row['open'],row['close']) or type(row['volume']) not in (int,float) or not math.isfinite(row['volume']) or row['volume']<0:
            raise ValueError('原始OHLC或成交量无效: '+code)
    return data, raw


def _actions(actions, code):
    if code not in actions or not isinstance(actions[code],dict):raise ValueError('缺少公司行动资料: '+code)
    value = actions[code]
    if not isinstance(value.get('splits'),list) or not isinstance(value.get('dividends'),list):
        raise ValueError('公司行动必须明确拆分与分红列表: '+code)
    for event in value['splits']:
        date.fromisoformat(event['date'])
        if type(event['ratio']) not in (int,float) or not math.isfinite(event['ratio']) or event['ratio']<=0:
            raise ValueError('拆分比例无效: '+code)
    for event in value['dividends']:
        if date.fromisoformat(event['pay'])<date.fromisoformat(event['ex']) or type(event['cash_per_share']) not in (int,float) or not math.isfinite(event['cash_per_share']) or event['cash_per_share']<0:
            raise ValueError('现金分红无效: '+code)
    return value


def validate_actions(raw, action, code=''):
    """Reject action combinations the frozen single ledger cannot represent.

    Match its actual adjacent-quote effective windows; this check does not
    calculate returns, adjust prices or silently repair the frozen formula.
    """
    for previous,current in zip(raw,raw[1:]):
        split=any(previous['date']<=e['date']<current['date'] for e in action['splits'])
        dividend=any(previous['date']<e['ex']<=current['date'] and e['cash_per_share']>0 for e in action['dividends'])
        if split and dividend:
            raise ValueError('固定单ETF账本不支持同生效区间拆并与现金分红: '+code+' '+current['date'])


def compute(root, plan, cell):
    """One fixed rule, one ETF sleeve, one cost and one requested window."""
    root = Path(root); manifest = json.loads((root/'manifest.json').read_text(encoding='utf-8'))
    if digest(manifest) != plan['snapshot_sha256']:raise ValueError('执行期间快照清单变化')
    if cell['strategy'] not in SINGLE_RULES+SINGLE_CONTROLS:raise ValueError('单标的规则未注册')
    if type(cell['stress']) is not bool:raise ValueError('成本场景无效')
    capital = plan['capital_per_pair']; start,end = cell['window']['start'],cell['window']['end']
    if type(capital) not in (int,float) or not math.isfinite(capital) or capital<=0:raise ValueError('每组资金须为有限正数')
    if date.fromisoformat(start)>date.fromisoformat(end) or end>manifest['cutoff']:raise ValueError('研究区间超出快照')
    bt = runtime(root,manifest)
    actions = json.loads(frozen_bytes(root,manifest,manifest['actions']))
    code = cell['code']; dataset,raw = _raw(root,manifest,code)
    _,master = _raw(root,manifest,manifest['bond'])
    action = _actions(actions,code)
    validate_actions(raw,action,code)
    dates = [r['date'] for r in master if start<=r['date']<=end]
    if len(dates)<2 or master[-1]['date']<end:raise ValueError('主交易日历缺少请求区间数据')
    observed = {r['date'] for r in raw}; calendar = {r['date'] for r in master}
    if any(start<=d<=end and d not in calendar for d in observed):raise ValueError('标的交易日不在主日历中')
    gaps = {d for d in dates if d>=raw[0]['date']} - observed
    if gaps-set(manifest['assets'][code].get('verified_halts',[])):
        raise ValueError('未核实的缺失日线，不能当停牌: '+code)
    # Only file adaptation happens here. All adjustments/features/decisions/fees
    # remain inside the byte-identical original load/features/simulate functions.
    with tempfile.TemporaryDirectory(prefix='guance-single-') as temporary:
        directory = Path(temporary);(directory/'data').mkdir()
        (directory/'data'/(code+'.json')).write_text(json.dumps(dataset,allow_nan=False),encoding='utf-8')
        (directory/'corporate-actions.json').write_text(json.dumps({code:action},allow_nan=False),encoding='utf-8')
        bt.ROOT = directory; bt._CODE = code
        bars = bt.load(code)
        eligible = [r for i,r in enumerate(bars) if i>=200 and start<=r['date']<=end]
        if eligible and len(eligible)<30:raise ValueError('固定原账本至少需要30根可计算区间日线')
        result = bt.simulate(bars,cell['strategy'],start,end,capital=capital,stress=cell['stress'])
    if result is None:
        result = dict(equity=[],trades=[],order_log=[],fees=0.,slippage_cost=0.,
                      closing_cost_provision=0.,terminal_open=False)
    by_date = {r['date']:r for r in result['equity']}; first = min(by_date) if by_date else None
    equity = []; previous = None; prefix = 0
    for day in dates:
        if day in by_date:row=by_date[day]
        elif first is None or day<first:
            row=dict(date=day,value=1.,exposure=0.);prefix+=1
        elif day in gaps and previous is not None:row=dict(previous,date=day,verified_halt=True)
        else:raise ValueError('计算中途缺交易日，不能删除样本: '+day)
        equity.append(row);previous=row
    terminal = [dict(t,asset='stock') for t in result['trades'] if t['forced']]
    natural = [dict(t,asset='stock') for t in result['trades'] if not t['forced']]
    result.update(equity=equity,trades=natural,terminal_valuations=terminal)
    result.update(bt.metrics(equity,natural,capital))
    result.update(code=code,terminal_provision=result['closing_cost_provision'],
        terminal_open_episodes=int(result['terminal_open']),cash_prefix_days=prefix,
        verified_halt_days=len(gaps),signal_log=[],signal_log_available=False,
        gross_profits=result['gross_profit'],gross_losses=result['gross_loss'],
        adapter_version=VERSION,calculation_status='computed' if first else 'cash_only_warmup')
    return dict(plan_id=plan['id'],cell=cell,result=result)
