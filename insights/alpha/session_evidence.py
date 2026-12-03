"""Small append-only, retrospective evidence receipts for saved research reports."""
from contextlib import closing
from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from insights.alpha.calendar import published_holiday
from insights.alpha.datasets import DatasetStore, canonical
from insights.alpha.nse_evidence import (actions_result, actions_url, archive_url,
    cash_result, compare_cash_bounds, download, futures_result, master_result, master_url, source_result)
from insights.alpha.readiness import timestamp
from insights.alpha.sessions import CAS_START, cash_session_bounds
from insights.alpha.workbench import WorkbenchStore
from insights.config import IST, ROOT


class EvidenceStore:
    def __init__(self, path=None):
        self.path = Path(path) if path else ROOT / 'research' / 'nse_session_evidence.sqlite'

    def save(self, result):
        encoded = canonical(result)
        receipt_id = sha256(encoded.encode()).hexdigest()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=8)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS checks (id TEXT PRIMARY KEY, report TEXT NOT NULL, day TEXT NOT NULL, payload TEXT NOT NULL)')
            db.execute('CREATE INDEX IF NOT EXISTS checks_by_report ON checks(report, day)')
            for action in ('UPDATE', 'DELETE'):
                db.execute(f"CREATE TRIGGER IF NOT EXISTS no_check_{action} BEFORE {action} ON checks BEGIN SELECT RAISE(ABORT,'immutable evidence'); END")
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='current_check' AND type='table'").fetchone():
                db.execute('CREATE TABLE current_check (report TEXT, day TEXT, receipt TEXT NOT NULL, PRIMARY KEY(report,day))')
                db.execute('INSERT INTO current_check SELECT report,day,id FROM checks '
                           'WHERE rowid IN (SELECT MAX(rowid) FROM checks GROUP BY report,day)')
            db.execute('INSERT OR IGNORE INTO checks VALUES (?,?,?,?)',
                       (receipt_id, result['report_id'], result['session_date'], encoded))
            db.execute('INSERT INTO current_check VALUES (?,?,?) ON CONFLICT(report,day) DO UPDATE '
                       'SET receipt=excluded.receipt WHERE receipt<>excluded.receipt',
                       (result['report_id'], result['session_date'], receipt_id))
        return dict(result, receipt_id=receipt_id)

    def latest(self, report_id):
        if not self.path.exists():
            return []
        with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro', uri=True, timeout=8)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='checks'").fetchone():
                return []
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='current_check' AND type='table'").fetchone():
                query = ('SELECT c.id,c.payload FROM checks c JOIN current_check p ON c.id=p.receipt '
                         'AND c.day=p.day AND c.report=p.report WHERE c.report=? ORDER BY c.day')
            else:
                query = ('SELECT id,payload FROM checks WHERE rowid IN '
                         '(SELECT MAX(rowid) FROM checks WHERE report=? GROUP BY day) ORDER BY day')
            rows = db.execute(query,(report_id,)).fetchall()
        return [self._decode(key, encoded) for key, encoded in rows]

    @staticmethod
    def _decode(key, encoded):
        if sha256(encoded.encode()).hexdigest() != key:
            raise ValueError('Saved evidence failed its integrity check.')
        return dict(json.loads(encoded), receipt_id=key)

    def read_receipt(self, report_id, key):
        """Export the exact version displayed, even if a newer run finishes in another tab."""
        if self.path.is_file():
            with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro', uri=True, timeout=8)) as db:
                row = db.execute('SELECT payload FROM checks WHERE report=? AND id=?', (report_id, key)).fetchone()
            if row is not None:
                return self._decode(key, row[0])
        raise ValueError('This receipt was not found for the selected report.')

    def current_index(self, *, include_history=False):
        """List receipt IDs without loading their payloads."""
        if not self.path.is_file():
            return []
        with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro', uri=True, timeout=8)) as db:
            if include_history and db.execute("SELECT 1 FROM sqlite_master WHERE name='checks' AND type='table'").fetchone():
                rows = db.execute('SELECT report,day,id FROM checks ORDER BY rowid DESC').fetchall()
            elif db.execute("SELECT 1 FROM sqlite_master WHERE name='current_check' AND type='table'").fetchone():
                rows = db.execute('SELECT p.report,p.day,p.receipt FROM current_check p '
                                  'JOIN checks c ON p.receipt=c.id ORDER BY c.rowid DESC').fetchall()
            elif db.execute("SELECT 1 FROM sqlite_master WHERE name='checks' AND type='table'").fetchone():
                rows = db.execute('SELECT report,day,id FROM checks WHERE rowid IN '
                                  '(SELECT MAX(rowid) FROM checks GROUP BY report,day) ORDER BY rowid DESC').fetchall()
            else:
                rows = []
        return [dict(report_id=report,session_date=day,receipt_id=key) for report,day,key in rows]


def session_grid(day, close_minute, observed, manifest, cutoff):
    opening = datetime.combine(day, time(9, 15), tzinfo=IST)
    as_of = timestamp(manifest['as_of'])
    start = as_of - timedelta(days=manifest['requested_days'])
    grid = [opening + timedelta(minutes=i) for i in range(0, close_minute - 555, 5)]
    expected = {t for t in grid if start <= t and t+timedelta(minutes=5) <= min(as_of, cutoff)}
    missing = sorted(expected.difference(observed))
    return dict(regular_close_ist=f'{close_minute // 60:02d}:{close_minute % 60:02d}',
                expected=len(expected), present=len(expected.intersection(observed)),
                missing=[t.strftime('%H:%M') for t in missing],
                outside_grid=sorted(t.strftime('%H:%M') for t in observed.difference(expected)))


def verify_day(report_id, day_text, *, reports=None, datasets=None, evidence=None, fetch=None):
    report = (reports or WorkbenchStore()).read(report_id)
    try:
        day = date.fromisoformat(day_text)
    except (TypeError, ValueError):
        raise ValueError('Select a research session in YYYY-MM-DD format.') from None
    cutoff = timestamp(report['holdout_start'])
    sessions = {s['date'] for s in report['audit']['sessions'] if s['present'] and s['classification'] != 'HOLIDAY_DATA_CONFLICT'}
    if day.isoformat() != day_text or day >= cutoff.date() or day_text not in sessions:
        raise ValueError('Select an observed research session strictly before the holdout.')
    data = (datasets or DatasetStore()).read(report['dataset_id'])
    item = data['manifest']['instrument']
    if (item != report['instrument'] or item.get('segment') != 'NSE_EQ' or item.get('instrument') != 'EQUITY'
            or data['manifest'].get('timeframe') != '5m' or day.weekday() >= 5 or published_holiday(item, day)):
        raise ValueError('A matching NSE cash five-minute snapshot on a regular research date is required.')
    early, late, _, _ = cash_session_bounds(item, day)
    observed = set()
    common, full = [], []
    for row in data['rows']:
        start = timestamp(row['time'])
        if start.date() != day:
            continue
        close = timestamp(row['closed_at'])
        if close < cutoff and close.date() == day:
            observed.add(start)
            end_minute = close.hour*60 + close.minute
            if start.hour*60+start.minute >= 555 and end_minute <= late:
                full.append(row)
                if end_minute <= early:
                    common.append(row)
    if not common:
        raise ValueError('No replayed candles are available for this date.')
    def extremes(selected):
        return dict(count=len(selected), first=selected[0]['time'], last=selected[-1]['time'],
                    low=min(r['low'] for r in selected), high=max(r['high'] for r in selected),
                    volume=sum(r['volume'] for r in selected))
    bars = extremes(common)
    fetch = fetch or download
    cash = source_result(archive_url('CM', day), lambda raw: cash_result(raw, day, item, bars), fetch)
    master = {'status': 'WAITING_FOR_CASH_IDENTITY'}
    future = {'status': 'WAITING_FOR_CASH_IDENTITY'}
    actions = {'status': 'WAITING_FOR_CASH_IDENTITY'}
    if cash.get('identity_match'):
        ticker = cash['ticker']
        if day >= CAS_START:
            master = source_result(master_url(day), lambda raw: master_result(raw, cash, item['id']), fetch)
        else:
            master = {'status': 'BEFORE_CAS_START'}
        if 'eligible' in master or early == late:
            close_minute = early if master.get('eligible') or early == late else late
            if close_minute > early and len(full) != len(common):
                bars = extremes(full)
                cash = compare_cash_bounds(cash,bars)
            master['grid'] = session_grid(day, close_minute, observed, data['manifest'], cutoff)
        future = source_result(archive_url('FO', day), lambda raw: futures_result(raw, day, ticker), fetch)
        actions = source_result(actions_url(day, ticker), lambda raw: actions_result(raw, day, ticker, cash['isin']), fetch)
    result = dict(version='nse-session-evidence-v2', report_id=report_id, dataset_id=report['dataset_id'],
                  session_date=day_text, checked_at=datetime.now(IST).isoformat(), bars=bars,
                  cash=cash, cas_master=master, stock_futures=future, corporate_actions=actions,
                  training_allowed=False, intraday_feature_allowed=False, holdout_evaluated=False)
    return (evidence or EvidenceStore()).save(result)
