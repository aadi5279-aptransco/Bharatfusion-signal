"""Where chart pictures go: the newest picture of every chart, a history of pictures, and what each browser tab is doing.

History rule: a chart that keeps ticking is saved at most once a minute, plus at once on a big change, a new
instrument or timeframe, or a capture asked for by hand. Identical pictures are never saved twice. Old pictures are
deleted after KEEP_DAYS and the oldest go first when the folder passes MAX_STORE_MB.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from . import config
from .imageinfo import EXT, MIME, image_info

STATES = {'capturing', 'paused', 'stopped', 'error', 'needs-permission', 'no-chart'}
_SOURCE_ID = re.compile(r'^[A-Za-z0-9:_\-]{1,80}$')

SCHEMA = """
CREATE TABLE IF NOT EXISTS frames(
  id INTEGER PRIMARY KEY AUTOINCREMENT, received_at TEXT NOT NULL, captured_at TEXT, source_id TEXT, chart_key TEXT,
  host TEXT, broker TEXT, symbol TEXT, timeframe TEXT, reason TEXT, change_level TEXT, change_pct REAL,
  width INTEGER, height INTEGER, bytes INTEGER, fmt TEXT, sha256 TEXT, archived INTEGER NOT NULL DEFAULT 0,
  path TEXT, parsed TEXT);
CREATE INDEX IF NOT EXISTS frames_chart ON frames(chart_key, id);
CREATE INDEX IF NOT EXISTS frames_received ON frames(received_at);
CREATE TABLE IF NOT EXISTS charts(
  chart_key TEXT PRIMARY KEY, display TEXT, symbol TEXT, timeframe TEXT, host TEXT, broker TEXT, last_frame_id INTEGER,
  last_at TEXT, last_archive_at TEXT, last_sha TEXT, latest_path TEXT, latest_fmt TEXT, frames INTEGER DEFAULT 0,
  archived INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS readings(
  frame_id INTEGER PRIMARY KEY, chart_key TEXT, read_at TEXT, status TEXT, confidence INTEGER, ms INTEGER, body TEXT);
CREATE INDEX IF NOT EXISTS readings_chart ON readings(chart_key, frame_id);
CREATE TABLE IF NOT EXISTS calibrations(
  chart_key TEXT PRIMARY KEY, saved_at TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS sources(
  source_id TEXT PRIMARY KEY, first_seen TEXT, last_seen TEXT, state TEXT, note TEXT, host TEXT, chart_key TEXT,
  interval_s REAL, last_frame_at TEXT, frames INTEGER DEFAULT 0);
"""


def _now():
    return datetime.now(config.IST)


def source_id_of(value):
    return value if isinstance(value, str) and _SOURCE_ID.match(value) else 'unknown'


class Store:
    def __init__(self, root=None, keep_days=None, max_mb=None, archive_every_s=None, clock=None):
        self.root = Path(root or config.DATA)
        self.keep_days = keep_days or config.KEEP_DAYS
        self.max_bytes = (max_mb or config.MAX_STORE_MB) * 1024 * 1024
        self.archive_every = timedelta(seconds=archive_every_s if archive_every_s is not None else config.ARCHIVE_EVERY_S)
        self.clock = clock or _now
        self.lock = threading.Lock()
        self.saves = 0
        (self.root / 'latest').mkdir(parents=True, exist_ok=True)
        (self.root / 'frames').mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / 'chart_reader.sqlite'
        with self._db() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(SCHEMA)

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.db_path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    # ------------------------------------------------------------ saving pictures

    def save(self, data, meta, parsed):
        fmt, width, height = image_info(data)
        if not (100 <= width <= 12000 and 60 <= height <= 12000):
            raise ValueError(f'The chart picture is {width}×{height} px; it must be at least 100×60 px.')
        now = self.clock()
        stamp = now.isoformat(timespec='seconds')
        sha = hashlib.sha256(data).hexdigest()
        meta = meta if isinstance(meta, dict) else {}
        source = source_id_of(meta.get('source_id'))
        key = parsed['chart_key']
        instrument, timeframe = parsed.get('instrument') or {}, parsed.get('timeframe') or {}
        reason = str(meta.get('reason') or 'timer')[:20]
        level = str(meta.get('change_level') or 'unknown')[:10]
        pct = meta.get('change_pct') if isinstance(meta.get('change_pct'), (int, float)) else None
        with self.lock, self._db() as db:
            chart = db.execute('SELECT * FROM charts WHERE chart_key=?', (key,)).fetchone()
            duplicate = bool(chart and chart['last_sha'] == sha)
            forced = reason in ('manual', 'first', 'meta') or bool(meta.get('meta_changed')) or level == 'major'
            due = chart is None or not chart['last_archive_at'] or \
                now - datetime.fromisoformat(chart['last_archive_at']) >= self.archive_every
            archive = not duplicate and (forced or due)
            why = 'same picture as before' if duplicate else (
                'new instrument/timeframe' if (meta.get('meta_changed') or reason == 'meta') else
                'asked by hand' if reason == 'manual' else 'big change' if level == 'major' else
                'first picture' if chart is None else 'one-minute history' if due else 'newest picture only')
            latest = Path('latest') / (hashlib.sha1(key.encode()).hexdigest()[:16] + EXT[fmt])
            self._write(self.root / latest, data)
            path = None
            if archive:
                path = Path('frames') / now.strftime('%Y-%m-%d') / f"{now.strftime('%H%M%S')}_{sha[:10]}{EXT[fmt]}"
                self._write(self.root / path, data)
            cur = db.execute(
                'INSERT INTO frames(received_at,captured_at,source_id,chart_key,host,broker,symbol,timeframe,reason,'
                'change_level,change_pct,width,height,bytes,fmt,sha256,archived,path,parsed) '
                'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (stamp, str(meta.get('captured_at') or '')[:40] or None, source, key, parsed['broker']['host'],
                 parsed['broker']['name'], instrument.get('symbol'), timeframe.get('code'), reason, level, pct,
                 width, height, len(data), fmt, sha, int(archive), path and path.as_posix(),
                 json.dumps(parsed, separators=(',', ':'))))
            frame_id = cur.lastrowid
            db.execute(
                'INSERT INTO charts(chart_key,display,symbol,timeframe,host,broker,last_frame_id,last_at,last_archive_at,'
                'last_sha,latest_path,latest_fmt,frames,archived) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,?) '
                'ON CONFLICT(chart_key) DO UPDATE SET display=excluded.display,symbol=excluded.symbol,'
                'timeframe=excluded.timeframe,host=excluded.host,broker=excluded.broker,'
                'last_frame_id=excluded.last_frame_id,last_at=excluded.last_at,'
                'last_archive_at=COALESCE(excluded.last_archive_at,charts.last_archive_at),last_sha=excluded.last_sha,'
                'latest_path=excluded.latest_path,latest_fmt=excluded.latest_fmt,frames=charts.frames+1,'
                'archived=charts.archived+excluded.archived',
                (key, instrument.get('display'), instrument.get('symbol'), timeframe.get('code'),
                 parsed['broker']['host'], parsed['broker']['name'], frame_id, stamp, stamp if archive else None, sha,
                 latest.as_posix(), fmt, int(archive)))
            self._touch_source(db, source, stamp, 'capturing', 'Capturing the chart', parsed['broker']['host'], key,
                               meta.get('capture_s'), frame=True)
        self.saves += 1
        if archive and self.saves % 50 == 0:
            self.prune()
        return {'frame_id': frame_id, 'archived': archive, 'why': why, 'duplicate': duplicate, 'chart_key': key,
                'width': width, 'height': height, 'format': fmt, 'bytes': len(data), 'received_at': stamp}

    @staticmethod
    def _write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + '.part')
        tmp.write_bytes(data)
        os.replace(tmp, path)

    def _touch_source(self, db, source, stamp, state, note, host, chart_key, interval, frame=False):
        interval = float(interval) if isinstance(interval, (int, float)) and 1 <= interval <= 3600 else None
        db.execute(
            'INSERT INTO sources(source_id,first_seen,last_seen,state,note,host,chart_key,interval_s,last_frame_at,frames) '
            'VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(source_id) DO UPDATE SET last_seen=excluded.last_seen,'
            'state=excluded.state,note=excluded.note,host=COALESCE(excluded.host,sources.host),'
            'chart_key=COALESCE(excluded.chart_key,sources.chart_key),'
            'interval_s=COALESCE(excluded.interval_s,sources.interval_s),'
            'last_frame_at=COALESCE(excluded.last_frame_at,sources.last_frame_at),frames=sources.frames+excluded.frames',
            (source, stamp, stamp, state, note, host, chart_key, interval, stamp if frame else None, 1 if frame else 0))

    # ------------------------------------------------------------ browser tab state

    def heartbeat(self, payload):
        payload = payload if isinstance(payload, dict) else {}
        state = payload.get('state')
        if state not in STATES:
            raise ValueError('Unknown state.')
        source = source_id_of(payload.get('source_id'))
        if source == 'unknown':
            raise ValueError('Missing source id.')
        note = str(payload.get('note') or '')[:200]
        host = str(payload.get('host') or '')[:100] or None
        key = payload.get('chart_key') if isinstance(payload.get('chart_key'), str) else None
        stamp = self.clock().isoformat(timespec='seconds')
        with self.lock, self._db() as db:
            self._touch_source(db, source, stamp, state, note, host, key and key[:90], payload.get('capture_s'))
        return {'source_id': source, 'state': state, 'received_at': stamp}

    def status(self):
        now = self.clock()
        with self._db() as db:
            sources = [dict(r) for r in db.execute('SELECT * FROM sources ORDER BY last_seen DESC LIMIT 20')]
            charts = [dict(r) for r in db.execute('SELECT * FROM charts ORDER BY last_at DESC LIMIT 20')]
            today = now.strftime('%Y-%m-%d')
            counts = db.execute('SELECT COUNT(*), COALESCE(SUM(archived),0) FROM frames WHERE received_at>=?',
                                (today,)).fetchone()
        for s in sources:
            age = (now - datetime.fromisoformat(s['last_seen'])).total_seconds()
            allowed = max(35.0, 3 * (s['interval_s'] or 5))   # keep-alives come every 15-20 s
            s['seconds_since_seen'] = round(age)
            s['live'] = s['state'] == 'capturing' and age <= allowed
            if s['state'] == 'capturing' and not s['live']:
                s['state'], s['note'] = 'no signal', (f'No word from the browser for {round(age)} s: the tab may be '
                                                     'closed, the browser shut or the PC asleep. Not monitoring.')
        with self._db() as db:
            for c in charts:
                row = db.execute('SELECT body FROM readings WHERE chart_key=? ORDER BY frame_id DESC LIMIT 1',
                                 (c['chart_key'],)).fetchone()
                c['reading'] = self.summary(json.loads(row['body'])) if row else None
        for c in charts:
            c['latest_image'] = f"/api/frames/{c['last_frame_id']}/image"
            c.pop('last_sha', None)
            c.pop('latest_path', None)
        return {'sources': sources, 'charts': charts, 'today': {'frames': counts[0], 'saved_to_history': counts[1]},
                'storage_mb': round(self._size() / 1048576, 1), 'keep_days': self.keep_days,
                'max_mb': round(self.max_bytes / 1048576), 'checked_at': now.isoformat(timespec='seconds')}

    # ------------------------------------------------------------ what was read off the pictures

    def save_reading(self, frame_id, chart_key, reading):
        """Keeps the reading of the newest picture of a chart and of every picture saved to history; readings of
        pictures that were only ever 'newest' are dropped once a newer one is read."""
        stamp = self.clock().isoformat(timespec='seconds')
        reading = dict(reading, frame_id=frame_id, chart_key=chart_key, read_at=stamp)
        with self.lock, self._db() as db:
            db.execute('INSERT OR REPLACE INTO readings(frame_id,chart_key,read_at,status,confidence,ms,body) '
                       'VALUES(?,?,?,?,?,?,?)',
                       (int(frame_id), chart_key, stamp, str(reading.get('status')), int(reading.get('confidence') or 0),
                        int(reading.get('ms') or 0), json.dumps(reading, separators=(',', ':'))))
            db.execute('DELETE FROM readings WHERE chart_key=? AND frame_id<? AND frame_id IN '
                       '(SELECT id FROM frames WHERE archived=0)', (chart_key, int(frame_id)))
        return stamp

    # ------------------------------------------------------------ manual calibration (two prices you set)

    def calibration(self, chart_key):
        with self._db() as db:
            row = db.execute('SELECT body FROM calibrations WHERE chart_key=?', (str(chart_key)[:120],)).fetchone()
        return json.loads(row['body']) if row else None

    def save_calibration(self, chart_key, record):
        with self._db() as db:
            db.execute('INSERT OR REPLACE INTO calibrations(chart_key,saved_at,body) VALUES(?,?,?)',
                       (str(chart_key)[:120], self.clock().isoformat(timespec='seconds'), json.dumps(record)))

    def clear_calibration(self, chart_key):
        with self._db() as db:
            return db.execute('DELETE FROM calibrations WHERE chart_key=?', (str(chart_key)[:120],)).rowcount > 0

    def reading(self, frame_id):
        with self._db() as db:
            row = db.execute('SELECT body FROM readings WHERE frame_id=?', (int(frame_id),)).fetchone()
        return json.loads(row['body']) if row else None

    def same_picture(self, frame_id, limit=8):
        """Other frames of the chart with exactly this picture, newest first. An unchanged chart is not read again, so its
        reading stays under the first frame's number."""
        with self._db() as db:
            rows = db.execute('SELECT b.id FROM frames a JOIN frames b ON b.chart_key=a.chart_key AND b.sha256=a.sha256 AND b.id<>a.id '
                              'WHERE a.id=? ORDER BY b.id DESC LIMIT ?', (int(frame_id or 0), int(limit))).fetchall()
        return [r['id'] for r in rows]

    def latest_reading(self, chart_key):
        with self._db() as db:
            row = db.execute('SELECT body FROM readings WHERE chart_key=? ORDER BY frame_id DESC LIMIT 1',
                             (chart_key,)).fetchone()
        return json.loads(row['body']) if row else None

    @staticmethod
    def summary(reading):
        """The short form shown on the captures page and in the popup."""
        if not reading:
            return None
        scale = reading.get('price_scale') or {}
        candles = reading.get('candles') or {}
        items = candles.get('items') or []
        cur = reading.get('current_price') or {}
        return {'frame_id': reading.get('frame_id'), 'read_at': reading.get('read_at'), 'status': reading.get('status'),
                'confidence': reading.get('confidence'), 'reason': reading.get('reason'), 'ms': reading.get('ms'),
                'current_price': cur.get('value') if cur.get('status') == 'READ' else None,
                'current_source': cur.get('source') if cur.get('status') == 'READ' else cur.get('reason'),
                'scale': scale.get('scale'), 'price_per_px': scale.get('price_per_px'),
                'scale_labels': sum(1 for t in scale.get('labels') or [] if t.get('used')),
                'candles': candles.get('count', 0), 'precision': candles.get('precision'),
                'last_candle': {k: items[-1].get(k) for k in ('dir', 'o', 'h', 'l', 'c')} if items else None,
                'lines': [{'name': ln.get('name'), 'colour': ln.get('colour'), 'last': ln.get('last_value')}
                          for ln in reading.get('lines') or []],
                'volume': (reading.get('volume') or {}).get('status'),
                'scale_fit_px': scale.get('fit_error_px'),
                'failed': [f"{c.get('what')} ({c.get('detail')})" for c in reading.get('cross_checks') or []
                           if c.get('ok') is False],
                'checks_passed': sum(1 for c in reading.get('cross_checks') or [] if c.get('ok') is True),
                'warnings': list(reading.get('warnings') or []),
                'scale_basis': scale.get('basis'),
                'link': {k: (reading.get('chart_link') or {}).get(k) for k in ('status', 'symbol', 'timeframe', 'reason')}
                if reading.get('chart_link') else None,
                'times': {k: (reading.get('chart_map') or {}).get(k) for k in ('status', 'reason', 'first_time', 'last_time')}
                if reading.get('chart_map') else None,
                'levels': Store._levels_short(reading.get('levels')),
                'guide': Store._guide_short(reading.get('drawings')),
                'company': reading.get('company'),
                'options': reading.get('options'),
                'trend': Store._trend_short(reading.get('trendlines')),
                'verdict': reading.get('verdict') or ({'call': 'NO TRADE', 'why': [reading.get('reason') or 'The picture could not be read.']}
                                                      if reading.get('status') == 'DATA INSUFFICIENT' else None),
                'signals': {'status': (reading.get('signals') or {}).get('status'), 'context': (reading.get('signals') or {}).get('context'),
                            'tested': (reading.get('signals') or {}).get('tested'), 'volume': (reading.get('signals') or {}).get('volume'),
                            'items': [{k: e.get(k) for k in ('kind', 'group', 'dir', 'text', 'candles_ago', 'tested')}
                                      for e in ((reading.get('signals') or {}).get('items') or [])[:8]]}
                if reading.get('signals') else None,
                'mtf': {'status': (reading.get('mtf') or {}).get('status'),
                        'text': ((reading.get('mtf') or {}).get('alignment') or {}).get('text'),
                        'agree': ((reading.get('mtf') or {}).get('alignment') or {}).get('agree')}
                if reading.get('mtf') else None}

    @staticmethod
    def _trend_short(t):
        """The Trendlines card of the popup: direction, support, resistance and what each line does."""
        if not t:
            return None
        if t.get('status') != 'READ':
            return {'status': t.get('status'), 'reason': t.get('reason')}
        texts = [x['text'] for x in t['lines']] + ([t['shape']['text']] if t.get('shape') else []) + [t['regression']['text']]
        return {'status': 'READ', 'lines': texts, **{k: t.get(k) for k in ('tf', 'source', 'candles', 'price', 'direction', 'turn', 'support', 'resistance', 'tested')}}

    @staticmethod
    def _guide_short(drawings):
        """Drawing counts, the guide's first lines and the nearest levels to watch, for the popup."""
        if not drawings:
            return None
        if drawings.get('status') != 'READ':
            return {'status': drawings.get('status'), 'reason': drawings.get('reason')}
        g = drawings.get('guide') or {}
        return {'status': 'READ', 'tf': drawings.get('tf'), 'counts': drawings.get('counts'),
                'drawn': sum(1 for d in drawings.get('items') or [] if d.get('visible')),
                'summary': (g.get('summary') or [])[:3], 'watch': [{k: w.get(k) for k in ('side', 'level', 'text')}
                                                                  for w in (g.get('watch') or [])[:4]],
                'alerts': [{'text': a.get('text'), 'kind': a.get('kind'), 'dir': a.get('dir'),
                            'works': (a.get('tested') or {}).get('works')} for a in (drawings.get('alerts') or [])[:3]],
                'tested': g.get('tested'), 'note': g.get('note'), 'placed_with': drawings.get('placed_with')}

    @staticmethod
    def _levels_short(levels):
        if not levels:
            return None
        if levels.get('status') != 'READ':
            return {'status': levels.get('status'), 'reason': levels.get('reason'), 'rows': []}
        rows = []
        for g in levels.get('groups') or []:
            if g.get('status') != 'READ':
                rows.append({'group': g.get('label'), 'missing': g.get('reason')})
                continue
            for lv in g.get('levels') or []:
                rows.append({'group': g.get('label'), 'key': lv.get('key'), 'value': lv.get('value'),
                             'visible': lv.get('visible')})
        return {'status': 'READ', 'rows': rows, 'drawn_with': levels.get('drawn_with')}

    # ------------------------------------------------------------ reading back

    def frames(self, limit=50, chart_key=None):
        limit = max(1, min(500, int(limit)))
        sql = ('SELECT id,received_at,captured_at,source_id,chart_key,host,broker,symbol,timeframe,reason,change_level,'
               'change_pct,width,height,bytes,fmt,archived FROM frames')
        args = ()
        if chart_key:
            sql += ' WHERE chart_key=?'
            args = (chart_key,)
        with self._db() as db:
            return [dict(r) for r in db.execute(sql + ' ORDER BY id DESC LIMIT ?', args + (limit,))]

    def frame(self, frame_id):
        with self._db() as db:
            row = db.execute('SELECT * FROM frames WHERE id=?', (int(frame_id),)).fetchone()
        if row is None:
            return None
        out = dict(row)
        out['parsed'] = json.loads(out['parsed']) if out['parsed'] else None
        return out

    def image(self, frame_id, latest_ok=True):
        """Picture bytes of a saved frame. A frame kept as 'newest picture only' is served while it is still newest."""
        with self._db() as db:
            row = db.execute('SELECT id,chart_key,path,fmt FROM frames WHERE id=?', (int(frame_id),)).fetchone()
            if row is None:
                return None
            path = row['path']
            if not path and latest_ok:
                chart = db.execute('SELECT last_frame_id,latest_path FROM charts WHERE chart_key=?',
                                   (row['chart_key'],)).fetchone()
                if chart and chart['last_frame_id'] == row['id']:
                    path = chart['latest_path']
        if not path:
            return None
        file = (self.root / path).resolve()
        if self.root.resolve() not in file.parents or not file.is_file():
            return None
        return file.read_bytes(), MIME[row['fmt']]

    # ------------------------------------------------------------ housekeeping

    def _size(self):
        total = 0
        for folder in ('frames', 'latest'):
            for p in (self.root / folder).rglob('*'):
                if p.is_file():
                    total += p.stat().st_size
        return total

    def prune(self):
        now = self.clock()
        cutoff = (now - timedelta(days=self.keep_days)).isoformat(timespec='seconds')
        removed = 0
        with self.lock, self._db() as db:
            old = db.execute('SELECT id,path FROM frames WHERE received_at<?', (cutoff,)).fetchall()
            for row in old:
                removed += self._unlink(row['path'])
            db.execute('DELETE FROM frames WHERE received_at<?', (cutoff,))
            db.execute('DELETE FROM readings WHERE frame_id NOT IN (SELECT id FROM frames)')
            size = self._size()
            if size > self.max_bytes:
                for row in db.execute('SELECT id,path,bytes FROM frames WHERE archived=1 ORDER BY id').fetchall():
                    if size <= self.max_bytes * 0.9:
                        break
                    removed += self._unlink(row['path'])
                    size -= row['bytes'] or 0
                    db.execute('UPDATE frames SET archived=0,path=NULL WHERE id=?', (row['id'],))
        for day in (self.root / 'frames').iterdir():
            if day.is_dir() and not any(day.iterdir()):
                shutil.rmtree(day, ignore_errors=True)
        return {'removed_files': removed}

    def _unlink(self, path):
        if not path:
            return 0
        try:
            (self.root / path).unlink()
            return 1
        except FileNotFoundError:
            return 0
