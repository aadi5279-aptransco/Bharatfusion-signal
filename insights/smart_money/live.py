"""The app's side of the smart money engine: starts the daily build as a separate low-priority process when it is due,
reads its result, and during the session checks the watched shares once every five minutes with one quote request.

Intraday rule (tested in intraday_study.py, chosen on 2024-01 to 2025-11 and read once on 2025-12 to 2026-12):
at the first check from 11:15, BUY a share with yesterday's RS rating of 70 or more that trades above its VWAP, is up 0.5
point or more against the average watched share, and has traded at least twice its usual volume for the time of day.
SELL is the mirror for RS 30 or less in Stage 4. Stop at the day's low (high for SELL), exit at 15:15.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, time as dtime, timedelta
from pathlib import Path

from insights.config import IST, is_market_session
from insights.smart_money import actions
from insights.smart_money.splits import change_today, split_today

CHECK = dtime(11, 15)
LAST_ENTRY = dtime(11, 45)
EXIT = dtime(15, 15)
EVERY = 300                    # Seconds between quote checks.
BUILD_AFTER = dtime(18, 45)    # NSE publishes the day's bhavcopy in the evening.
RETRY = 3600                   # Seconds before a failed or empty build is tried again.
BUILD_LIMIT = 1800             # Seconds a build may run.
PACE = 2.0
LEAD = .5
# Usual share of a day's volume traded by each quarter hour from 09:15, measured on the one-minute candles of 60 shares.
FRACTION = {15: .088, 30: .14, 45: .182, 60: .222, 75: .259, 90: .296, 105: .33, 120: .365, 135: .396, 150: .427, 165: .459,
            180: .49, 195: .519, 210: .55, 225: .58, 240: .609, 255: .638, 270: .668, 285: .696, 300: .728, 315: .761, 330: .799,
            345: .841, 360: .917, 375: 1.0}
PROJECT = Path(__file__).resolve().parents[2]


def usual_fraction(now):
    """Share of a usual day's volume traded by `now`, interpolated between quarter hours."""
    m = (now.hour*60+now.minute)-555
    if m <= 0:
        return None
    keys = sorted(FRACTION)
    if m >= keys[-1]:
        return 1.0
    lo = max([0]+[k for k in keys if k <= m])
    hi = min(k for k in keys if k > m)
    a = FRACTION.get(lo, 0)
    return a+(FRACTION[hi]-a)*(m-lo)/(hi-lo)


def judge(rows, quotes, now, notices=None):
    """The live reading of every watched share, and which meet the BUY or SELL rule now. `notices`: the splits and bonuses that
    take effect today (actions.today)."""
    frac = usual_fraction(now)
    seen = []
    for side, group in (('BUY', 'strong'), ('SELL', 'weak')):
        for r in rows.get(group, []):
            q = quotes.get(str(r.get('id')))
            if not q:
                continue
            vwap = q.get('average_price')
            ratio = split_today(r.get('close'), q, (notices or {}).get(r['symbol']))     # A split today: the usual volume is still on the old scale.
            vol20 = (r.get('volume20') or 0)/ratio
            pace = q['volume']/(vol20*frac) if frac and vol20 else None
            seen.append(dict(symbol=r['symbol'], id=r.get('id'), side=side, rs=r.get('rs'), stage=r.get('stage'), price=q['last_price'],
                             change=change_today(r.get('close'), q, ratio), vwap=round(float(vwap), 2) if vwap else None, pace=round(pace, 2) if pace else None,
                             high=q.get('day_high'), low=q.get('day_low')))
    if not seen:
        return [], None
    market = sum(x['change'] for x in seen)/len(seen)
    for x in seen:
        x['lead'] = round(x['change']-market, 2)
        why = []
        if x['vwap'] is None:
            why.append('VWAP not in the quote')
        elif (x['price'] > x['vwap']) != (x['side'] == 'BUY'):
            why.append('on the wrong side of VWAP')
        if (x['lead'] >= LEAD) != (x['side'] == 'BUY') or abs(x['lead']) < LEAD:
            why.append(f'not {LEAD} point {"ahead of" if x["side"] == "BUY" else "behind"} the average watched share')
        if x['pace'] is None or x['pace'] < PACE:
            why.append(f'volume under {PACE} times usual')
        x['meets'] = not why
        x['missing'] = why
    return seen, round(market, 2)


class SmartMoney:
    def __init__(self, broker, root, holidays=lambda: None, spawn=None, clock=None):
        self.broker = broker
        self.root = Path(root)
        self.home = self.root/'smart_money'
        self.holidays = holidays
        self.spawn = spawn or self._spawn
        self.clock = clock or (lambda: datetime.now(IST))
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._proc = None
        self._proc_started = 0.
        self._last_try = 0.
        self._last_quote = 0.
        self._daily, self._daily_mtime = {}, None
        self._live = dict(status='WAITING', rows=[], signals=[])
        from insights.smart_money.footprints import Footprints
        self.footprints = Footprints(self)
        from insights.smart_money.opening import Opening
        self.opening = Opening(self, self.footprints)
        from insights.smart_money.stretch import Stretch
        self.stretch = Stretch(self)
        from insights.preopen import PreOpen
        self.preopen = PreOpen(self)
        self.jobs = []                      # Called with the time after each round, e.g. the Strong stocks picks (insights/strong.py).

    # ------------------------------------------------------------------ daily build
    def has_history(self):
        return (self.home/'panel.npz').exists() or (self.root/'research'/'gap_study'/'shares.json').exists()

    def daily(self):
        p = self.home/'daily.json'
        try:
            m = p.stat().st_mtime
        except OSError:
            return {}
        with self._lock:
            if m != self._daily_mtime:
                try:
                    self._daily, self._daily_mtime = json.loads(p.read_text('utf-8')), m
                except (OSError, ValueError):
                    pass
            return self._daily

    def expected_day(self, now):
        """The latest session whose bhavcopy should be out."""
        day = now.date() if now.time() >= BUILD_AFTER else now.date()-timedelta(days=1)
        for _ in range(12):
            if day.weekday() < 5 and self._trading(day):
                return day
            day -= timedelta(days=1)
        return None

    def _trading(self, day):
        cal = self.holidays()
        if cal is None:
            return True
        return is_market_session(datetime.combine(day, dtime(10, 0), IST), cal)

    def build_due(self, now):
        if not self.has_history() or os.getenv('BHARATSIGNAL_SMART_MONEY', '1') == '0':
            return False
        if self._proc is not None or time.monotonic()-self._last_try < RETRY and self._last_try:
            return False
        d = self.daily()
        want = self.expected_day(now)
        return not d.get('asof') or (want is not None and d['asof'] < str(want))

    def _spawn(self):
        flags = 0
        if os.name == 'nt':
            flags = getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0x4000) | getattr(subprocess, 'CREATE_NO_WINDOW', 0x8000000)
        return subprocess.Popen([sys.executable, '-m', 'insights.smart_money.engine', '--root', str(self.root)], cwd=str(PROJECT),
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags,
                                **({} if os.name == 'nt' else dict(preexec_fn=lambda: os.nice(10))))

    def tick_build(self, now):
        if self._proc is not None:
            if self._proc.poll() is None:
                if time.monotonic()-self._proc_started > BUILD_LIMIT:
                    self._proc.kill()
                    self._proc = None
                return
            self._proc = None
        if self.build_due(now):
            self._last_try = time.monotonic()
            self._proc_started = time.monotonic()
            try:
                self._proc = self.spawn()
            except OSError:
                self._proc = None

    def building(self):
        return self._proc is not None and self._proc.poll() is None

    # ------------------------------------------------------------------ intraday
    def tick_live(self, now):
        if not is_market_session(now, self.holidays()):          # Fails closed without the holiday file, like the rest of the app.
            return
        if time.monotonic()-self._last_quote < EVERY and self._last_quote:
            return
        watch = self.daily().get('watch') or {}
        items = [dict(segment='NSE_EQ', id=r['id'], kind='stock', symbol=r['symbol']) for g in ('strong', 'weak') for r in watch.get(g, []) if r.get('id')]
        if not items or not callable(getattr(self.broker, 'market_quotes', None)):
            return
        self._last_quote = time.monotonic()
        try:
            quotes = self.broker.market_quotes(items[:500], now)
        except Exception:
            quotes = {}
        self.update_live(watch, quotes, now)

    def update_live(self, watch, quotes, now):
        rows, market = judge(watch, quotes, now, actions.today(self.home, self.daily().get('asof') or now.date(), now.date()))
        path = self.home/f'intraday_{now.date()}.json'
        state = self._live if self._live.get('day') == str(now.date()) else self._load_day(path, now)
        signals = state.get('signals', [])
        taken = {s['symbol'] for s in signals}
        if CHECK <= now.time() <= LAST_ENTRY:
            for x in rows:
                if x['meets'] and x['symbol'] not in taken:
                    stop = x['low'] if x['side'] == 'BUY' else x['high']
                    signals.append(dict(symbol=x['symbol'], side=x['side'], at=now.isoformat(timespec='minutes'), price=x['price'], stop=stop,
                                        state='OPEN', rs=x['rs'], lead=x['lead'], pace=x['pace']))
        price = {x['symbol']: x['price'] for x in rows}
        for s in signals:
            p = price.get(s['symbol'])
            if s['state'] != 'OPEN' or p is None:
                continue
            sign = 1 if s['side'] == 'BUY' else -1
            s['now'] = p
            s['result'] = round(sign*100*(p/s['price']-1), 2)
            if s['stop'] and sign*(p-s['stop']) <= 0:
                s['state'] = 'STOPPED'
            elif now.time() >= EXIT:
                s['state'] = 'CLOSED'
        live = dict(status='LIVE' if quotes else 'NO QUOTES', day=str(now.date()), checked=now.isoformat(timespec='seconds'), market=market,
                    rows=sorted(rows, key=lambda x: (not x['meets'], -abs(x['lead']))), signals=signals)
        with self._lock:
            self._live = live
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            tmp = Path(str(path)+'.tmp')
            tmp.write_text(json.dumps(dict(day=live['day'], signals=signals)), 'utf-8')
            os.replace(tmp, path)
        except OSError:
            pass

    def _load_day(self, path, now):
        try:
            d = json.loads(path.read_text('utf-8'))
            if d.get('day') == str(now.date()):
                return d
        except (OSError, ValueError):
            pass
        return dict(day=str(now.date()), signals=[])

    def live(self):
        now = self.clock()
        with self._lock:
            live = dict(self._live)
        if live.get('day') != str(now.date()):
            live = dict(self._load_day(self.home/f'intraday_{now.date()}.json', now), status='WAITING', rows=[])
        return live

    # ------------------------------------------------------------------ thread
    def start(self):
        if self._thread:
            return
        def run():
            while not self._stop.wait(30):
                now = self.clock()
                try:
                    self.tick_build(now)
                    self.tick_live(now)
                except Exception:
                    pass
                try:
                    self.footprints.tick(now)
                except Exception:
                    pass
                try:
                    self.opening.tick(now)
                except Exception:
                    pass
                try:
                    self.stretch.tick(now)
                except Exception:
                    pass
                try:
                    self.preopen.tick(now)
                except Exception:
                    pass
                for job in list(self.jobs):
                    try:
                        job(now)
                    except Exception:
                        pass
        self._thread = threading.Thread(target=run, name='smart-money', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def status(self):
        d = self.daily()
        try:
            build = json.loads((self.home/'build.json').read_text('utf-8'))
        except (OSError, ValueError):
            build = {}
        return dict(status=d.get('status') or ('NO PRICE HISTORY' if not self.has_history() else 'WAITING FOR FIRST BUILD'), asof=d.get('asof'),
                    built=d.get('built'), building=self.building(), market=d.get('market'), model=d.get('model'), last_build=build)
