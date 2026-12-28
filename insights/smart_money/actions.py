"""NSE's own list of splits, bonuses and demergers, for the price table and the live lists (the user, 28 Dec 2026).

splits.py reads a large split from the price alone, but a 1:4 bonus opens 20% lower, just like a share at its lower circuit.
Only the exchange can tell them apart. One public request returns every share's corporate actions between two dates, also the
announced ones, so the evening build saves the next weeks and the morning lists know what takes effect today.

Checked on 28 Dec 2026 against the saved daily candles, Oct 2023 - Dec 2026: all 303 splits and bonuses of the list were
already adjusted by Dhan, and demergers had been adjusted by the opening price of the ex-date. New days come from NSE's daily
file, which adjusts nothing, so they are treated the same way here. Rights issues were not adjusted and are left alone.
"""
from __future__ import annotations

import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

from insights.alpha import nse_evidence as N
from insights.smart_money.splits import DEMERGER

BACK, AHEAD, KEEP = 20, 45, 400        # days asked before and after today, and days an old event is kept
FIRST = 150                            # days asked back the first time
SPAN = 90                              # days in one request
SERIES = ('EQ', 'BE', 'BZ')
_SAVED = {}


def ratio(text):
    """New price / old price of a split, bonus or consolidation, DEMERGER for a demerger, None for anything else."""
    text = ' '.join(str(text or '').split())
    f = N.share_factor(text)
    if f:
        return float(1/f)
    m = re.fullmatch(r'consolidation of (?:equity )?shares from r[se]\.? ?([\d.]+)(?: ?/-)? per share to r[se]\.? ?([\d.]+)(?: ?/-)? per share', text, re.I)
    if m and float(m[2]) > float(m[1]) > 0:
        return float(m[2])/float(m[1])
    return DEMERGER if re.match(r'demerger\b', text, re.I) else None


def parse(raw, start, end):
    try:
        rows = json.loads(raw)
    except (ValueError, UnicodeError):
        raise N.SourceError('NSE returned an unreadable corporate-actions list.') from None
    if not isinstance(rows, list):
        raise N.SourceError('NSE returned a corporate-actions list in another format.')
    out = {}
    for r in rows:
        if not isinstance(r, dict) or r.get('series') not in SERIES:
            continue
        change = ratio(r.get('subject'))
        try:
            day = datetime.strptime(str(r.get('exDate')), '%d-%b-%Y').date()
        except ValueError:
            continue
        if change is not None and start <= day <= end and r.get('symbol'):
            text = ' '.join(str(r['subject']).split())[:120]
            out[r['symbol'], day.isoformat(), text] = dict(symbol=str(r['symbol']), day=day.isoformat(), ratio=change, text=text)
    return list(out.values())


def fetch(start, end, get=N.download):
    out = []
    while start <= end:
        stop = min(start+timedelta(days=SPAN-1), end)
        url = N.ACTIONS+'?'+urlencode(dict(index='equities', from_date=start.strftime('%d-%m-%Y'), to_date=stop.strftime('%d-%m-%Y')))
        out += parse(get(url), start, stop)
        start = stop+timedelta(days=1)
    return out


def load(home):
    """The saved list, read again only when the file changes."""
    path = Path(home)/'corporate_actions.json'
    try:
        stamp = (str(path), path.stat().st_mtime_ns)
        if _SAVED.get('stamp') != stamp:
            _SAVED.update(data=json.loads(path.read_text('utf-8')), stamp=stamp)
        return _SAVED['data']
    except (OSError, ValueError):
        return dict(events=[])


def refresh(home, today, since=None, get=N.download):
    """Asks NSE again and saves the list. What it says about the days asked for replaces what was saved: an ex-date can move."""
    start = today-timedelta(days=BACK if load(home).get('checked') else FIRST)
    if since:
        start = max(min(start, date.fromisoformat(str(since))), today-timedelta(days=KEEP))
    end = today+timedelta(days=AHEAD)
    new = fetch(start, end, get)
    oldest = (today-timedelta(days=KEEP)).isoformat()
    kept = [e for e in load(home).get('events', []) if oldest <= e['day'] < start.isoformat()]
    out = dict(checked=today.isoformat(), to=end.isoformat(), events=sorted(kept+new, key=lambda e: (e['day'], e['symbol'])))
    path = Path(home)/'corporate_actions.json'
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(out), 'utf-8')
    os.replace(tmp, path)
    return out


def between(events, after, upto):
    """symbol -> the announced scale change with an ex-date after `after` up to and including `upto`. A split and a bonus on
    one day multiply (BOSCHLTD, 23 Dec 2026); a demerger has no announced size, so with one the opening price decides."""
    out = {}
    for e in events:
        if str(after) < e['day'] <= str(upto):
            out[e['symbol']] = out.get(e['symbol'], 1.)*e['ratio']
    return out


def today(home, after, day):
    """The same from the saved list: what takes effect between the last saved session and today."""
    return between(load(home).get('events', []), after, day)
