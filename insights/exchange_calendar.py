"""Reviewed NSE cash sessions. Dates only; no market data.

2026 closures come from the exchange circular plus the later-declared municipal
election holiday. Earlier closures and special sessions are the dates on which
no stock (or every stock) returned a daily candle across an independent panel of
NSE histories; the short sessions also trade at 0.07-0.21 of normal volume.
"""
from datetime import date, timedelta
from functools import lru_cache
import json
import os
from pathlib import Path

SOURCE = 'https://nsearchives.nseindia.com/content/circulars/CMTR71775.pdf'
ELECTION_SOURCE = 'https://nsearchives.nseindia.com/content/circulars/CMTR72260.pdf'
CLOSURES_2026 = frozenset('''2026-01-15 2026-01-26 2026-03-03 2026-03-26 2026-03-31 2026-04-03 2026-04-14 2026-05-01
2026-05-28 2026-06-26 2026-09-14 2026-10-02 2026-10-20 2026-11-10 2026-11-24 2026-12-25'''.split())

_PAST = {
    2016: '11-14',
    2017: '01-26 02-24 03-13 04-04 04-14 05-01 06-26 08-15 08-25 10-02 10-20 12-25',
    2018: '01-26 02-13 03-02 03-29 03-30 05-01 08-15 08-22 09-13 09-20 10-02 10-18 11-08 11-23 12-25',
    2019: '03-04 03-21 04-17 04-19 04-29 05-01 06-05 08-12 08-15 09-02 09-10 10-02 10-08 10-21 10-28 11-12 12-25',
    2020: '02-21 03-10 04-02 04-06 04-10 04-14 05-01 05-25 10-02 11-16 11-30 12-25',
    2021: '01-26 03-11 03-29 04-02 04-14 04-21 05-13 07-21 08-19 09-10 10-15 11-05 11-19',
    2022: '01-26 03-01 03-18 04-14 04-15 05-03 08-09 08-15 08-31 10-05 10-26 11-08',
    2023: '01-26 03-07 03-30 04-04 04-07 04-14 05-01 06-29 08-15 09-19 10-02 10-24 11-14 11-27 12-25',
    2024: '01-22 01-26 03-08 03-25 03-29 04-11 04-17 05-01 05-20 06-17 07-17 08-15 10-02 11-15 11-20 12-25',
    2025: '02-26 03-14 03-31 04-10 04-14 04-18 05-01 08-15 08-27 10-02 10-22 11-05 12-25',
}
CLOSURES = CLOSURES_2026 | {f'{year}-{day}' for year, days in _PAST.items() for day in days.split()}
# Complete-day weekend sessions: normal hours, normal candles.
FULL_SPECIAL = frozenset('2020-02-01 2024-01-20 2025-02-01 2026-02-01'.split())
# About one hour of trading (Muhurat) or two short disaster-recovery windows.
SHORT_SPECIAL = frozenset('''2017-10-19 2018-11-07 2019-10-27 2020-11-14 2021-11-04 2022-10-24 2023-11-12 2024-03-02
2024-05-18 2024-11-01 2025-10-21 2026-11-08'''.split())
KNOWN_FROM, KNOWN_TO = date(2016, 11, 1), date(2026, 12, 31)


def closures(year):
    return {d for d in CLOSURES if d.startswith(f'{year}-')}


@lru_cache(maxsize=8)
def _configured(path, stamp):
    value = json.loads(Path(path).read_text('utf-8')).get('special_sessions', {})
    if not isinstance(value, dict) or any(kind not in ('FULL', 'SHORT') for kind in value.values()):
        raise ValueError('special_sessions must map dates to FULL or SHORT')
    return {date.fromisoformat(day).isoformat(): kind for day, kind in value.items()}


def special_sessions():
    """Built-in reviewed sessions plus any the user reviewed in the holiday file."""
    from insights import holidays
    later = {d for d in holidays.muhurat() if d > KNOWN_TO.isoformat()}            # Diwali evenings of the years NSE's own list names
    known = {**dict.fromkeys(FULL_SPECIAL, 'FULL'), **dict.fromkeys(SHORT_SPECIAL | later, 'SHORT')}
    path = Path(os.getenv('INSIGHTS_HOLIDAY_FILE') or '')
    if path.is_file():
        try:
            known.update(_configured(str(path), path.stat().st_mtime_ns))
        except (OSError, TypeError, AttributeError) as exc:
            raise ValueError('Holiday file special_sessions unreadable') from exc
    return known


def session_kind(day, holidays=(), special=None):
    """REGULAR, FULL, SHORT or CLOSED. Dates after KNOWN_TO depend on the supplied holidays."""
    key = day.isoformat()
    kind = (special_sessions() if special is None else special).get(key)
    if kind:
        return kind
    if day.weekday() > 4 or key in CLOSURES or key in holidays or day in holidays:
        return 'CLOSED'
    return 'REGULAR'


def next_session(day, holidays=()):
    for _ in range(30):
        day += timedelta(days=1)
        if session_kind(day, holidays) in ('REGULAR', 'FULL'):
            return day
    raise ValueError('No session within 30 days')