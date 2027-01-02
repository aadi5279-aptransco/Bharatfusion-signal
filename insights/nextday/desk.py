"""When the next-day analysis runs, what it keeps, and how its plans turned out.

It runs whenever the app is open and the market is closed: from 15:40, when the last daily candle is there, through the evening, the night, weekends and holidays, until 9:00 of the
next session. It is made again every half hour, and at once when the US session is over or Asia has opened. From 9:00 the last plan stands unchanged for the day, so that it can be
compared with what happened."""
from __future__ import annotations

import json
import logging
import math
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from insights import files
from insights.config import IST
from insights.exchange_calendar import next_session, session_kind
from insights.nextday import model as M, report as R, world as W

log = logging.getLogger(__name__)
NAMES = ('NIFTY', 'SENSEX')
READY, STOP = (15, 40), (9, 0)                 # from the last daily candle to nine o'clock
EVERY = 1800                                   # seconds between two rounds
AGAIN = 300                                    # after a failed one
WORLD = 600                                    # seconds the world's prices are kept
OPEN = ('REGULAR', 'FULL')
LAST = 260                                     # plans kept in the record


def clock(now, holidays):
    """(the session the plan is for, may it be worked on now?). During a session the plan of that day stands."""
    t, today = (now.hour, now.minute), now.date()
    if session_kind(today, holidays or ()) in OPEN:
        if t < STOP:
            return today, True
        if t < READY:
            return today, False
    return next_session(today, holidays or ()), True


class NextDay:
    def __init__(self, service, holidays, tell=None, now=None, gather=W.gather):
        self.service, self.holidays, self.tell, self.gather = service, holidays, tell or (lambda *a: None), gather
        self.now = now or (lambda: datetime.now(IST))
        self.home = Path(service.root)/'nextday'
        self._lock, self._stop, self._thread = threading.Lock(), threading.Event(), None
        self._world, self._next, self.state = (-1e9, None, None), -1e9, 'WAITING'

    # ---------------------------------------------------------------------------------------------- the data
    def world(self):
        at, got, bad = self._world
        if got is None or time.monotonic()-at > WORLD:
            got, bad = self.gather(since='3 years')
            self._world = (time.monotonic(), got, bad)
        return got, bad

    def sessions(self, symbol, now):
        """The app's own daily candles of an index, the last session built from its five-minute candles when the daily one is not out yet."""
        from insights import levels as LV
        link = self.service.chart_link
        if symbol == 'INDIA VIX':
            from insights.expiry.engine import VIX as item
        else:
            item = link._item(symbol, now)
        daily = link._daily(item, now)
        try:
            five = self.service.broker.history(item, now, minutes=5, lookback_days=5)
        except Exception:
            five = None
        got = LV.sessions(daily, five, now, holidays=self.holidays())
        return got if len(got) else None

    def own(self, name, now):
        """What the app's engines say about the index now. Each part may be missing; the plan names it."""
        out = {}
        for key, work in (('technical', lambda: self.service.technical.analyse(name) if hasattr(self.service, 'technical') else None),
                          ('options', lambda: self.service.expiry.analyse(name, now=now)),
                          ('lines1d', lambda: self.service.chart_link.drawings(name, '1D', 400, now)), ('lines1h', lambda: self.service.chart_link.drawings(name, '1h', 400, now))):
            try:
                got = work()
                if isinstance(got, dict) and (got.get('timeframes') or got.get('chain') or got.get('drawings')):
                    out[key] = got
            except Exception as exc:
                log.info('Next day: %s of %s left out (%s)', key, name, type(exc).__name__)
        return out

    def markets(self, now):
        raw, bad = self.world()
        raw = dict(raw)
        for key, symbol in (('NIFTY', 'NIFTY'), ('SENSEX', 'SENSEX'), ('BANKNIFTY', 'BANKNIFTY'), ('VIX', 'INDIA VIX')):
            try:
                raw[key] = R.patch(raw.get(key), self.sessions(symbol, now))
            except Exception as exc:
                log.info('Next day: own candles of %s left out (%s)', key, type(exc).__name__)
        return raw, R.finished(raw, now), bad

    # ---------------------------------------------------------------------------------------------- the plan
    def _path(self, name, day):
        return self.home/'plans'/f'{name}_{day}.json'

    def _save(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, default=str), 'utf-8')
        files.swap(tmp, path)

    def plan(self, name, day):
        try:
            return json.loads(self._path(name, day).read_text('utf-8'))
        except (OSError, ValueError):
            return None

    def make(self, now, names=NAMES):
        """Works out the plans for the next session and keeps them."""
        day, free = clock(now, self.holidays())
        if not free:
            return False
        raw, markets, bad = self.markets(now)
        done = 0
        for name in names:
            x = markets.get(name)
            if x is None or len(x) < 260:
                raise OSError(f'No daily candles of {name}')
            want = self.before(day)
            if str(x.index[-1].date()) != str(want):
                raise OSError(f'The candle of {want} is not there yet')
            got = R.build(self.service, name, day, now, markets, raw, self.own(name, now))
            if bad:
                got['missing'] += [W.NAMES.get(k, k) for k in bad if k in W.NAMES]
            old = self.plan(name, day)
            self._save(self._path(name, day), clean(got))
            self._note(got)
            if got['reading'] != 'EVENING' and (old or {}).get('reading') != got['reading']:
                self._say(got)
            done += 1
        return done == len(names)

    def before(self, day):
        """The session before `day`."""
        d = day
        for _ in range(30):
            d -= timedelta(days=1)
            if session_kind(d, self.holidays() or ()) in OPEN:
                return d
        raise ValueError('No session before')

    def _say(self, p):
        c, r = p['call'], p['range']
        o = p.get('open')
        self.tell(f"nextday:{p['name']}:{p['day']}:{p['reading']}", f"{p['title']} on {p['day_text']}: {c['word'].lower()}"+(f" ({c['chance']}% for a higher close)" if c.get('chance') is not None else ''),
                  (f"Likely opening near {R._n(o['price'])}. " if o else '')+f"Usual range {R._n(r['low'])} to {R._n(r['high'])}. The plan with levels and scenarios is on Premarket analysis.", 'Premarket analysis')

    # ---------------------------------------------------------------------------------------------- the record
    def _journal(self):
        try:
            d = json.loads((self.home/'journal.json').read_text('utf-8'))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _note(self, p):
        """The last plan before nine o'clock is the one that is judged."""
        with self._lock:
            j = self._journal()
            j[f"{p['day']}:{p['name']}"] = dict(name=p['name'], day=p['day'], built=p['built'], reading=p['reading'], close=p['last']['close'], chance=p['call'].get('chance'), side=p['call'].get('side'), low=p['range']['low'], high=p['range']['high'],
                                                open=(p.get('open') or {}).get('price'))
            self._save(self.home/'journal.json', dict(sorted(j.items())[-2*LAST:]))

    def settle(self, now):
        """Writes down what the index did, once its session is over."""
        with self._lock:
            j = self._journal()
        todo = [k for k, v in j.items() if 'did' not in v and (v['day'] < str(now.date()) or (v['day'] == str(now.date()) and (now.hour, now.minute) >= READY))]
        if not todo:
            return 0
        frames, n = {}, 0
        for k in todo:
            v = j[k]
            if v['name'] not in frames:
                try:
                    frames[v['name']] = self.sessions(v['name'], now)
                except Exception:
                    frames[v['name']] = None
            x = frames[v['name']]
            row = None if x is None else next((r for d, r in x.iterrows() if str(d)[:10] == v['day']), None)
            if row is None:
                continue
            o, h, l, c = (round(float(row[q]), 2) for q in ('open', 'high', 'low', 'close'))
            v['did'] = dict(open=o, high=h, low=l, close=c, change_pct=round(100*(c/v['close']-1), 2), right=None if not v.get('side') else (c > v['close']) == (v['side'] > 0), held=l >= v['low'] and h <= v['high'])
            n += 1
        if n:
            with self._lock:
                now_j = self._journal()
                for k in todo:
                    if 'did' in j[k] and k in now_j:
                        now_j[k]['did'] = j[k]['did']
                self._save(self.home/'journal.json', now_j)
        return n

    def record(self, name):
        rows = [v for v in self._journal().values() if v['name'] == name and 'did' in v]
        rows.sort(key=lambda v: v['day'], reverse=True)
        called = [v for v in rows if v['did']['right'] is not None]
        return dict(days=len(rows), called=len(called), right=sum(v['did']['right'] for v in called), held=sum(v['did']['held'] for v in rows), rows=rows[:20])

    # ---------------------------------------------------------------------------------------------- the clock
    def due(self, now):
        """Is a new round wanted? Every half hour, and at once when more of the night is known."""
        day, free = clock(now, self.holidays())
        if not free or time.monotonic() < self._next:
            return False
        plans = [self.plan(n, day) for n in NAMES]
        if any(p is None for p in plans):
            return True
        built = min(datetime.fromisoformat(p['built']) for p in plans)
        marks = [datetime.combine(d, datetime.min.time(), IST)+timedelta(minutes=m) for d in (now.date(), now.date()-timedelta(days=1)) for m in (165, 440, 500, 530)]      # 2:45 US over, 7:20 and 8:20 Asia open, 8:50 the last look
        return (now-built).total_seconds() >= EVERY or any(built < m <= now for m in marks)

    def tick(self, now=None):
        now = now or self.now()
        try:
            self.settle(now)
        except Exception as exc:
            log.info('Next day: record not settled (%s)', type(exc).__name__)
        if not self.due(now):
            return False
        self.state = 'BUILDING'
        try:
            self.make(now)
            self.state, self._next = 'OK', -1e9
            return True
        except Exception as exc:                             # a source that does not answer: asked again, and the last plan stays
            log.warning('Next day analysis put off (%s)', type(exc).__name__)
            self.state = f'The next try is in a few minutes: {exc}' if isinstance(exc, OSError) else f'The next try is in a few minutes ({type(exc).__name__}).'
            self._next = time.monotonic()+AGAIN
            return False

    def start(self, wait=45):
        if self._thread:
            return

        def run():
            if self._stop.wait(wait):                       # the page comes first
                return
            from insights.data_layer.transport import first
            first()                                         # some twenty requests every half hour: they do not wait behind the scan of all shares
            while not self._stop.is_set():
                self.tick()
                self._stop.wait(30)
        self._thread = threading.Thread(target=run, name='NextDay', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def snapshot(self, now=None):
        now = now or self.now()
        day, free = clock(now, self.holidays())
        out = dict(day=str(day), day_text=R.said(day), working=free, state=self.state, building=self.state == 'BUILDING', plans={}, record={n: self.record(n) for n in NAMES}, tested=R.TESTED)
        for n in NAMES:
            p = self.plan(n, day)
            if p:
                out['plans'][n] = p
        out['status'] = 'OK' if out['plans'] else 'WAITING'
        return out


def clean(x):
    """Plain numbers, no NaN: what JSON can hold."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if hasattr(x, 'item'):
        x = x.item()
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    return str(x) if isinstance(x, (date, pd.Timestamp)) else x


__all__ = ['NextDay', 'clock', 'M']
