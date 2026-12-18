"""Read-only levels and candles for the AI Chart Reader, a separate app on this PC (AI_Chart_Reader/).

The Chart Reader reads a broker's chart picture; with this link it can match the picture's candles to Dhan's to learn
each candle's time and exact price, and draw last week's, yesterday's, today's, the opening range's, last month's and
last quarter's open/high/low/close/50% (insights/levels.py, holidays from the NSE calendar).

Read-only: Dhan candles by symbol, nothing else. No orders, no positions, no funds, no account details.
Shares, indices and the MCX crude oil future; option and futures charts are not linked (their candles depend on the
contract chosen on the broker's page).
"""
from __future__ import annotations

import threading
import time
from datetime import datetime

import pandas as pd

from insights import levels as LV
from insights.config import IST
from insights.technical import data as DA
from insights.technical.report import resolve

FETCH = {'1m': (1, 4), '5m': (5, 20), '15m': (15, 45), '1h': (60, 85)}
BUILT = {'3m': ('1m', 3), '30m': ('15m', 30), '4h': ('1h', 240)}
PERIOD = {'1W': 'W', '1Mo': 'M'}
TIMEFRAMES = ('1m', '3m', '5m', '15m', '30m', '1h', '4h', '1D', '1W', '1Mo')
MAX_COUNT = 1000
TTL = dict(levels=60., candles=20.)
DERIVATIVE = ('FUTIDX', 'FUTSTK', 'OPTIDX', 'OPTSTK')


def _norm(s):
    return ''.join(ch for ch in str(s).upper() if ch.isalnum())


class ChartLink:
    def __init__(self, service, holidays=lambda: None, clock=None):
        self.service, self.holidays = service, holidays
        self.clock = clock or (lambda: datetime.now(IST))
        self._lock = threading.Lock()
        self._cache = {}

    # ---------------------------------------------------------------------------------------------------- helpers
    def _item(self, symbol, now):
        s = str(symbol or '').strip()
        if not s or len(s) > 40:
            raise ValueError('Give a symbol such as RELIANCE, NIFTY or CRUDEOIL.')
        k = _norm(s)
        if k.startswith('CRUDE'):
            s = 'CRUDEOIL'                                # any crude oil contract name links to the MCX crude future
        elif 'FUT' in k or k[-2:] in ('CE', 'PE') and any(c.isdigit() for c in k):
            raise ValueError('Option and futures charts are not linked: their candles depend on the contract on the broker\'s page. '
                             'Open the underlying share or index chart to link it.')
        item = resolve(self.service, s, now, _norm)
        if item.get('instrument') in DERIVATIVE and item.get('kind') != 'commodity':
            raise ValueError('Option and futures charts are not linked.')
        return item

    def _cached(self, key, ttl, build):
        with self._lock:
            hit = self._cache.get(key)
            if hit and time.monotonic()-hit[0] < ttl:
                return hit[1]
        out = build()
        with self._lock:
            self._cache = {k: v for k, v in self._cache.items() if time.monotonic()-v[0] < 600}
            self._cache[key] = (time.monotonic(), out)
        return out

    def _daily(self, item, now):
        broker = self.service.broker
        commodity = item.get('kind') == 'commodity'
        d = None
        for span in ((1100, 200, 120) if commodity else (500,)):
            try:
                d = broker.daily(item, now, days=span)
                break
            except Exception:
                continue
        if d is not None and len(d) and commodity:
            t = now.astimezone(IST)
            if t.hour*60+t.minute < DA.hours(item, t.date())[1]:
                d = d[d.index.date < t.date()]          # Dhan can add today's MCX candle while it still trades.
        return d

    @staticmethod
    def _describe(item):
        return dict(symbol=item.get('ticker') or item.get('symbol'), name=item.get('symbol'), kind=item.get('kind'),
                    exchange='MCX' if item.get('kind') == 'commodity' else 'NSE', security_id=str(item.get('id') or ''))

    # ---------------------------------------------------------------------------------------------------- levels
    def levels(self, symbol, opening=15, now=None):
        now = (now or self.clock()).astimezone(IST)
        try:
            opening = int(opening)
        except (TypeError, ValueError):
            raise ValueError('opening must be 5, 15, 30 or 60 minutes.')
        if opening not in LV.OPENING_MINUTES:
            raise ValueError('opening must be 5, 15, 30 or 60 minutes.')
        item = self._item(symbol, now)

        def build():
            commodity = item.get('kind') == 'commodity'
            open_, close = DA.hours(item, now.date())
            daily = self._daily(item, now)
            notes = []
            try:
                five = self.service.broker.history(item, now, minutes=5, lookback_days=5)
            except Exception as exc:
                five = None
                notes.append(f'Five-minute candles could not be read ({type(exc).__name__}): current day and opening range are '
                             'DATA INSUFFICIENT.')
            if daily is None or not len(daily):
                return dict(ok=False, **self._describe(item), error='Dhan returned no daily candles for this instrument just now.',
                            as_of=now.isoformat(timespec='seconds'))
            hol = None if commodity else self.holidays()
            r = LV.levels(daily, five, now, holidays=hol, open_=open_, close=close, commodity=commodity, opening_minutes=opening)
            return dict(ok=True, **self._describe(item), source='Dhan candles through BharatSignal (read-only)',
                        session=dict(open=f'{open_//60:02d}:{open_ % 60:02d}', close=f'{close//60:02d}:{close % 60:02d}'),
                        opening_minutes=opening, notes=notes+r.get('notes', []), groups=r['groups'], as_of=r['as_of'],
                        flat=LV.flat(r))
        return self._cached(('levels', _norm(symbol), opening, now.strftime('%Y%m%d')), TTL['levels'], build)

    # ---------------------------------------------------------------------------------------------------- candles
    def candles(self, symbol, tf='5m', count=300, now=None):
        now = (now or self.clock()).astimezone(IST)
        if tf not in TIMEFRAMES:
            raise ValueError('tf must be one of ' + ', '.join(TIMEFRAMES) + '.')
        try:
            count = max(10, min(MAX_COUNT, int(count)))
        except (TypeError, ValueError):
            raise ValueError('count must be a number.')
        item = self._item(symbol, now)

        def build():
            commodity = item.get('kind') == 'commodity'
            open_, close = DA.hours(item, now.date())
            broker = self.service.broker
            forming = None
            if tf in FETCH:
                f = broker.history(item, now, minutes=FETCH[tf][0], lookback_days=FETCH[tf][1])
                last_end = f.index[-1]+pd.Timedelta(minutes=FETCH[tf][0]) if f is not None and len(f) else None
                forming = bool(last_end is not None and now < min(last_end, last_end.normalize()+pd.Timedelta(minutes=close)))
            elif tf in BUILT:
                src, m = BUILT[tf]
                raw = broker.history(item, now, minutes=FETCH[src][0], lookback_days=FETCH[src][1])
                full = DA.bucket(raw, m, now+pd.Timedelta(days=1), open_, close)       # keep the running one too
                f = full
                if f is not None and len(f):
                    t = f.index[-1]
                    forming = bool(now < min(t+pd.Timedelta(minutes=m), t.normalize()+pd.Timedelta(minutes=close)))
            else:
                daily = self._daily(item, now)
                if tf == '1D':
                    f = daily
                    forming = False
                    if f is not None and len(f) and not commodity:
                        today = f[f.index.date == now.date()]
                        forming = bool(len(today) and now.hour*60+now.minute < close)
                else:
                    g, form = DA.periods(daily, PERIOD[tf], now, close, None if commodity else self.holidays(), commodity)
                    f = g
                    if form:
                        row = pd.DataFrame([dict(open=form['open'], high=form['high'], low=form['low'], close=form['close'], volume=float('nan'))],
                                           index=[pd.Timestamp(form['start'])])
                        f = pd.concat([g, row])
                        forming = True
                    else:
                        forming = False
            if f is None or not len(f):
                return dict(ok=False, **self._describe(item), tf=tf, error='Dhan returned no candles for this timeframe just now.')
            f = f.tail(count)
            rows = [dict(t=int(pd.Timestamp(t).timestamp()), o=round(float(r.open), 2), h=round(float(r.high), 2),
                         l=round(float(r.low), 2), c=round(float(r.close), 2),
                         v=None if pd.isna(r.volume) else float(r.volume)) for t, r in f.iterrows()]
            has_volume = DA.has_volume(f)
            return dict(ok=True, **self._describe(item), tf=tf, count=len(rows), candles=rows, last_forming=bool(forming),
                        volume=('own' if has_volume else 'none: Dhan index candles carry no volume') if item.get('kind') == 'index'
                        else ('own' if has_volume else 'none'),
                        times='candle start, IST, seconds since 1970', as_of=now.isoformat(timespec='seconds'),
                        source='Dhan candles through BharatSignal (read-only)')
        return self._cached(('candles', _norm(symbol), tf, count, now.strftime('%Y%m%d')), TTL['candles'], build)
