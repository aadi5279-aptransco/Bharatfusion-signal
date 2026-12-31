"""NSE's trading holidays, read from NSE by the app itself, every year (the user, 31 December 2026).

NSE publishes the next year's list in December (2027: circular NSE/CMTR/78111 of 22 December 2026) and answers one small public request with the
list of any year. The app asks once a day for the running year, because a holiday can be added or moved during the year (an election, a moon
sighting), and from 1 December also for the next one. When NSE does not answer it tries again every hour and keeps what it has.

A list is used only when it makes sense: every date lies in that year, its weekday is right, Republic Day and Christmas are in it, and 5 to 25
of the dates are weekdays. Anything else is thrown away and the saved list stays. No list at all for the running year means the scheduled scans wait, as before.

The same answer holds NSE's commodity sessions, which say when only the morning or only the evening is closed. MCX does not answer programs, so
this list stands in for it: on all six holidays from September to December 2026 the Crude Oil future traded exactly in the sessions it names.

Saved in ROOT/nse_holidays.json. 2027 is also built in, so a PC without internet knows it. The user's own INSIGHTS_HOLIDAY_FILE can still add days.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import date, datetime
from pathlib import Path

from insights.config import IST, ROOT

URL = 'https://www.nseindia.com/api/holiday-master?type=trading&year={}'
CIRCULAR = 'https://nsearchives.nseindia.com/content/circulars/CMTR78111.pdf'
EVENING = 17*60                               # MCX and NSE commodities: the evening session starts at 17:00
HOUR = 3600
_NAMES_2027 = {'01-26': 'Republic Day', '03-06': 'Mahashivratri', '03-10': 'Id-Ul-Fitr (Ramadan Eid)', '03-22': 'Holi', '03-26': 'Good Friday', '04-14': 'Dr. Baba Saheb Ambedkar Jayanti',
               '04-15': 'Shri Ram Navami', '04-19': 'Shri Mahavir Jayanti', '05-01': 'Maharashtra Day', '05-17': 'Bakri Id', '06-16': 'Muharram', '08-15': 'Independence Day', '09-04': 'Ganesh Chaturthi',
               '10-02': 'Mahatma Gandhi Jayanti', '10-09': 'Dussehra', '10-29': 'Diwali Laxmi Pujan', '10-30': 'Diwali-Balipratipada', '11-14': 'Prakash Gurpurb Sri Guru Nanak Dev', '12-25': 'Christmas'}
_EVENING_ONLY_2027 = ('03-10', '03-22', '04-14', '04-15', '04-19', '05-17', '06-16')
BUILT_IN = {'2027': dict(source=CIRCULAR, nse={f'2027-{d}': n for d, n in _NAMES_2027.items()},
                         mcx={'2027-01-01': [True, False], **{f'2027-{d}': [False, d in _EVENING_ONLY_2027] for d in _NAMES_2027}})}
_LOCK, _CACHE = threading.Lock(), {}


def path():
    return Path(ROOT)/'nse_holidays.json'


def saved():
    """{year: list} from the file, read again only when it changes; {} when there is none or it cannot be read."""
    p = path()
    try:
        stamp = (str(p), p.stat().st_mtime_ns)
        if _CACHE.get('stamp') != stamp:
            got = json.loads(p.read_text('utf-8'))
            years = {y: d for y, d in got.items() if isinstance(d, dict) and (not d.get('nse') or _sound(int(y), d['nse']))}
            _CACHE.update(stamp=stamp, value=years)
        return _CACHE['value']
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def year_list(year):
    """dict(nse={date: name}, mcx={date: [morning open, evening open]}, source, checked) of one year, or None."""
    d = saved().get(str(year))
    if d and d.get('nse'):
        return d
    if str(year) in BUILT_IN:
        return BUILT_IN[str(year)]
    from insights.exchange_calendar import SOURCE, closures
    known = closures(year)
    return dict(nse={x: 'Exchange holiday' for x in sorted(known)}, mcx={}, source=SOURCE) if known and year > 2016 else None


def calendar(year):
    """All known closing days of `year` and the years beside it (for the session before and after), or None when `year` is not known."""
    if year_list(year) is None:
        return None
    return {d for y in (year-1, year, year+1) for d in (year_list(y) or {}).get('nse', {})}


def known():
    """Every closing day of the saved and built-in lists."""
    return frozenset(d for y in {*saved(), *BUILT_IN} for d in (year_list(int(y)) or {}).get('nse', {}))


def muhurat():
    """The one-hour Diwali evening sessions: on Laxmi Pujan the exchange is closed but for that hour."""
    return {d for y in {*saved(), *BUILT_IN} for d, name in (year_list(int(y)) or {}).get('nse', {}).items() if name.lower().startswith('diwali laxmi pujan')}


def mcx_sessions(day):
    """(is the morning session open, is the evening session open) of a weekday. A day that no list names is a normal day."""
    got = ((year_list(day.year) or {}).get('mcx') or {}).get(day.isoformat())
    return (bool(got[0]), bool(got[1])) if got else (True, True)


def name(day, market='NSE'):
    """The holiday's name when `market` is closed that day, for part of it too (MCX)."""
    names = (year_list(day.year) or {}).get('nse', {})
    if market != 'MCX':
        return names.get(day.isoformat())
    return None if mcx_sessions(day) == (True, True) else names.get(day.isoformat()) or 'Exchange holiday'


# ---------------------------------------------------------------------------------------------------------- reading NSE
def _sound(year, days):
    dates = [date.fromisoformat(d) for d in days]
    return (all(d.year == year for d in dates) and {f'{year}-01-26', f'{year}-12-25'} <= set(days) and 5 <= sum(d.weekday() < 5 for d in dates) <= 25)


def parse(raw, year):
    """The list of `year` from NSE's answer, None when NSE has not published it yet; ValueError when it does not make sense."""
    try:
        got = json.loads(raw)
    except (ValueError, UnicodeError):
        raise ValueError('NSE returned an unreadable holiday list') from None
    if not isinstance(got, dict):
        raise ValueError('NSE returned a holiday list in another format')
    if not got.get('CM'):
        return None

    def rows(segment):
        for r in got.get(segment) or []:
            d = datetime.strptime(str(r['tradingDate']), '%d-%b-%Y').date()
            if d.strftime('%A') != str(r.get('weekDay')).strip():
                raise ValueError(f'NSE names another weekday for {d}')
            yield d, r
    try:
        nse = {d.isoformat(): ' '.join(str(r.get('description') or 'Exchange holiday').replace('*', '').split())[:80] for d, r in rows('CM')}
        mcx = {d.isoformat(): [str(r.get('morning_session')).strip().lower() == 'open', str(r.get('evening_session')).strip().lower() == 'open'] for d, r in rows('COM') if d.year == year}
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError('NSE returned a holiday list in another format') from exc
    if not _sound(year, nse):
        raise ValueError(f'NSE\'s holiday list for {year} does not look complete')
    return dict(nse=nse, mcx=mcx)


def due(now):
    """The years to ask for now: the running one once a day, from 1 December the next one too; after a failure an hour later."""
    out, have = [], saved()
    for year in (now.year, now.year+1) if now.month == 12 else (now.year,):
        d = have.get(str(year)) or {}
        if str(d.get('checked') or '')[:10] != now.date().isoformat() and now.timestamp()-float(d.get('tried') or 0) >= HOUR:
            out.append(year)
    return out


def _write(year, **new):
    with _LOCK:
        p = path()
        all_ = dict(saved())
        all_[str(year)] = {**(all_.get(str(year)) or {}), **new}
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f'nse_holidays.{os.getpid()}.tmp')
        tmp.write_text(json.dumps(all_, ensure_ascii=False, indent=1), 'utf-8')
        tmp.replace(p)


def _changes(year, old, new):
    """What to tell the user: a new year's list, or days that were added or dropped. Weekends change nothing."""
    week = lambda days: {d for d in days if date.fromisoformat(d).weekday() < 5}
    say = lambda days, names: ', '.join(f"{date.fromisoformat(d):%d %b} ({names[d]})" for d in sorted(days))
    if old is None:
        return f"NSE's trading holidays for {year} are loaded: {say(week(new), new)}."
    added, gone = week(new)-week(old), week(old)-week(new)
    parts = ([f"added {say(added, new)}"] if added else [])+([f"no longer a holiday: {say(gone, old)}"] if gone else [])
    return f"NSE changed its trading holidays for {year}: {'; '.join(parts)}." if parts else None


def refresh(now=None, get=None):
    """Ask NSE for the years that are due and save what makes sense. Returns the messages for the user."""
    now = (now or datetime.now(IST)).astimezone(IST)
    if get is None:
        from insights.alpha.nse_evidence import download as get
    told = []
    for year in due(now):
        before = year_list(year)
        try:
            got = parse(get(URL.format(year)), year)
        except Exception as exc:                       # keep the saved list; the reason is shown under Data health
            _write(year, tried=now.timestamp(), error=(str(exc) or type(exc).__name__)[:160])
            continue
        if got is None:
            _write(year, checked=now.isoformat(timespec='seconds'), tried=now.timestamp(), error='NSE has not published this list yet')
            continue
        text = _changes(year, before and before['nse'], got['nse'])
        _write(year, **got, source=URL.format(year), checked=now.isoformat(timespec='seconds'), tried=now.timestamp(), error='')
        if text:
            told.append((year, text))
    return told


def keep(stop, publish=None, every=600):
    """The app's background loop: looks every ten minutes whether something is due (it seldom is)."""
    while not stop.is_set():
        try:
            for year, text in refresh():
                if publish:
                    publish(f"holidays:{year}:{int(time.time())}", f'Trading holidays {year}', text, 'Dashboard')
        except Exception:                              # a full disk or a locked file must not end the loop
            pass
        stop.wait(every)


def status(now=None):
    """For the screen: is the running year known, from where, and which holiday comes next."""
    now = (now or datetime.now(IST)).astimezone(IST)
    today, d, next_ = now.date().isoformat(), year_list(now.year), year_list(now.year+1)
    ahead = {k: n for x in (d, next_) if x for k, n in x['nse'].items() if k >= today and date.fromisoformat(k).weekday() < 5}
    first = min(ahead, default=None)
    s = saved().get(str(now.year)) or {}
    return dict(year=now.year, known=d is not None, weekdays=sum(date.fromisoformat(k).weekday() < 5 for k in d['nse']) if d else None, source=(d or {}).get('source'), checked=s.get('checked'), error=s.get('error') or None,
                next=dict(date=first, name=ahead[first]) if first else None, next_year=next_ is not None)
