"""Read-only levels and candles for the AI Chart Reader, a separate app on this PC (AI_Chart_Reader/).

The Chart Reader reads a broker's chart picture; with this link it can match the picture's candles to Dhan's to learn
each candle's time and exact price, and draw last week's, yesterday's, today's, the opening range's, last month's and
last quarter's open/high/low/close/50% (insights/levels.py, holidays from the NSE calendar).

Read-only: Dhan candles by symbol, nothing else. No orders, no positions, no funds, no account details.
Shares, indices and the MCX crude oil future; option and futures charts are not linked (their candles depend on the
contract chosen on the broker's page).
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path
import time
from datetime import datetime

import pandas as pd

from insights import levels as LV
from insights.config import IST
from insights.technical import data as DA
from insights.technical.report import resolve

FETCH = {'1m': (1, 4), '5m': (5, 20), '15m': (15, 45), '1h': (60, 85)}
# Any other minute or hour timeframe is built from the largest of these that divides it, counted from the session open.
# Hours are built from 15-minute candles, not fetched: Dhan's 60-minute series has no 15:15-15:30 bar, so its days have 6
# bars where every broker chart and TradingView draw 7, and the Chart Reader could not match a 1-hour chart (seen live,
# 21 Dec 2026: 20.7 px off). 2h and 4h were built from those 60-minute bars and slipped the same way.
BASES = ((15, '15m'), (5, '5m'), (1, '1m'))
HOURS_LOOKBACK = 85                                   # days of 15-minute candles behind an hour timeframe, as for 1h before
PERIOD = {'1W': 'W', '1Mo': 'M'}
TIMEFRAMES = ('1m', '3m', '5m', '15m', '30m', '1h', '4h', '1D', '1W', '1Mo')   # the common ones; tf_spec takes any N minutes or hours
MAX_MINUTES = 720
MAX_COUNT = 1000
TTL = dict(levels=60., candles=20., drawings=20.)
TF_HELP = ('tf must be minutes or hours (1m to 12h, such as 1m, 2m, 3m, 5m, 10m, 15m, 45m, 75m, 1h, 2h, 4h), 1D, 1W or 1Mo. '
           'Dhan has no seconds candles.')


def _study():
    """Verdicts of the drawing-alert back-test (insights/drawing_study.py), read from its result file; {} before it ran."""
    from insights.config import ROOT
    p = Path(ROOT)/'research'/'drawing_study'/'result.json'
    try:
        stamp = p.stat().st_mtime
    except OSError:
        return {}
    if _STUDY.get('stamp') != stamp:
        try:
            r = json.loads(p.read_text('utf-8'))
        except (OSError, ValueError):
            return {}
        _STUDY.update(stamp=stamp, verdicts=r.get('verdicts') or {}, tf=r.get('tf'), periods=r.get('periods'),
                      instruments=r.get('instruments'))
    return _STUDY


_STUDY = {}


def _tested(study, layer, kind):
    v = (study.get('verdicts') or {}).get(f'{layer} {kind}')
    if not v:
        return None
    pick = lambda s: {k: s.get(k) for k in ('n', 'win', 'avg_net', 'avg_r', 'pf')} if s else None
    return dict(works=bool(v.get('works')), why=v.get('why'), earlier=pick(v.get('earlier')), later=pick(v.get('later')))


def higher(tf):
    """The higher timeframes kept in step with a chart's own: the next two or three a trader reads above it."""
    if tf == '1D':
        return ['1W', '1Mo']
    if tf == '1W':
        return ['1Mo']
    if tf == '1Mo':
        return []
    m = re.fullmatch(r'(\d+)(m|h)', str(tf or ''))
    if not m:
        return []
    minutes = int(m[1])*(60 if m[2] == 'h' else 1)
    if minutes < 5:
        return ['5m', '15m', '1h']
    if minutes < 15:
        return ['15m', '1h', '1D']
    if minutes < 45:
        return ['1h', '1D']
    return ['1D', '1W']


MTF_LAYERS = ('zones', 'trendlines', 'channels', 'fibonacci')


def tf_spec(tf):
    """How a timeframe is read: ('fetch', code) from Dhan, ('built', source code, minutes) from shorter Dhan candles
    counted from each session's open (as NSE charts draw them), ('daily',) or ('period', 'W' or 'M')."""
    if tf in FETCH and tf != '1h':
        return ('fetch', tf)
    if tf == '1D':
        return ('daily',)
    if tf in PERIOD:
        return ('period', PERIOD[tf])
    m = re.fullmatch(r'(\d{1,3})(m|h)', str(tf or ''))
    if m:
        minutes = int(m[1])*(60 if m[2] == 'h' else 1)
        if 1 <= minutes <= MAX_MINUTES:
            for base, code in BASES:
                if minutes == base:
                    return ('fetch', code)
                if minutes % base == 0:
                    return ('built', code, minutes)
    raise ValueError(TF_HELP)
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

    def _with_today(self, item, now, daily):
        """Dhan's daily history has no row for the running day, but every broker chart and TradingView show today's
        candle. Without it the Chart Reader matched a daily chart one day off (seen live on 21 Dec 2026) and the running
        week and month left today out. While the session runs, and after it until Dhan publishes the day, today's candle
        is built from today's 5-minute candles."""
        from insights.exchange_calendar import session_kind
        t = now.astimezone(IST)
        if daily is None or not len(daily) or daily.index[-1].date() >= t.date() or t.weekday() > 4:
            return daily
        open_, _ = DA.hours(item, t.date())
        if t.hour*60+t.minute < open_:
            return daily
        if item.get('kind') != 'commodity':
            try:
                if session_kind(t.date(), self.holidays()) == 'CLOSED':
                    return daily
            except Exception:
                pass
        try:
            five = self.service.broker.history(item, now, minutes=5, lookback_days=5)
        except Exception:
            return daily
        if five is None or not len(five):
            return daily
        today = five[five.index.date == t.date()]
        if not len(today):
            return daily
        day = pd.Timestamp(t.date())
        day = day.tz_localize(daily.index.tz) if daily.index.tz is not None else day
        row = pd.DataFrame([dict(open=float(today['open'].iloc[0]), high=float(today['high'].max()), low=float(today['low'].min()),
                                 close=float(today['close'].iloc[-1]), volume=float(today['volume'].sum()))], index=[day])
        return pd.concat([daily[['open', 'high', 'low', 'close', 'volume']], row])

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
        spec = tf_spec(tf)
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
            if spec[0] == 'fetch':
                code = spec[1]
                f = broker.history(item, now, minutes=FETCH[code][0], lookback_days=FETCH[code][1])
                last_end = f.index[-1]+pd.Timedelta(minutes=FETCH[code][0]) if f is not None and len(f) else None
                forming = bool(last_end is not None and now < min(last_end, last_end.normalize()+pd.Timedelta(minutes=close)))
            elif spec[0] == 'built':
                src, m = spec[1], spec[2]
                raw = broker.history(item, now, minutes=FETCH[src][0],
                                     lookback_days=FETCH[src][1] if m < 60 else max(FETCH[src][1], HOURS_LOOKBACK))
                full = DA.bucket(raw, m, now+pd.Timedelta(days=1), open_, close)       # keep the running one too
                f = full
                if f is not None and len(f):
                    t = f.index[-1]
                    forming = bool(now < min(t+pd.Timedelta(minutes=m), t.normalize()+pd.Timedelta(minutes=close)))
            else:
                daily = self._with_today(item, now, self._daily(item, now))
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

    # ---------------------------------------------------------------------------------------------------- timeframes
    def mtf(self, symbol, tf='5m', now=None):
        """The chart's timeframe and the higher ones (higher()), built at the same moment from the same Dhan data: each
        one's structure and nearest zones, and the higher ones' zones, lines and Fibonacci with their candle times so
        they can be drawn on the chart's own candles. `alignment` says whether the trends agree."""
        now = (now or self.clock()).astimezone(IST)
        tf_spec(tf)

        def build():
            frames, trends, now_price = [], {}, None
            for t in [tf]+higher(tf):
                try:
                    d = self.drawings(symbol, t, 400, now)
                except ValueError as exc:
                    frames.append(dict(tf=t, status='DATA INSUFFICIENT', reason=str(exc)))
                    continue
                if d.get('status') != 'READ':
                    frames.append(dict(tf=t, status='DATA INSUFFICIENT', reason=d.get('reason') or d.get('error')))
                    continue
                st = d.get('structure') or {}
                trends[t] = st.get('trend', 0)
                if now_price is None:
                    now_price = d.get('price')                  # every timeframe is judged against the chart's own price
                zones = [z for z in d['drawings'] if z['type'] == 'zone']
                p = now_price if now_price is not None else d.get('price')
                res = min((z for z in zones if z['boundaries']['low'] > p), key=lambda z: z['boundaries']['low'], default=None)
                sup = max((z for z in zones if z['boundaries']['high'] < p), key=lambda z: z['boundaries']['high'], default=None)
                frame = dict(tf=t, status='READ', structure=st, price=d.get('price'), atr=d.get('atr'),
                             summary=(d.get('guide') or {}).get('summary', [])[:2],
                             resistance=res and res['boundaries'], support=sup and sup['boundaries'],
                             alerts=[{k: a.get(k) for k in ('kind', 'dir', 'text', 'layer')} for a in (d.get('alerts') or [])[:3]],
                             last_completed=d.get('last_completed'))
                if t != tf:
                    c = self.candles(symbol, t, 400, now)
                    frame['times'] = [r['t'] for r in c.get('candles') or []]
                    frame['drawings'] = [z for z in d['drawings'] if z['layer'] in MTF_LAYERS]
                frames.append(frame)
            word = {1: 'up', -1: 'down', 0: 'no trend'}
            ups = sum(1 for v in trends.values() if v > 0)
            downs = sum(1 for v in trends.values() if v < 0)
            agree = bool(trends) and (ups == len(trends) or downs == len(trends))
            text = ('Timeframes in step: ' + ', '.join(f'{k} {word.get(v, "no trend")}' for k, v in trends.items())
                    + ('; all agree.' if agree else '; no clear trend on any.' if not ups and not downs else
                       f'; mixed ({ups} up, {downs} down).')) if trends else 'No timeframe could be read.'
            return dict(ok=True, symbol=symbol, tf=tf, frames=frames, as_of=now.isoformat(timespec='seconds'),
                        alignment=dict(trends=trends, ups=ups, downs=downs, agree=agree, text=text),
                        source='Dhan candles through BharatSignal (read-only); every timeframe built at the same moment')
        return self._cached(('mtf', _norm(symbol), tf, now.strftime('%Y%m%d%H%M')), TTL['drawings'], build)

    # ---------------------------------------------------------------------------------------------------- drawings
    def drawings(self, symbol, tf='5m', count=400, now=None):
        """Zones, trendlines, channels, a pitchfork, Fibonacci and a guide (insights/drawings.py) on the completed
        candles of this timeframe."""
        from insights import drawings as DR
        now = (now or self.clock()).astimezone(IST)
        tf_spec(tf)
        try:
            count = max(DR.MIN_CANDLES, min(MAX_COUNT, int(count)))
        except (TypeError, ValueError):
            raise ValueError('count must be a number.')

        def build():
            got = self.candles(symbol, tf, count, now)
            if not got.get('ok'):
                return dict(got, drawings=[], guide=None)
            rows = got['candles']
            forming = bool(got.get('last_forming'))
            done = rows[:-1] if forming else rows
            out = DR.build(DR.frame(done), tf, now_price=rows[-1]['c'] if rows else None, forming=forming)
            study = _study()
            kinds = {'harmonics': ('REVERSAL', 'RETEST')}
            for d in out.get('drawings') or []:
                d['tested'] = {k: _tested(study, d['layer'], k) for k in kinds.get(d['layer'], ('BREAKOUT', 'RETEST'))}
            for a in out.get('alerts') or []:
                a['tested'] = _tested(study, a['layer'], a['kind']) if a['kind'] != 'FAILED' else None
            if out.get('guide'):
                works = sorted(k for k, v in (study.get('verdicts') or {}).items() if v.get('works'))
                out['guide']['tested'] = (
                    'Alerts not back-tested yet.' if not study else
                    f"Back-test ({study.get('tf')} candles, {study.get('instruments')} instruments, after costs, intraday): "
                    + (('worked on the earlier period: ' + ', '.join(works) + '; the rest did not.') if works else
                       'no alert kind made money after costs, so every alert is watch-only.'))
            return dict(out, **{k: got.get(k) for k in ('symbol', 'name', 'kind', 'exchange', 'security_id', 'volume')},
                        source='Dhan candles through BharatSignal (read-only); drawings by insights/drawings.py',
                        as_of=now.isoformat(timespec='seconds'))
        return self._cached(('drawings', _norm(symbol), tf, count, now.strftime('%Y%m%d%H%M')), TTL['drawings'], build)
