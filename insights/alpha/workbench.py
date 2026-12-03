"""Offline snapshot-to-pattern research preparation and append-only human review.

Preparation is allowed for research-only data; fitting and promotion are not.
No broker calls, inferred eligibility, fabricated outcomes or holdout inspection.
"""
from collections import Counter
from contextlib import closing
from dataclasses import asdict
from datetime import timedelta
import hashlib
import json
from pathlib import Path
import sqlite3

from insights.config import ROOT
from insights.alpha.datasets import DatasetStore, canonical
from insights.alpha.readiness import assess, timestamp
from insights.alpha.sessions import cash_session_bounds
from insights.alpha.calendar import published_holiday
from patterns import Bar, Context, PatternConfig, scan

VERSION = 'research-preparation-v1'
MAX_REPLAY_BARS = 1000
WINDOW = 300


class PreparationInputError(ValueError):
    """A validation failure that can be shown to the person preparing the report."""


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def holdout_boundary(payload, holdout_start):
    cutoff = timestamp(holdout_start)
    end = timestamp(payload['manifest']['as_of'])
    if cutoff >= end or cutoff <= end-timedelta(days=payload['manifest']['requested_days']):
        raise PreparationInputError('Choose a holdout start inside the snapshot window.')
    if cutoff.hour or cutoff.minute or cutoff.second or cutoff.microsecond:
        raise PreparationInputError('Choose a holdout date starting at midnight IST.')
    if not any(timestamp(r['closed_at']) < cutoff for r in payload['rows']):
        raise PreparationInputError('Choose a later holdout date so earlier research candles are available.')
    if not any(timestamp(r['time']) >= cutoff for r in payload['rows']):
        raise PreparationInputError('Choose a holdout date that includes at least one saved session.')
    return cutoff


def prepare_research(payload, dataset_id, holdout_start, *, progress=None, reserve_holdout=None):
    """Reserve holdout by explicit date, not by observed prices or performance.

    The common continuous-session window is usable for geometry inspection,
    not an approval of corporate actions, universe, liquidity or costs.
    """
    if digest(payload) != dataset_id:
        raise ValueError('Dataset integrity mismatch')
    cutoff = holdout_boundary(payload, holdout_start)
    # Inspect timestamp metadata only for held-out rows. Never use their OHLCV.
    selected = [r for r in payload['rows'] if timestamp(r['closed_at']) < cutoff]
    item = payload['manifest']['instrument']
    if (item.get('segment') != 'NSE_EQ' or item.get('instrument') != 'EQUITY'
            or payload['manifest'].get('timeframe') != '5m'):
        raise PreparationInputError('Select an NSE cash equity snapshot with five-minute candles.')
    eligible_rows = []
    for row in selected:
        t, close = timestamp(row['time']), timestamp(row['closed_at'])
        limit = cash_session_bounds(item, t.date())[0]
        if published_holiday(item, t.date()) or close.hour*60+close.minute > limit:
            continue
        eligible_rows.append((t, close, row))
    if len(eligible_rows) > MAX_REPLAY_BARS:
        raise PreparationInputError('Choose a shorter window with at most 1,000 pre-holdout candles.')
    if len(eligible_rows) < 30:
        raise PreparationInputError('Choose a snapshot and holdout date with at least 30 earlier continuous-session candles.')
    # Reject unusable windows before fixing the date, then reserve it before replay.
    if reserve_holdout:
        reserve_holdout(dataset_id, cutoff.isoformat())
    research_payload = dict(payload, rows=selected,
        quarantine=[r for r in payload.get('quarantine', []) if timestamp(r['time']) < cutoff],
        manifest=dict(payload['manifest'], as_of=cutoff.isoformat(),
                      requested_days=max(1, min(30, (cutoff-timestamp(selected[0]['time'])).days+1))))
    audit = assess(research_payload)
    bars = [Bar(t, close, *(row[k] for k in ('open','high','low','close','volume')), eligible=False)
            for t, close, row in eligible_rows]
    excluded = len(selected) - len(bars)
    config = PatternConfig()
    context = Context(source='Immutable Dhan snapshot; research geometry only')
    records = {}
    if progress:
        progress('Reviewing candles', 29, len(bars))
    for index in range(29, len(bars)):
        prefix = tuple(bars[max(0,index-WINDOW+1):index+1])
        for pattern in scan(prefix, '5m', bars[index].closed_at, config, context):
            # First-seen morphology forms the review item. Later confirmation is
            # a separate event, so future bars cannot rewrite earlier evidence.
            record = pattern.to_dict()
            record['bar_index'] = index
            key = (record['pattern'], record['direction'], record['start'], record['end'])
            if key in records:
                continue
            record.update(entry=None, stop=None, target=None, confirmed=False,
                          status='WEAK_LABEL_REVIEW', source_dataset_id=dataset_id,
                          scope='Geometry only; not an eligible trade or outcome label')
            record['review_id'] = digest([dataset_id, VERSION, key, record['available_at']])
            record['chart_bars'] = [dict(time=b.time.isoformat(),open=b.open,high=b.high,
                low=b.low,close=b.close,volume=b.volume) for b in prefix[-30:]]
            records[key] = record
            if len(records) > 2000:
                raise PreparationInputError('This report exceeds 2,000 detections. Use a shorter snapshot.')
        if progress:
            progress('Reviewing candles', index + 1, len(bars))
    detections = sorted(records.values(), key=lambda r:(r['available_at'],r['review_id']))
    return {'version':VERSION, 'dataset_id':dataset_id, 'instrument':item,
            'status':'PREPARED_RESEARCH_ONLY', 'training_allowed':False,
            'promotion_allowed':False, 'holdout_start':cutoff.isoformat(),
            'holdout_evaluated':False, 'research_bars':len(bars),
            'excluded_session_rows':excluded, 'configuration':asdict(config),
            'rolling_window':WINDOW, 'audit':audit,
            'pattern_counts':dict(Counter(r['pattern'] for r in detections)),
            'detections':detections,
            'blockers':list(dict.fromkeys(audit['reasons']+[
                'Weak geometry labels require human review; review is not a trading eligibility approval',
                'Verified historical eligibility, corporate actions, tick/lot and dated fees required before outcome labels',
                'No trained model, out-of-sample edge or paper-forward evidence exists for this report'])),
            'limitations':['Intraday NSE cash 5m only; at most 1000 pre-holdout bars',
                          'Rolling 300-bar pattern window; not multi-year or all-time history',
                          'Default tick is used only inside geometry diagnostics; no entry prices are published',
                          'No holdout prices, outcomes, training, broker calls or orders are used']}


class WorkbenchStore:
    def __init__(self, path=None):
        self.path = Path(path) if path else ROOT/'research'/'workbench.sqlite'

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.execute('CREATE TABLE IF NOT EXISTS reports (id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS reviews (seq INTEGER PRIMARY KEY, report_id TEXT NOT NULL, review_id TEXT NOT NULL, verdict TEXT NOT NULL, note TEXT NOT NULL, created_at TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS reservations (dataset_id TEXT PRIMARY KEY, holdout_start TEXT NOT NULL)')
            for table in ('reports','reviews','reservations'):
                for action in ('UPDATE','DELETE'):
                    db.execute(f"CREATE TRIGGER IF NOT EXISTS no_{table}_{action} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'immutable research'); END")
            db.commit()
            return db
        except Exception:
            db.close()
            raise

    def reserve(self, dataset_id, cutoff):
        with closing(self._connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                row=db.execute('SELECT holdout_start FROM reservations WHERE dataset_id=?',(dataset_id,)).fetchone()
                if row and row[0]!=cutoff:
                    fixed_date = timestamp(row[0]).date().isoformat()
                    raise PreparationInputError(f'This snapshot already uses {fixed_date} as its holdout. Select that date.')
                db.execute('INSERT OR IGNORE INTO reservations VALUES (?,?)',(dataset_id,cutoff))
                db.commit()
            except Exception:
                db.rollback()
                raise

    def save(self, report):
        key = digest(report)
        with closing(self._connect()) as db, db:
            db.execute('INSERT OR IGNORE INTO reports VALUES (?,?)',(key,canonical(report)))
        return dict(report, report_id=key)

    def read(self, key):
        if not isinstance(key,str) or len(key)!=64 or any(c not in '0123456789abcdef' for c in key):
            raise ValueError('Invalid report ID')
        with closing(self._connect()) as db:
            row = db.execute('SELECT payload FROM reports WHERE id=?',(key,)).fetchone()
        if row is None or hashlib.sha256(row[0].encode()).hexdigest()!=key:
            raise ValueError('Report missing or corrupt')
        return json.loads(row[0])

    def review(self, report_id, review_id, verdict, note, now):
        if verdict not in ('CONFIRM','REJECT','UNSURE') or not isinstance(note,str) or not 1<=len(note.strip())<=500:
            raise ValueError('Choose a verdict and provide a 1-500 character review note')
        timestamp(now)
        report = self.read(report_id)
        if review_id not in {r['review_id'] for r in report['detections']}:
            raise ValueError('Unknown detection')
        with closing(self._connect()) as db, db:
            previous=db.execute('SELECT verdict,note FROM reviews WHERE report_id=? AND review_id=? ORDER BY seq DESC LIMIT 1',(report_id,review_id)).fetchone()
            if previous != (verdict,note.strip()):
                db.execute('INSERT INTO reviews(report_id,review_id,verdict,note,created_at) VALUES (?,?,?,?,?)',
                           (report_id,review_id,verdict,note.strip(),now))
        return {'status':'REVIEW_RECORDED','training_allowed':False}

    def view(self, key):
        report = self.read(key)
        with closing(self._connect()) as db:
            reviews=db.execute('SELECT review_id,verdict,note,created_at FROM reviews WHERE report_id=? ORDER BY seq',(key,)).fetchall()
        return dict(report,report_id=key,reviews=[dict(zip(('review_id','verdict','note','created_at'),r)) for r in reviews])

    def holdout_reservations(self):
        """Includes reservations made before a preparation job finished."""
        if not self.path.exists():
            return {}
        with closing(self._connect()) as db:
            return dict(db.execute('SELECT dataset_id,holdout_start FROM reservations'))

    def inventory(self):
        if not self.path.exists(): return []
        with closing(self._connect()) as db:
            ids=[r[0] for r in db.execute('SELECT id FROM reports ORDER BY rowid DESC LIMIT 10')]
        return [dict(report_id=key,**{k:v for k,v in self.read(key).items() if k not in ('detections','configuration')}) for key in ids]

    def equity_index(self):
        """Picker metadata for all saved NSE equity reports, independent of the recent-report limit."""
        if not self.path.is_file():
            return []
        with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            rows = db.execute("SELECT id,json_extract(payload,'$.instrument.symbol'),"
                              "json_extract(payload,'$.dataset_id'),json_extract(payload,'$.holdout_start') FROM reports "
                              "WHERE json_extract(payload,'$.instrument.segment')='NSE_EQ' "
                              "AND json_extract(payload,'$.instrument.instrument')='EQUITY' ORDER BY rowid DESC").fetchall()
        return [dict(report_id=key,symbol=symbol,dataset_id=dataset,holdout_start=cutoff)
                for key,symbol,dataset,cutoff in rows]


def prepare_saved(service, dataset_id, holdout_start, datasets=None, reports=None, *, progress=None):
    """Replay local data. The service argument is retained for existing callers."""
    payload = (datasets or DatasetStore()).read(dataset_id)
    reports = reports or WorkbenchStore()
    result = prepare_research(payload, dataset_id, holdout_start, progress=progress,
                              reserve_holdout=reports.reserve)
    if progress:
        progress('Saving report', result['research_bars'], result['research_bars'])
    # Bind the report to exact algorithm sources as well as data/config.
    paths = [Path(__file__), Path(__file__).with_name('readiness.py'),
             Path(__file__).with_name('sessions.py')]
    paths += sorted((Path(__file__).parents[2] / 'patterns').glob('*.py'))
    result['code_hash'] = hashlib.sha256(b''.join(p.name.encode() + p.read_bytes() for p in paths)).hexdigest()
    return reports.save(result)
