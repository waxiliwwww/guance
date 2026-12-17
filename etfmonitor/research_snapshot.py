"""Append-only raw daily research snapshots; no strategy or exposure-ledger writes.

Public distribution tables are a discovery check, not an announcement auditor.
An unfamiliar/changed event always requires a separately reviewed source snapshot.
"""
import argparse
import copy
import hashlib
import html
import json
import math
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from . import market

CN = timezone(timedelta(hours=8))
VERSION = 'research-snapshot-update-1'
RAW_FIELDS = ('open', 'high', 'low', 'close', 'volume')


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2,
                      allow_nan=False).encode('utf-8')


def _date(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError('日期必须为YYYY-MM-DD')
    return date.fromisoformat(value)


def _child(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root) or '__pycache__' in path.parts:
        raise ValueError('快照文件路径无效或超出目录')
    return path


def _source(root):
    manifest_raw = (root / 'manifest.json').read_bytes()
    manifest = json.loads(manifest_raw)
    frozen = {}
    for name, expected in manifest['files'].items():
        raw = _child(root, name).read_bytes()
        if _hash(raw) != expected:
            raise ValueError('源快照哈希变化: ' + name)
        frozen[name] = raw
    required = {manifest['actions'], *(a['file'] for a in manifest['assets'].values())}
    if not required <= set(frozen):
        raise ValueError('源快照引用未冻结文件')
    if not manifest['assets'] or manifest.get('bond') not in manifest['assets']:
        raise ValueError('源快照缺少资产或债券基准')
    if any(not a.get('exposure') for a in manifest['assets'].values()):
        raise ValueError('源快照缺少既有样本暴露信息')
    return manifest, frozen, _hash(manifest_raw)


def completed_date(now):
    """Allow today's mainland bar only after a conservative16:00 CST cutoff."""
    if now.tzinfo is None:
        raise ValueError('now必须包含时区')
    local = now.astimezone(CN)
    return local.date() if local.time() >= time(16) else local.date() - timedelta(days=1)


def parse_action_page(code, content, source):
    """Read exact source text; rounded ratios are discovery values only."""
    text = html.unescape(re.sub('<[^>]+>', '', content))
    dividends, splits = [], []
    for table in re.findall(r'<table\b.*?</table>', content, re.S | re.I):
        for row in re.findall(r'<tr\b.*?</tr>', table, re.S | re.I):
            cells = [html.unescape(re.sub('<[^>]+>', '', c)).strip()
                     for c in re.findall(r'<t[dh]\b[^>]*>(.*?)</t[dh]>', row, re.S | re.I)]
            if len(cells) == 5 and re.fullmatch(r'\d{4}-\d{2}-\d{2}', cells[2]):
                nums = re.findall(r'\d+(?:\.\d+)?', cells[3])
                if not nums:
                    raise ValueError('分红金额不可解析')
                _date(cells[1]); _date(cells[2]); _date(cells[4])
                dividends.append(dict(record=cells[1], ex=cells[2], pay=cells[4],
                                      cash_per_share=float(Decimal(nums[-1]) / 10)))
            if len(cells) == 4 and re.fullmatch(r'\d{4}-\d{2}-\d{2}', cells[1]):
                _date(cells[1])
                if not re.fullmatch(r'\d+(?:\.\d+)?\s*:\s*\d+(?:\.\d+)?', cells[3]):
                    raise ValueError('份额折算比例不可解析，不能猜测')
                left, right = [Decimal(x.strip()) for x in cells[3].split(':')]
                if min(left, right) <= 0:
                    raise ValueError('份额折算比例无效')
                splits.append(dict(date=cells[1], ratio=float(right / left), ratio_text=cells[3]))
    complete = (len(re.findall(r'<table\b', content, re.I)) >= 2 and code in text and '权益登记日' in text and '除息日' in text and
                bool(dividends or '暂无分红' in text) and
                bool(splits or '暂无拆分' in text or '暂无折算' in text))
    return dict(source=source, content=content, dividends=dividends, splits=splits,
                complete=complete)


def public_actions(code, *, asset, now):
    if asset.get('type') != 'ETF':
        raise ValueError('默认公开行动发现器只支持ETF；个股需要可核验行动来源')
    source = 'https://fundf10.eastmoney.com/fhsp_' + code + '.html'
    content = market.get_text(source)
    try:
        return parse_action_page(code, content, source)
    except (ValueError, KeyError, TypeError) as exc:
        return dict(source=source, content=content, complete=False,
                    dividends=[], splits=[], parse_error=str(exc))


def _ratio_tolerance(event):
    value = event.get('ratio_text', '')
    if not re.fullmatch(r'\d+(?:\.\d+)?\s*:\s*\d+(?:\.\d+)?', value):
        return 1e-10
    left, right = [x.strip() for x in value.split(':')]
    # An integer split ratio is exact; decimals may be rounded in the table.
    if '.' not in right:
        return 1e-10
    return .5 * 10 ** -len(right.split('.')[1]) / float(left) + 1e-10


# Only exact, separately checked fund announcements may extend a snapshot.
REVIEWED = {
    ('511010','2026-12-22'): (
        dict(record='2026-12-21', ex='2026-12-22', pay='2026-12-25', cash_per_share=1.1084),
        'https://qcloud.fund.eastmoney.com/gonggao/511010,AN202612161832795805.html')
}


def add_reviewed(code, old_cutoff, known, observed):
    for event in observed.get('dividends',[]):
        key=(code,event['ex'])
        if (key in REVIEWED and event==REVIEWED[key][0] and old_cutoff<event['ex']
                and not any(d['ex']==event['ex'] for d in known['dividends'])):
            known['dividends'].insert(0,dict(event))
            observed.setdefault('reviewed_announcements',[]).append(REVIEWED[key][1])


def _action_issues(known, observed):
    if (observed.get('complete') is not True or not isinstance(observed.get('content'), str)
            or not observed.get('source') or any(not isinstance(observed.get(k), list) for k in ('dividends', 'splits'))):
        return ['行动来源不完整或不可核验']
    issues = []
    for kind, key in [('dividends', 'ex'), ('splits', 'date')]:
        existing = {e[key]: e for e in known.get(kind, [])}
        seen = set()
        for e in observed.get(kind, []):
            _date(e[key])
            value = float(e['cash_per_share'] if kind == 'dividends' else e['ratio'])
            if not math.isfinite(value) or value <= 0:
                raise ValueError('行动来源数值无效')
            if kind == 'dividends' and not _date(e['record']) <= _date(e['ex']) <= _date(e['pay']):
                raise ValueError('行动来源登记/除息/支付日期无效')
            if e[key] in seen:
                issues.append('行动来源存在重复事件: ' + e[key])
            seen.add(e[key])
            old = existing.get(e[key])
            if old is None:
                issues.append('新行动尚未核验: ' + kind + ' ' + e[key])
            elif kind == 'dividends':
                if (any(e.get(k) != old.get(k) for k in ('record', 'pay')) or
                        not math.isclose(float(e['cash_per_share']), float(old['cash_per_share']), rel_tol=0, abs_tol=1e-10)):
                    issues.append('既有分红来源变化: ' + e[key])
            elif abs(float(e['ratio']) - float(old['ratio'])) > _ratio_tolerance(e):
                issues.append('既有折算来源变化: ' + e[key])
            elif 'rounding' in e and e['rounding'] != old.get('rounding', 'floor'):
                issues.append('既有折算取整来源变化: ' + e[key])
        if set(existing) - seen:
            issues.append('行动来源遗漏既有事件，不能当作无新行动: ' + kind)
    return issues


def _valid_rows(rows, today):
    if not isinstance(rows, list) or not rows:
        raise ValueError('供应商没有返回日线')
    dates = []
    for row in rows:
        d = _date(row['date']); dates.append(row['date'])
        if d > today or d.weekday() >= 5:
            raise ValueError('供应商返回未来或非工作日日线')
        if row.get('price_basis') != 'day':
            raise ValueError('只接受未复权day日线')
        if any(type(row.get(k)) not in (int, float) for k in RAW_FIELDS):
            raise ValueError('日线数值字段缺失或类型无效')
        market.validate_prices(row)
    if dates != sorted(set(dates)):
        raise ValueError('供应商日线重复或乱序')


def update_snapshot(source_snapshot, versions_root, *, codes=None, now=None,
                    provider=None, action_provider=None, dry_run=False):
    """Check all assets, then publish a separate version; partial codes only stage.

    Injected provider(code, adjust='none', count=640) returns raw daily rows.
    action_provider(code, asset=..., now=...) returns complete/source/content and
    dividend/split lists. It cannot self-approve a newly discovered event.
    dry_run performs no writes and returns evidence in memory.
    """
    root = Path(source_snapshot).resolve(); versions = Path(versions_root).resolve()
    if versions == root or versions.is_relative_to(root):
        raise ValueError('新版本目录不能写入旧快照内部')
    now = now or datetime.now(CN); closed = completed_date(now); today = now.astimezone(CN).date()
    manifest, frozen, parent_hash = _source(root)
    selected = list(manifest['assets']) if codes is None else list(codes)
    if not selected or len(selected) != len(set(selected)) or not set(selected) <= set(manifest['assets']):
        raise ValueError('更新代码为空、重复或不在旧快照内')
    full = set(selected) == set(manifest['assets'])
    provider = provider or market.daily_bars; action_provider = action_provider or public_actions
    known = json.loads(frozen[manifest['actions']]); revised = {}; appended = {}; evidence = {}; issues = []
    eligible = {}; old_cutoff = manifest['cutoff']
    for code in selected:
        asset = manifest['assets'][code]; old = json.loads(frozen[asset['file']]); historical = old['series']['raw']
        entry = evidence[code] = {'quotes': {}, 'actions': {}}
        try:
            rows = provider(code, adjust='none', count=640)
            _valid_rows(rows, today)
            usable = [copy.deepcopy(r) for r in rows if _date(r['date']) <= closed]
            entry['quotes'] = dict(checked_at=now.isoformat(), adjust='none', rows=usable,
                                   excluded_unfinished_dates=[r['date'] for r in rows if _date(r['date']) > closed])
            if not usable:
                raise ValueError('供应商没有已完成日线')
            previous = {r['date']: r for r in historical}; overlap = set(previous) & {r['date'] for r in usable}
            if historical[-1]['date'] not in overlap:
                issues.append(dict(status='history_gap', code=code, detail='近期窗口未覆盖旧快照末日，需独立补历史'))
            for row in usable:
                if row['date'] in previous and any(not math.isclose(float(row[k]), float(previous[row['date']][k]), rel_tol=0, abs_tol=1e-9) for k in RAW_FIELDS):
                    issues.append(dict(status='history_revision', code=code, detail='历史原始OHLCV变化: ' + row['date']))
            omitted = {d for d in previous if usable[0]['date'] <= d <= usable[-1]['date']} - {r['date'] for r in usable}
            if omitted:
                issues.append(dict(status='history_revision', code=code, detail='供应商遗漏既有日线', dates=sorted(omitted)))
            filled = {r['date'] for r in usable if historical[0]['date'] <= r['date'] <= old_cutoff} - set(previous)
            if filled:
                issues.append(dict(status='history_revision', code=code, detail='供应商新增旧截止日以内的历史行，需独立复核', dates=sorted(filled)))
            new = [r for r in usable if r['date'] > old_cutoff]
            old['series'] = {'raw': historical + new}; revised[code] = old; appended[code] = len(new); eligible[code] = usable
        except Exception as exc:
            entry['quotes']['error'] = str(exc)
            issues.append(dict(status='source_unavailable' if not isinstance(exc, (ValueError, KeyError, TypeError)) else 'invalid_data', code=code, detail=str(exc)))
        try:
            action = action_provider(code, asset=copy.deepcopy(asset), now=now)
            if isinstance(action.get('content'), str):
                action['content_sha256'] = _hash(action['content'].encode('utf-8'))
            add_reviewed(code,old_cutoff,known[code],action)
            entry['actions'] = copy.deepcopy(action)
            for detail in _action_issues(known[code], action):
                issues.append(dict(status='needs_action_review', code=code, detail=detail))
        except Exception as exc:
            # Keep original source text even when parsed values are invalid.
            # Do not serialize nonfinite/untrusted parsed numeric values.
            previous = entry.get('actions', {})
            entry['actions'] = {k:previous[k] for k in ('source','content','content_sha256','parse_error') if k in previous}
            entry['actions']['error'] = str(exc)
            if action_provider is public_actions:
                entry['actions']['requested_source'] = 'https://fundf10.eastmoney.com/fhsp_' + code + '.html'
            issues.append(dict(status='needs_action_review', code=code, detail='行动来源失效或无法解析: ' + str(exc)))
    target = max([old_cutoff] + [r['date'] for rows in eligible.values() for r in rows])
    new_dates = {r['date'] for rows in eligible.values() for r in rows if old_cutoff < r['date'] <= target}
    if full:
        for code in selected:
            observed = {r['date'] for r in eligible.get(code, [])}
            missing = sorted(new_dates - observed - set(manifest['assets'][code].get('verified_halts', [])))
            if missing:
                issues.append(dict(status='incomplete_coverage', code=code, detail='新交易日缺少真实报价且停牌未核验', dates=missing))
    # A large unexplained discontinuity is evidence for review, never a guessed split.
    for code, data in revised.items():
        rows = data['series']['raw']
        for previous, row in zip(rows, rows[1:]):
            if row['date'] <= old_cutoff:
                continue
            ratio = math.prod(e['ratio'] for e in known[code].get('splits', []) if previous['date'] <= e['date'] < row['date'])
            div = sum(e['cash_per_share'] for e in known[code].get('dividends', []) if previous['date'] < e['ex'] <= row['date'])
            adjusted = (row['close'] + div) * ratio / previous['close']
            if not .7 <= adjusted <= 1.3:
                issues.append(dict(status='needs_action_review', code=code, detail='新增报价异常跳变，需核验行动或原始价格', date=row['date']))
    priorities = ['needs_action_review', 'source_unavailable', 'history_revision', 'history_gap', 'invalid_data', 'incomplete_coverage']
    status = next((s for s in priorities if any(i['status'] == s for i in issues)), None)
    status = status or ('staged' if not full else ('no_completed_bars' if target == old_cutoff else 'ready'))
    receipt = dict(version=VERSION, status=status, source_snapshot=str(root), source_manifest_sha256=parent_hash,
                   requested_at=now.isoformat(), completed_date_limit=closed.isoformat(), target_cutoff=target,
                   full_asset_update=full, codes=selected, appended_by_code=appended, issues=issues,
                   snapshot_path=None, evidence_path=None, dry_run=dry_run)
    if dry_run:
        return dict(receipt, evidence=evidence)
    versions.mkdir(parents=True, exist_ok=True)
    identifier = uuid.uuid4().hex
    stage = versions / ('.stage-' + identifier); stage.mkdir()
    audit_name = 'evidence/updates/' + identifier + '/receipt.json'
    audit_dir = stage / 'evidence/updates' / identifier; audit_dir.mkdir(parents=True)
    (audit_dir / 'sources.json').write_bytes(_json(evidence))
    receipt['evidence_path'] = str(audit_dir / 'receipt.json')
    if status != 'ready':
        (audit_dir / 'receipt.json').write_bytes(_json(receipt))
        return receipt
    # Recheck source bytes just before publication, including original binary evidence.
    current, _, current_hash = _source(root)
    if current_hash != parent_hash or current != manifest:
        raise ValueError('更新期间源快照发生变化，未发布新版本')
    for name, raw in frozen.items():
        destination = _child(stage.resolve(), name); destination.parent.mkdir(parents=True, exist_ok=True); destination.write_bytes(raw)
    updated = copy.deepcopy(manifest)
    if any(e['actions'].get('reviewed_announcements') for e in evidence.values()):
        (stage / manifest['actions']).write_bytes(_json(known))
    for code, data in revised.items():
        asset = updated['assets'][code]; data['updated_from_manifest_sha256'] = parent_hash
        content = _json(data); (stage / asset['file']).write_bytes(content)
        asset['source_sha256'] = _hash(content); asset['last'] = data['series']['raw'][-1]['date']
    version_name = manifest['version'].split('.update-',1)[0] + '.update-' + target + '-' + identifier[:8]
    destination = versions / version_name
    updated.update(version=version_name, cutoff=target, closed_through=target,
                   snapshot_update=dict(parent_manifest_sha256=parent_hash, appended_by_code=appended,
                                        checked_at=now.isoformat(), exposure_policy='Inherited unchanged; data download does not clear or rewrite exposure ledger'))
    receipt.update(status='updated', snapshot_path=str(destination), evidence_path=str(destination / audit_name))
    (audit_dir / 'receipt.json').write_bytes(_json(receipt))
    updated['files'] = {str(p.relative_to(stage)).replace('\\', '/'): _hash(p.read_bytes())
                        for p in sorted(stage.rglob('*')) if p.is_file() and p.name != 'manifest.json' and '__pycache__' not in p.parts}
    (stage / 'manifest.json').write_bytes(_json(updated))
    stage.rename(destination)
    return receipt


def main():
    parser = argparse.ArgumentParser(description='校验并另存未复权研究快照；新行动需要人工核验')
    parser.add_argument('--snapshot', required=True); parser.add_argument('--versions', required=True)
    parser.add_argument('--codes', nargs='+'); parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    result = update_snapshot(args.snapshot, args.versions, codes=args.codes, dry_run=args.dry_run)
    print(json.dumps({k:v for k,v in result.items() if k != 'evidence'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
