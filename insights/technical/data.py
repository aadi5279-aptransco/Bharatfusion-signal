"""Candles for every timeframe of one share, index or the MCX crude oil future, from Dhan (read-only), plus the NSE
delivery figures and company facts.

Dhan supplies 1, 5, 15 and 60-minute and daily candles. 3 minutes are built from 1 minute, 30 minutes from 15, 4 hours from
60 (09:15-13:15 and 13:15-15:30 on NSE; from 09:00 in four-hour steps on MCX), weeks and months from days. A built candle that has not finished yet is left out, so
every signal uses completed candles; the week and month still running are reported separately as "forming".
"""
from __future__ import annotations

import csv
import io
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from insights.data_layer.transport import first, is_first
from insights import holidays as holidays_
from insights.config import IST

OPEN, CLOSE = 9*60+15, 15*60+30
MCX_OPEN = 9*60
NEW_YORK = ZoneInfo('America/New_York')
FETCH = (('1m', 1, 4), ('5m', 5, 20), ('15m', 15, 45), ('1h', 60, 85))
BUILD = (('3m', '1m', 3), ('30m', '15m', 30), ('4h', '1h', 240))
NIFTY = dict(segment='IDX_I', id='13', instrument='INDEX', kind='index', symbol='NIFTY 50')
# NSE industry (NIFTY 500 list) -> the Dhan sector index it is compared with. Banks are told apart by the company's own
# industry line when its statements have been loaded on the Fundamental Analysis tab.
SECTOR = {'Information Technology': 'NIFTY IT', 'Financial Services': 'FINNIFTY', 'Fast Moving Consumer Goods': 'NIFTY FMCG',
          'Healthcare': 'NIFTY HEALTHCARE', 'Automobile and Auto Components': 'NIFTY AUTO', 'Metals & Mining': 'NIFTY METAL',
          'Oil Gas & Consumable Fuels': 'NIFTY OIL AND GAS', 'Power': 'NIFTY ENERGY', 'Realty': 'NIFTY REALTY',
          'Media Entertainment & Publication': 'NIFTY MEDIA'}
_PANEL = {}


def mcx_close(day):
    """MCX energy contracts close at 23:30 while the USA is on summer time (March to November) and at 23:55 otherwise; at 17:00 on a day
    whose evening session is closed, such as 1 January."""
    if holidays_.mcx_sessions(day if type(day) is date else day.date()) == (True, False):
        return holidays_.EVENING
    noon = datetime(day.year, day.month, day.day, 12, tzinfo=NEW_YORK)
    return 23*60+30 if noon.dst() else 23*60+55


def hours(item, day):
    """(opening minute, closing minute) of the regular session for this instrument on `day`."""
    if (item or {}).get('kind') == 'commodity':
        return MCX_OPEN, mcx_close(day)
    return OPEN, CLOSE


def has_volume(f, look=50):
    """Index candles from Dhan carry no volume; volume checks are then left out instead of reading as weak."""
    return f is not None and len(f) > 0 and float(f.volume.fillna(0).tail(look).sum()) > 0


def bucket(f, minutes, now, open_=OPEN, close=CLOSE):
    """Candles of `minutes` counted from the session open each day. The last one is dropped while it is still running."""
    if f is None or f.empty:
        return f
    m = f.index.hour*60+f.index.minute-open_
    start = f.index.normalize()+pd.to_timedelta(open_+(m//minutes)*minutes, unit='m')
    g = f.groupby(start).agg(open=('open', 'first'), high=('high', 'max'), low=('low', 'min'), close=('close', 'last'), volume=('volume', 'sum'))
    if len(g):
        t = g.index[-1]
        end = min(t+pd.Timedelta(minutes=minutes), t.normalize()+pd.Timedelta(minutes=close))
        if pd.Timestamp(now) < end:
            g = g.iloc[:-1]
    return g


def periods(daily, how, now, close=CLOSE, holidays=None, commodity=False):
    """(completed weekly or monthly candles, the one still forming or None). A period is complete when its last trading
    session by the exchange calendar has closed and is in the data (insights/levels.py), so a week whose Friday is a
    holiday is complete at Thursday's close."""
    from insights import levels as LV
    if daily is None or daily.empty:
        return daily, None
    g, forming = LV.split(daily, how, now, holidays=holidays, close=close, commodity=commodity)
    if forming:
        forming = {k: forming[k] for k in ('start', 'open', 'high', 'low', 'close')}
    return g[['open', 'high', 'low', 'close', 'volume']], forming


def market_open(now, holidays=None, item=None):
    """Is the regular session running? MCX trades into the evening and on some NSE holidays, so crude oil is open on any
    weekday in its hours, but for the sessions its own holiday list closes (insights/holidays.py)."""
    from insights.exchange_calendar import session_kind
    t = now.astimezone(IST)
    a, b = hours(item, t.date())
    if t.weekday() > 4 or not a <= t.hour*60+t.minute < b:
        return False
    if (item or {}).get('kind') == 'commodity':
        morning, evening = holidays_.mcx_sessions(t.date())
        return evening if t.hour*60+t.minute >= holidays_.EVENING else morning
    try:
        return session_kind(t.date(), holidays or ()) in ('REGULAR', 'FULL')
    except Exception:
        return True


def frames(broker, item, now):
    """{name: candles or None}, {name: reason} for every timeframe, the forming week and month, and notes (where a
    timeframe came from, how long each Dhan request took)."""
    import time
    out, why, took, notes = {}, {}, {}, []
    commodity = item.get('kind') == 'commodity'

    def get(spec):
        name, minutes, days = spec
        t0 = time.monotonic()
        try:
            return name, broker.history(item, now, minutes=minutes, lookback_days=days), None, time.monotonic()-t0
        except Exception as exc:
            return name, None, str(exc)[:160] or type(exc).__name__, time.monotonic()-t0

    def day():
        t0, err = time.monotonic(), None
        # A futures contract's daily answer can hold days before it traded, which the broker's check rejects whole;
        # for crude oil a shorter window is asked for next.
        for span in ((1100, 200, 120) if commodity else (1100,)):
            try:
                return 'daily', broker.daily(item, now, days=span), None, time.monotonic()-t0
            except Exception as exc:
                err = err or (str(exc)[:160] or type(exc).__name__)
        return 'daily', None, err, time.monotonic()-t0

    with ThreadPoolExecutor(5, initializer=first, initargs=(is_first(),)) as pool:
        jobs = [pool.submit(get, s) for s in FETCH]+[pool.submit(day)]
        for j in jobs:
            name, frame, err, sec = j.result()
            out[name] = frame
            took[name] = round(sec, 1)
            if err:
                why[name] = err
    t = now.astimezone(IST)
    open_, close = hours(item, t.date())
    d = out.get('daily')
    if commodity and (d is None or len(d) < 60) and out.get('1h') is not None:
        hourly = out['1h']
        try:                                              # The 85 days before the first window, when the contract traded then.
            older = broker.history(item, now-pd.Timedelta(days=84), minutes=60, lookback_days=85)
            hourly = pd.concat([older, hourly])
            hourly = hourly[~hourly.index.duplicated(keep='last')].sort_index()
        except Exception:
            pass
        built = hourly.groupby(hourly.index.normalize()).agg(open=('open', 'first'), high=('high', 'max'), low=('low', 'min'),
                                                             close=('close', 'last'), volume=('volume', 'sum'))
        if d is None or len(built) > len(d):
            out['daily'] = built
            why.pop('daily', None)
            notes.append(f'Daily candles built from 60-minute candles of this contract ({len(built)} sessions): Dhan\'s daily '
                         'answer for the contract did not pass the broker\'s data check. Weekly and monthly need more history than one '
                         'contract has, so positional analysis may be unavailable.')
    d = out.get('daily')
    if d is not None and len(d) and commodity and t.hour*60+t.minute < close:
        # Dhan's daily request can include today's MCX candle while it is still trading until late evening: left out.
        out['daily'] = d[d.index.date < t.date()]
    for name, src, minutes in BUILD:
        out[name] = bucket(out.get(src), minutes, now, open_, close) if out.get(src) is not None else None
        if out[name] is None:
            why[name] = f'built from {src}, which is unavailable'
    forming = {}
    for name, how in (('weekly', 'W'), ('monthly', 'M')):
        if out.get('daily') is not None and len(out['daily']):
            out[name], forming[name] = periods(out['daily'], how, now, close, commodity=commodity)
        else:
            out[name] = None
            why[name] = 'built from daily candles, which are unavailable'
    return out, why, forming, dict(notes=notes, seconds=took)


def benchmark(broker, item, now):
    try:
        return broker.daily(item, now, days=400)
    except Exception:
        return None


def panel_delivery(root, symbols):
    """(dates, delivery %) for the first of `symbols` in the saved NSE daily table, or (None, None)."""
    path = Path(root)/'smart_money'/'panel.npz'
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return None, None
    if _PANEL.get('stamp') != stamp:
        try:
            with np.load(path, allow_pickle=False) as z:
                if 'delivery' not in z.files:
                    return None, None
                _PANEL.clear()
                _PANEL.update(stamp=stamp, days=z['days'].astype(str), symbols={s: i for i, s in enumerate(z['symbols'].astype(str))},
                              delivery=z['delivery'][-90:].astype(float))
        except (OSError, ValueError, KeyError):
            return None, None
    for s in symbols:
        i = _PANEL['symbols'].get(str(s or '').upper())
        if i is not None:
            return list(_PANEL['days'][-90:]), _PANEL['delivery'][:, i]
    return None, None


def company(root, symbol):
    """Name, NSE industry, and market cap / sector from the Fundamental Analysis page when it has been loaded."""
    out = dict(name=None, industry=None, market_cap=None, sector=None, cap_source=None)
    try:
        raw = json.loads((Path(root)/'nifty500_constituents.json').read_text('utf-8'))['csv']
        row = next((r for r in csv.DictReader(io.StringIO(raw)) if r['Symbol'] == symbol), None)
        if row:
            out.update(name=row['Company Name'], industry=row['Industry'])
    except (OSError, ValueError, KeyError):
        pass
    try:
        d = json.loads((Path(root)/'fundamentals'/'pages'/f'{symbol}.json').read_text('utf-8'))
        st = d.get('statements') or {}
        top = st.get('top') or {}
        out['name'] = out['name'] or st.get('name')
        out['sector'] = st.get('sector') or None
        out['company_industry'] = st.get('industry') or None
        if top.get('Market Cap'):
            out.update(market_cap=float(top['Market Cap']), cap_source=f"public company page read on {d.get('day')}")
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return out


def sector_name(info):
    ind = ' '.join(str(info.get(k) or '') for k in ('company_industry', 'sector')).lower()
    if 'bank' in ind:
        return 'BANKNIFTY'
    return SECTOR.get(info.get('industry') or '')


def returns(close, days):
    if close is None or len(close) <= days:
        return None
    a, b = float(close.iloc[-days-1]), float(close.iloc[-1])
    return round(100*(b/a-1), 2) if a > 0 else None


def stamp(now):
    return now.astimezone(IST).isoformat(timespec='seconds') if isinstance(now, datetime) else None


