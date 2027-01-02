"""The 09:08 pre-open list: which shares have the biggest buy or sell side waiting (the user's request, 22 Dec 2026).

From 09:00 to 09:08 NSE collects orders and fixes each share's opening price (the equilibrium price, IEP) at the price
that matches the most. Its pre-open page then shows, per share, the IEP, the matched quantity, the total pending buy and
sell quantity, and the five price levels around the IEP with the quantity still waiting at each (buyers below, sellers
above). Totals include orders far from the price (ADANIENSOL on 22 Dec 2026: 13.9 million shares bid in total, most of
it well below, while it opened 4.15% down), so the lists rank the NEAR-PRICE imbalance: the buy and sell quantity on those
five levels, and show the totals beside it. After 09:15 Dhan's order book (pending buy and sell quantity) is added for
the listed shares and each one is followed to 15:15.

Not back-tested: NSE publishes only today's pre-open. Each day's list is saved under preopen/ so it can be tested after
costs once enough sessions exist; until then it is a watch list, never a BUY or SELL. Read-only; nothing is ordered.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, time as dtime
from pathlib import Path

import numpy as np

from insights.config import IST, is_market_session

URL = 'https://www.nseindia.com/api/market-data-pre-open?key={key}'
READY = dtime(9, 8, 30)
MIN_VALUE = 10.          # crore rupees a day: an intraday share must be liquid enough to trade
SHOWN = 10
FOLLOW_EVERY = 300
NEAR_SHARE = .6          # a side counts when it holds 60% or more of the near-price quantity


def parse(body, value20=None):
    """Rows of one NSE pre-open answer: IEP, change, matched, totals and the near-price buy and sell quantity."""
    out = []
    for r in (body or {}).get('data') or []:
        m, p = r.get('metadata') or {}, (r.get('detail') or {}).get('preOpenMarket') or {}
        try:
            iep = float(p.get('IEP') or m.get('iep') or 0)
            prev = float(p.get('prevClose') or m.get('previousClose') or 0)
        except (TypeError, ValueError):
            continue
        if iep <= 0 or prev <= 0:
            continue
        levels = p.get('preopen') or []
        near_buy = float(sum(float(x.get('buyQty') or 0) for x in levels))
        near_sell = float(sum(float(x.get('sellQty') or 0) for x in levels))
        sym = str(m.get('symbol') or '')
        out.append(dict(symbol=sym, series=m.get('series'), iep=iep, prev=prev, change=round(100 * (iep / prev - 1), 2),
                        matched=float(p.get('finalQuantity') or 0), total_buy=float(p.get('totalBuyQuantity') or 0),
                        total_sell=float(p.get('totalSellQuantity') or 0), near_buy=near_buy, near_sell=near_sell,
                        near_net_cr=round((near_buy - near_sell) * iep / 1e7, 2),
                        value20=None if value20 is None or value20.get(sym) is None else round(float(value20[sym]), 1),
                        at=p.get('lastUpdateTime')))
    return out


def side(row):
    """BUY when the near-price buy quantity holds NEAR_SHARE or more of it, SELL for the sell side, '' otherwise."""
    tot = row['near_buy'] + row['near_sell']
    if tot <= 0:
        return ''
    share = row['near_buy'] / tot
    return 'BUY' if share >= NEAR_SHARE else 'SELL' if share <= 1 - NEAR_SHARE else ''


def rank(rows, fno=None, value20_floor=MIN_VALUE):
    """The strongest buy-side and sell-side shares by near-price imbalance value, for F&O shares and liquid intraday shares."""
    fno = fno or set()
    for r in rows:
        r['side'] = side(r)
    liquid = [r for r in rows if r.get('series') == 'EQ' and (r.get('value20') or 0) >= value20_floor]
    fo = [r for r in rows if r['symbol'] in fno]
    pick = lambda rs, s: sorted([r for r in rs if r['side'] == s], key=lambda r: -abs(r['near_net_cr']))[:SHOWN]
    return dict(fo_buy=pick(fo, 'BUY'), fo_sell=pick(fo, 'SELL'), intraday_buy=pick(liquid, 'BUY'), intraday_sell=pick(liquid, 'SELL'),
                counted=dict(all=len(rows), fo=len(fo), liquid=len(liquid)))


def value20s(home):
    """20-session average traded value (crore rupees) per NSE symbol, from the evening build's panel."""
    try:
        with np.load(Path(home) / 'panel.npz', allow_pickle=False) as z:
            syms = z['symbols'].astype(str)
            c, v = z['close'][-20:].astype(float), z['volume'][-20:].astype(float)
        vals = np.nanmean(c * v, axis=0) / 1e7
        return {s: float(x) for s, x in zip(syms, vals) if np.isfinite(x)}
    except (OSError, KeyError, ValueError):
        return {}


class PreOpen:
    """A job of the smart money engine's loop (insights/smart_money/live.py), like the 09:30 lists: `sm` has the broker,
    root, home and holidays."""
    def __init__(self, sm, fetch=None):
        self.sm = sm
        self.fetch = fetch
        self._lock = threading.Lock()
        self._state = None
        self._tried = 0.
        self._last_follow = 0.

    @property
    def folder(self):
        return Path(self.sm.root) / 'preopen'

    def _path(self, day):
        return self.folder / f'{day}.json'

    def _load(self, day):
        try:
            return json.loads(self._path(day).read_text('utf-8'))
        except (OSError, ValueError):
            return None

    def _save(self, state):
        with self._lock:
            self._state = state
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            tmp = self._path(state['day']).with_suffix('.tmp')
            tmp.write_text(json.dumps(state), 'utf-8')
            tmp.replace(self._path(state['day']))
        except OSError:
            pass

    def _get(self, key):
        if self.fetch:
            return self.fetch(URL.format(key=key))
        from insights.ai_dashboard import market as M
        return M.get_json(URL.format(key=key), 15)

    def tick(self, now):
        trading_day = is_market_session(datetime.combine(now.date(), dtime(10, 0), tzinfo=now.tzinfo), self.sm.holidays())
        if now.time() < READY or not trading_day:
            return
        day = str(now.date())
        state = self._state if self._state and self._state.get('day') == day else self._load(day)
        if not state:
            if time.monotonic() - self._tried < 60:
                return
            self._tried = time.monotonic()
            self.build(now)
        elif now.time() >= dtime(9, 15) and now.time() <= dtime(15, 20) and time.monotonic() - self._last_follow >= FOLLOW_EVERY:
            self.follow(now)

    def build(self, now):
        try:
            body_all, body_fo = self._get('ALL'), self._get('FO')
        except Exception as exc:
            with self._lock:
                self._state = dict(day=str(now.date()), status='UNAVAILABLE', note=f'NSE pre-open page could not be read ({type(exc).__name__}); tried again in a minute.')
            return None
        v20 = value20s(self.sm.home)
        rows = parse(body_all, v20)
        fno = {str(r.get('metadata', {}).get('symbol')) for r in (body_fo or {}).get('data') or []}
        if not rows:
            return None
        ranked = rank(rows, fno)
        listed = {r['symbol'] for k in ('fo_buy', 'fo_sell', 'intraday_buy', 'intraday_sell') for r in ranked[k]}
        state = dict(day=str(now.date()), status='READY', built=now.isoformat(timespec='seconds'), nse_time=rows[0].get('at'),
                     late=now.time() >= dtime(9, 30), **ranked, fno=sorted(fno),
                     raw=[{k: r[k] for k in ('symbol', 'series', 'iep', 'prev', 'matched', 'total_buy', 'total_sell', 'near_buy', 'near_sell')}
                          for r in rows])
        for k in ('fo_buy', 'fo_sell', 'intraday_buy', 'intraday_sell'):
            for r in state[k]:
                r['fno'] = r['symbol'] in fno
        state['listed'] = sorted(listed)
        self._save(state)
        if now.time() >= dtime(9, 15):
            self.follow(now)
        return state

    def follow(self, now):
        """Dhan's order book (pending buy and sell quantity) and the move since the IEP for every listed share."""
        self._last_follow = time.monotonic()
        state = dict(self._state or self._load(str(now.date())) or {})
        if not state.get('listed'):
            return
        broker = self.sm.broker
        if not callable(getattr(broker, 'market_quotes', None)):
            return
        from insights.smart_money import engine as SME
        ids = SME.ids(self.sm.root)
        items = [dict(segment='NSE_EQ', id=ids[s], kind='stock', instrument='EQUITY', symbol=s) for s in state['listed'] if s in ids]
        try:
            q = broker.market_quotes(items, now) or {}
        except Exception:
            return
        by = {it['symbol']: q.get(str(it['id'])) for it in items}
        for k in ('fo_buy', 'fo_sell', 'intraday_buy', 'intraday_sell'):
            for r in state.get(k) or []:
                x = by.get(r['symbol'])
                if not x or not x.get('last_price'):
                    continue
                r.update(last=round(float(x['last_price']), 2), dhan_buy=x.get('buy_quantity'), dhan_sell=x.get('sell_quantity'),
                         since_iep=round(100 * (float(x['last_price']) / r['iep'] - 1), 2), day_high=x.get('day_high'), day_low=x.get('day_low'))
        state['followed'] = now.isoformat(timespec='seconds')
        self._save(state)

    def snapshot(self, now=None):
        now = now or datetime.now(IST)
        day = str(now.date())
        with self._lock:
            state = dict(self._state) if self._state and self._state.get('day') == day else None
        state = state or self._load(day)
        if not state:
            last = sorted(self.folder.glob('*.json')) if self.folder.is_dir() else []
            prior = json.loads(last[-1].read_text('utf-8')) if last else None
            note = ('Today\'s pre-open list is read at 09:08.' if now.time() < READY else 'Not read yet today.')
            state = dict(prior or {}, note=note + (f" Showing the list of {prior['day']}." if prior else ''))
        state.pop('raw', None)
        state['tested'] = ('Not back-tested yet: NSE publishes only today\'s pre-open, so the app saves each day\'s list to test it '
                           'after costs once enough sessions exist. A watch list, not a BUY or SELL.')
        state['days_saved'] = len(list(self.folder.glob('*.json'))) if self.folder.is_dir() else 0
        return state
