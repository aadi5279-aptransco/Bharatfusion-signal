"""Price levels from completed candles, shared by the Technical Analysis tab, the expiry tool and the AI Chart Reader.

Groups
  previous week     the last calendar week (Monday to Sunday) that is complete: PWO, PWH, PWL, PWC and PWE (50%)
  previous day      the last complete session before today's (before the current one when today trades)
  current day       today's session from intraday candles, running or finished
  opening range     the first N minutes (5, 15, 30 or 60) of today's session, else of the last session
  previous month    the last complete calendar month
  previous quarter  the last complete calendar quarter (Apr-Jun is Q1 of the Indian financial year)

A period is complete when its last trading session has closed AND that session's candle is in the data. The last
session comes from the exchange calendar (insights/exchange_calendar.py: published closures, budget-day and Muhurat
sessions, plus the user's holiday file), so a week whose Friday is a holiday is complete at Thursday's close. A finished
session that Dhan has not published as a daily candle yet is built from the day's 5-minute candles; if those are missing
too, the period says DATA INSUFFICIENT instead of quietly using an older one. MCX crude oil trades on most NSE holidays,
so for it every weekday counts as a session.

Open, high, low and close are read from candles (basis 'observed'); the 50% level is (high + low) / 2 ('calculated').
"""
from __future__ import annotations

import calendar
import json
import os
from datetime import date, datetime, time as dtime, timedelta
from pathlib import Path

import pandas as pd

from insights.config import IST

OPEN, CLOSE = 9*60+15, 15*60+30
OPENING_MINUTES = (5, 15, 30, 60)
GROUPS = (('previous_week', 'Previous week', 'PW'), ('previous_day', 'Previous day', 'PD'), ('current_day', 'Current day', 'CD'),
          ('opening_range', 'Opening range', 'OR'), ('previous_month', 'Previous month', 'PM'),
          ('previous_quarter', 'Previous quarter', 'PQ'))
NAMES = {'O': 'open', 'H': 'high', 'L': 'low', 'C': 'close', 'E': '50%'}


def _date(x):
    return x.date() if isinstance(x, (datetime, pd.Timestamp)) else x


def bounds(day, how):
    """First and last calendar day of the week (Monday-Sunday), month or quarter holding `day`."""
    day = _date(day)
    if how == 'W':
        a = day-timedelta(days=day.weekday())
        return a, a+timedelta(days=6)
    if how == 'M':
        return day.replace(day=1), day.replace(day=calendar.monthrange(day.year, day.month)[1])
    if how == 'Q':
        m = 3*((day.month-1)//3)+1
        return date(day.year, m, 1), date(day.year, m+2, calendar.monthrange(day.year, m+2)[1])
    raise ValueError(f'Unknown period {how!r}')


_FILE = {}


def configured_holidays():
    """Holidays from the user's holiday file (INSIGHTS_HOLIDAY_FILE, any year), re-read when the file changes."""
    path = Path(os.getenv('INSIGHTS_HOLIDAY_FILE') or '')
    try:
        stamp = path.stat().st_mtime_ns if path.is_file() else None
    except OSError:
        stamp = None
    if stamp is None:
        return frozenset()
    if _FILE.get('stamp') != (str(path), stamp):
        try:
            got = json.loads(path.read_text('utf-8')).get('holidays') or []
            value = frozenset(date.fromisoformat(str(x)).isoformat() for x in got)
        except (OSError, ValueError, TypeError, AttributeError):
            value = frozenset()
        _FILE.update(stamp=(str(path), stamp), value=value)
    return _FILE['value']


def session_kind(day, holidays=None, commodity=False):
    """REGULAR, FULL, SHORT or CLOSED. Crude oil (MCX) trades every weekday but its full holidays. `holidays` None: the
    published closures plus the user's holiday file."""
    from insights import exchange_calendar, holidays as official
    if commodity:                                     # closed only when NSE's commodity list closes the morning and the evening
        return 'REGULAR' if day.weekday() < 5 and any(official.mcx_sessions(day)) else 'CLOSED'
    if holidays is None:
        holidays = configured_holidays() | official.known()
    try:
        return exchange_calendar.session_kind(day, holidays or ())
    except Exception:                                 # an unreadable holiday file must not stop the levels
        return 'REGULAR' if day.weekday() < 5 else 'CLOSED'


def last_session(a, b, holidays=None, commodity=False):
    """(last trading day in a..b by the calendar, its kind) or (None, None)."""
    d = b
    while d >= a:
        k = session_kind(d, holidays, commodity)
        if k != 'CLOSED':
            return d, k
        d -= timedelta(days=1)
    return None, None


def finished_at(day, kind, close=CLOSE):
    """When the session of `day` is over. Muhurat-style short sessions have no fixed hours here: the end of that day."""
    if kind == 'SHORT':
        return datetime.combine(day, dtime(23, 59), IST)
    return datetime.combine(day, dtime(close//60, close % 60), IST)


def sessions(daily, intraday, now, *, holidays=None, open_=OPEN, close=CLOSE, commodity=False):
    """Complete sessions as one daily table (index: session dates, IST). `daily` holds Dhan's completed daily candles;
    a finished session missing from it (Dhan publishes the day's candle late) is built from `intraday` when those
    candles cover the session from its open to its close. Column `source` says which."""
    now = pd.Timestamp(now).tz_convert(IST)
    cols = ['open', 'high', 'low', 'close', 'volume']
    out = pd.DataFrame(columns=cols+['source'])
    if daily is not None and len(daily):
        d = daily[cols].copy()
        d.index = pd.DatetimeIndex([pd.Timestamp(_date(i)) for i in d.index]).tz_localize(IST)
        d['source'] = 'Dhan daily candles'
        out = d
    if intraday is not None and len(intraday):
        f = intraday.copy()
        f.index = f.index.tz_convert(IST)
        last = out.index[-1].date() if len(out) else date.min
        for day, g in f.groupby(f.index.date):
            if day <= last:
                continue
            kind = session_kind(day, holidays, commodity)
            if now < finished_at(day, kind, close):
                continue                              # still trading: that is the current day, not a complete session
            first_m = g.index[0].hour*60+g.index[0].minute
            last_m = g.index[-1].hour*60+g.index[-1].minute
            if kind != 'SHORT' and (first_m > open_+15 or last_m < close-20):
                continue                              # candles do not cover the whole session
            row = pd.DataFrame({'open': [float(g.open.iloc[0])], 'high': [float(g.high.max())], 'low': [float(g.low.min())],
                                'close': [float(g.close.iloc[-1])], 'volume': [float(g.volume.sum())],
                                'source': ['Dhan 5-minute candles (the daily candle is not published yet)']},
                               index=pd.DatetimeIndex([pd.Timestamp(day)]).tz_localize(IST))
            out = pd.concat([out, row]) if len(out) else row
    return out.sort_index()


def split(daily, how, now, *, holidays=None, close=CLOSE, commodity=False):
    """(complete period candles indexed by the period's first calendar day in IST, the period still running or None).
    The running one is dict(start, open, high, low, close, sessions, last, reason)."""
    now = pd.Timestamp(now).tz_convert(IST)
    if daily is None or not len(daily):
        return daily, None
    idx = pd.DatetimeIndex(daily.index)
    day = (idx.tz_convert(IST).tz_localize(None) if idx.tz is not None else idx).normalize()
    if how == 'W':
        start = day-pd.to_timedelta(day.weekday, unit='D')
    else:
        start = day.to_period('M' if how == 'M' else 'Q').start_time
    d = daily[['open', 'high', 'low', 'close', 'volume']].copy()
    d.index = day
    d['start'] = start
    d['day'] = day
    g = d.groupby('start', sort=True).agg(open=('open', 'first'), high=('high', 'max'), low=('low', 'min'),
                                          close=('close', 'last'), volume=('volume', 'sum'), sessions=('day', 'size'),
                                          first=('day', 'min'), last=('day', 'max'))
    g['first'] = [x.date() for x in g['first']]
    g['last'] = [x.date() for x in g['last']]
    g.index = [x.date() for x in g.index]
    a = g.index[-1]
    _, b = bounds(a, how)
    end_day, kind = last_session(a, b, holidays, commodity)
    have = g['last'].iloc[-1]
    if end_day is None or have > end_day:             # the data holds a session the calendar did not know: trust the data
        end_day, kind = have, session_kind(have, holidays, commodity)
        if kind == 'CLOSED':
            kind = 'REGULAR'
    forming = None
    if now < finished_at(end_day, kind, close) or have < end_day:
        x = g.iloc[-1]
        reason = ('still trading' if now < finished_at(end_day, kind, close)
                  else f'its last session ({end_day.isoformat()}) has finished but its candle is not in the data yet')
        forming = dict(start=a.isoformat(), open=float(x.open), high=float(x.high), low=float(x.low), close=float(x.close),
                       sessions=int(x.sessions), last=x['last'].isoformat(), ends=end_day.isoformat(), reason=reason)
        g = g.iloc[:-1]
    g.index = pd.DatetimeIndex([pd.Timestamp(s) for s in g.index]).tz_localize(IST)
    return g, forming


def _r(x):
    return None if x is None else round(float(x), 2)


def _group(gid, label, prefix, row, *, first, last, n, source, complete=True, note=None):
    lv = []
    for k in 'OHLC':
        lv.append(dict(key=prefix+k, name=f'{label} {NAMES[k]}', value=_r(row[NAMES[k]]), basis='observed'))
    lv.append(dict(key=prefix+'E', name=f'{label} 50% (midpoint of high and low)', value=_r((row['high']+row['low'])/2),
                   basis='calculated'))
    out = dict(id=gid, label=label, status='READ', first=first, last=last, sessions=n, source=source, complete=complete,
               period=_period_text(first, last), levels=lv)
    if note:
        out['note'] = note
    return out


def _period_text(first, last):
    a, b = date.fromisoformat(first), date.fromisoformat(last)
    if a == b:
        return f'{a.day} {a:%b %Y}'
    if (a.year, a.month) == (b.year, b.month):
        return f'{a.day}-{b.day} {b:%b %Y}'
    return f'{a.day} {a:%b} - {b.day} {b:%b %Y}'


def _none(gid, label, reason):
    return dict(id=gid, label=label, status='DATA INSUFFICIENT', reason=reason, levels=[])


def _quarter_name(a):
    fy = a.year+1 if a.month >= 4 else a.year
    q = {4: 1, 7: 2, 10: 3, 1: 4}[a.month]
    return f'Q{q} FY{str(fy)[2:]}'


def levels(daily, intraday, now, *, holidays=None, open_=OPEN, close=CLOSE, commodity=False, opening_minutes=15):
    """Every group above for one instrument. `daily`: Dhan completed daily candles; `intraday`: 5-minute candles of the
    last few sessions (today's included while it trades). Returns dict(as_of, groups=[...], notes=[...])."""
    now = pd.Timestamp(now).tz_convert(IST)
    today = now.date()
    notes = []
    if opening_minutes not in OPENING_MINUTES:
        raise ValueError(f'Opening range must be one of {OPENING_MINUTES} minutes.')
    if today.year > 2026 and not commodity and not any(str(h).startswith(str(today.year)) for h in
                                                       (configured_holidays() if holidays is None else holidays)):
        notes.append(f'No {today.year} NSE holiday list is loaded (Settings: holiday file), so a holiday on the last weekday '
                     'of a week or month is not known in advance.')
    S = sessions(daily, intraday, now, holidays=holidays, open_=open_, close=close, commodity=commodity)
    groups = {}

    # ---------------------------------------------------------------- today
    f = None
    if intraday is not None and len(intraday):
        f = intraday.copy()
        f.index = f.index.tz_convert(IST)
    todays = f[f.index.date == today] if f is not None else None
    trading_today = session_kind(today, holidays, commodity) != 'CLOSED'
    if todays is not None and len(todays):
        done = now >= finished_at(today, session_kind(today, holidays, commodity), close)
        x = dict(open=todays.open.iloc[0], high=todays.high.max(), low=todays.low.min(), close=todays.close.iloc[-1])
        groups['current_day'] = _group('current_day', 'Current day', 'CD', x, first=today.isoformat(), last=today.isoformat(),
                                       n=1, source='Dhan 5-minute candles', complete=done,
                                       note=None if done else f'still trading: high, low and close as of {todays.index[-1]:%H:%M} '
                                                              'candle')
    else:
        why = ('the market is closed today' if not trading_today else
               'the session has not opened yet' if now.hour*60+now.minute < open_ else 'no 5-minute candles of today were received')
        groups['current_day'] = _none('current_day', 'Current day', f'No session today: {why}.')

    # ---------------------------------------------------------------- previous day
    before = S[S.index.date < today] if len(S) else S
    if before is not None and len(before):
        x = before.iloc[-1]
        day = before.index[-1].date().isoformat()
        groups['previous_day'] = _group('previous_day', 'Previous day', 'PD', x, first=day, last=day, n=1, source=x['source'])
        expected, _ = last_session(today-timedelta(days=10), today-timedelta(days=1), holidays, commodity)
        if expected and before.index[-1].date() < expected:
            groups['previous_day'] = _none('previous_day', 'Previous day',
                                           f'The session of {expected.isoformat()} is not in the data yet (neither the daily '
                                           'candle nor its 5-minute candles).')
    else:
        groups['previous_day'] = _none('previous_day', 'Previous day', 'No completed daily candles were received.')

    # ---------------------------------------------------------------- opening range
    src = todays if todays is not None and len(todays) else None
    if src is None and f is not None and len(f):
        src = f[f.index.date == f.index[-1].date()]
    if src is not None and len(src):
        day = src.index[0].date()
        start = datetime.combine(day, dtime(open_//60, open_ % 60), IST)
        end = start+timedelta(minutes=opening_minutes)
        orb = src[(src.index >= start) & (src.index < end)]
        if len(orb) and orb.index[0] < start+timedelta(minutes=5):
            done = now >= end
            x = dict(open=orb.open.iloc[0], high=orb.high.max(), low=orb.low.min(), close=orb.close.iloc[-1])
            g = _group('opening_range', f'Opening range ({opening_minutes} min)', 'OR', x, first=day.isoformat(),
                       last=day.isoformat(), n=1, source='Dhan 5-minute candles', complete=done,
                       note=None if done else f'still forming until {end:%H:%M}')
            g['minutes'] = opening_minutes
            groups['opening_range'] = g
        else:
            groups['opening_range'] = _none('opening_range', 'Opening range',
                                            f'The first {opening_minutes} minutes of {day.isoformat()} are not in the candles.')
    else:
        groups['opening_range'] = _none('opening_range', 'Opening range', 'No 5-minute candles were received.')

    # ---------------------------------------------------------------- week, month, quarter
    for gid, label, prefix, how in (('previous_week', 'Previous week', 'PW', 'W'), ('previous_month', 'Previous month', 'PM', 'M'),
                                    ('previous_quarter', 'Previous quarter', 'PQ', 'Q')):
        if not len(S):
            groups[gid] = _none(gid, label, 'No completed daily candles were received.')
            continue
        done, forming = split(S[['open', 'high', 'low', 'close', 'volume']], how, now, holidays=holidays, close=close,
                              commodity=commodity)
        # a complete period that ended after the data begins: the data may start inside it, so check its first session
        if done is None or not len(done):
            groups[gid] = _none(gid, label, f'Not enough daily candles for a complete {label.split()[1]}.')
            continue
        x = done.iloc[-1]
        a = done.index[-1].date()
        first_cal, last_cal = bounds(a, how)
        first_day, _ = _first_session(first_cal, last_cal, holidays, commodity)
        if first_day and x['first'] > first_day and S.index[0].date() > first_cal:
            groups[gid] = _none(gid, label, f'The daily candles start inside the {label.lower()[9:]} of {a.isoformat()}.')
            continue
        srcs = set(S[(S.index.date >= first_cal) & (S.index.date <= last_cal)]['source'])
        g = _group(gid, label, prefix, x, first=x['first'].isoformat(), last=x['last'].isoformat(), n=int(x['sessions']),
                   source=' + '.join(sorted(srcs)) or 'Dhan daily candles')
        if how == 'Q':
            g['period'] += f' ({_quarter_name(first_cal)})'
        if forming and forming.get('reason', '').startswith('its last session'):
            groups[gid] = _none(gid, label, f'The {label.lower()[9:]} starting {forming["start"]} has finished, but the candle '
                                f'of its last session ({forming["ends"]}) is not in the data yet.')
            continue
        groups[gid] = g
    return dict(as_of=now.isoformat(timespec='seconds'), groups=[groups[g] for g, _, _ in GROUPS], notes=notes)


def _first_session(a, b, holidays=None, commodity=False):
    d = a
    while d <= b:
        k = session_kind(d, holidays, commodity)
        if k != 'CLOSED':
            return d, k
        d += timedelta(days=1)
    return None, None


def flat(result):
    """{key: value} of every level that was read, e.g. {'PWH': 26150.0, ...}."""
    return {lv['key']: lv['value'] for g in result.get('groups', []) if g.get('status') == 'READ' for lv in g['levels']}
