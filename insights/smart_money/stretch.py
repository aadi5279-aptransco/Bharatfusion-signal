"""Stretched 25% from the 20-day average at 09:30, for the Intraday and F&O Stocks tabs (the user's request, 21 Dec 2026).

At 09:30 one quote round covers every tradeable NSE share of the evening build's panel (20-session average traded value
at least 10 crore rupees, price at least 20 rupees). A share whose price is 25% or more ABOVE the average of its previous
20 closes is a SELL, 25% or more BELOW is a BUY: the move is expected to give some of it back during the day.

What was measured (stretch_study.py, results.STRETCH): in at the open, out at the close, 0.1% costs, both periods positive
with profit factors 1.44 and 1.25. The test had no stop and no circuit or trade-to-trade limits, so the live list follows
each share from its 09:30 price to 15:15 and says so; SELL on a share that is not in F&O may not be allowed intraday.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, time as dtime
from pathlib import Path

import numpy as np

from insights.config import IST, is_market_session
from insights.smart_money import engine
from insights.smart_money import results as R
from insights.smart_money.stretch_study import MIN_PRICE, MIN_VALUE, STRETCH, adjusted

READY = dtime(9, 30)
EXIT = dtime(15, 25)            # the test exited at the day's close; the last look is just before it
FOLLOW_EVERY = 300
COST = .1
BATCH = 500
SHOWN = 20


def candidates(home, root):
    """Tradeable shares with their 20-day average, from the panel's last 20 sessions (the evening build)."""
    with np.load(Path(home)/'panel.npz', allow_pickle=False) as z:
        symbols, days = z['symbols'].astype(str), z['days'].astype(str)
        o, c_raw, v = z['open'][-21:].astype(float), z['close'][-21:].astype(float), z['volume'][-20:].astype(float)
    c = adjusted(o, c_raw)[-20:]                      # splits and bonuses taken out (CHOICEIN halved on 18 Dec 2026)
    ma = np.nanmean(c, axis=0)
    value = np.nanmean(c_raw[-20:]*v, axis=0)/1e7
    ids = engine.ids(root)
    rows = []
    for j in np.nonzero((value >= MIN_VALUE) & (c[-1] >= MIN_PRICE) & (ma > 0))[0]:
        s = str(symbols[j])
        if s in ids:
            rows.append(dict(symbol=s, id=ids[s], ma20=round(float(ma[j]), 2), close=round(float(c[-1, j]), 2), value20=round(float(value[j]), 1)))
    return dict(asof=str(days[-1]), rows=rows)


def pick(rows, quotes):
    """The stretched shares among the quoted ones: SELL 25% or more above the 20-day average, BUY 25% or more below."""
    out = []
    for r in rows:
        q = quotes.get(str(r['id']))
        if not q or not q.get('last_price'):
            continue
        price = float(q['last_price'])
        dev = price/r['ma20']-1
        if abs(dev) >= STRETCH:
            out.append(dict(symbol=r['symbol'], id=r['id'], side='SELL' if dev > 0 else 'BUY', entry=round(price, 2), ma20=r['ma20'],
                            stretch=round(100*dev, 1), value20=r['value20'], change=q.get('change_pct'), last=round(price, 2), net=-COST))
    return sorted(out, key=lambda x: -abs(x['stretch']))


def net(side, entry, price):
    return round(100*((price/entry-1) if side == 'BUY' else (1-price/entry))-COST, 2)


class Stretch:
    def __init__(self, sm):
        self.sm = sm
        self._lock = threading.Lock()
        self._state = None
        self._last_follow = 0.
        self._tried = 0.

    @property
    def path(self):
        return Path(self.sm.home)/'stretch_0930.json'

    def _load(self):
        if self._state is None:
            try:
                self._state = json.loads(self.path.read_text('utf-8'))
            except (OSError, ValueError):
                self._state = {}
        return self._state

    def _save(self, state):
        with self._lock:
            self._state = state
        try:
            tmp = self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps(state), 'utf-8')
            tmp.replace(self.path)
        except OSError:
            pass

    def _quotes(self, rows, now):
        items = [dict(segment='NSE_EQ', id=r['id'], kind='stock', instrument='EQUITY', symbol=r['symbol']) for r in rows]
        got = {}
        for k in range(0, len(items), BATCH):
            try:
                got.update(self.sm.broker.market_quotes(items[k:k+BATCH], now) or {})
            except Exception:
                continue
        return got

    def tick(self, now):
        if not is_market_session(now, self.sm.holidays()) or now.time() < READY:
            return
        if not callable(getattr(self.sm.broker, 'market_quotes', None)):
            return
        state = self._load()
        if state.get('day') != str(now.date()):
            if time.monotonic()-self._tried < 120:
                return
            self._tried = time.monotonic()
            self.build(now)
        elif state.get('rows') and not state.get('closed') and time.monotonic()-self._last_follow >= FOLLOW_EVERY:
            self.follow(now)

    def build(self, now):
        try:
            u = candidates(self.sm.home, self.sm.root)
        except (OSError, KeyError, ValueError):
            return
        if not u['rows']:
            return
        quotes = self._quotes(u['rows'], now)
        if not quotes:
            return
        rows = pick(u['rows'], quotes)
        self._save(dict(day=str(now.date()), built=now.isoformat(timespec='seconds'), late=now.time() >= dtime(9, 40),
                        checked=len(quotes), universe=len(u['rows']), asof=u['asof'], rows=rows[:SHOWN], more=max(0, len(rows)-SHOWN)))
        self._last_follow = time.monotonic()

    def follow(self, now):
        state = dict(self._load())
        self._last_follow = time.monotonic()
        quotes = self._quotes(state.get('rows', []), now)
        for x in state.get('rows', []):
            q = quotes.get(str(x['id']))
            if q and q.get('last_price'):
                x['last'] = round(float(q['last_price']), 2)
                x['net'] = net(x['side'], x['entry'], x['last'])
        state['followed'] = now.isoformat(timespec='seconds')
        if now.time() >= EXIT:
            state['closed'] = True
        self._save(state)

    def snapshot(self, now=None):
        now = now or datetime.now(IST)
        with self._lock:
            state = json.loads(json.dumps(self._load()))
        out = dict(state, tested=R.STRETCH_TEXT, measured=R.STRETCH, stretch=round(100*STRETCH))
        if state.get('day') != str(now.date()):
            out['note'] = ('Today\'s list is built at 09:30.' if now.time() < READY else 'Not built yet today.') + \
                          (f" Showing the list of {state['day']}." if state.get('day') else '')
        return out
