"""The Index Options desk: every 30 seconds the live price of each open market, and at most one steady call per index.

Prices     one Dhan quote request for everything (indices, their futures, Crude Oil and the options of open calls) every 30 seconds, every 10 while a call is open.
Candles    five-minute candles are asked for once after each candle closes. When Dhan refuses (its limit is per account, so a second
           PC on the same account uses it up too), the desk waits longer each time and builds the missing candles from its own
           30-second prices, marked as such, until Dhan's candles are back.
Chain      the option chain of the index on the screen every 30 seconds.
Call       sweep.py decides on completed candles only. A call that was given is written down and never changes: same side, strike,
           entry, SL1, SL2 and targets until it is over. While it is open no other call is given on that index, on either side.
Tools      a call is also given when all four tools of the tab agree in a movement time (agree.py); it is out at SL1 with everything, as tested. Both kinds
           of call wait for the movement times of the index (timing.py): in the quiet hours a bought option mostly loses time value.
Following  on the option's own live price: half out at SL1 and at T1, the rest at SL2; after T1 the stop is the entry, after T2 it is T1.
Nothing here places an order.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from insights import holidays as HOL
from insights.config import IST
from insights.data_layer.transport import first, quick
from insights.expiry import agree as AG, chain as CH, setup as SU, stops as ST, sweep as SW, timing as TM
from insights.technical import data as DA, options as OPT

log = logging.getLogger(__name__)
EVERY = 30                              # seconds
EVERY_OPEN = 10                         # seconds while a call is open: on 1 January 2027 the stop 494.75 was seen only at 482.90
WATCHED = 120                           # an index is "on the screen" this long after the page last asked for it
STALE = 90                              # a price older than this is marked
CAP1, CAP2 = ST.CAP, .25                # SL1 and SL2 are never further than 15% and 25% of the option price (chosen on EARLIER)
LIMIT = {'index': 2, 'commodity': 3}    # calls a day
SEGMENT = {'NSE': 'NSE_FNO', 'BSE': 'BSE_FNO', 'MCX': 'MCX_COMM'}
FIVE = pd.Timedelta(minutes=5)
LATE = pd.Timedelta(seconds=75)
KEYS = ('open', 'high', 'low', 'close', 'volume')


def _f(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v == v and v > 0 else None


def slot(t):
    return pd.Timestamp(t).floor('5min')


class Built:
    """Five-minute candles from the desk's own prices, for the time Dhan's are missing."""

    def __init__(self):
        self.rows = {}

    def add(self, t, price, total):
        k = slot(t)
        r = self.rows.setdefault(k, [price, price, price, price, total, total, 0, t])
        r[1], r[2], r[3], r[5], r[6] = max(r[1], price), min(r[2], price), price, total if total is not None else r[5], r[6]+1
        if len(self.rows) > 400:
            for old in sorted(self.rows)[:100]:
                del self.rows[old]

    def frame(self, after, before):
        """Completed candles in (after, before) seen in at least half of their time."""
        out = []
        for k in sorted(self.rows):
            r = self.rows[k]
            if after < k < before and r[6] >= 5:
                prev = self.rows.get(k-FIVE)
                start = prev[5] if prev and prev[5] is not None else r[4]
                out.append((k, *r[:4], max(0., r[5]-start) if r[5] is not None and start is not None else 0.))
        return pd.DataFrame([x[1:] for x in out], index=pd.DatetimeIndex([x[0] for x in out]) if out else None, columns=KEYS)


class Desk:
    def __init__(self, engine):
        self.engine, self.service, self.store = engine, engine.service, engine.store
        self.home = Path(engine.service.root)/'expiry'/'live'
        self.lock = threading.RLock()
        self.items, self.day = {}, None
        self.quotes, self.built = {}, {}
        self.candles, self.volumes = {}, {}
        self.seen, self.tries = {}, {}
        self.states, self.chains, self.notes = {}, {}, {}
        self.watched = {}
        self.calls = {}                                  # index -> today's calls, oldest first
        self.charts_until, self.refused = 0., 0
        self.quoted_at = None
        self.failed = 0
        self._stop, self._thread, self._priced = threading.Event(), None, threading.Event()
        self._turn, self._pricing, self._naming = threading.Lock(), threading.Lock(), threading.RLock()

    # ------------------------------------------------------------------ what is read
    def _names(self, now):
        from insights.expiry.engine import INDICES
        return [n for n in INDICES+('CRUDEOIL',) if self.engine._open_now(n, now)]

    def _item(self, name, now):
        """(item, kind, exchange, future, lot) for today; looked up once a day."""
        with self._naming:                                   # the prices and the candles are read by two threads
            if self.day != now.date():
                self.day, self.items, self.seen, self.states, self.notes = now.date(), {}, {}, {}, {}
                self.calls = {}
            if name not in self.items:
                item, kind, _, exchange, fut, lot = self.engine.resolve(name, now)
                self.items[name] = (item, kind, exchange, fut, lot)
            return self.items[name]

    def _quote(self, wanted):
        """{(segment, id): dict(last, bid, ask, volume, close, high, low)} in one request; {} when Dhan does not answer."""
        body = {}
        for seg, sid in sorted(set(wanted)):
            try:
                body.setdefault(seg, []).append(int(sid))
            except (TypeError, ValueError):
                continue
        if not body:
            return {}
        raw = (self.service.broker.transport.request('POST', '/marketfeed/quote', body) or {}).get('data') or {}
        raw = raw.get('data', raw) if isinstance(raw, dict) else {}
        out = {}
        for seg, rows in raw.items():
            for sid, q in (rows.items() if isinstance(rows, dict) else ()):
                if not isinstance(q, dict):
                    continue
                depth, day = q.get('depth') or {}, q.get('ohlc') or {}
                top = lambda side: next((_f(x.get('price')) for x in depth.get(side) or [] if _f(x.get('price'))), None)
                out[seg, str(sid)] = dict(last=_f(q.get('last_price')), bid=top('buy'), ask=top('sell'), volume=_f(q.get('volume')), close=_f(day.get('close')),
                                          high=_f(day.get('high')), low=_f(day.get('low')))
        return out

    def _read_prices(self, names, now):
        wanted, of = [], {}
        for name in names:
            item, kind, exchange, fut, _ = self._item(name, now)
            of[name] = [(item['segment'], str(item['id'])), (fut['segment'], str(fut['id'])) if fut else None]
            wanted += [k for k in of[name] if k]
            wanted += [(c['segment'], str(c['security_id'])) for c in self._today(name, now) if c['status'] == 'OPEN']
        try:
            got = self._quote(wanted)
        except Exception as exc:
            self.failed += 1
            log.info('Live prices delayed (%s)', type(exc).__name__)
            return False
        if not got:
            self.failed += 1
            return False
        self.failed = 0
        with self.lock:
            self.quoted_at = now
            for name in names:
                q, f = got.get(of[name][0]), got.get(of[name][1]) if of[name][1] else None
                if q and q['last']:
                    self.quotes[name] = dict(q, at=now, future=(f or {}).get('last'))
                    own = self.items[name][1] == 'commodity'
                    self.built.setdefault(name, Built()).add(now, q['last'], q['volume'] if own else None)
                    if not own and f and f['last']:
                        self.built.setdefault(name+'|F', Built()).add(now, f['last'], f['volume'])
            for name in names:
                for c in self._today(name, now):
                    if c['status'] == 'OPEN':
                        self._follow(c, got.get((c['segment'], str(c['security_id']))), self.quotes.get(name), now)
        return True

    # ------------------------------------------------------------------ candles
    def rest(self):
        """Dhan refused a candle request: ask no more for one, two, four .. ten minutes. Asking on keeps the refusal going."""
        if time.monotonic() >= self.charts_until:
            self.refused += 1
            self.charts_until = time.monotonic()+min(600, 60*2**(self.refused-1))

    def resting(self):
        return time.monotonic() < self.charts_until

    def _file(self, name):
        return self.home/(name.replace('|', '_')+'.npz')

    def _saved(self, name):
        try:
            with np.load(self._file(name), allow_pickle=False) as z:
                return pd.DataFrame({k: z[k] for k in KEYS}, index=pd.DatetimeIndex(pd.to_datetime(z['t'], unit='s', utc=True)).tz_convert(IST))
        except (OSError, ValueError, KeyError):
            return None

    def _save(self, name, f):
        try:
            self.home.mkdir(parents=True, exist_ok=True)
            tmp = self._file(name).with_suffix('.tmp.npz')
            np.savez(tmp, t=f.index.tz_convert('UTC').tz_localize(None).to_numpy().astype('datetime64[s]').astype('int64'), **{k: f[k].to_numpy(float) for k in KEYS})
            tmp.replace(self._file(name))
        except OSError:
            pass

    def _fetch(self, key, item, now, last):
        """Dhan's five-minute candles of `key` with the one starting at `last`, when it can be had. True when they are complete."""
        have = self.candles.get(key)
        if have is None:
            have = self.candles[key] = self._saved(key)
        if have is not None and len(have) and have.index[-1] >= last:
            return True
        if self.resting():
            return False
        n = self.tries.get(key, 0)
        try:
            # The broker keeps an answer for three minutes; another span asks again when the newest candle was not in it yet.
            f = self.service.broker.history(item, now, minutes=5, lookback_days=8+n % 3)
        except Exception as exc:
            self.rest()
            log.info('Candles of %s refused (%s); asked again in %d s', key, type(exc).__name__, self.charts_until-time.monotonic())
            return False
        self.refused = 0
        f = f[list(KEYS)]
        if have is not None and len(have):                   # older days that are saved but outside this answer
            f = pd.concat([have[have.index < f.index[0]], f])
        f = f[f.index >= pd.Timestamp(now)-pd.Timedelta(days=12)]
        self.candles[key] = f
        self._save(key, f)
        done = len(f) > 0 and f.index[-1] >= last
        self.tries[key] = 0 if done else n+1
        return done

    def _merged(self, key, last):
        """Dhan's candles, with the missing newest ones built from the desk's own prices. (frame, how many were built)."""
        f, b = self.candles.get(key), self.built.get(key)
        if f is None or not len(f):
            return None, 0
        extra = b.frame(f.index[-1], last+FIVE) if b else None
        if extra is None or not len(extra):
            return f, 0
        return pd.concat([f, extra]), len(extra)

    # ------------------------------------------------------------------ the call
    def _today(self, name, now):
        if name not in self.calls:
            self.calls[name] = self.store.calls(name, now.date().isoformat())
        return self.calls[name]

    def _decide(self, name, now):
        item, kind, exchange, fut, lot = self._item(name, now)
        market = usual = SW.MCX if kind == 'commodity' else SW.NSE
        if kind == 'commodity':                               # a holiday can close the morning or the evening session
            end, opens = DA.mcx_close(now.date()), usual.opens if HOL.mcx_sessions(now.date())[0] else HOL.EVENING
            market = SW.Market(opens, end, end-70, end-15, usual.split)
        last = slot(now)-FIVE
        first = now.replace(hour=market.opens//60, minute=market.opens % 60, second=0, microsecond=0)
        if last < pd.Timestamp(first):
            return
        if now.second+60*(now.minute % 5) >= 8:               # Dhan needs a few seconds after a candle closes
            self._fetch(name, item, now, last)
            if fut and kind != 'commodity':
                self._fetch(name+'|F', fut, now, last)
        # Dhan's candle comes a few seconds after the close: wait for it. The desk's own is used when Dhan refuses, or is over a minute late.
        have = self.candles.get(name)
        if have is not None and len(have) and have.index[-1] < last and not self.resting() and pd.Timestamp(now)-last-FIVE < LATE and name in self.states:
            return
        f, made = self._merged(name, last)
        if f is None:
            self.notes[name] = 'Waiting for the first candles from Dhan.'
            return
        stamp = (f.index[-1], made)
        if self.seen.get(name) == stamp:
            return
        g = self._merged(name+'|F', last)[0] if fut and kind != 'commodity' else None
        m = f.index.hour*60+f.index.minute
        f = f[(m >= usual.opens) & (m < usual.closes)]
        if not len(f) or f.index[-1].date() != now.date():
            self.notes[name] = "Waiting for today's first candles."
            return
        gap = (last-f.index[-1]) > FIVE
        b = SW.prepare(f, market, g)
        day = int(b['codes'][-1])
        sides, fresh = {}, []
        for s, opt in ((1, 'CE'), (-1, 'PE')):
            calls, state = SW.walk(b, day, s)
            if state is None:
                self.notes[name] = 'Not enough candles yet to read this market.'
                return
            steps, wait = SW.progress(state, b)
            sides[opt] = dict(steps=[dict(n=k, name=SW.STEPS[k-1], done=ok, at=at, text=text) for k, ok, at, text in steps], done=sum(1 for x in steps if x[1]) if state['active'] else 0,
                              waiting=wait, ended=dict(why=state['last']['ended'], at=(f.index[state['last']['at']]+FIVE).strftime('%H:%M')) if state['last'] else None)
            fresh += [dict(x, opt=opt) for x in calls if x['bar'] == len(f)-1]
        earlier = [dict(side='CE' if x['side'] > 0 else 'PE', at=(f.index[x['bar']]+FIVE).isoformat(), entry=round(x['entry'], 2), result=x['outcome']['status'], stage=x['outcome']['stage'],
                        half=x['outcome']['half'] is not None) for x in SW.one_at_a_time(b, day, limit=LIMIT[kind])]
        with self.lock:
            self.seen[name] = stamp
            self.notes[name] = None
            self.states[name] = dict(sides=sides, candle=(f.index[-1]+FIVE).isoformat(), built=made, gap=gap, earlier=earlier, levels=dict(vwap=round(float(b['vwap'][-1]), 2) if np.isfinite(b['vwap'][-1]) else None))
        for x in fresh:
            self._issue(name, x, b, now)

    def on_screen(self, name):
        return time.monotonic()-self.watched.get(name, -1e9) < WATCHED

    def give(self, name, r, v, now):
        """A call from the tools: all four agree, in a movement time. The same rules as the other calls: one open call an index, a few a day, never changed."""
        now = now.astimezone(IST)
        item, kind, exchange, fut, fixed = self._item(name, now)
        given = [c for c in self._today(name, now) if c['status'] != 'SKIPPED']
        bar, lv = slot(datetime.fromisoformat(r['built'])), v['levels']
        cid = f"{name}|{now.date()}|{v['side']}|{bar.strftime('%H:%M')}|tools"
        if any(c['status'] == 'OPEN' for c in given) or len(given) >= LIMIT[kind] or any(c['id'] == cid for c in given) or not self.engine._open_now(name, now):
            return None
        if given and (now-datetime.fromisoformat(given[-1].get('closed') or given[-1]['given'])).total_seconds() < 1800:
            return None                                       # the same setup again, right after its stop or target
        t, e = lv['targets'], lv['entry']
        if not v.get('lot') or not v.get('security_id') or not lv['sl2'] < lv['sl1'] < e < t[0] < t[1] < t[2]:
            return None
        u = v['underlying']
        call = dict(id=cid, name=name, side=v['side'], bar=bar.isoformat(), given=now.isoformat(timespec='seconds'), status='OPEN', kind=kind, exchange=exchange, segment=SEGMENT[exchange], source='tools',
                    level=dict(name=v['trigger'], price=u['entry'], extreme=u['stop']), zone=None, underlying=dict(entry=u['entry'], sl1=u['stop'], sl2=u['stop'], targets=u['targets']), volume=None,
                    steps=[dict(n=i+1, name=f"{x['name']}: {x['text']}", at=now.strftime('%H:%M')) for i, x in enumerate(v['tools'])], events=[], reason=None, expiry=v['expiry'], strike=v['strike'],
                    security_id=str(v['security_id']), lot=v['lot'], contract=v['contract'], entry=e, no_chase=lv.get('no_chase') or ST.tick(e+.3*(t[0]-e)), sl1=lv['sl1'], sl2=lv['sl2'], targets=t,
                    cost_per_lot=lv['cost_per_lot'], note=None, iv=None, delta=None, risk_per_lot=[lv['risk_per_lot'], lv['risk2_per_lot']], reward_per_lot=lv['reward_per_lot'],
                    stage=0, half=False, left=1., booked=0., last=e, worst=e, best=e)
        call['events'].append(dict(at=now.strftime('%H:%M'), text=f"Call given: all four tools agree on the {v['side']}. Buy {call['contract']} near ₹{e:,.2f}"))
        with self.lock:
            self._today(name, now).append(call)
        self.store.save_call(call)
        self._tell(call, 'given', f"{name}: BUY {call['contract']}", f"Entry ₹{e:,.2f}, SL1 ₹{call['sl1']:,.2f}, SL2 ₹{call['sl2']:,.2f}, targets " + ' / '.join(f'₹{x:,.2f}' for x in t)
                   + '. All four tools agree in a movement time. Watch only; no order is placed.')
        return call

    def _blocked(self, name, x, b, now):
        """Why a completed setup is not given as a call, or None."""
        kind, got = self._item(name, now)[1], self._today(name, now)
        given = [c for c in got if c['status'] != 'SKIPPED']
        if any(c['status'] == 'OPEN' for c in given):
            return 'a call is already open on this index'
        if len(given) >= LIMIT[kind]:
            return f'{LIMIT[kind]} calls were already given today'
        if not TM.signal_time(name, now):
            return 'it came in the quiet time of this index, when a bought option mostly loses time value'
        if given and pd.Timestamp(given[-1]['bar']) >= b['index'][x['sweep']]:
            return 'its sweep started before the last call was given'
        return None

    def _issue(self, name, x, b, now):
        item, kind, exchange, fut, fixed = self._item(name, now)
        bar = b['index'][x['bar']]
        cid = f"{name}|{now.date()}|{x['opt']}|{bar.strftime('%H:%M')}"
        if any(c['id'] == cid for c in self._today(name, now)):
            return
        why = self._blocked(name, x, b, now)
        if why and why.startswith('a call is already'):
            return
        rnd = lambda v: round(v, 2)
        call = dict(id=cid, name=name, side=x['opt'], bar=bar.isoformat(), given=now.isoformat(timespec='seconds'), status='SKIPPED', kind=kind, exchange=exchange, segment=SEGMENT[exchange],
                    level=dict(name=x['name'], price=rnd(x['level']), extreme=rnd(x['extreme'])), zone=x['zone'] and dict(x['zone'], low=rnd(x['zone']['low']), high=rnd(x['zone']['high'])),
                    underlying=dict(entry=rnd(x['entry']), sl1=rnd(x['sl1']), sl2=rnd(x['sl2']), targets=[rnd(t) for t in x['targets']]), volume=x['volume'] and round(x['volume'], 1),
                    steps=[dict(n=k, name=SW.STEPS[k-1], at=(b['index'][i]+FIVE).strftime('%H:%M') if i is not None else None) for k, i in x['steps']], events=[], reason=why)
        if not why:
            why = self._price(call, x, item, kind, fixed, now)
        call['reason'] = why
        if not why:
            call.update(status='OPEN', stage=0, half=False, left=1., booked=0., last=call['entry'], worst=call['entry'], best=call['entry'])
            call['events'].append(dict(at=now.strftime('%H:%M'), text=f"Call given: buy {call['contract']} near ₹{call['entry']:,.2f}"))
        with self.lock:
            self._today(name, now).append(call)
        self.store.save_call(call)
        if call['status'] == 'OPEN':
            self._tell(call, 'given', f"{name}: BUY {call['contract']}", f"Entry ₹{call['entry']:,.2f}, SL1 ₹{call['sl1']:,.2f}, SL2 ₹{call['sl2']:,.2f}, targets "
                       + ' / '.join(f'₹{t:,.2f}' for t in call['targets'])+'. All ten conditions are met. Watch only; no order is placed.')

    def _price(self, call, x, item, kind, fixed, now):
        """Fill in the contract and its prices. Returns why the call cannot be given, or None."""
        name, s = call['name'], x['side']
        try:
            exps = self.engine.expiries(item, kind, now)
            if exps[0] == now.date().isoformat():
                return 'expiry day: options are not bought (your rule of 18 December)'
            tab, spot, years = self._chain(name, now, exps[0])
        except Exception as exc:
            return f'the option chain could not be read ({type(exc).__name__})'
        if not tab.get('rows'):
            return 'the option chain came back empty'
        row, _, note = SU.pick_strike(tab, spot, s, kind)
        leg = (row or {}).get(call['side'].lower()) or {}
        if not row or not leg.get('mid') or not leg.get('sid'):
            return 'the option has no price'
        if leg.get('spread_pct') is not None and leg['spread_pct'] > SU.MAX_SPREAD.get(kind, 2.):
            return f"the gap between buyers and sellers is {leg['spread_pct']}% of the option price"
        lot = self.engine._lot(item, kind, leg['sid'], exps[0], row['strike'], call['side'], fixed)
        if not lot:
            return 'the lot size is not loaded yet'
        tg = [dict(price=t) for t in x['targets']]
        lv = {k: SU.premium_levels(leg, row['strike'], call['side'], tab.get('forward') or spot, spot, years, x['entry'], x[k], tg, lot, call['exchange'], chart_stop=True) for k in ('sl1', 'sl2')}
        if not lv['sl1'] or not lv['sl2']:
            return 'the option price could not be worked out'
        e = lv['sl1']['entry']
        sl1, sl2 = ST.tick(max(lv['sl1']['stop'], e*(1-CAP1))), ST.tick(max(lv['sl2']['stop'], e*(1-CAP2)))
        t = lv['sl1']['targets']
        if not sl2 < sl1 < e < t[0] < t[1] < t[2]:
            return 'its stops and targets do not line up as option prices'
        cost = lv['sl1']['cost_per_lot']
        call.update(expiry=exps[0], strike=row['strike'], security_id=str(leg['sid']), lot=lot, contract=f"{name} {datetime.fromisoformat(exps[0]).strftime('%d %b').upper()} {row['strike']:g} {call['side']}",
                    entry=e, no_chase=ST.tick(e+.3*(t[0]-e)), sl1=sl1, sl2=sl2, targets=t, cost_per_lot=cost, note=note, iv=leg.get('iv'), delta=leg.get('delta'),
                    risk_per_lot=[round((e-v)*lot+cost) for v in (sl1, sl2)], reward_per_lot=[round((v-e)*lot-cost) for v in t])
        return None

    # ------------------------------------------------------------------ following an open call
    def _book(self, c, part, price, text, now):
        part = min(part, c['left'])
        c['booked'] += part*price
        c['left'] = round(c['left']-part, 4)
        c['events'].append(dict(at=now.strftime('%H:%M'), text=text))

    def _close(self, c, price, why, text, now):
        self._book(c, c['left'], price, text, now)
        cost = c['cost_per_lot']/(c['entry']*c['lot'])
        c.update(status='CLOSED', closed=now.isoformat(timespec='seconds'), why=why, result_pct=round(100*(c['booked']/c['entry']-1-cost), 1))
        self._tell(c, 'closed', f"{c['name']}: {c['contract']} is over", f"{text}. Result {c['result_pct']:+.1f}% after costs. Watch only.")

    def _follow(self, c, q, u, now):
        """The option's live price against the call's fixed levels. Prices come every 10 seconds, so a touch between two is missed."""
        before = (c['stage'], c['half'], c['status'])
        px = (q or {}).get('bid') or (q or {}).get('last')
        minute = now.hour*60+now.minute
        out = DA.mcx_close(now.date())-15 if c['kind'] == 'commodity' else SW.NSE.out
        if px:
            c.update(last=px, best=max(c['best'], px), worst=min(c['worst'], px), at=now.isoformat(timespec='seconds'))
            e, t = c['entry'], c['targets']
            s = 1 if c['side'] == 'CE' else -1
            stop = c['sl2'] if c['stage'] == 0 else e if c['stage'] == 1 else t[0]
            whole = c.get('source') == 'tools'                # as tested: everything out at SL1, nothing sold before target 3, only the option's price counts
            gone = not whole and c['stage'] == 0 and u and s*(u['last']-c['underlying']['sl2']) <= 0
            if whole and c['stage'] == 0:
                stop = c['sl1']
            if c['stage'] == 0 and not c['half'] and not whole and px <= c['sl1']:
                c['half'] = True
                self._book(c, .5, px, f'SL1 reached at ₹{px:,.2f}: half out (with one lot, all out)', now)
                self._tell(c, 'sl1', f"{c['name']}: SL1 on {c['contract']}", f'₹{px:,.2f}: half out; with one lot, all out. SL2 is ₹{c["sl2"]:,.2f}. Watch only.')
            if px <= stop or gone:
                word = ('SL1 reached' if whole else 'SL2 reached') if px <= stop and c['stage'] == 0 else 'The sweep level broke' if gone else 'Back at the entry after target 1' if c['stage'] == 1 else 'Back at target 1'
                self._close(c, px, 'TRAIL' if c['stage'] else 'SL1' if whole else 'SL2', f'{word} at ₹{px:,.2f}', now)
            else:
                while c['status'] == 'OPEN' and c['stage'] < 3 and px >= t[c['stage']]:
                    c['stage'] += 1
                    if c['stage'] == 3:
                        self._close(c, px, 'T3', f'Target 3 reached at ₹{px:,.2f}', now)
                    elif whole:
                        now_stop = e if c['stage'] == 1 else t[0]
                        c['events'].append(dict(at=now.strftime('%H:%M'), text=f"Target {c['stage']} reached at ₹{px:,.2f}: stop now ₹{now_stop:,.2f}"))
                        self._tell(c, f"t{c['stage']}", f"{c['name']}: target {c['stage']} on {c['contract']}", f'₹{px:,.2f}. Stop is now ₹{now_stop:,.2f}. Watch only.')
                    else:
                        self._book(c, c['left']*.5, px, f"Target {c['stage']} reached at ₹{px:,.2f}: half of the rest out, stop now ₹{(e if c['stage'] == 1 else t[0]):,.2f}", now)
                        self._tell(c, f"t{c['stage']}", f"{c['name']}: target {c['stage']} on {c['contract']}", f"₹{px:,.2f}. Stop is now ₹{(e if c['stage'] == 1 else t[0]):,.2f}. Watch only.")
        if c['status'] == 'OPEN' and minute >= out:
            self._close(c, px or c['last'], 'TIME', f"Closed before the market ends at ₹{(px or c['last']):,.2f}", now)
        if (c['stage'], c['half'], c['status']) != before:
            self.store.save_call(c)

    def _tell(self, c, what, title, text):
        ec = getattr(self.service, 'event_center', None)
        if ec is None:
            return
        try:
            ec.publish(f"steady:{c['id']}:{what}", title, text, 'Index Options')
        except Exception as exc:
            log.warning('Call alert failed (%s)', type(exc).__name__)

    # ------------------------------------------------------------------ option chain
    def _chain(self, name, now, expiry=None):
        item, kind = self._item(name, now)[:2]
        expiry = expiry or self.engine.expiries(item, kind, now)[0]
        raw = self.service.broker.option_chain(item, expiry)
        from insights.expiry.engine import years_left
        close = DA.mcx_close(datetime.fromisoformat(expiry).date()) if kind == 'commodity' else 15*60+30
        years = years_left(expiry, close, now)
        spot = (self.quotes.get(name) or {}).get('last') or _f((raw or {}).get('last_price'))
        quoted = _f((raw or {}).get('last_price'))
        trust = not (kind != 'index' and quoted and spot and abs(quoted/spot-1) > .005)
        tab = CH.table(OPT.chain_rows(raw), spot, years, trust)
        if tab.get('rows'):
            walls = CH.walls(tab['rows'], spot, tab['step'])
            atm = next((r for r in tab['rows'] if r['strike'] == tab['atm']), None) or {}
            with self.lock:
                self.chains[name] = dict(at=now, expiry=expiry, atm=tab['atm'], ce=(atm.get('ce') or {}).get('mid'), pe=(atm.get('pe') or {}).get('mid'), pcr=CH.pcr(tab['rows'], tab['atm'], tab['step']).get('oi'),
                                         support=(walls.get('support') or {}).get('strike'), resistance=(walls.get('resistance') or {}).get('strike'))
        return tab, spot, years

    # ------------------------------------------------------------------ the 30-second round
    def pace(self):
        """Seconds between two rounds of prices."""
        return min(EVERY, EVERY_OPEN) if any(c['status'] == 'OPEN' for day in list(self.calls.values()) for c in day) else EVERY

    def prices(self, now=None):
        """The prices of every market and of the open calls, and nothing else. (open markets, whether Dhan answered)."""
        now = (now or self.engine.clock()).astimezone(IST)
        if not self.service.broker.configured() or not self._pricing.acquire(blocking=False):
            return [], False
        try:
            from insights.expiry.engine import INDICES
            open_, names, closed = self._names(now), [], []
            for n in INDICES+('CRUDEOIL',):
                if n not in open_ and n in self.quotes:
                    continue                             # a closed market is read once, for its last price
                try:
                    self._item(n, now)
                    (names if n in open_ else closed).append(n)
                except Exception as exc:
                    self.notes[n] = str(exc) if isinstance(exc, ValueError) else f'Not available from Dhan now ({type(exc).__name__}).'
            return names, bool(names or closed) and self._read_prices(names+closed, now)
        finally:
            self._pricing.release()

    def tick(self, now=None, names=None):
        """One round: the prices, then candles, calls and the option list. With `names` the prices were read already."""
        now = (now or self.engine.clock()).astimezone(IST)
        if not self.service.broker.configured() or not self._turn.acquire(blocking=False):
            return []
        try:
            if names is None:
                names = self.prices(now)[0]
            if not names:
                return []
            on = [n for n in names if time.monotonic()-self.watched.get(n, -1e9) < WATCHED]
            for n in sorted(names, key=lambda n: n not in on):
                try:
                    self._decide(n, now)
                except Exception:
                    log.exception('the call of %s could not be worked out', n)
                    self.notes[n] = 'This market could not be read in this round; it is tried again in 30 seconds.'
            for n in on[:1]:
                try:
                    self._chain(n, now)
                except Exception as exc:
                    log.info('Chain of %s delayed (%s)', n, type(exc).__name__)
            return names
        finally:
            self._turn.release()

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()

        # Two threads. On 1 January 2027 one slow answer held the prices for two minutes while a call was open: its stop could have been missed.
        names = []

        def prices():
            first()                                      # the live prices and calls do not wait behind the share scans at Dhan
            quick()
            told = -1e9
            while not self._stop.is_set():
                t = time.monotonic()
                try:
                    names[:] = self.prices()[0]
                except Exception as exc:
                    log.warning('Live prices delayed (%s)', type(exc).__name__)
                if t-told >= EVERY-1:                    # candles and the option list keep their 30 seconds
                    told = t
                    self._priced.set()
                self._stop.wait(max(2., self.pace()-(time.monotonic()-t)))

        def loop():
            first()
            while not self._stop.is_set():
                self._priced.wait(EVERY)
                self._priced.clear()
                if self._stop.is_set():
                    return
                try:
                    self.tick(names=list(names))
                except Exception as exc:
                    log.warning('Index Options round delayed (%s)', type(exc).__name__)
        threading.Thread(target=prices, name='IndexPrices', daemon=True).start()
        self._thread = threading.Thread(target=loop, name='IndexDesk', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._priced.set()

    # ------------------------------------------------------------------ the screen
    def _shown(self, c):
        keep = ('id', 'name', 'side', 'given', 'status', 'contract', 'expiry', 'strike', 'lot', 'entry', 'no_chase', 'sl1', 'sl2', 'targets', 'risk_per_lot', 'reward_per_lot', 'stage', 'half', 'last', 'at',
                'closed', 'why', 'result_pct', 'reason', 'level', 'zone', 'underlying', 'steps', 'events', 'volume', 'note', 'source')
        out = {k: c.get(k) for k in keep}
        if c['status'] == 'OPEN':
            e = c['entry']
            out['now_pct'] = round(100*(c['last']/e-1), 1)
            out['stop_now'] = (c['sl1'] if c.get('source') == 'tools' else c['sl2']) if c['stage'] == 0 else e if c['stage'] == 1 else c['targets'][0]
            late = c['last'] > c['no_chase']
            out['todo'] = (f"SL1 was reached: keep half at most. All out at ₹{c['sl2']:,.2f}." if c['half'] and not c['stage'] else
                           f"Target {c['stage']} is done. Keep the rest, stop at ₹{out['stop_now']:,.2f}." if c['stage'] else
                           f"Too late to enter above ₹{c['no_chase']:,.2f}. If you are in, hold." if late else
                           'Buy only up to the "not above" price. If you are in, hold.')
        return out

    def _together(self, name, now, live):
        v = self.engine.agreement(name, now)
        if live and v and v.get('status') == 'MARKET CLOSED':      # just opened: the levels are still those of the last session
            v = dict(v, status='FIRST READ', why='The market has just opened. The first reading comes within ten minutes; these levels and reasons are still from before the open.', todo='Wait for the first reading.')
        return v

    def _hours(self, name, now):
        """(holiday name when nothing more trades today, 'Opens at ...' while a session is still to come) of a closed market."""
        m, day = now.hour*60+now.minute, now.date()
        if name != 'CRUDEOIL':
            closed = HOL.name(day, 'NSE')
            return closed, None if closed or day.weekday() > 4 or m >= 555 else 'Opens at 09:15.'
        morning, evening = HOL.mcx_sessions(day)
        if day.weekday() > 4:
            return None, None
        if morning and m < 540:
            return None, 'Opens at 09:00.' if evening else 'Opens at 09:00 and closes at 17:00 today: there is no evening session.'
        if evening and m < HOL.EVENING:
            return None, 'Opens at 17:00: there is no morning session today.'
        return HOL.name(day, 'MCX'), None

    def board(self, name=None, now=None):
        from insights.expiry.engine import INDICES, NOTE
        now = (now or self.engine.clock()).astimezone(IST)
        names = INDICES+('CRUDEOIL',)
        if name in names:
            self.watched[name] = time.monotonic()
        rows = []
        with self.lock:
            for n in names:
                live, q, st, ch, near = self.engine._open_now(n, now), self.quotes.get(n), self.states.get(n), self.chains.get(n), self.engine.nearest.get(n) or {}
                if self.day not in (None, now.date()):
                    st = None
                calls = [self._shown(c) for c in self._today(n, now)]
                active = next((c for c in calls if c['status'] == 'OPEN'), None)
                age = round((now-q['at']).total_seconds()) if q else None
                price = q['last'] if q else near.get('spot')
                if not live and q and near.get('spot') and abs(price/near['spot']-1) > .005:      # before the open Dhan quotes an older close of Crude Oil
                    price = near['spot']
                elif not live and n == 'CRUDEOIL' and not near.get('spot'):      # its candles are not read yet: no price is better than an old one
                    price = None
                rows.append(dict(name=n, market='LIVE' if live else 'CLOSED', price=price, change_pct=round(100*(q['last']/q['close']-1), 2) if live and q and q.get('close') else None, age=age,
                                 at=q['at'].isoformat(timespec='seconds') if q else near.get('built'), stale=bool(live and (age is None or age > STALE)), word=active['side'] if active else 'WAIT' if live else 'CLOSED',
                                 call=active, calls=[c for c in calls if c['status'] != 'SKIPPED'], skipped=[c for c in calls if c['status'] == 'SKIPPED'], sides=(st or {}).get('sides'), candle=(st or {}).get('candle'),
                                 built=(st or {}).get('built') or 0, earlier=[x for x in (st or {}).get('earlier') or [] if not any(c['side'] == x['side'] and pd.Timestamp(c['bar'])+FIVE == pd.Timestamp(x['at']) for c in self._today(n, now))],
                                 note=self.notes.get(n), tested=TESTED.get(n), together=self._together(n, now, live) if n == name else None, timing=TM.state(n, now, DA.mcx_close(now.date()) if n == 'CRUDEOIL' else None),
                                 profile=TM.profile(n, DA.mcx_close(now.date()) if n == 'CRUDEOIL' else None) if n == name else None, holiday=None if live else self._hours(n, now)[0], opens=None if live else self._hours(n, now)[1],
                                 now=dict(trend=(near.get('price') or {}).get('htf_word'), vwap=((st or {}).get('levels') or {}).get('vwap'), chain=ch and dict(ch, at=ch['at'].isoformat(timespec='seconds')),
                                          futures=(((near.get('futures') or {}).get('day') or {}).get('label')) if near.get('futures') else None)))
        open_ = [r for r in rows if r['market'] == 'LIVE']
        problem = None
        if open_ and self.failed >= 3:
            problem = 'Dhan has not answered for over a minute. The prices below are the last ones read.'
        elif open_ and self.refused >= 2:
            problem = "Dhan is refusing candle requests just now (too many requests on this account). The app builds the candles from its own 30-second prices meanwhile."
        return dict(rows=rows, every=self.pace(), problem=problem, disclaimer=NOTE, now=now.isoformat(timespec='seconds'))


def _tested():
    nse = ('Not proven here. With volume in the data (Dec 2025 to Dec 2026) all ten conditions met only 13 times on four indices in a year, too few to judge. Without the volume condition, NIFTY options made about 0% a trade '
           '(26 trades, Jan 2024 to Nov 2025).')
    return dict(NIFTY=nse, BANKNIFTY=nse, FINNIFTY=nse, MIDCPNIFTY=nse, SENSEX=nse,
                CRUDEOIL='Not proven. On Crude from 10 November to 31 December 2026 the ten conditions met 8 times: 1 made money, 7 did not. Few calls, and so far not good ones: watch or paper trade.')


TESTED = _tested()
