"""Frozen judgments and local follow-up, with no model or network calls."""
import json
import math
from datetime import timedelta
from .market import now_cn

HORIZONS = (1, 3, 5)


def _schema(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS verdict_records(
            source_key TEXT PRIMARY KEY, created TEXT NOT NULL, code TEXT,
            kind TEXT NOT NULL, body TEXT NOT NULL, frozen TEXT NOT NULL,
            captured TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS verdict_returns(
            source_key TEXT NOT NULL, horizon INTEGER NOT NULL,
            date TEXT NOT NULL, close REAL NOT NULL, change REAL NOT NULL,
            measured TEXT NOT NULL, PRIMARY KEY(source_key,horizon));
    """)


def _number(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _completed(cache, clock):
    """Use only existing final daily closes, never the live quote as a final bar."""
    today = clock.date().isoformat()
    after_close = clock.strftime('%H:%M') >= '15:10'
    bars = cache.get('bars', [])
    return [bar for bar in bars if bar['date'] < today or
            (bar['date'] == today and after_close)]


def _basis_valid(payload, bars):
    value = payload.get('basis_close')
    basis = next((b for b in bars if b['date'] == payload.get('basis_date')), None)
    return basis is not None and _number(value) and abs(basis['close'] - value) <= .002


def capture(monitor, clock=None):
    """Import saved original evidence once and freeze each available horizon once."""
    clock = clock or now_cn()
    stamp = clock.isoformat()
    store = monitor.store
    episodes = {row['id']: row for row in store.episodes()}
    with store.connect() as db:
        _schema(db)
        events = db.execute("""
            SELECT e.* FROM events e LEFT JOIN verdict_records v
              ON v.source_key='event:'||e.id
            WHERE v.source_key IS NULL AND e.kind IN
              ('接近支撑','确认','失效','到期','观察条件','智能体研判')
            ORDER BY e.id
        """).fetchall()
        for event in events:
            frozen = {'event_id': event['id'], 'unique_key': event['unique_key'],
                      'prospective_capture': event['created'][:10] == clock.date().isoformat()}
            parts = (event['unique_key'] or '').split(':')
            if len(parts) == 3 and parts[0] == 'episode' and parts[1].isdigit():
                episode = episodes.get(int(parts[1]))
                if episode:
                    frozen.update(episode_id=episode['id'], payload=episode['payload'])
            db.execute('INSERT OR IGNORE INTO verdict_records VALUES (?,?,?,?,?,?,?)',
                       ('event:' + str(event['id']), event['created'], event['code'],
                        event['kind'], event['body'], json.dumps(frozen, ensure_ascii=False), stamp))
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='assistant_jobs'").fetchone():
            jobs = db.execute('''SELECT j.* FROM assistant_jobs j LEFT JOIN verdict_records v
                ON v.source_key='job:'||j.id WHERE v.source_key IS NULL
                AND j.status='complete' AND j.kind!='test' ORDER BY j.finished,j.created,j.id ''').fetchall()
            for job in jobs:
                result = json.loads(job['result'] or '{}')
                payload = json.loads(job['payload'] or '{}')
                analysis = result.get('analysis')
                if not analysis:
                    continue
                event = payload.get('event') or {}
                forecast=result.get('forecast','') if job['kind'] in ('morning','close','event') else ''
                allowed={e['code'] for e in payload.get('report',{}).get('discovery',{}).get('picks',[])}
                if event.get('code'):allowed.add(event['code'])
                code,_,side=str(forecast).partition(':')
                valid=code in allowed and code in analysis and side in ('strong','weak') and len(code)==6 and code.isdigit() and code!='510300' and analysis.strip('。 ')!='无变化'
                if valid:
                    from .opportunities import register
                    register(store,'agent',job['finished'] or job['created'],code,side,job['id'],db)
                frozen = {'job_id': job['id'], 'event_id': event.get('id'),
                          'actions': result.get('actions', []), 'sources': result.get('sources', []),
                          'scoring': forecast if valid else '未事先声明可验证方向，原文留存'}
                db.execute('INSERT OR IGNORE INTO verdict_records VALUES (?,?,?,?,?,?,?)',
                           ('job:' + job['id'], job['finished'] or job['created'],
                            event.get('code'), '模型研判', analysis,
                            json.dumps(frozen, ensure_ascii=False), stamp))
        # Plain model prose remains unscored. A saved conclusion cannot supply a
        # direction or success criterion that the model never declared.
        rows = db.execute("SELECT * FROM verdict_records WHERE kind='接近支撑'").fetchall()
        for row in rows:
            frozen = json.loads(row['frozen'])
            payload = frozen.get('payload', {})
            if not _number(payload.get('price')):
                continue
            bars = _completed(store.cache(row['code']), clock)
            if not _basis_valid(payload, bars):
                continue
            later = sorted((b for b in bars if b['date'] > row['created'][:10]), key=lambda b: b['date'])
            for horizon in HORIZONS:
                if len(later) < horizon:
                    continue
                bar = later[horizon - 1]
                if not _number(bar.get('close')):
                    continue
                db.execute('INSERT OR IGNORE INTO verdict_returns VALUES (?,?,?,?,?,?)',
                           (row['source_key'], horizon, bar['date'], bar['close'],
                            bar['close'] / payload['price'] - 1, stamp))


def snapshot(monitor, clock=None):
    clock = clock or now_cn()
    store = monitor.store
    with store.connect() as db:
        _schema(db)
        rows = db.execute('SELECT * FROM verdict_records ORDER BY created DESC,source_key DESC LIMIT 300').fetchall()
        returns = db.execute('SELECT * FROM verdict_returns').fetchall()
        since=(clock.date()-timedelta(days=clock.weekday())).isoformat()
        decisions=db.execute("SELECT code,kind,created FROM events WHERE unique_key LIKE 'episode:%' "
                             "AND kind IN ('确认','失效','到期') AND created>=? AND created<=? ORDER BY created DESC,id DESC",
                             (since,clock.isoformat())).fetchall()
    outcomes = {}
    for row in returns:
        outcomes.setdefault(row['source_key'], {})[str(row['horizon'])] = {
            key: row[key] for key in ('date', 'close', 'change', 'measured')}
    episodes = {row['id']: row for row in store.episodes()}
    records = []
    for row in rows:
        frozen = json.loads(row['frozen'])
        payload = frozen.get('payload', {})
        episode = episodes.get(frozen.get('episode_id'))
        future = outcomes.get(row['source_key'], {})
        bars = _completed(store.cache(row['code']), clock) if row['code'] else []
        if row['kind'] != '接近支撑':
            evaluation = '原始记录'
        elif not _number(payload.get('price')):
            evaluation = '缺少当时价格'
        elif not _basis_valid(payload, bars):
            evaluation = '复权基准待核对'
        else:
            evaluation = '已跟踪' if len(future) == len(HORIZONS) else '继续跟踪'
        records.append(dict(id=row['source_key'], code=row['code'], kind=row['kind'],
                            created=row['created'], captured=row['captured'], body=row['body'],
                            frozen=frozen, returns=future, evaluation=evaluation,
                            condition_status=episode['status'] if episode else None))
    observations = [r for r in records if r['kind'] == '接近支撑']
    resolved = [r for r in observations if r['condition_status'] in ('确认', '失效', '到期')]
    counts = {status: sum(r['condition_status'] == status for r in resolved)
              for status in ('确认', '失效', '到期')}
    week_start = since
    conclusions={}
    for item in decisions:
        action={'确认':'收盘守住支撑并突破前高，原企稳条件兑现。','失效':'收盘跌破支撑带，取消原观察。','到期':'观察期内未企稳，原条件到期。'}[item['kind']]
        conclusions.setdefault(item['code'],item['code']+' · '+action)
    weekly = [r for r in observations if week_start <= r['created'][:10] <= clock.date().isoformat()]
    missing = sum(r['evaluation'] in ('缺少当时价格', '复权基准待核对') for r in observations)
    suggestions = []
    if missing:
        suggestions.append(dict(id='data-baseline', evidence_count=missing, action='核对历史基准与当时价格后补齐追踪', status='待核对'))
    if counts['到期']:
        suggestions.append(dict(id='expired-conditions', evidence_count=counts['到期'], action='研究观察期限与触发距离，沿用原验证门槛后再决定调整', status='待研究'))
    followups = {}
    for horizon in HORIZONS:
        samples = [r['returns'][str(horizon)]['change'] for r in observations
                   if str(horizon) in r['returns'] and r['evaluation'] != '复权基准待核对']
        followups[str(horizon)] = dict(samples=len(samples),
                                      mean_change=sum(samples) / len(samples) if samples else None,
                                      positive_fraction=sum(value > 0 for value in samples) / len(samples) if samples else None)
    from .opportunities import review
    return dict(discovery=review(store,clock),as_of=clock.isoformat(), capture_error=monitor.store.setting('verdict_error'), records=records, followups=followups,
                summary=dict(observations=len(observations), resolved=len(resolved), counts=counts,
                             condition_confirmation_rate=counts['确认'] / len(resolved) if resolved else None,
                             missing_data=missing),
                weekly=dict(since=week_start,highlights=list(conclusions.values())[:2], observations=len(weekly),
                            completed_followups=sum(len(r['returns']) == len(HORIZONS) for r in weekly)),
                improvements=suggestions,
                methodology='1/3/5个后续标的交易日收盘相对当时报价的变化。按已保存日线，含当日的数值在15:10后核对。观察收益未扣费，条件确认率单列。自由文本研判保留原文，待事先登记可验证条件后评分。',
                truncated=len(rows) == 300)
