"""Big movers: the F&O shares most likely to make a strong move today, with CE or PE, the option's price and the traps (the user,
30 December 2026). It leads the F&O Stocks tab.

    which share      usual day's range x square root of its volume against usual (fno_movers_study.py): the eight highest a day went
                     on to move 1.55 times as much as the average F&O share to Nov 2025 and 1.41 times in the year after
    CE or PE         five readings, one point each: futures build-up (long or short build-up, short covering, long unwinding), side of
                     VWAP, the move against the market, the institutional footprint and the daily trend. In the same test the
                     direction was right about half of the time, so this is a lean, not a forecast
    the option       the expiry engine's full read of the best six (chain, structure, sweeps, divergence, Greeks) and its seven checks
                     (expiry/entry_check.py), with the footprint in the place of the FII and PRO report; prices and the small stop
                     from expiry/stops.py
Inputs are the ones the app already reads: the quote round of the 300 most traded shares and the F&O futures quote read. Only the
option chains of the best six are asked for, in the engine's own fifteen-minute turn. No order is placed.
"""
from __future__ import annotations

import json
import math
import os
import threading
from datetime import datetime, time as dtime
from pathlib import Path

from insights.config import IST
from insights.smart_money.stretch import circuit

SHOWN, DEEP = 8, 6
LEFT = ((580, .98), (585, .93), (600, .88), (630, .80), (675, .70))     # minute of the day -> share of the usual range still made (study)
TESTED = dict(moves=(1.55, 1.41), touched=(28, 25), right=(46, 49),
              text='Tested on 120 F&O shares, Dec 2023 to Dec 2026. The eight shares ranked this way at 09:45 went on to move 1.55 times as much as the average '
                   'F&O share up to Nov 2025 and 1.41 times in the year after (read once): about 3% between their high and low. One in four moved 2% or more '
                   'the way they were already going. The direction was right only 46% and 49% of the time, so big moves are found, but CE or PE is a lean, '
                   'not a forecast.')
FRESH = 25*60                             # seconds an option read is shown


def _f(x):
    return isinstance(x, (int, float)) and x == x and abs(x) != float('inf')


def _norm(s):
    return ''.join(ch for ch in str(s).upper() if ch.isalnum())


def left_factor(minute):
    """Share of its usual day's range such a share still made from this minute on, or None outside the tested times."""
    if minute < LEFT[0][0]-5 or minute > LEFT[-1][0]+15:
        return None
    if minute <= LEFT[0][0]:
        return LEFT[0][1]
    for (a, x), (b, y) in zip(LEFT, LEFT[1:]):
        if minute <= b:
            return x+(y-x)*(minute-a)/(b-a)
    return LEFT[-1][1]


def lean(row, future, tech, market):
    """(+1 call, -1 put or 0, [reasons for], [reasons against]) from the five readings."""
    marks = []
    if future and future.get('bias'):
        marks.append((1 if future['bias'] > 0 else -1, f"{future['label']}: futures {future['price_pct']:+.1f}%, open interest {future['oi_pct']:+.1f}%"))
    if _f(row.get('quote_vwap')) and _f(row.get('price')) and row['price'] != row['quote_vwap']:
        up = row['price'] > row['quote_vwap']
        marks.append((1 if up else -1, f"price {'above' if up else 'below'} its VWAP"))
    if _f(row.get('change')) and abs(row['change']-market) >= .3:
        marks.append((1 if row['change'] > market else -1, f"{row['change']-market:+.1f}% against the average share"))
    if row.get('lean') in ('UP', 'DOWN'):
        marks.append((1 if row['lean'] == 'UP' else -1, f"institutional footprint {'buying' if row['lean'] == 'UP' else 'selling'} ({', '.join(row.get('why') or []) or row.get('kind') or 'steady volume'})"))
    stage = (tech or {}).get('stage')
    if stage in (2, 4):
        marks.append((1 if stage == 2 else -1, f"daily {'up' if stage == 2 else 'down'}-trend"))
    total = sum(m for m, _ in marks)
    side = 1 if total >= 2 else -1 if total <= -2 else 0
    return side, [t for m, t in marks if m == side], [t for m, t in marks if side and m == -side], total


def _limit(r):
    """A warning when the share is at or within 1% of a circuit limit: the move is over or stuck, and its options jump."""
    state, text = circuit('BUY', r.get('price'), r.get('upper'), r.get('lower'), True)
    return text if state == 'DO NOT TRADE' else None


def rank(rows, tech, fno, futures, prints, now):
    """The F&O shares of the quote round, the likeliest big mover first."""
    rows = [r for r in rows if _norm(r['symbol']) in fno and _f(r.get('rvol')) and _f(r.get('change'))]
    if len(rows) < 30:
        return []
    moves = sorted(r['change'] for r in rows)
    market = moves[len(moves)//2]
    left = left_factor(now.hour*60+now.minute)
    out = []
    for r in rows:
        t = tech.get(r['symbol'])
        if not t or not _f(t.get('range20')) or t['range20'] <= 0:
            continue
        p = prints.get(r['symbol']) or {}
        f = futures.get(_norm(r['symbol']))
        side, why, against, points = lean(dict(r, lean=p.get('lean'), why=p.get('why'), kind=p.get('kind')), f, t, market)
        out.append(dict(symbol=r['symbol'], score=round(t['range20']*math.sqrt(min(25., max(.2, r['rvol']))), 2), price=r['price'], change=r['change'], vs_market=round(r['change']-market, 2),
                        rvol=r['rvol'], vwap=r.get('quote_vwap'), usual=t['range20'], left=round(left*t['range20'], 1) if left else None,
                        future=f, footprint=dict(lean=p.get('lean') or '', kind=p.get('kind'), why=p.get('why') or []) if p else None,
                        side='CE' if side > 0 else 'PE' if side < 0 else None, points=points, why=why, against=against, limit=_limit(r)))
    return sorted(out, key=lambda x: (-x['score'], x['symbol']))


def institutions(p):
    """The footprint as the third of the seven checks: dict(score, text) for expiry/entry_check.participants."""
    if not p:
        return dict(score=0, text='no huge-volume footprint: under twice its usual volume, or not among the busiest shares')
    word = {'UP': 'buying', 'DOWN': 'selling'}.get(p.get('lean'))
    more = ', '.join(p.get('why') or [])
    volume = f"{p['rvol']:.1f} times usual volume" if _f(p.get('rvol')) else 'heavy volume'
    return dict(score=2 if word == 'buying' else -2 if word else 0, text=f"{p.get('kind') or 'Heavy volume'}, {volume}: " + (f'looks like {word}' + (f' ({more})' if more else '') if word else 'no clear side'))


class Movers:
    def __init__(self, service, clock=None):
        self.service = service
        self.clock = clock or (lambda: datetime.now(IST))
        self._lock = threading.Lock()

    def _inputs(self):
        s = self.service
        fp = getattr(s.smart_money, 'footprints', None)
        got = fp.everything() if fp else None
        prints = {x['symbol']: x for x in (fp.snapshot().get('rows') or [])} if fp else {}
        return got, prints

    def ranked(self, now=None):
        now = now or self.clock()
        got, prints = self._inputs()
        if not got or got.get('day') != str(now.date()):
            return []
        tech = {r['symbol']: r for r in self.service.strong.table()['rows']}
        return rank(got['rows'], tech, self.service.fno_symbols() or set(), self.service.expiry.futures_rows, prints, now)

    def wanted(self):
        """The shares whose option chains the engine should read next."""
        return [x['symbol'] for x in self.ranked()[:DEEP]]

    def footprint(self, symbol):
        _, prints = self._inputs()
        return institutions(next((x for s, x in prints.items() if _norm(s) == _norm(symbol)), None))

    # ---- what the listed shares did afterwards
    @property
    def path(self):
        return Path(self.service.root)/'smart_money'/'fno_movers_day.json'

    def _read(self):
        try:
            return json.loads(self.path.read_text('utf-8'))
        except (OSError, ValueError):
            return {}

    def tick(self, now=None):
        """Called after each quote round: writes down the list at 09:45 and 11:15 and follows how far each share moved."""
        now = now or self.clock()
        got, _ = self._inputs()
        if not got or got.get('day') != str(now.date()) or now.time() >= dtime(15, 31):
            return
        with self._lock:
            state = self._read()
            if state.get('day') != str(now.date()):
                state = dict(day=str(now.date()), taken=[], picks=[])
            price = {r['symbol']: r['price'] for r in got['rows']}
            for x in state['picks']:
                p = price.get(x['symbol'])
                if _f(p):
                    x.update(last=p, high=max(x['high'], p), low=min(x['low'], p))
            for at, until in ((dtime(9, 45), dtime(10, 15)), (dtime(11, 15), dtime(11, 45))):
                key = at.strftime('%H:%M')
                if at <= now.time() < until and key not in state['taken']:
                    rows = self.ranked(now)[:SHOWN]
                    if not rows:
                        continue
                    state['taken'].append(key)
                    have = {x['symbol'] for x in state['picks']}
                    state['picks'] += [dict(symbol=x['symbol'], at=now.isoformat(timespec='minutes'), side=x['side'], entry=x['price'], last=x['price'], high=x['price'], low=x['price'])
                                       for x in rows if x['symbol'] not in have]
            try:
                tmp = self.path.with_suffix('.tmp')
                tmp.write_text(json.dumps(state), 'utf-8')
                os.replace(tmp, self.path)
            except OSError:
                pass

    def board(self, now=None):
        now = now or self.clock()
        rows = self.ranked(now)[:SHOWN]
        eng = self.service.expiry
        latest = {_norm(k): v for k, v in list(eng.latest.items())}
        for i, x in enumerate(rows):
            r = latest.get(_norm(x['symbol']))
            age = (now-datetime.fromisoformat(r['built'])).total_seconds() if r else None
            if r and age < FRESH:
                ch = r.get('chain') or {}
                w = ch.get('walls') or {}
                x['option'] = dict(built=r['built'], expiry=r['expiry'], lot=r.get('lot'), check=r.get('entry_check'), pcr=(ch.get('pcr') or {}).get('oi'), resistance=(w.get('resistance') or {}).get('strike'),
                                   support=(w.get('support') or {}).get('strike'), six=eng.short(r), unusual=(ch.get('unusual') or [])[:3], divergences=[d for d in r.get('divergences') or [] if d.get('bias')][:4])
            else:
                x['option'] = None
                x['option_note'] = 'Its option chain is read in the next round (every 15 minutes).' if i < DEEP else f'Option prices are read for the best {DEEP} only.'
        state = self._read()
        picks = [dict(x, moved=round(100*(x['high']-x['low'])/x['entry'], 2), result=round(100*(x['last']/x['entry']-1), 2)) for x in state.get('picks', [])]
        got, _ = self._inputs()
        return dict(status='LIVE' if rows else 'WAITING', checked=(got or {}).get('checked'), rows=rows, tested=TESTED, day=state.get('day'), today=str(now.date()), picks=picks,
                    futures=eng.stocks.get('status'), futures_at=eng.stocks.get('updated_at'))
