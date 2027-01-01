"""FII, DII, Pro and Retail day changes in index futures, index calls and index puts, as in the uploaded sheet, and the
trend they point to for every NIFTY weekly expiry.

The source is NSE's participant-wise open interest report (all index contracts and expiries together, published after
the close). Net = long - short contracts. The net change is today's net minus the previous trading day's.
A participant that adds net futures "Bought Future", net calls "Bought Calls", net puts "Bought Puts"; less is "Sold".
The trend rule and its measured result are in participant_trend_results.py.
"""
from __future__ import annotations

PARTICIPANTS = (('FII', 'FII'), ('DII', 'DII'), ('PRO', 'Pro'), ('CLIENT', 'Retail'))
INSTRUMENTS = (('future', 'Future', 'future_index_long', 'future_index_short'),
               ('call', 'CE', 'option_index_call_long', 'option_index_call_short'),
               ('put', 'PE', 'option_index_put_long', 'option_index_put_short'))
WORDS = dict(future=('Bought Future', 'Sold Future'), call=('Bought Calls', 'Sold Calls'), put=('Bought Puts', 'Sold Puts'))


def nets(values):
    """Net long contracts of one participant: future, call and put."""
    out = {}
    for key, _, long_, short in INSTRUMENTS:
        try:
            out[key] = int(values[long_])-int(values[short])
        except (KeyError, TypeError, ValueError):
            out[key] = None
    return out


def activity(key, change):
    if change is None:
        return 'No data'
    if change == 0:
        return 'Nil'
    return WORDS[key][0] if change > 0 else WORDS[key][1]


def changes(before, after):
    """Participant -> instrument -> net change between two days' reports ({participant: values})."""
    out = {}
    for code, _ in PARTICIPANTS:
        a, b = before.get(code), after.get(code)
        if not a or not b:
            continue
        na, nb = nets(a), nets(b)
        out[code] = {k: (nb[k]-na[k] if nb[k] is not None and na[k] is not None else None) for k, *_ in INSTRUMENTS}
    return out


def way(key, change):
    """Which way an action points for NIFTY: +1 up (bought futures, bought calls, sold puts), -1 down, 0 nothing."""
    return 0 if not change else (1 if change > 0 else -1)*(-1 if key == 'put' else 1)


MIXED = .1                                                     # a group whose actions cancel out to less than this part of all it did points nowhere


def impact(row):
    """All of a group's actions together, in futures: an option near the money moves about half as much as a future. {way, net} or None."""
    if not row or any(row.get(k) is None for k, *_ in INSTRUMENTS):
        return None
    parts = [row['future'], .5*row['call'], -.5*row['put']]
    net, gross = sum(parts), sum(abs(x) for x in parts)
    return dict(net=round(net), way=0 if not gross or abs(net) < MIXED*gross else 1 if net > 0 else -1)


def score(change):
    """The trend score chosen on the earlier period: FII and Pro, one point for each bullish action (bought futures,
    bought calls, sold puts) and minus one for each bearish one. From -6 to +6."""
    total = 0
    for code in ('FII', 'PRO'):
        row = change.get(code) or {}
        for key, *_ in INSTRUMENTS:
            v = row.get(key)
            if not v:
                continue
            total += (1 if v > 0 else -1)*(-1 if key == 'put' else 1)
    return total


def trend(change, threshold=2):
    s = score(change)
    return dict(score=s, trend='Bullish' if s >= threshold else 'Bearish' if s <= -threshold else 'Neutral')


def table(history, expiries=()):
    """The sheet's table for the latest day, the current expiry's running total, and the past expiries.
    `history` is {'YYYY-MM-DD': {'oi': {participant: values}}} in date order."""
    days = sorted(d for d, v in history.items() if (v.get('oi') or {}).get('FII'))
    if len(days) < 2:
        return dict(status='WAITING FOR TWO NSE REPORTS', rows=[], expiries=[])
    oi = {d: history[d]['oi'] for d in days}
    latest, previous = days[-1], days[-2]
    day = changes(oi[previous], oi[latest])
    rows = []
    for code, label in PARTICIPANTS:
        if code not in day:
            continue
        rows.append(dict(participant=label, code=code, impact=impact(day[code]), cells=[dict(instrument=name, change=day[code][key], way=way(key, day[code][key]), activity=activity(key, day[code][key]))
                                                              for key, name, *_ in INSTRUMENTS]))
    windows = cycles(days, expiries)
    past = []
    for start, end, expiry in windows[-9:]:
        if start not in oi or end not in oi:
            continue
        c = changes(oi[start], oi[end])
        past.append(dict(after=start, last=end, expiry=expiry, complete=end == expiry, trend=trend(c), changes=_cells(c)))
    return dict(status='OK', date=latest, previous=previous, rows=rows, day_trend=trend(day), expiries=past[::-1])


def _cells(c):
    return [dict(participant=label, code=code, **{key: c[code][key] for key, *_ in INSTRUMENTS}) for code, label in PARTICIPANTS if code in c]


def cycles(days, expiries=()):
    """(last report before the window, last report in it, expiry) for each verified NIFTY expiry window with reports
    on both ends. Only verified expiry dates are used; none are worked out from the day of the week."""
    known = sorted({str(x)[:10] for x in expiries})
    out = []
    for i, end in enumerate(known):
        inside = [d for d in days if d <= end and (i == 0 or d > known[i-1])]
        before = [d for d in days if i > 0 and d <= known[i-1]]
        if inside and before:
            out.append((before[-1], inside[-1], end))
    return out
