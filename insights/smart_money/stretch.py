"""Stretched 25% from the 20-day average at 09:30, for the Intraday and F&O Stocks tabs (the user's request, 21 Dec 2026).

At 09:30 one quote round covers every tradeable NSE share of the evening build's panel (20-session average traded value
at least 10 crore rupees, price at least 20 rupees). A share whose price is 25% or more ABOVE the average of its previous
20 closes is a SELL, 25% or more BELOW is a BUY: the move is expected to give some of it back during the day.

What was measured (stretch_study.py, results.STRETCH): in at the open, out at the close, 0.1% costs, both periods positive
with profit factors 1.44 and 1.26. The test had no stop and no circuit or trade-to-trade limits, so the live list follows
each share from its 09:30 price to 15:15 and says so; SELL on a share that is not in F&O may not be allowed intraday.

Circuits (the user, 28 Dec 2026: 'Yes, mark them'): a share within 1% of either circuit limit at 09:30 is marked DO NOT TRADE.
At the limit against the trade it may not be possible to get out; at the other one there is nobody to trade with. EMUDHRA on
22 Dec sat on its 5% upper circuit at 09:30. Shares 1-7% from the limit against them get a warning.

The same rule held for a week (the user, 28 Dec 2026) is kept as a record for the Swing Trades tab: stretch_swing_study.py,
stop 8%, profit at the 20-day average, out at the fifth session's close. It lost on the later year, so it is watch-only.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, time as dtime
from pathlib import Path

import numpy as np

from insights.config import IST, is_market_session
from insights.smart_money import actions, engine
from insights.smart_money import results as R
from insights.smart_money.splits import number, split_ratio, split_today
from insights.smart_money.stretch_study import MIN_PRICE, MIN_VALUE, STRETCH, adjusted

READY = dtime(9, 30)
EXIT = dtime(15, 25)            # the test exited at the day's close; the last look is just before it
FOLLOW_EVERY = 300
COST = .1
BATCH = 500
SHOWN = 20
NEAR = 1.                       # % from a circuit limit: DO NOT TRADE
CLOSE = 7.                      # % from the limit against the trade: warned
AT = .05
SWING_COST = .5
SWING_KEEP = 200                # closed week-long trades kept on disk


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


def circuit(side, price, upper, lower, fno=False):
    """(state, text) of a share against its circuit limits: DO NOT TRADE, CLOSE, OK or UNKNOWN."""
    price, upper, lower = number(price), number(upper), number(lower)
    if not price or not upper or not lower or upper <= lower:
        return 'UNKNOWN', 'Its circuit limits could not be read: check them with your broker first.'
    up, down = 100*(upper/price-1), 100*(1-lower/price)
    flex = ' NSE widens this band for F&O shares after a pause, so wait for that.' if fno else ''
    if min(up, down) <= NEAR:
        name, room = ('upper', up) if up <= down else ('lower', down)
        where = f'At its {name} circuit' if room <= AT else f'{room:.1f}% from its {name} circuit'
        why = {('SELL', 'upper'): 'you may not be able to buy it back', ('SELL', 'lower'): 'there may be no buyers to sell to',
               ('BUY', 'upper'): 'there may be no sellers to buy from', ('BUY', 'lower'): 'you may not be able to sell it again'}[side, name]
        return 'DO NOT TRADE', f'{where}: {why}.{flex}'
    against, name = (up, 'upper') if side == 'SELL' else (down, 'lower')
    if against < CLOSE and not fno:
        return 'CLOSE', f'{against:.1f}% from its {name} circuit: about 1 in 3 such shares closed locked there in the test.'
    return 'OK', f'{against:.1f}% from its {name} circuit.'


def annotate(rows, is_fno):
    """Adds fno and the circuit state at 09:30 and now. A DO NOT TRADE share stays on the list but has no result."""
    for x in rows:
        x['fno'] = bool(is_fno(x['symbol']))
        x['circuit'], x['circuit_text'] = circuit(x['side'], x.get('entry'), x.get('upper'), x.get('lower'), x['fno'])
        x['locked_now'] = False
        limit = number(x.get('upper' if x['side'] == 'SELL' else 'lower'))
        last = number(x.get('last'))
        if limit and last:
            x['locked_now'] = last >= limit*(1-AT/100) if x['side'] == 'SELL' else last <= limit*(1+AT/100)
        if x['circuit'] == 'DO NOT TRADE':
            x['net'] = None
    return sorted(rows, key=lambda x: (x['circuit'] == 'DO NOT TRADE', -abs(x['stretch'])))


def pick(rows, quotes):
    """The stretched shares among the quoted ones: SELL 25% or more above the 20-day average, BUY 25% or more below."""
    out = []
    for r in rows:
        q = quotes.get(str(r['id']))
        if not q or not q.get('last_price'):
            continue
        price = float(q['last_price'])
        ma = round(r['ma20']*split_today(r['close'], q, r.get('notice')), 2)
        dev = price/ma-1
        if abs(dev) >= STRETCH:
            out.append(dict(symbol=r['symbol'], id=r['id'], side='SELL' if dev > 0 else 'BUY', entry=round(price, 2), ma20=ma,
                            upper=number(q.get('upper_circuit_limit')), lower=number(q.get('lower_circuit_limit')), stretch=round(100*dev, 1), value20=r['value20'], change=q.get('change_pct'), last=round(price, 2), net=-COST))
    return sorted(out, key=lambda x: -abs(x['stretch']))


def net(side, entry, price):
    return round(100*((price/entry-1) if side == 'BUY' else (1-price/entry))-COST, 2)


# ---------------------------------------------------------------------- held for a week (Swing Trades)
def swing_trade(x, day):
    """A week-long record of one 09:30 row: stop 8%, profit at that day's 20-day average, out at the fifth session's close."""
    sign, stop = (1 if x['side'] == 'BUY' else -1), R.STRETCH_SWING['stop']
    return dict(symbol=x['symbol'], id=x['id'], side=x['side'], day=day, entry=x['entry'], stop=round(x['entry']*(1-sign*stop/100), 2), target=x['ma20'],
                stretch=x['stretch'], state='OPEN', last=x['entry'], last_day=day, seen=1, net=-SWING_COST)


def swing_net(t, price):
    return round(100*(1 if t['side'] == 'BUY' else -1)*(price/t['entry']-1)-SWING_COST, 2)


def swing_step(t, day, o, h, l, last, final):
    """One session of an open trade. On the entry day only the last price counts: the day's high and low may be from before
    09:30. The stop counts before the target, a gap through a level fills at the open. `final`: the session is over."""
    if t['state'] != 'OPEN' or last is None:
        return
    buy = t['side'] == 'BUY'
    if day == t['day'] or None in (o, h, l):
        o = h = l = last
    if day != t['last_day']:
        t['seen'], t['last_day'] = t['seen']+1, day
    out = None
    if (l <= t['stop']) if buy else (h >= t['stop']):
        out, state = (min(o, t['stop']) if buy else max(o, t['stop'])), 'STOP'
    elif (h >= t['target']) if buy else (l <= t['target']):
        out, state = (max(o, t['target']) if buy else min(o, t['target'])), 'TARGET'
    elif final and t['seen'] >= R.STRETCH_SWING['sessions']:
        out, state = last, 'WEEK OVER'
    t['last'] = round(last if out is None else out, 2)
    t['net'] = swing_net(t, t['last'])
    if out is not None:
        t.update(state=state, exit=t['last'], exit_day=day)


def settle(trades, home):
    """Replays open trades from their entry day on the evening panel, so days when the app was closed are not lost."""
    left = [t for t in trades if t['state'] == 'OPEN']
    if not left:
        return False
    with np.load(Path(home)/'panel.npz', allow_pickle=False) as z:
        days, symbols = z['days'][-40:].astype(str), z['symbols'].astype(str)
        p = {k: z[k][-40:].astype(float) for k in ('open', 'high', 'low', 'close')}
    c = adjusted(p['open'], p['close'])
    where, changed = {s: j for j, s in enumerate(symbols)}, False
    for t in left:
        j = where.get(t['symbol'])
        k0 = np.nonzero(days == t['day'])[0]
        if j is None or not len(k0):
            continue
        # The table's prices are on its newest scale, the entry on that of its own day: `ref` is that day's close as it was when
        # the trade was first settled. Without it (the app was closed that evening) the announced ratio counts, and then the
        # entry price itself, which after a split lies far outside its own day's range.
        k, f = k0[0], c[k0[0], j]/p['close'][k0[0], j]
        notice = actions.today(home, t['day'], days[-1]).get(t['symbol'])
        if t.get('ref'):
            base = c[k, j]/t['ref']
        elif notice:
            base = notice
        else:
            inside = .99*p['low'][k, j]*f <= t['entry'] <= 1.01*p['high'][k, j]*f
            base = 1. if inside else split_ratio(c[k, j]/t['entry'])
        if np.isfinite(base) and base > 0:
            t['ref'] = float(c[k, j]/base)
        if str(days[-1]) < t['last_day']:
            continue                                            # the panel is behind the live record
        for k in range(k0[0], len(days)):
            if not np.isfinite(p['close'][k, j]):
                continue
            t['last_day'], t['seen'] = str(days[k]), int(k-k0[0])+1     # sessions, not days the app was open
            f = c[k, j]/p['close'][k, j]/base if np.isfinite(base) and base > 0 else 1.
            swing_step(t, str(days[k]), *(float(p[n][k, j]*f) for n in ('open', 'high', 'low', 'close')), final=True)
            changed = True
            if t['state'] != 'OPEN':
                break
    return changed


class Stretch:
    def __init__(self, sm):
        self.sm = sm
        self._lock = threading.Lock()
        self._state = None
        self._last_follow = 0.
        self._tried = 0.
        self._swing = None
        self._settled = None            # the panel (mtime) the week-long trades were last settled from
        self._preview = (None, [])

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

    @property
    def swing_path(self):
        return Path(self.sm.home)/'stretch_swing.json'

    def _swing_load(self):
        if self._swing is None:
            try:
                self._swing = json.loads(self.swing_path.read_text('utf-8'))
            except (OSError, ValueError):
                self._swing = []
        return json.loads(json.dumps(self._swing))

    def _swing_save(self, trades):
        done = [t for t in trades if t['state'] != 'OPEN'][-SWING_KEEP:]
        trades = done+[t for t in trades if t['state'] == 'OPEN']
        with self._lock:
            self._swing = trades
        try:
            tmp = self.swing_path.with_suffix('.tmp')
            tmp.write_text(json.dumps(trades), 'utf-8')
            tmp.replace(self.swing_path)
        except OSError:
            pass

    def _mtime(self):
        try:
            return (Path(self.sm.home)/'panel.npz').stat().st_mtime
        except OSError:
            return None

    def _settle(self):
        m = self._mtime()
        if m is None or m == self._settled:
            return
        self._settled = m
        trades = self._swing_load()
        try:
            if settle(trades, self.sm.home):
                self._swing_save(trades)
        except (OSError, KeyError, ValueError):
            pass

    def _swing_open(self, rows, day):
        trades = self._swing_load()
        busy = {t['symbol'] for t in trades if t['state'] == 'OPEN' or t.get('exit_day') == day}
        new = [swing_trade(x, day) for x in rows if x['symbol'] not in busy and circuit(x['side'], x['entry'], x['upper'], x['lower'])[0] != 'DO NOT TRADE']
        if new:
            self._swing_save(trades+new)

    def _swing_follow(self, now):
        trades = self._swing_load()
        left = [t for t in trades if t['state'] == 'OPEN']
        if not left:
            return
        quotes, final = self._quotes(left, now), now.time() >= EXIT
        for t in left:
            q = quotes.get(str(t['id'])) or {}
            if not number(q.get('last_price')):
                continue
            if str(now.date()) != t['last_day']:
                t['scale'] = split_today(t['last'], q, actions.today(self.sm.home, t['last_day'], now.date()).get(t['symbol']))          # a split since the entry: today's prices are put on the entry's scale
            put = lambda v: number(v)/t.get('scale', 1.) if number(v) else None
            swing_step(t, str(now.date()), *(put(q.get(k)) for k in ('day_open', 'day_high', 'day_low', 'last_price')), final)
        self._swing_save(trades)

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
        self._settle()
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
        elif not state.get('closed') and time.monotonic()-self._last_follow >= FOLLOW_EVERY:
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
        notices = actions.today(self.sm.home, u['asof'], now.date())
        rows = pick([dict(r, notice=notices.get(r['symbol'])) for r in u['rows']], quotes)
        self._save(dict(day=str(now.date()), built=now.isoformat(timespec='seconds'), late=now.time() >= dtime(9, 40),
                        checked=len(quotes), universe=len(u['rows']), asof=u['asof'], rows=rows[:SHOWN], more=max(0, len(rows)-SHOWN)))
        self._swing_open(rows, str(now.date()))
        self._last_follow = time.monotonic()

    def follow(self, now):
        state = dict(self._load())
        self._last_follow = time.monotonic()
        self._swing_follow(now)
        quotes = self._quotes(state.get('rows', []), now) if state.get('rows') else {}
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

    def preview(self):
        """Shares already 25% away at the last close: the likely names for the next 09:30 list."""
        m = self._mtime()
        if m is None:
            return dict(asof=None, rows=[])
        if self._preview[0] != m:
            try:
                u = candidates(self.sm.home, self.sm.root)
            except (OSError, KeyError, ValueError):
                return dict(asof=None, rows=[])
            rows = [dict(symbol=r['symbol'], side='SELL' if r['close'] > r['ma20'] else 'BUY', close=r['close'], ma20=r['ma20'],
                         stretch=round(100*(r['close']/r['ma20']-1), 1)) for r in u['rows'] if abs(r['close']/r['ma20']-1) >= STRETCH]
            self._preview = (m, dict(asof=u['asof'], rows=sorted(rows, key=lambda x: -abs(x['stretch']))))
        return json.loads(json.dumps(self._preview[1]))

    def swing(self, is_fno):
        """The week-long record for the Swing Trades tab. SELLs in shares outside F&O are counted, never listed as trades."""
        trades, prev = self._swing_load(), self.preview()
        for t in trades+prev['rows']:
            t['fno'] = bool(is_fno(t['symbol']))
        ok = [t for t in trades if t['side'] == 'BUY' or t['fno']]
        done = [t for t in ok if t['state'] != 'OPEN']
        won = sum(t['net'] > 0 for t in done)
        return dict(open=sorted((t for t in ok if t['state'] == 'OPEN'), key=lambda t: t['day'], reverse=True), closed=done[::-1][:SHOWN],
                    not_allowed=sum(t['state'] == 'OPEN' for t in trades)-sum(t['state'] == 'OPEN' for t in ok), preview_asof=prev['asof'],
                    preview=[r for r in prev['rows'] if r['side'] == 'BUY' or r['fno']], preview_not_allowed=sum(r['side'] == 'SELL' and not r['fno'] for r in prev['rows']),
                    live=dict(n=len(done), won=won, mean=round(sum(t['net'] for t in done)/len(done), 2) if done else None),
                    sessions=R.STRETCH_SWING['sessions'], stop=R.STRETCH_SWING['stop'], measured=R.STRETCH_SWING, tested=R.STRETCH_SWING_TEXT)
