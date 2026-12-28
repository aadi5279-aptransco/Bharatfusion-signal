"""Top 5 by 09:40 for the Intraday tab: the shares where institutions and big money came in during the first 25 minutes.

At 09:40 one quote request covers the 300 most traded NSE shares; the 30 with the most volume against usual have their
09:15-09:39 one-minute candles read. Each gets the footprint measures of footprint_study (volume against usual, steady
algorithm-like volume, holding above or below VWAP, where buyers or sellers closed the minutes, absorption, strength
against the average share). A share with volume 3 times usual and three of the four signs agreeing gets a lean, BUY or
SELL; the five with the most volume among those whose opening range puts the stop 0.3-3% away are the Top 5 (on the
earlier test period this gave exactly the trades measured; busier shares with a wider range are listed as watch only).

The trade is the one chosen in opening_study.py (results.OPENING): wait for a break of the 09:15-09:40 range in the
lean's direction by 11:15, stop at the other side of the range, target 1R (2R shown for reference), close at 15:15.
After 09:40 the five are followed every 5 minutes from their one-minute candles. The list is kept on disk for the day.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, time as dtime
from pathlib import Path

import numpy as np

from insights.config import IST, is_market_session
from insights.smart_money import actions, results as R
from insights.trade_guide import guide
from insights.smart_money.footprints import measure, on_today, slot_share
from insights.smart_money.live import usual_fraction
from insights.smart_money.splits import change_today

CHECK = 25                     # Minutes after 09:15: the 09:39 candle closes at 09:40.
LAST_BREAK = 120               # 11:15.
EXIT = 360                     # 15:15.
HUGE = 3.0
PICKS = 5
CANDIDATES = 30
MIN_RISK, MAX_RISK = .3, 3.
READY = dtime(9, 40, 30)
# The 09:30 read (the user, 21 Dec 2026: big moves can come by 09:40, so the footprints must be read by 09:30). Its trade was
# chosen on EARLIER in opening_study.py with OPENING_STUDY_CHECK=15: a break of the 09:15-09:29 range by 11:15, the stop at
# the 09:30 VWAP, target 2R (results.OPENING_0930). The 09:40 read stays as the second look, with its own tested plan.
EARLY_CHECK = 15
EARLY_READY = dtime(9, 30, 30)
READS = {'09:30': dict(check=EARLY_CHECK, stop='VWAP', target=2.), '09:40': dict(check=CHECK, stop='RANGE', target=1.)}
FOLLOW_EVERY = 300
COST = .1


def minute_arrays(frame, day):
    """Today's one-minute candles as 375-long arrays from 09:15 (NaN where a minute has not happened)."""
    f = frame[[str(t.date()) == day for t in frame.index]]
    m = ((f.index.hour*60+f.index.minute)-555).to_numpy()
    keep = (m >= 0) & (m < 375)
    out = {}
    for k in ('open', 'high', 'low', 'close', 'volume'):
        a = np.full(375, np.nan)
        a[m[keep]] = f[k].to_numpy(float)[keep]
        out[k[0]] = a
    return out, f[keep]


def opening(frame, day, volume20, previous_close, check=CHECK):
    """The footprints of one share from its first `check` minutes (25 = 09:40, 15 = 09:30), or None when too few of them
    traded (15 of 25, or 12 of 15)."""
    a, f = minute_arrays(frame, day)
    first = f[((f.index.hour*60+f.index.minute)-555) < check]
    if len(first) < (15 if check >= 25 else 12) or not volume20:
        return None
    got = measure(first, volume20)
    if not got:
        return None
    v = np.nan_to_num(a['v'][:check]).sum()
    price = float(first['close'].iloc[-1])
    return dict(got, rvol=round(v/(volume20*slot_share(0, check)), 2), price=round(price, 2),
                range_high=round(float(np.nanmax(a['h'][:check])), 2), range_low=round(float(np.nanmin(a['l'][:check])), 2),
                change=round(100*(price/previous_close-1), 2) if previous_close else None)


def lean(row):
    """BUY / SELL / '' by footprint_study.lean with volume 3 times usual, and the signs that agreed."""
    if (row.get('rvol') or 0) < HUGE or (row.get('persist') or 0) < .3 or row.get('rel') is None:
        return '', []
    at = row.get('absorb_at')
    up = [t for t, ok in (('held above VWAP', row['hold'] >= .8), ('buyers closed the minutes', row['flow'] >= .1),
                          ('stronger than the average share', row['rel'] >= .5), ('heavy volume absorbed near the low', at is not None and at <= 1/3)) if ok]
    down = [t for t, ok in (('held below VWAP', row['hold'] <= .2), ('sellers closed the minutes', row['flow'] <= -.1),
                            ('weaker than the average share', row['rel'] <= -.5), ('heavy volume absorbed near the high', at is not None and at >= 2/3)) if ok]
    if len(up) >= 3:
        return 'BUY', up
    if len(down) >= 3:
        return 'SELL', down
    return '', []


def levels(row, stop_at='RANGE', target=1.):
    """Entry on the break of the opening range; stop at its other side (09:40 read) or at the VWAP (09:30 read);
    targets 1R and 2R, `target` being the tested exit."""
    buy = row['side'] == 'BUY'
    entry = row['range_high'] if buy else row['range_low']
    stop = (row['range_low'] if buy else row['range_high']) if stop_at == 'RANGE' else row.get('vwap')
    if stop is None or (stop >= entry if buy else stop <= entry):
        return dict(entry=entry, stop=stop, risk_pct=None, target1=None, target2=None, target=target,
                    skip='No trade: the VWAP is on the wrong side of the entry, so there is no tested stop.')
    risk = abs(entry-stop)
    pct = 100*risk/entry if entry else 0
    out = dict(entry=entry, stop=round(stop, 2), risk_pct=round(pct, 2), target=target,
               target1=round(entry+risk if buy else entry-risk, 2), target2=round(entry+2*risk if buy else entry-2*risk, 2))
    if not MIN_RISK <= pct <= MAX_RISK:
        out['skip'] = (f'No trade: the stop would be {pct:.2f}% away, outside the tested 0.3–3%.')
    return out


def walk(o, h, l, c, buy, entry, stop, target, upto=EXIT, check=CHECK):
    """The trade of opening_study.trade (BREAK entry after the check minute) on the minutes completed so far.

    Returns (state, minute, price, net %): WAITING, NO BREAK, IN TRADE, TARGET, STOP or CLOSED.
    """
    upto = min(upto, EXIT)
    k = None
    for j in range(check, min(LAST_BREAK+1, upto)):
        if (h[j] >= entry) if buy else (l[j] <= entry):
            k = j
            break
    if k is None:
        return ('NO BREAK', None, None, None) if upto > LAST_BREAK else ('WAITING', None, None, None)
    price = max(entry, o[k]) if buy else min(entry, o[k])
    risk = (price-stop) if buy else (stop-price)
    if risk <= 0 or not MIN_RISK <= 100*risk/price <= MAX_RISK:
        return 'GAPPED', k, price, None
    goal = price+target*risk if buy else price-target*risk
    net = lambda out: round(100*((out/price-1) if buy else (1-out/price))-COST, 3)
    for j in range(k, upto):
        if (l[j] <= stop) if buy else (h[j] >= stop):
            out = stop if (o[j] > stop if buy else o[j] < stop) or j == k else o[j]
            return 'STOP', j, out, net(out)
        if j > k and ((h[j] >= goal) if buy else (l[j] <= goal)):
            out = goal if (o[j] < goal if buy else o[j] > goal) else o[j]
            return 'TARGET', j, out, net(out)
    if upto >= EXIT:
        return 'CLOSED', EXIT-1, c[EXIT-1], net(c[EXIT-1])
    return 'IN TRADE', k, price, net(c[upto-1])


def clock(m):
    return None if m is None else f'{(555+m)//60:02d}:{(555+m) % 60:02d}'


class Opening:
    def __init__(self, sm, footprints):
        self.sm, self.fp = sm, footprints
        self._lock = threading.Lock()
        self._state = None
        self._last_follow = 0.
        self._tried = None

    @property
    def path(self):
        return Path(self.sm.home)/'opening_top5.json'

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
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps(state), 'utf-8')
            tmp.replace(self.path)
        except OSError:
            pass

    def tick(self, now):
        if not is_market_session(now, self.sm.holidays()) or now.time() < EARLY_READY:
            return
        day = str(now.date())
        state = self._load()
        early_due = (state.get('early') or {}).get('day') != day
        main_due = now.time() >= READY and state.get('day') != day
        if early_due or main_due:
            if self._tried and time.monotonic()-self._tried < 120:
                return
            self._tried = time.monotonic()
            if early_due:
                self.build(now, '09:30')
            if main_due:
                self.build(now, '09:40')
            return
        if time.monotonic()-self._last_follow >= FOLLOW_EVERY and (state.get('picks') or (state.get('early') or {}).get('picks')):
            self._last_follow = time.monotonic()
            self.follow(now)

    def build(self, now, which='09:40'):
        broker = self.sm.broker
        u = self.fp.members()
        if not u or not u['rows'] or not callable(getattr(broker, 'market_quotes', None)):
            return
        items = [dict(segment='NSE_EQ', id=r['id'], kind='stock', instrument='EQUITY', symbol=r['symbol']) for r in u['rows']]
        quotes = broker.market_quotes(items, now) or {}
        if u['asof'] < str(now.date()):
            u = dict(u, rows=on_today(u['rows'], quotes, actions.today(self.sm.home, u['asof'], now.date())))
        frac = usual_fraction(now)
        spec = READS[which]
        late = now.time() >= (dtime(9, 45) if which == '09:40' else dtime(9, 35))
        rows = []
        for r in u['rows']:
            q = quotes.get(str(r['id']))
            if q and frac and r['volume20']:
                rows.append(dict(r, now_rvol=q['volume']/(r['volume20']*frac), change_now=change_today(r.get('close'), q, r.get('split', 1.)),
                                 previous_close=r['close']*r['split'] if r.get('split') else q.get('previous_close')))
        if not rows:
            return
        market_now = sum(x['change_now'] for x in rows)/len(rows)
        rows.sort(key=lambda x: -x['now_rvol'])
        day = str(now.date())
        read = []
        busy = [x for x in rows if x['now_rvol'] >= (1.5 if late else 2.)]
        for x in busy[:CANDIDATES if not late else CANDIDATES+10]:
            item = dict(segment='NSE_EQ', id=x['id'], kind='stock', instrument='EQUITY', symbol=x['symbol'])
            try:
                got = opening(broker.history(item, now, minutes=1, lookback_days=1), day, x['volume20'], x['previous_close'],
                              spec['check'])
            except Exception:
                got = None
            if got:
                read.append(dict(got, symbol=x['symbol'], id=x['id'], delivery20=x.get('delivery20'), value20=x.get('value20')))
        if not read:
            return
        changes = [x['change'] for x in read if x['change'] is not None]
        market = market_now if not late else (sum(changes)/len(changes) if changes else 0.)
        for x in read:
            x['rel'] = None if x['change'] is None else round(x['change']-market, 2)
            x['side'], x['why'] = lean(x)
        leaning = sorted([x for x in read if x['side']], key=lambda x: -x['rvol'])
        for x in leaning:
            x.update(levels(x, spec['stop'], spec['target']))
            x['state'] = 'WAITING'
        picks = [x for x in leaning if not x.get('skip')][:PICKS]
        wide = [dict(symbol=x['symbol'], side=x['side'], rvol=x['rvol'], risk_pct=x['risk_pct'], why=x['why'], skip=x.get('skip'))
                for x in leaning if x.get('skip')][:8]
        watch = sorted([x for x in read if not x['side'] and x['rvol'] >= HUGE], key=lambda x: -x['rvol'])[:5]
        got = dict(day=day, built=now.isoformat(timespec='seconds'), late=late, market=round(market, 2), read=len(read),
                   universe=len(rows), picks=picks, wide=wide, watch=[dict(symbol=x['symbol'], rvol=x['rvol'], change=x['change'],
                                                                hold=x['hold'], flow=x['flow']) for x in watch])
        state = dict(self._load())
        if which == '09:30':
            state['early'] = got
        else:
            state = dict(got, early=state.get('early') if (state.get('early') or {}).get('day') == day else None)
        self._save(state)
        self._last_follow = 0.
        self.follow(now)

    def follow(self, now):
        state = dict(self._load())
        broker = self.sm.broker
        m = now.hour*60+now.minute-555
        lists = [('09:40', state.get('picks', []) if state.get('day') == str(now.date()) else [])]
        if (state.get('early') or {}).get('day') == str(now.date()):
            lists.append(('09:30', state['early'].get('picks', [])))
        for read, x in [(r, x) for r, picks in lists for x in picks]:
            if x.get('skip') or x.get('state') in ('TARGET', 'STOP', 'CLOSED', 'NO BREAK', 'GAPPED'):
                continue
            item = dict(segment='NSE_EQ', id=x['id'], kind='stock', instrument='EQUITY', symbol=x['symbol'])
            try:
                a, _ = minute_arrays(broker.history(item, now, minutes=1, lookback_days=1), state['day'])
            except Exception:
                continue
            o, h, l, c = (a[k] for k in 'ohlc')
            done = int(np.max(np.nonzero(np.isfinite(c))[0]))+1 if np.isfinite(c).any() else 0
            c = np.where(np.isfinite(c), c, c[done-1] if done else np.nan)
            o, h, l = (np.where(np.isfinite(z), z, c) for z in (o, h, l))
            spec = READS[read]
            s, k, price, net = walk(o, h, l, c, x['side'] == 'BUY', x['entry'], x['stop'], x.get('target') or spec['target'],
                                    upto=min(done, max(m, 0)), check=spec['check'])
            x.update(state=s, at=clock(k), price=None if price is None else round(float(price), 2), net=net,
                     last=round(float(c[done-1]), 2) if done else None)
        state['followed'] = now.isoformat(timespec='seconds')
        self._save(state)

    def snapshot(self, now=None):
        now = now or datetime.now(IST)
        with self._lock:
            state = json.loads(json.dumps(self._load()))
        out = dict(state, tested=R.OPENING_TEXT, measured=R.OPENING)
        today = str(now.date())
        to_close = max(0, EXIT-(now.hour*60+now.minute-555))

        def guides(picks, left):
            for x in picks:
                if x.get('skip') or x.get('entry') is None:
                    continue
                two = (x.get('target') or 1.) >= 2           # the 09:30 read's tested exit is 2R, the 09:40 read's 1R
                x['guide'] = guide(dict(side=x['side'], entry=x['entry'], stop=x['stop'], target=x.get('target2') if two else x.get('target1'),
                                        target2=None if two else x.get('target2'), state=x.get('state'), net=x.get('net'),
                                        entry_by='11:15', exit_rule='otherwise close at 15:15'),
                                   price=x.get('last'), minutes_left=left if x.get('state') == 'IN TRADE' else None)
        guides(out.get('picks', []), to_close if state.get('day') == today else None)
        if state.get('day') != today:
            out['note'] = ('Today\'s 09:40 list is built at 09:40.' if now.time() < READY else 'Not built yet today.') + \
                          (f" Showing the list of {state['day']}." if state.get('day') else '')
        early = out.get('early') or {}
        if early:
            early.update(tested=R.OPENING_0930_TEXT, measured=R.OPENING_0930)
            guides(early.get('picks', []), to_close if early.get('day') == today else None)
        if early.get('day') != today:
            out['early'] = dict(early, note=('Today\'s 09:30 list is built at 09:30.' if now.time() < EARLY_READY else 'Not built yet today.')
                                + (f" Showing the list of {early['day']}." if early.get('day') else ''),
                                tested=R.OPENING_0930_TEXT, measured=R.OPENING_0930)
        return out
