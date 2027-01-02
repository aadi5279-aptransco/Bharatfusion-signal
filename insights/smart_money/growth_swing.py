"""Swing setups of companies whose growth is speeding up: an extra list (the user, 31 December 2026), on Positional since 1 January 2027.

  1  the evening's swing setups of every liquid share, ten kinds, each with the trigger, stop, target variant and 20-session exit of
     swing_edge_study.py; near, pullback, pocket pivots, RS line highs and volume breakouts are the tab's own lists traded by the same rule
  2  of those shares, the companies that pass the user's query: TTM sales growth above the 3-year rate, TTM net profit above zero (fundamentals/growth.py)
  3  each share once, with the setup that did best on such companies, the others named beside it, and an entry, a stop and three targets

Built in the evening with the other lists (growth_swing.json); company pages are read in the background, those with a setup first.

  python -m insights.smart_money.growth_swing      builds the file from the saved panel (no download)
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

from insights.fundamentals.growth import CHARTINK
from insights.smart_money import results as R, scans as S, swing_edge as SE, swing_edge_study as W
from insights.smart_money.view import LISTS
from insights.trade_guide import guide

OWN = ('near', 'pullback', 'pocket', 'rsline', 'volume')                   # lists of the tab that get the study's trade rule
NAMES = {**{k: LISTS[k][0] for k in OWN}, **SE.NAMES}
CHOSEN = {**{k: dict(target=None, market=False) for k in OWN}, **R.SWING_EDGE['chosen']}
ORDER = R.GROWTH_SWING['order']                                            # how a share with several setups is shown: the best tested first
FILE = 'growth_swing.json'
_QUOTES = dict(at=0., data={})


def more(t):
    """The tables of the lists that swing_edge_study.signals does not give: pocket pivots, RS line highs, volume breakouts."""
    x = t['x']
    old = S.all_lists(t)
    liquid = (x['c']*x['v']).rolling(50, min_periods=40).median() >= W.SWING_LIQUID
    return {k: ((old[k] & liquid).fillna(False).astype(bool), x['h'], x['l'].rolling(10).min()) for k in ('pocket', 'rsline', 'volume')}


def build(t, pn, dhan, home, now=None):
    rows = SE.rows_for(t, pn.days, pn.symbols, dhan, NAMES, CHOSEN, more)
    out = dict(asof=str(pn.days[-1]), built=(now or datetime.now()).isoformat(timespec='seconds'), rows=[r for r in rows if r['state'] in SE.OPEN_STATES+('TARGET', 'STOP', 'TIME')])
    home.mkdir(parents=True, exist_ok=True)
    tmp = home/(FILE+f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(out), 'utf-8')
    os.replace(tmp, home/FILE)
    return out


def load(home):
    try:
        return json.loads((Path(home)/FILE).read_text('utf-8'))
    except (OSError, ValueError):
        return None


def wanted(rows):
    """The shares with an open setup, the strongest first: whose company page the list needs."""
    best = {}
    for r in rows:
        if r['state'] in SE.OPEN_STATES:
            best[r['symbol']] = max(best.get(r['symbol'], 0), r.get('rs') or 0)
    return sorted(best, key=lambda s: -best[s])


def plan(r):
    """Entry, stop and targets at 1, 2 and 3 times the risk, and what the plan asks for now."""
    entry = r.get('entry') or r['trigger']
    risk = entry-r['stop']
    state = r['state']
    did = R.GROWTH_SWING['setups'][r['setup']]
    price = r.get('price') or r.get('last') or r.get('close')
    if state == 'WAITING' and not r.get('price') and price and price >= entry:
        price = None                                                       # closed at the day's high: nothing is being crossed until a live price is
    g = guide(dict(side='BUY', entry=entry, stop=r['stop'], target=r.get('target'), state=state, net=r.get('net'), exit_rule='otherwise sell at the close of the 20th session', tested=True,
                   entry_by=f"the end of {r.get('left', 0)} more session(s)" if state == 'WAITING' else None),
              price=price, sessions_left=r.get('left') if state == 'IN TRADE' else None)
    return dict(buy=round(entry, 2), risk_pct=round(100*risk/entry, 1), **{f'target{k}': round(entry+k*risk, 2) for k in (1, 2, 3)}, guide=g, did=did)


def one_each(rows, book, lists=None):
    """symbol -> its row: the best setup first, a setup that can still be bought before one already in a trade."""
    out = {}
    rank = lambda r: (r['state'] != 'WAITING', ORDER.index(r['setup']), r['listed'])
    for r in sorted((r for r in rows if r['state'] in SE.OPEN_STATES), key=rank):
        b = book.get(r['symbol']) or {}
        if not (b.get('growing') or {}).get('passes'):
            continue
        if r['symbol'] in out:
            if r['title'] not in out[r['symbol']]['others'] and r['title'] != out[r['symbol']]['title']:
                out[r['symbol']]['others'].append(r['title'])
            continue
        out[r['symbol']] = dict(r, **plan(r), others=[], name=b.get('name'), sector=b.get('sector'), mcap=b.get('mcap'), pe=b.get('pe'), verdict=b.get('verdict'), growth=b['growing'], read=b.get('read'), url=b.get('url'),
                                lists=[LISTS[n][0] for n in (lists or {}).get(r['symbol'], []) if n in LISTS and n not in OWN and n != 'ai'])
    return sorted(out.values(), key=lambda r: (r['state'] != 'WAITING', ORDER.index(r['setup']), -(r.get('rs') or 0)))


def snapshot(home, book, table=None, broker=None, now=None, live=False, every=60, fno=(), strong=()):
    """The list for the screen. book: fundamentals.book.Book; table: the evening's technical rows (for the names of other lists);
    fno and strong: the F&O shares and the shares of the tab's Strong stocks list, to mark them."""
    base = dict(tested=R.GROWTH_SWING_TEXT, chartink=list(CHARTINK), wait=W.WAIT, hold=W.HOLD, chase_pct=round(100*W.CHASE), rows=[], done=[])
    d = load(home)
    if d is None:
        return dict(base, status='WAITING', note='The swing setups are being worked out. This takes about a minute the first time, then it is done every evening.')
    known = book.rows()
    waiting = book.ask(wanted(d['rows']))
    passing = {s for s, b in known.items() if (b.get('growing') or {}).get('passes')}
    mine = [r for r in d['rows'] if r['symbol'] in passing]
    rows, quoted = SE.live_rows(mine, home, d['asof'], broker, now, live, every, _QUOTES, CHOSEN)
    where = {r['symbol']: r.get('lists') for r in (table or {}).get('rows', [])}
    shown = one_each(rows, known, where)
    for r in shown:
        r['fno'] = ''.join(c for c in r['symbol'].upper() if c.isalnum()) in fno
        r['strong'] = r['symbol'] in strong
    done = sorted((dict(symbol=r['symbol'], title=r['title'], state=r['state'], entry=r.get('entry'), exit=r.get('exit'), net=r.get('net'), day=r.get('day')) for r in rows if r['state'] in ('TARGET', 'STOP', 'TIME')),
                  key=lambda r: (r.get('day') or '', r['symbol']), reverse=True)
    measured = sum(1 for b in known.values() if b.get('growing'))
    return dict(base, status='OK', asof=d['asof'], built=d['built'], live=quoted, rows=shown, done=done, read=len(known), measured=measured, passing=len(passing),
                waiting=waiting, reading=book.reading(), reading_note=book.note)


def main():
    from insights.config import ROOT
    from insights.smart_money import engine as E, panel as P
    home = E.folder(ROOT)
    pn = P.Panel.load(home/'panel.npz')
    out = build(S.everything(pn), pn, E.ids(ROOT), home)
    print(f"{FILE}: {len(out['rows'])} setups as of {out['asof']}")


if __name__ == '__main__':
    sys.exit(main())
