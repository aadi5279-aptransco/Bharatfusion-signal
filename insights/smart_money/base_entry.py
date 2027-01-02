"""The user's rules for swing trading (2 January 2027), as rules on daily candles:

  "Growing SALES"                                    sales up 10% a year or more over 3 years, and the latest quarter above the same one a year ago
  "Best entry when stock is making a base"           for `days` sessions the price stays inside a range at most `width` deep, and its high is at least 5 sessions old
  "Always plan a small SL (not more than 8%)"        the stop is the base's low, and never more than 8% under the entry
  "Trail your SL"                                    the stop only moves up (`trail`), and it is the only way out besides the time limit
  "Only in strong stocks"                            Weinstein stage 2, RS rating `rs` or more, above the 50-day average, liquid

PLAN is the version that did best on July 2024 to November 2025 in base_entry_study.py, before the year after was read; it lost in that year (the results are there and in my_rules.py).
A signal uses prices to that day's close only.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

CAP = .08                                 # the user's rule: never more than 8%
OLD = 5                                   # sessions since the base's high
WAIT, CHASE = 10, .03                     # sessions a base waits for its entry; an open further above the base's high is not chased
GAP = 10                                  # a share counts once in this many sessions
COST = .5                                 # % of the price for a round trip
PLAN = dict(days=60, width=.25, rs=80, entry='out', far='cap', trail='step', market=None, hold=60)
FILE = 'base_entry.json'


def bases(t, days, width, rs, market=None):
    """(on, high, low) as tables of days x shares: True where a strong share is inside a base at the close. market: 'up' wants the average share above its own average
    of 50 sessions, 'breadth' half of all shares above theirs."""
    x = t['x']
    c, h, l = x['c'], x['h'], x['l']
    hi, lo = h.rolling(days, min_periods=days).max(), l.rolling(days, min_periods=days).min()
    quiet = h.rolling(OLD, min_periods=OLD).max() < hi                       # no new high in the last five sessions
    on = x['liquid'] & (t['stage'] == 2) & (t['rs'] >= rs) & (c > x['sma50']) & quiet & ((hi-lo)/hi <= width)
    if market:
        fine = x['market'] > x['market'].rolling(50, min_periods=50).mean() if market == 'up' else x['breadth'] >= .5
        on = on.mul(fine.reindex(on.index).fillna(False).astype(bool), axis=0)
    return on.fillna(False).astype(bool), hi, lo


def firsts(a):
    """True on the first day of a base: not seen in the sessions before."""
    before = np.zeros_like(a)
    for s in range(1, GAP+1):
        before[s:] |= a[:-s]
    return a & ~before


def first_stop(entry, low, far):
    """The stop of a trade, or None when the rules allow none. far: 'cap' moves it up to 8%, 'skip' leaves the trade out."""
    if low >= entry:
        return None
    if low < entry*(1-CAP):
        return None if far == 'skip' else entry*(1-CAP)
    return low


def raised(stop, entry, risk, k, start, h, l, c, trail):
    """The stop after the close of session k. It never goes down."""
    if trail == 'pct':
        return max(stop, (1-CAP)*float(np.nanmax(c[start:k+1])))
    if trail == 'low10':
        return max(stop, float(np.nanmin(l[k-9:k+1]))) if k-start >= 4 else stop      # the lowest low of ten sessions, from the fifth session in the trade
    if trail == 'step':                                                     # one risk behind the best price, in whole steps: to the entry at +1, to +1 at +2 ...
        steps = int((float(np.nanmax(h[start:k+1]))-entry)/risk+1e-9)
        return max(stop, entry+(steps-1)*risk) if steps >= 1 else stop
    return stop


def follow(o, h, l, c, i, hi, lo, plan):
    """One base from the close of session i to its end: dict(state, ...). Arrays are one share's."""
    n, hold = len(c), plan['hold']
    start, entry = None, None
    if plan['entry'] == 'in':
        if i+1 >= n:
            return dict(state='WAITING', left=1)
        if not np.isfinite(o[i+1]):
            return dict(state='EXPIRED')
        start, entry = i+1, float(o[i+1])
        if entry > hi*(1+CHASE) or entry <= lo:
            return dict(state='CANCELLED', at=start)
    else:
        for d in range(i+1, min(i+1+WAIT, n)):
            if not np.isfinite(o[d]):
                continue
            if h[d] > hi:
                if o[d] > hi*(1+CHASE):
                    return dict(state='GAPPED', at=d)
                start, entry = d, float(max(o[d], hi))
                break
            if c[d] < lo:
                return dict(state='CANCELLED', at=d)
        if start is None:
            return dict(state='WAITING', left=WAIT-(n-1-i)) if n-1-i < WAIT else dict(state='EXPIRED')
    stop = first_stop(entry, lo, plan['far'])
    if stop is None:
        return dict(state='SKIPPED', at=start)
    risk, first = entry-stop, stop
    out = dict(entry=entry, entry_at=start, first=first)
    for k in range(start, min(start+hold, n)):
        if k > start and np.isfinite(o[k]) and o[k] <= stop:
            return dict(out, state='STOP', at=k, exit=float(o[k]), stop=stop)
        # On the day of the entry the low may have come before it: only a close under the stop counts then.
        if np.isfinite(l[k]) and (l[k] <= stop if k > start else c[k] <= stop):
            return dict(out, state='STOP', at=k, exit=float(stop if k > start else c[k]), stop=stop)
        if np.isfinite(c[k]):
            stop = raised(stop, entry, risk, k, start, h, l, c, plan['trail'])
    last = min(start+hold, n)-1
    if last-start < hold-1:
        return dict(out, state='IN TRADE', stop=stop, left=hold-1-(last-start))
    return dict(out, state='TIME', at=last, exit=float(c[last]), stop=stop)


def net(x):
    return 100*(x['exit']/x['entry']-1)-COST


TRAILS = dict(pct='8% under the highest close since the entry', low10='the lowest low of the last ten sessions, from the fifth session on', step='to the entry when the price is up by the risk, then one risk behind it',
              none='not moved')


def rows_for(t, days, symbols, dhan, plan=PLAN):
    on, hi, lo = bases(t, plan['days'], plan['width'], plan['rs'], plan.get('market'))
    x = t['x']
    o, h, l, c = (x[k].to_numpy() for k in 'ohlc')
    first, hi, lo, rs, n, out = firsts(on.to_numpy()), hi.to_numpy(), lo.to_numpy(), t['rs'].to_numpy(), len(days), []
    for i in range(max(plan['days'], n-WAIT-plan['hold']-6), n):
        for j in np.nonzero(first[i])[0]:
            s = follow(o[:, j], h[:, j], l[:, j], c[:, j], i, float(hi[i, j]), float(lo[i, j]), plan)
            if s['state'] in ('EXPIRED', 'CANCELLED', 'GAPPED', 'SKIPPED') or (s['state'] in ('STOP', 'TIME') and n-1-s['at'] > 5):
                continue
            entry = s.get('entry') or float(hi[i, j] if plan['entry'] == 'out' else c[n-1, j])
            stop = s.get('first') or first_stop(entry, float(lo[i, j]), plan['far'])
            if stop is None:
                continue
            risk, sym = entry-stop, str(symbols[j])
            row = dict(symbol=sym, id=(dhan or {}).get(sym), listed=str(days[i]), state=s['state'], high=round(float(hi[i, j]), 2), low=round(float(lo[i, j]), 2),
                       depth=round(100*float(1-lo[i, j]/hi[i, j]), 1), entry=round(entry, 2), stop=round(stop, 2), now_stop=round(s.get('stop') or stop, 2), risk_pct=round(100*risk/entry, 1),
                       close=round(float(c[n-1, j]), 2), rs=int(rs[n-1, j]) if np.isfinite(rs[n-1, j]) else None, **{f'target{k}': round(entry+k*risk, 2) for k in (1, 2, 3)})
            if 'left' in s:
                row['left'] = int(s['left'])
            if 'entry_at' in s:
                row['entry_day'] = str(days[s['entry_at']])
                row['gain'] = round(100*(float(c[n-1, j])/entry-1), 1) if np.isfinite(c[n-1, j]) else None
            if 'exit' in s:
                row.update(day=str(days[s['at']]), exit=round(s['exit'], 2), net=round(net(s), 2))
            out.append(row)
    order = {'WAITING': 0, 'IN TRADE': 1}
    return sorted(out, key=lambda r: (order.get(r['state'], 2), -(r['rs'] or 0), r['symbol']))


def build(t, pn, dhan, home, now=None):
    out = dict(asof=str(pn.days[-1]), built=(now or datetime.now()).isoformat(timespec='seconds'), plan=PLAN, rows=rows_for(t, pn.days, pn.symbols, dhan))
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    tmp = home/(FILE+f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(out), 'utf-8')
    os.replace(tmp, home/FILE)
    return out


def load(home):
    try:
        d = json.loads((Path(home)/FILE).read_text('utf-8'))
        return d if d.get('plan') == PLAN else None
    except (OSError, ValueError):
        return None


def main():
    from insights.config import ROOT
    from insights.smart_money import engine as E, panel as P, scans as S
    home = E.folder(ROOT)
    pn = P.Panel.load(home/'panel.npz')
    out = build(S.everything(pn), pn, E.ids(ROOT), home)
    print(f"{FILE}: {len(out['rows'])} bases as of {out['asof']}")


if __name__ == '__main__':
    sys.exit(main())
