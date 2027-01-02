"""Does it matter WHO holds a share? The test behind the hold check (owners.py), on past filings.

The user's post of 2 January 2027: index funds hold a share because an index contains it, so "mutual funds hold it" is no reason to hold it yourself. Written down
before any result was seen:

  Shares    500 drawn by lot (seed 7) from every NSE share that was among the 900 most traded at one of the quarter ends below, so shares that later fell or
            dropped out are in the draw. No other choice.
  Dates     the shareholding filings for September 2023, March and September 2024, March 2025 (EARLIER) and September 2025, March 2026 (LATER, read once).
            A filing counts from the session after NSE published it.
  Result    the price change over the next 120 sessions less the middle share of the draw over the same sessions; and how often the price fell 30% or more
            from the start at some time in them. Prices are the evening table's, adjusted for splits.
  Company   found in the fund files by the issuer part of its ISIN, from NSE's list of equity shares (equities.csv in the study folder).
  Index     fund_book.build for the same quarter end: weight in every index x the money in all funds on it, against the market value. ACTIVE = the funds' holding in the
  part      filing less that part.
  Groups    NONE    funds hold under 0.05%
            INDEX   funds hold it, and index funds have 80% or more of it                          <- the post's case
            LITTLE  actively managed funds hold less than 2%
            CHOSEN  actively managed funds hold 2% or more
  Signs     CROWD   shareholders up 50% or more in a year          PLEDGE  10% or more of the promoters' shares pledged
            SOLD    promoters' holding down 2 points or more in a year
            ADDED   active funds up 1 point or more in a year      CUT     active funds down 1 point or more in a year
            TREND   the price under its 200-session average on the start day (for comparison; the app already shows it)
  Rule      A sign counts as a warning in the hold check when it did worse than the shares without it in EARLIER, in both the average and the 30% falls. LATER is
            then read once for the record and decides what is said about it, not what is counted. Size matters (small shares have few funds), so every
            comparison is also made inside three equal groups by traded value, and the average of the three is what counts.

READ on 2 January 2027 (average against the middle share in 120 sessions, and how many fell 30%; shares of the same size; EARLIER | LATER):
  CHOSEN by managers  +3.7%, 13%  against +6.3%, 18% for all others  |  +5.8%, 21%  against +5.7%, 27%      no advantage: a fund's holding is never a reason to hold
  INDEX only          14 cases, middle share -3.0%                   |  16 cases, middle share -11.3%       few cases, poor both times
  ADDED by managers   +4.5%, 24%  against +3.0%, 28%                 |  +7.6%, 21%  against +5.2%, 24%      a little better both times: said, not counted
  CROWD               +3.8%, 33%  against +3.6%, 25%                 |  +6.5%, 40%  against +6.0%, 22%      the same average, deep falls more often both times
  TREND (under 200)   +2.8%, 13%  against +7.2%, 25%                 |  +1.4%, 24%  against +12.4%, 21%     a lower average both times
  SOLD                +3.2%, 31%  against +3.6%, 25%                 |  +11.5%, 27% against +4.9%, 22%      turned round
  PLEDGE              +11.1%, 13% against +4.6%, 16%                 |  +4.1%, 31%  against +7.8%, 26%      turned round
  CUT                 +6.6%, 22%  against +2.9%, 27%                 |  +5.4%, 22%  against +5.9%, 23%      nothing
  (Worked out again the same day: NSE's list of filings had a wrong or missing company code for one share in three, so their index part was unknown or zero. No conclusion
  changed, the figures above are the repaired ones. Nothing was chosen on LATER in between.)
  By the rule above only SOLD would count, and it turned round in LATER. What the hold check counts is therefore CROWD and TREND, the two that said the same in both periods.
  That choice was made after both were read, so it is not confirmed; it can only make the check more careful (HOLD becomes CHECK FIRST), never more hopeful.

  python -m insights.fundamentals.owners_study fetch | books | EARLIER | LATER
"""
from __future__ import annotations

import json
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.parse import quote

import numpy as np

from insights.config import ROOT
from insights.fundamentals import filings as G, fund_book as F

HOME = Path(ROOT)/'fundamentals'/'study'
QUARTERS = dict(EARLIER=('2023-09-30', '2024-03-31', '2024-09-30', '2025-03-31'), LATER=('2025-09-30', '2026-03-31'))
ALL = QUARTERS['EARLIER']+QUARTERS['LATER']
HOLD, FALL = 120, -30.
SIGNS = ('CROWD', 'PLEDGE', 'SOLD', 'ADDED', 'CUT', 'TREND')


def panel():
    with np.load(Path(ROOT)/'smart_money'/'panel.npz', allow_pickle=False) as z:
        return z['days'].astype(str), z['symbols'].astype(str), z['close'].astype(float), z['volume'].astype(float)


def draw(n=500, top=900, seed=7):
    days, symbols, c, v = panel()
    names = set()
    for q in ALL:
        k = max(int(np.searchsorted(days, q, side='right')), 50)
        value = np.nanmedian((c*v)[k-50:k], axis=0)
        names |= {str(symbols[j]) for j in np.argsort(-np.nan_to_num(value))[:top]}
    return sorted(random.Random(seed).sample(sorted(names), min(n, len(names))))


def fetch():
    path = HOME/'filings.json'
    HOME.mkdir(parents=True, exist_ok=True)
    got = json.loads(path.read_text('utf-8')) if path.exists() else {}

    def one(s):
        try:
            rows = {f['quarter']: f for f in G.listing(G.read(G.LIST+quote(s, safe='')))}
        except G.SourceError as exc:
            return s, dict(error=str(exc))
        out = {}
        for q in ALL:
            if q in rows:
                try:
                    out[q] = dict(G.parse(G.read(rows[q]['url'])), **rows[q])
                except G.SourceError as exc:
                    out[q] = dict(error=str(exc))
        return s, out
    todo = [s for s in draw() if s not in got or 'error' in got[s]]
    with ThreadPoolExecutor(4) as pool:
        for i, (s, d) in enumerate(pool.map(one, todo), 1):
            got[s] = d
            if i % 50 == 0 or i == len(todo):
                path.write_text(json.dumps(got), 'utf-8')
                print(i, 'of', len(todo), flush=True)


def issuers():
    """symbol -> the issuer part of its ISIN, from NSE's list of equity shares (kept: one request)."""
    import csv
    import io
    path = HOME/'equities.csv'
    if not path.exists():
        path.write_bytes(G.read('https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv'))
    rows = csv.DictReader(io.StringIO(path.read_text('utf-8-sig')))
    return {r['SYMBOL'].strip(): next(v for k, v in r.items() if k.strip() == 'ISIN NUMBER').strip()[:7] for r in rows}


def books():
    for q in ALL:
        path = HOME/f'book-{q}.json'
        if path.exists():
            continue
        end = date.fromisoformat(q)
        try:
            b = F.build(end, listed=max(end, date(2023, 12, 31)))
        except F.Unavailable as exc:
            print(q, exc, flush=True)
            continue
        path.write_text(json.dumps(b), 'utf-8')
        print(q, b['read'], b['missing'], 'covered', b['covered'], 'indices', len(b['weights']), 'active funds', len(b['active']), flush=True)


def cases(quarters):
    """One dict a share and quarter: its group, its signs, its size and what followed."""
    days, symbols, c, v = panel()
    col = {str(s): j for j, s in enumerate(symbols)}
    filed = json.loads((HOME/'filings.json').read_text('utf-8'))
    names, code = [s for s in filed if s in col], issuers()
    out = []
    for q in quarters:
        book = json.loads((HOME/f'book-{q}.json').read_text('utf-8'))
        year = f'{int(q[:4])-1}{q[4:]}'
        old = json.loads((HOME/f'book-{year}.json').read_text('utf-8')) if year in ALL else None
        mine = np.array([col[s] for s in names])
        for s in names:
            f, j = dict(filed[s].get(q) or {}, issuer=code.get(s)), col[s]
            if not f.get('pct'):
                continue
            k = int(np.searchsorted(days, f['published'], side='right'))      # the first session after the day it was published
            if k+HOLD >= len(days) or not np.isfinite(c[k, j]) or not np.isfinite(c[k+HOLD, j]):
                continue
            change = 100*(c[k+HOLD, mine]/c[k, mine]-1)
            path = c[k:k+HOLD+1, j]
            x = dict(symbol=s, quarter=q, change=100*(c[k+HOLD, j]/c[k, j]-1), excess=100*(c[k+HOLD, j]/c[k, j]-1)-float(np.nanmedian(change)),
                     fell=float(np.nanmin(path)/path[0]-1)*100 <= FALL, value=float(np.nanmedian((c*v)[max(0, k-50):k, j])))
            part = split(f, book)
            x.update(group=part['group'], mf=part['mf'], index=part['index'], active=part['active'])
            g = dict(filed[s].get(year) or {}, issuer=code.get(s))
            before = c[max(0, k-200):k, j]
            x['TREND'] = bool(c[k, j] < np.nanmean(before)) if np.isfinite(before).sum() >= 100 else None
            x['PLEDGE'] = f['pledged'] >= 10 if f.get('pledged') is not None else None
            if g.get('pct') and old:
                was = split(g, old)
                n0, n1 = (g.get('holders') or {}).get('total'), (f.get('holders') or {}).get('total')
                x['CROWD'] = n1 >= 1.5*n0 if n0 and n1 else None
                x['SOLD'] = f['pct'].get('promoters', 0)-g['pct'].get('promoters', 0) <= -2
                if part['active'] is not None and was['active'] is not None:
                    x['ADDED'], x['CUT'] = part['active']-was['active'] >= 1, part['active']-was['active'] <= -1
            out.append(x)
    return out


def split(f, book):
    """The funds' holding of a filing into the index part and the rest."""
    from insights.fundamentals.owners import parts
    return parts(f, book)


def figures(rows):
    if not rows:
        return dict(n=0)
    e = np.clip([r['excess'] for r in rows], -80, 120)
    b = np.random.default_rng(1).choice(e, (2000, len(e))).mean(1)
    return dict(n=len(e), mean=round(float(e.mean()), 1), low=round(float(np.percentile(b, 2.5)), 1), high=round(float(np.percentile(b, 97.5)), 1),
                middle=round(float(np.median(e)), 1), fell=int(round(100*np.mean([r['fell'] for r in rows]))))


def balanced(rows, test):
    """(average excess, share that fell 30%) with and without a sign, averaged over three groups by traded value."""
    known = sorted((r for r in rows if test(r) is not None), key=lambda r: r['value'])
    third, out = len(known)//3, {}
    for flag in (True, False):
        part = [figures([r for r in known[i*third:(i+1)*third if i < 2 else None] if test(r) is flag]) for i in range(3)]
        part = [p for p in part if p['n'] >= 5]
        out[flag] = dict(n=sum(p['n'] for p in part), mean=round(float(np.mean([p['mean'] for p in part])), 1), fell=round(float(np.mean([p['fell'] for p in part])))) if part else dict(n=0)
    return out


def report(rows):
    print(len(rows), 'cases,', sum(r['group'] is None for r in rows), 'without a known index part')
    for g in ('NONE', 'INDEX', 'LITTLE', 'CHOSEN'):
        print(f'{g:8s}', figures([r for r in rows if r['group'] == g]), 'same size:', balanced(rows, lambda r, g=g: r['group'] == g))
    for s in SIGNS:
        print(f'{s:8s}', figures([r for r in rows if r.get(s)]), 'same size:', balanced(rows, lambda r, s=s: r.get(s)))


if __name__ == '__main__':
    what = sys.argv[1] if len(sys.argv) > 1 else ''
    if what == 'fetch':
        fetch()
    elif what == 'books':
        books()
    elif what in QUARTERS:
        report(cases(QUARTERS[what]))
    else:
        print(__doc__)
