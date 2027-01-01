"""Timestamped option-chain snapshots and everything the engine must remember between reads.

  snaps     the strikes near the money every few minutes: genuine intraday OI changes, wall migration, IV change
  iv_hist   the ATM IV at the end of each day: IV rank and percentile (shown only with 20 days or more)
  signals   every BUY CE / BUY PE card issued, with its outcome checked against later snapshots
  alerts    which alerts were sent, so each is sent once
  reads     every reading of the six engines (intel.py): scores, steps, regime and decision, for the timeline and the replay
  calls     the steady calls of the Index Options desk (live.py), as they were given and how they went
  baseline  the previous session's close and OI of each stock future (for the F&O stock radar)
All in ROOT/expiry/expiry.sqlite; market data only, no credentials.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

KEEP_DAYS = 20
MIN_GAP = 120            # seconds between two saved snapshots of one chain


class Store:
    def __init__(self, root):
        self.path = Path(root)/'expiry'/'expiry.sqlite'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        with closing(self._db()) as db, db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS snaps(u TEXT, expiry TEXT, ts INTEGER, day TEXT, spot REAL, atm REAL, straddle REAL, iv REAL,
                                             pcr REAL, sup REAL, res REAL, rows TEXT, PRIMARY KEY(u, expiry, ts));
            CREATE TABLE IF NOT EXISTS iv_hist(u TEXT, day TEXT, iv REAL, PRIMARY KEY(u, day));
            CREATE TABLE IF NOT EXISTS signals(id TEXT PRIMARY KEY, u TEXT, day TEXT, ts INTEGER, card TEXT, outcome TEXT);
            CREATE TABLE IF NOT EXISTS alerts(k TEXT PRIMARY KEY, ts INTEGER);
            CREATE TABLE IF NOT EXISTS calls(id TEXT PRIMARY KEY, u TEXT, day TEXT, bar TEXT, body TEXT);
            CREATE TABLE IF NOT EXISTS reads(u TEXT, expiry TEXT, ts INTEGER, day TEXT, spot REAL, body TEXT, PRIMARY KEY(u, expiry, ts));
            CREATE TABLE IF NOT EXISTS baseline(day TEXT, sid TEXT, close REAL, oi REAL, PRIMARY KEY(day, sid));
            ''')

    def _db(self):
        db = sqlite3.connect(self.path, timeout=30)
        db.execute('PRAGMA journal_mode=WAL')
        return db

    def _run(self, sql, args=(), many=False):
        with self.lock, closing(self._db()) as db, db:
            return (db.executemany if many else db.execute)(sql, args)

    def _all(self, sql, args=()):
        with self.lock, closing(self._db()) as db:
            return db.execute(sql, args).fetchall()

    # Snapshots
    def save(self, u, expiry, ts, day, spot, atm, straddle, iv, pcr, sup, res, rows, force=False):
        last = self._all('SELECT MAX(ts) FROM snaps WHERE u=? AND expiry=?', (u, expiry))[0][0]
        if not force and last is not None and ts-last < MIN_GAP:
            return False
        self._run('INSERT OR REPLACE INTO snaps VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                  (u, expiry, int(ts), day, spot, atm, straddle, iv, pcr, sup, res, json.dumps(rows)))
        self._run('DELETE FROM snaps WHERE ts<?', (int(ts)-KEEP_DAYS*86400,))
        return True

    @staticmethod
    def _snap(r):
        if not r:
            return None
        keys = ('u', 'expiry', 'ts', 'day', 'spot', 'atm', 'straddle', 'iv', 'pcr', 'sup', 'res', 'rows')
        d = dict(zip(keys, r))
        d['rows'] = json.loads(d['rows'] or '[]')
        return d

    def last_expiry(self, u, today):
        """The newest expiry before `today` that was read for this underlying, or None. Read from the kept snapshots, never from a weekday."""
        r = self._all('SELECT MAX(expiry) FROM snaps WHERE u=? AND expiry<?', (u, today))
        return r[0][0] if r else None

    def previous(self, u, expiry, ts, min_age=240):
        r = self._all('SELECT * FROM snaps WHERE u=? AND expiry=? AND ts<=? ORDER BY ts DESC LIMIT 1', (u, expiry, int(ts)-min_age))
        return self._snap(r[0] if r else None)

    def hour_ago(self, u, expiry, day, ts, age=3600, least=1200, since=0):
        """Today's snapshot about an hour old, or today's first one when that is at least `least` seconds old. since: the open of the market."""
        r = self._all('SELECT * FROM snaps WHERE u=? AND expiry=? AND day=? AND ts BETWEEN ? AND ? ORDER BY ts DESC LIMIT 1', (u, expiry, day, int(since), int(ts)-age))
        if not r:
            r = self._all('SELECT * FROM snaps WHERE u=? AND expiry=? AND day=? AND ts BETWEEN ? AND ? ORDER BY ts LIMIT 1', (u, expiry, day, int(since), int(ts)-least))
        return self._snap(r[0] if r else None)

    def first(self, u, expiry, day, since=0, until=1e11):
        """The day's first snapshot; since: the open of the market. One of 07:37 holds yesterday's closing prices (seen on 1 January 2027)."""
        r = self._all('SELECT * FROM snaps WHERE u=? AND expiry=? AND day=? AND ts BETWEEN ? AND ? ORDER BY ts LIMIT 1', (u, expiry, day, int(since), int(until)))
        return self._snap(r[0] if r else None)

    def path_of(self, u, expiry, since):
        """(ts, spot, rows) of the snapshots since `since`, oldest first (for checking signal outcomes)."""
        return [(t, s, json.loads(rw or '[]')) for t, s, rw in
                self._all('SELECT ts, spot, rows FROM snaps WHERE u=? AND expiry=? AND ts>=? ORDER BY ts', (u, expiry, int(since)))]

    def day_of(self, u, expiry, day, since=0, until=1e11):
        """All snapshots of one day between the open and the close, oldest first."""
        return [self._snap(r) for r in self._all('SELECT * FROM snaps WHERE u=? AND expiry=? AND day=? AND ts BETWEEN ? AND ? ORDER BY ts', (u, expiry, day, int(since), int(until)))]

    # Readings of the six engines
    def save_read(self, u, expiry, ts, day, spot, body):
        last = self._all('SELECT MAX(ts) FROM reads WHERE u=? AND expiry=?', (u, expiry))[0][0]
        if last is not None and ts-last < MIN_GAP:
            return False
        self._run('INSERT OR REPLACE INTO reads VALUES(?,?,?,?,?,?)', (u, expiry, int(ts), day, spot, json.dumps(body)))
        self._run('DELETE FROM reads WHERE ts<?', (int(ts)-KEEP_DAYS*86400,))
        return True

    def reads(self, u, expiry, day):
        return [dict(json.loads(b), ts=t, spot=s) for t, s, b in self._all('SELECT ts, spot, body FROM reads WHERE u=? AND expiry=? AND day=? ORDER BY ts', (u, expiry, day))]

    def read_days(self, u):
        """[(day, expiry, readings)] that can be replayed, the newest first."""
        return [(d, e, n) for d, e, n in self._all('SELECT day, expiry, COUNT(*) FROM reads WHERE u=? GROUP BY day, expiry ORDER BY day DESC, COUNT(*) DESC', (u,))]

    # ATM IV history
    def record_iv(self, u, day, iv):
        if iv:
            self._run('INSERT OR REPLACE INTO iv_hist VALUES(?,?,?)', (u, day, float(iv)))

    def seed_iv(self, u, pairs):
        self._run('INSERT OR IGNORE INTO iv_hist VALUES(?,?,?)', [(u, d, float(v)) for d, v in pairs if v and 3 <= v <= 150], many=True)

    def iv_rank(self, u, iv, today, need=20, days=252):
        xs = [v for (v,) in self._all('SELECT iv FROM iv_hist WHERE u=? AND day<? AND iv BETWEEN 3 AND 150 ORDER BY day DESC LIMIT ?',
                                      (u, today, days))]
        if iv is None or len(xs) < need:
            return dict(percentile=None, rank=None, days=len(xs), note=f'{len(xs)} days of ATM IV history; {need} needed')
        ys = sorted(xs)
        lo, hi = ys[int(.05*(len(ys)-1))], ys[int(.95*(len(ys)-1))]         # 5th and 95th percentiles: one odd day cannot set the scale
        return dict(percentile=round(100*sum(v <= iv for v in xs)/len(xs), 1), rank=round(min(100, max(0, 100*(iv-lo)/(hi-lo))), 1) if hi > lo else None,
                    days=len(xs), low=round(lo, 2), high=round(hi, 2))

    # Signals
    def add_signal(self, sid, u, day, ts, card):
        self._run('INSERT OR IGNORE INTO signals VALUES(?,?,?,?,?,?)', (sid, u, day, int(ts), json.dumps(card), None))

    def open_signals(self):
        return [(i, u, ts, json.loads(c)) for i, u, ts, c in self._all('SELECT id, u, ts, card FROM signals WHERE outcome IS NULL')]

    def close_signal(self, sid, outcome):
        self._run('UPDATE signals SET outcome=? WHERE id=?', (json.dumps(outcome), sid))

    def signals(self, limit=200):
        return [dict(id=i, underlying=u, day=d, ts=t, card=json.loads(c), outcome=json.loads(o) if o else None)
                for i, u, d, t, c, o in self._all('SELECT * FROM signals ORDER BY ts DESC LIMIT ?', (limit,))]

    # Steady calls
    def save_call(self, call):
        self._run('INSERT OR REPLACE INTO calls VALUES(?,?,?,?,?)', (call['id'], call['name'], call['bar'][:10], call['bar'], json.dumps(call)))

    def calls(self, u, day):
        return [json.loads(b) for (b,) in self._all('SELECT body FROM calls WHERE u=? AND day=? ORDER BY bar', (u, day))]

    def recent_calls(self, limit=60):
        return [json.loads(b) for (b,) in self._all('SELECT body FROM calls ORDER BY bar DESC LIMIT ?', (limit,))]

    # Alerts
    def seen(self, key):
        """Was this message sent before? Nothing is written."""
        with self.lock, closing(self._db()) as db:
            return db.execute('SELECT 1 FROM alerts WHERE k=?', (key,)).fetchone() is not None

    def once(self, key, ts):
        with self.lock, closing(self._db()) as db, db:
            cur = db.execute('INSERT OR IGNORE INTO alerts VALUES(?,?)', (key, int(ts)))
            db.execute('DELETE FROM alerts WHERE ts<?', (int(ts)-7*86400,))
            return cur.rowcount == 1

    # Stock futures baseline
    def save_baseline(self, day, rows):
        self._run('INSERT OR REPLACE INTO baseline VALUES(?,?,?,?)', [(day, sid, c, oi) for sid, c, oi in rows], many=True)

    def drop_baseline(self, day, sids):
        """Forget saved values that cannot be right, so they are read again."""
        self._run('delete from baseline where day=? and sid=?', [(day, str(s)) for s in sids], many=True)

    def baseline(self, day):
        """{security id: (close, oi)} saved for `day` (the previous session)."""
        return {sid: (c, oi) for sid, c, oi in self._all('SELECT sid, close, oi FROM baseline WHERE day=?', (day,))}
