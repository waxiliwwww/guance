"""Read-only machine research evidence; imported JSON never registers code.

We recompute frozen gates, not the producer's backtest. Evidence references and
source hashes are declarations until an independent verifier consumes them.
"""
import hashlib
import json
import math
import re
from datetime import date
from .market import now_cn

SCHEMA = 'strategy-pool-record-1'
# Only reviewed local adapters may enter this registry, bound to rule version,
# source hash and parameter hash. Imports must never populate it.
EXECUTABLE_ADAPTERS = {}
POLICY = dict(version='holdout-six-gates-1', gates=[
    dict(id='base_return', scenario='base', metric='net_return', op='>', threshold=0),
    dict(id='stress_return', scenario='stress', metric='net_return', op='>', threshold=0),
    dict(id='stress_profit_factor', scenario='stress', metric='profit_factor', op='>', threshold=1),
    dict(id='positive_instruments', scenario='stress', metric='positive_instruments', op='>half', denominator='instruments'),
    dict(id='positive_folds', scenario='folds', metric='positive', op='>half', denominator='eligible'),
    dict(id='natural_trades', scenario='stress', metric='trades_count', op='>=', threshold=30),
])
GATE_NAMES = dict(base_return='基础成本净收益为正', stress_return='压力成本净收益为正',
    stress_profit_factor='压力成本利润因子大于1', positive_instruments='压力成本盈利标的超过半数',
    positive_folds='压力成本盈利年份超过半数', natural_trades='自然完成交易至少30笔')
METRICS = ('net_return', 'cagr', 'max_drawdown', 'win_rate', 'payoff', 'profit_factor',
           'trades_count', 'max_consecutive_losses', 'positive_instruments', 'instruments',
           'gross_profit', 'gross_loss')
COUNTS = {'trades_count', 'max_consecutive_losses', 'positive_instruments', 'instruments'}

def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()

def text(value, label):
    if not isinstance(value, str) or not value.strip():raise ValueError(label+'不能为空。')
    return value

def sha(value, label):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):raise ValueError(label+'必须是SHA-256。')
    return value

def number(value):
    return type(value) in (int, float) and math.isfinite(value)

def metrics_checked(metrics):
    if not isinstance(metrics, dict):raise ValueError('metrics必须为对象。')
    for key in METRICS:
        value=metrics.get(key)
        if value is None:continue
        if not number(value):raise ValueError('指标不是有限数值：'+key)
        if key in COUNTS and (type(value) is not int or value<0):raise ValueError('计数无效：'+key)
        if key=='win_rate' and not 0<=value<=1:raise ValueError('胜率必须为0到1。')
        if key=='max_drawdown' and not -1<=value<=0:raise ValueError('最大回撤须为-1到0。')
        if key in ('gross_profit','gross_loss','profit_factor','payoff') and value<0:raise ValueError('盈亏统计必须非负：'+key)
    if 'profit_factor_infinite' in metrics and type(metrics['profit_factor_infinite']) is not bool:raise ValueError('无限利润因子标识无效。')
    if metrics.get('positive_instruments') is not None and metrics.get('instruments') is not None:
        if metrics['positive_instruments']>metrics['instruments']:raise ValueError('盈利标的数超过总数。')

def checked_record(record):
    if not isinstance(record, dict) or record.get('schema')!=SCHEMA:raise ValueError('策略池记录格式或版本不支持。')
    try:record=json.loads(json.dumps(record, ensure_ascii=False, allow_nan=False))
    except (ValueError, TypeError):raise ValueError('记录必须是有限数值的JSON。') from None
    rule=record.get('rule', {})
    if not isinstance(rule, dict):raise ValueError('rule必须为对象。')
    for key in ('id', 'version'):text(rule.get(key), '规则'+key)
    sha(rule.get('sha256'), '规则哈希')
    if not isinstance(rule.get('parameters'), dict):raise ValueError('规则参数必须为对象。')
    if sha(rule.get('parameters_sha256'), '参数哈希')!=digest(rule['parameters']):raise ValueError('规则参数哈希不匹配。')
    text(record.get('title'), '记录名称')
    producer=record.get('producer', {})
    if not isinstance(producer, dict):raise ValueError('producer必须为对象。')
    for key in ('name', 'version'):text(producer.get(key), '验证程序'+key)
    sha(record.get('protocol_sha256'), '研究协议哈希')
    stages=record.get('stages')
    if not isinstance(stages, dict) or set(stages)-{'A','B'}:raise ValueError('stages仅支持A和B。')
    for stage in stages.values():
        if stage is None:continue
        if not isinstance(stage, dict):raise ValueError('评估阶段必须为对象或null。')
        sample=stage.get('sample', {})
        if not isinstance(sample, dict):raise ValueError('样本区间必须为对象。')
        try:
            if date.fromisoformat(sample['start'])>date.fromisoformat(sample['end']):raise ValueError()
        except (KeyError, ValueError, TypeError):raise ValueError('样本日期无效。') from None
        codes=sample.get('codes')
        if not isinstance(codes, list) or not codes or any(not isinstance(c,str) or not re.fullmatch(r'\d{6}',c) for c in codes) or len(set(codes))!=len(codes):raise ValueError('样本代码须为不重复的六位代码。')
        sha(sample.get('data_sha256'), '样本数据哈希')
        scenarios=stage.get('scenarios', {})
        if not isinstance(scenarios, dict) or set(scenarios)-{'base','stress'}:raise ValueError('成本场景仅支持base和stress。')
        for metrics in scenarios.values():
            metrics_checked(metrics)
            if metrics.get('instruments') is not None and metrics['instruments']!=len(codes):raise ValueError('指标标的总数与样本清单不一致。')
        folds=stage.get('folds', [])
        if not isinstance(folds, list):raise ValueError('年份分组必须为列表。')
        years=[]
        for fold in folds:
            if not isinstance(fold, dict) or type(fold.get('year')) is not int or type(fold.get('eligible')) is not bool:raise ValueError('年份分组缺少年份或是否可评估。')
            years.append(fold['year'])
            if fold.get('stress_net_return') is not None and not number(fold['stress_net_return']):raise ValueError('年份净收益无效。')
        if len(set(years))!=len(years):raise ValueError('年份分组重复。')
        evidence=stage.get('evidence', {})
        if not isinstance(evidence, dict):raise ValueError('门槛证据必须为对象。')
        for key, item in evidence.items():
            if key not in GATE_NAMES or not isinstance(item, dict):raise ValueError('门槛证据字段无效。')
            text(item.get('source'), '证据出处');sha(item.get('sha256'), '证据哈希')
    return record

def profit_factor(metrics):
    profit,loss=metrics.get('gross_profit'),metrics.get('gross_loss')
    if number(profit) and number(loss):
        if loss>0:
            ratio=profit/loss
            return (ratio if math.isfinite(ratio) else None),False
        if profit>0 and number(metrics.get('trades_count')) and metrics['trades_count']>0:return None,True
        return None,False
    # A bare infinite flag is not mathematical evidence of positive profit / zero loss.
    return (None if metrics.get('profit_factor_infinite') else metrics.get('profit_factor')),False

def evaluate_stage(stage, policy):
    if stage is None:return dict(status='not_evaluated', gates=[], blocked_reason='未评估')
    scenarios=stage.get('scenarios', {});evidence=stage.get('evidence', {});results=[]
    for gate in policy['gates']:
        actual=None;denominator=None;infinite=False
        if gate['scenario']=='folds':
            folds=[f for f in stage.get('folds', []) if f['eligible']]
            if folds and all(number(f.get('stress_net_return')) for f in folds):
                actual=sum(f['stress_net_return']>0 for f in folds);denominator=len(folds)
        else:
            metrics=scenarios.get(gate['scenario'], {});actual=metrics.get(gate['metric'])
            if gate['metric']=='profit_factor':actual,infinite=profit_factor(metrics)
            if 'denominator' in gate:denominator=metrics.get(gate['denominator'])
        known=(number(actual) or infinite) and gate['id'] in evidence
        if gate['op']=='>half':known=known and number(denominator) and denominator>0
        if known:
            passed=(True if infinite else actual>denominator/2 if gate['op']=='>half' else
                    actual>=gate['threshold'] if gate['op']=='>=' else actual>gate['threshold'])
            status='passed' if passed else 'failed'
        else:status='unknown'
        results.append(dict(**gate, name=GATE_NAMES[gate['id']], actual=actual,
            actual_infinite=infinite, denominator_value=denominator, status=status, evidence=evidence.get(gate['id'])))
    status='failed' if any(r['status']=='failed' for r in results) else 'unknown' if any(r['status']=='unknown' for r in results) else 'passed'
    return dict(status=status, gates=results, blocked_reason='；'.join(r['name']+('未通过' if r['status']=='failed' else '缺数据或证据') for r in results if r['status']!='passed'))

class StrategyPool:
    def __init__(self, store):self.store=store
    def capabilities(self):
        return dict(schema=SCHEMA, policy=POLICY, policy_sha256=digest(POLICY),
                    executable_adapters=list(EXECUTABLE_ADAPTERS), imports_read_only=True,
                    provenance='仅校验格式、参数哈希和门槛算术；源码及证据文件哈希为导入方声明，尚未独立复算。')
    def view(self, saved):
        record=saved['record'];stages={s:evaluate_stage(record['stages'].get(s),saved['policy']) for s in ('A','B')}
        qualified=all(s['status']=='passed' for s in stages.values())
        reasons=[s+'段：'+v['blocked_reason'] for s,v in stages.items() if v['status']!='passed']
        reasons.append('导入来源尚未独立复算；当前没有经验证的固定执行适配器')
        return dict(**saved, stages=stages, historical_qualification='passed' if qualified else 'blocked',
                    provenance_status='imported_unverified', activatable=False,
                    blocked_reason='；'.join(reasons), signal_status='not_evaluated', signals=None)
    def import_record(self, record):
        record=checked_record(record)
        saved=dict(id=digest(record), imported_at=now_cn().isoformat(), record=record,
                   policy=POLICY, policy_sha256=digest(POLICY))
        self.store.save_pool_record(saved)
        return self.get(saved['id'])
    def get(self, record_id):
        sha(record_id, '记录编号')
        saved=self.store.pool_record(record_id)
        if not saved:raise ValueError('策略池记录不存在。')
        return self.view(saved)
    def list(self):return dict(records=[self.view(r) for r in self.store.pool_records()], **self.capabilities())
    def activate(self, record_id):
        record=self.get(record_id)
        raise ValueError('此策略池记录不能启用：'+record['blocked_reason'])
