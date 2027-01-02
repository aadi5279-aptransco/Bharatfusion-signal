"""Step 7: Catalysts, from the exchange's own filings (fundamental engine, Phase 7).

Three public NSE lists for the company, read through the app's guarded downloader (insights/alpha/nse_evidence.download:
NSE's public hosts only, size limits, no sign-in):
  corporate actions   dividends, splits, bonuses and buy-backs with their ex-dates
  board meetings      meetings the company has announced, with their purpose (results, dividend, fund raising ...)
  event calendar      the company's results dates since listing

What the report shows:
  announced   events dated today or later, as filed (type actual)
  recent      events of the last 120 days, for context (actual)
  expected    when no results meeting is announced yet, the likely window for the next results: the end of the next
              quarter plus the shortest and longest delay of the company's last eight results (the same quarter of the
              year when there are at least two of them). Type estimated, and always called expected, never announced.
Anything the exchange did not answer is said, never filled in.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from html import unescape
from urllib.parse import urlencode

from insights.alpha import nse_evidence as N

BASE = 'https://www.nseindia.in/api'
RECENT_DAYS = 120
AHEAD_DAYS = 180
LAGS = 8
MONTHS = {'Mar': 3, 'Jun': 6, 'Sep': 9, 'Dec': 12}


def urls(symbol, today):
    return dict(actions=N.actions_url(today-timedelta(days=RECENT_DAYS), symbol, end=today+timedelta(days=AHEAD_DAYS)),
                meetings=f'{BASE}/corporate-board-meetings?' + urlencode(dict(index='equities', symbol=symbol)),
                calendar=f'{BASE}/event-calendar?' + urlencode(dict(index='equities', symbol=symbol)))


def _text(s, n=280):
    t = ' '.join(unescape(re.sub(r'<[^>]*>', ' ', str(s or ''))).split())
    return t[:n] + ('…' if len(t) > n else '')


def _day(s):
    for fmt in ('%d-%b-%Y', '%d-%m-%Y', '%d %b %Y'):
        try:
            return datetime.strptime(str(s).strip(), fmt).date()
        except (TypeError, ValueError):
            continue
    return None


def _rows(raw):
    try:
        rows = json.loads(raw)
    except (ValueError, UnicodeError):
        raise N.SourceError('The exchange returned an unreadable list.') from None
    if isinstance(rows, dict):
        rows = rows.get('data') or []
    if not isinstance(rows, list) or len(rows) > 5000:
        raise N.SourceError('The exchange list has an unexpected format.')
    return [r for r in rows if isinstance(r, dict)]


def parse_actions(raw, symbol):
    out = []
    for r in _rows(raw):
        if r.get('symbol') != symbol or r.get('series') not in ('EQ', None):
            continue
        d = _day(r.get('exDate'))
        if d and r.get('subject'):
            out.append(dict(date=d.isoformat(), kind='Corporate action', text=_text(r['subject'], 160), list='corporate actions'))
    return out


def parse_meetings(raw, symbol):
    out = []
    for r in _rows(raw):
        if r.get('bm_symbol') != symbol:
            continue
        d = _day(r.get('bm_date'))
        if d:
            purpose = _text(r.get('bm_purpose'), 80)
            out.append(dict(date=d.isoformat(), kind='Board meeting', purpose=purpose, text=_text(r.get('bm_desc') or purpose),
                            results=bool(re.search(r'result', f"{r.get('bm_purpose')} {r.get('bm_desc')}", re.I)), list='board meetings'))
    return out


def parse_calendar(raw, symbol):
    out = []
    for r in _rows(raw):
        if r.get('symbol') != symbol:
            continue
        d = _day(r.get('date'))
        if d:
            out.append(dict(date=d.isoformat(), kind='Event calendar', purpose=_text(r.get('purpose'), 80), text=_text(r.get('bm_desc') or r.get('purpose')),
                            results=bool(re.search(r'result', f"{r.get('purpose')} {r.get('bm_desc')}", re.I)), list='event calendar'))
    return out


def quarter_end_before(d):
    """The last quarter end (31 Mar, 30 Jun, 30 Sep, 31 Dec) before day d."""
    for back in range(1, 400):
        x = d-timedelta(days=back)
        if (x.month, x.day) in ((3, 31), (6, 30), (9, 30), (12, 31)):
            return x
    return None


def next_quarter_end(column):
    """'Sep 2026' (the latest reported quarter) -> 31 Dec 2026, the quarter whose results come next."""
    m = re.match(r'(Mar|Jun|Sep|Dec)\s+(\d{4})$', str(column or '').strip())
    if not m:
        return None
    mon, year = MONTHS[m[1]], int(m[2])
    mon, year = (mon+3, year) if mon < 12 else (3, year+1)
    last = {3: 31, 6: 30, 9: 30, 12: 31}[mon]
    return date(year, mon, last)


def expected_results(past_results, latest_quarter, today):
    """Window for the next results from the company's own delays, or None with the reason."""
    q_end = next_quarter_end(latest_quarter)
    if q_end is None:
        return None, 'the latest reported quarter is not known'
    lags = []
    for day in sorted({e['date'] for e in past_results}, reverse=True):     # a date filed in two lists counts once
        d = date.fromisoformat(day)
        qe = quarter_end_before(d)
        if qe and 5 <= (d-qe).days <= 120:
            lags.append(((d-qe).days, qe.month))
        if len(lags) >= LAGS:
            break
    if len(lags) < 3:
        return None, f'only {len(lags)} past results dates found'
    same = [lag for lag, mon in lags if mon == q_end.month]
    use = same if len(same) >= 2 else [lag for lag, _ in lags]
    lo, hi = q_end+timedelta(days=min(use)), q_end+timedelta(days=max(use))
    note = (f'the {len(use)} most recent results of the same quarter' if use is same else f'the last {len(use)} results') + \
        f' came {min(use)} to {max(use)} days after their quarter ended'
    if hi < today:
        return None, f'the expected window ({lo:%d %b} to {hi:%d %b %Y}) has passed without a filing in the lists: check the exchange'
    return dict(quarter_end=q_end.isoformat(), start=lo.isoformat(), end=hi.isoformat(), basis=note), None


def merge(actions, meetings):
    """One line per corporate action and one per meeting day: the board-meeting list and the event calendar often file the
    same meeting twice or more; the line kept is the board meeting's, with the fullest description, results if any says so."""
    seen, out = set(), []
    for e in actions:
        k = (e['date'], e['text'].lower())
        if k not in seen:
            seen.add(k)
            out.append(e)
    days = {}
    for e in meetings:
        days.setdefault(e['date'], []).append(e)
    for day, rows in days.items():
        best = max(rows, key=lambda e: (e['kind'] == 'Board meeting', len(e['text'])))
        out.append(dict(best, results=any(e.get('results') for e in rows)))
    return sorted(out, key=lambda e: (e['date'], e['kind']))


def gather(symbol, today, latest_quarter, fetch=N.download):
    """Announced, recent and expected events for one company. Never raises for a source that did not answer."""
    u = urls(symbol, today)
    parsed, notes, ok = {}, [], 0
    for key, parse in (('actions', parse_actions), ('meetings', parse_meetings), ('calendar', parse_calendar)):
        try:
            parsed[key] = parse(fetch(u[key]), symbol)
            ok += 1
        except N.SourceError as exc:
            parsed[key] = []
            notes.append(f'NSE {key.replace("meetings", "board meetings").replace("actions", "corporate actions").replace("calendar", "event calendar")}: {exc}')
        except Exception as exc:                          # a source that misbehaves never stops the report
            parsed[key] = []
            notes.append(f'NSE {key}: unavailable ({type(exc).__name__}).')
    unique = merge(parsed['actions'], parsed['meetings'] + parsed['calendar'])
    t = today.isoformat()
    announced = [e for e in unique if e['date'] >= t]
    recent = [e for e in unique if e['date'] < t and (today-date.fromisoformat(e['date'])).days <= RECENT_DAYS][-6:]
    results_announced = next((e for e in announced if e.get('results')), None)
    past = [e for e in parsed['calendar'] + parsed['meetings'] if e.get('results') and e['date'] < t]
    expected, why = (None, 'a results meeting is announced') if results_announced else expected_results(past, latest_quarter, today)
    status = 'READ' if ok == 3 else 'PARTLY READ' if ok else 'UNAVAILABLE'
    return dict(status=status, retrieved=t, urls=u, announced=announced[:12], recent=list(reversed(recent)), expected=expected,
                expected_note=why, results_announced=results_announced, notes=notes, past_results=len({e['date'] for e in past}),
                source='NSE public lists: corporate actions, board meetings and the event calendar')
