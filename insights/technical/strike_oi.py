"""Index or Crude Oil + strike: change in OI and price action at one strike, live, as in the user's sheet "Change in OI and price
action at ATM" (NIFTY 25500 | 25500CE actual price beside the put OI change | 25500PE actual price beside the call OI
change).

The sheet's reading: put writers adding OI while the CE price rises points to the CE side; call writers adding OI while
the PE price rises points to the PE side. Four pieces of evidence are weighed, each from -1 (PE) to +1 (CE):

  sheet     the sheet's reading for the day: OI and price at the strike against yesterday's close (Dhan's chain)
  recent    the same reading over the last 30 minutes, from the CE and PE contracts' five-minute candles with OI
  index     the Technical Analysis tab's intraday plan on the index (worked out in the background)
  charts    the strike's own CE and PE charts: price against VWAP, 9 against 21 EMA, break of the 09:15-09:30 range

The verdict is a weighted sum shown with every part. It is a set of written rules, not a trained model, and it has
not been back-tested yet: strike_oi_study.py tests it on Dhan's expired-option candles once they are downloaded. Every
verdict is kept in a journal so its live record builds up.
"""
from __future__ import annotations

import json
import math
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import IST
from insights.technical import option_math as OM, options as OPT

INDEX_IDS = {'NIFTY': '13', 'BANKNIFTY': '25', 'FINNIFTY': '27', 'MIDCPNIFTY': '442', 'SENSEX': '51'}
WEIGHTS = dict(sheet=40, recent=20, index=20, charts=20)
LEAN = 30                    # Score (of 100) needed for a side.
RECENT_BARS = 6              # 30 minutes of five-minute candles.
KEEP = 30                    # Seconds one analysis is reused.
TA_EVERY = 300               # Seconds between background Technical Analysis runs of one index.
TESTED = ('Watch-only: it lost in the back-test. Buying the first verdict of the day on NIFTY\'s weekly options, after costs, '
          'lost 3.1% of the premium a trade from Jan 2024 to Nov 2025 (361 trades, 26% won, profit factor 0.78) and 3.8% from '
          'Dec 2025 to Dec 2026 (189 trades, 22% won, 0.73). All ten settings tried lost in both periods. The index Technical '
          'Analysis part was not in the test (insights/technical/strike_oi_study.py). Every verdict is saved and its live '
          'record is shown below.')


EXPIRY_DAY = ('It is expiry day: no option is bought today, on any expiry. NIFTY options bought on expiry day lost 6.6% and '
              '14.7% of the premium a trade in the two periods of the Expiry tool\'s back-test. The reading stays on for information.')


def _f(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


CRUDE = ('CRUDE', 'CRUDEOIL', 'CRUDEOILM')
CRUDE_TESTED = ('Watch-only: not tested on Crude Oil, because Dhan keeps no prices of expired crude options. On NIFTY the strike reading alone lost money in both '
                'periods; it did better only together with the other tools. Every verdict is saved and its live record is shown below.')


def index_item(name):
    """The Dhan index for an option underlying name (NIFTY, BANK NIFTY, SENSEX ...), or None."""
    key = ''.join(c for c in str(name or '').upper() if c.isalnum())
    canon = OPT.INDEX_OPTIONS.get(key) or (key if key in INDEX_IDS else None)
    if canon not in INDEX_IDS:
        return None
    return dict(segment='IDX_I', id=INDEX_IDS[canon], kind='index', instrument='INDEX', symbol=canon)


def buildup(price_change, oi_change):
    """The usual name for one option's price and OI move together."""
    if price_change is None or oi_change is None or (price_change == 0 and oi_change == 0):
        return '—'
    if oi_change > 0:
        return 'Long buildup' if price_change > 0 else 'Short buildup (writing)'
    if oi_change < 0:
        return 'Short covering' if price_change > 0 else 'Long unwinding'
    return 'Price only'


def sheet_side(put_oi_change, ce_change, call_oi_change, pe_change):
    """The sheet's reading: 'CE', 'PE', 'Both' or None."""
    ce = (put_oi_change or 0) > 0 and (ce_change or 0) > 0
    pe = (call_oi_change or 0) > 0 and (pe_change or 0) > 0
    return 'Both' if ce and pe else 'CE' if ce else 'PE' if pe else None


def tilt(a, b):
    """(a-b)/(|a|+|b|), from -1 to 1; 0 when both are zero or missing."""
    a, b = a or 0., b or 0.
    d = abs(a)+abs(b)
    return (a-b)/d if d else 0.


def sheet_score(put_oi, call_oi, ce_ret, pe_ret):
    """-1..1 from OI changes (contracts) and price returns (%) over one window: the sheet's side counts 60%, the OI
    balance 20% and the price balance 20%."""
    side = sheet_side(put_oi, ce_ret, call_oi, pe_ret)
    s = 1. if side == 'CE' else -1. if side == 'PE' else 0.
    return max(-1., min(1., .6*s+.2*tilt(put_oi, call_oi)+.2*math.tanh(((ce_ret or 0.)-(pe_ret or 0.))/10.)))


def rows_table(ce, pe, idx, day=None):
    """The sheet as a table: one row per completed five-minute candle of `day` (today). ce and pe have close and oi."""
    if not len(ce) or not len(pe):
        return []
    day = day or ce.index[-1].date()
    ce, pe = ce[ce.index.date == day], pe[pe.index.date == day]
    both = ce[['close', 'oi']].join(pe[['close', 'oi']], lsuffix='_ce', rsuffix='_pe', how='inner')
    if idx is not None and len(idx):
        both = both.join(idx[['close']].rename(columns={'close': 'index'}), how='left')
    out, prev = [], None
    for t, r in both.iterrows():
        row = dict(time=t.strftime('%H:%M'), index=_f(r.get('index')), ce=_f(r.close_ce), pe=_f(r.close_pe),
                   ce_oi=_f(r.oi_ce), pe_oi=_f(r.oi_pe))
        if prev:
            row.update(ce_change=round(row['ce']-prev['ce'], 2), pe_change=round(row['pe']-prev['pe'], 2),
                       put_oi_change=row['pe_oi']-prev['pe_oi'], call_oi_change=row['ce_oi']-prev['ce_oi'])
            row['reading'] = sheet_side(row['put_oi_change'], row['ce_change'], row['call_oi_change'], row['pe_change'])
            row['ce_buildup'] = buildup(row['ce_change'], row['call_oi_change'])
            row['pe_buildup'] = buildup(row['pe_change'], row['put_oi_change'])
        out.append(row)
        prev = row
    return out


LIVE = dict(sheet=40, recent=20, charts=20)        # the parts that have a history, as in the back-test


def side_of(parts, weights=LIVE, lean=LEAN):
    """The reading's side from its parts, without the Technical Analysis of the index (strike_oi_study.decide)."""
    used = {k: v for k, v in parts.items() if k in weights and v is not None}
    total = sum(weights[k] for k in used)
    if not total:
        return None
    score, s = 100*sum(weights[k]*v for k, v in used.items())/total, np.sign(parts.get('sheet') or 0)
    return 'CE' if score >= lean and s >= 0 else 'PE' if score <= -lean and s <= 0 else None


def held_sides(fce, fpe, before, day, n=3):
    """The side on each of the last n completed five-minute candles, oldest first. before: ((CE close, CE OI), (PE close, PE OI)) of yesterday."""
    (cc, coi), (pc, poi) = before
    if not all((cc, pc)) or coi is None or poi is None or fce is None or fpe is None:
        return []
    out = []
    times = fce.index[fce.index.date == day].intersection(fpe.index[fpe.index.date == day])[-n:]
    for t in times:
        c, p = fce[fce.index <= t], fpe[fpe.index <= t]
        a, b = c[c.index.date == day], p[p.index.date == day]
        if len(a) < 4 or len(b) < 4:
            continue
        parts = dict(sheet=sheet_score(float(b.oi.iloc[-1])-poi, float(a.oi.iloc[-1])-coi, 100*(float(a.close.iloc[-1])/cc-1), 100*(float(b.close.iloc[-1])/pc-1)))
        w = a[['close', 'oi']].join(b[['close', 'oi']], lsuffix='_ce', rsuffix='_pe', how='inner').iloc[-RECENT_BARS-1:]
        if len(w) >= 3:
            parts['recent'] = sheet_score(w.oi_pe.iloc[-1]-w.oi_pe.iloc[0], w.oi_ce.iloc[-1]-w.oi_ce.iloc[0], 100*(w.close_ce.iloc[-1]/w.close_ce.iloc[0]-1), 100*(w.close_pe.iloc[-1]/w.close_pe.iloc[0]-1))
        sc, sp = chart_strength(c, day)[0], chart_strength(p, day)[0]
        if sc is not None and sp is not None:
            parts['charts'] = (sc-sp)/2
        out.append(side_of(parts))
    return out


def chart_strength(f, day=None):
    """-1..1 for one option's five-minute chart today: above VWAP, 9 EMA above 21 EMA, beyond the 09:15-09:30 range."""
    if f is None or not len(f):
        return None, ['no candles']
    day = day or f.index[-1].date()
    d = f[f.index.date == day]
    if len(d) < 4:
        return None, ['too few candles today']
    vol = d.volume.where(d.volume > 0, 1.)
    typical = (d.high+d.low+d.close)/3
    vwap = float((typical*vol).sum()/vol.sum())
    c = float(d.close.iloc[-1])
    e9, e21 = (float(f.close.ewm(span=s, adjust=False).mean().iloc[-1]) for s in (9, 21))
    orh, orl = float(d.high.iloc[:3].max()), float(d.low.iloc[:3].min())
    parts = [1. if c > vwap else -1., 1. if e9 > e21 else -1., 1. if c > orh else -1. if c < orl else 0.]
    why = [f'{"above" if c > vwap else "below"} its VWAP {vwap:.2f}', f'9 EMA {"above" if e9 > e21 else "below"} 21 EMA',
           'above the 09:15-09:30 high' if c > orh else 'below the 09:15-09:30 low' if c < orl else 'inside the 09:15-09:30 range']
    return sum(parts)/3, why


def premium_levels(f, entry, lot, exchange, spread, chart_stop=False):
    """Stop under the option's last five-minute swing low when it is 1 to 2.5 ATR away, else 1.5 ATR, then made as small as
    expiry/stops.py allows; chart_stop=True keeps the chart's stop with targets 1R, 2R, 3R (the back-test)."""
    tr = pd.concat([f.high-f.low, (f.high-f.close.shift()).abs(), (f.low-f.close.shift()).abs()], axis=1).max(axis=1)
    atr = float(tr.tail(14).mean())
    if not atr or not math.isfinite(atr) or not entry:
        return None
    swing = float(f.low.tail(RECENT_BARS).min())
    stop = swing-OM.MIN_TICK if atr <= entry-swing <= 2.5*atr else entry-1.5*atr
    stop = max(OM.MIN_TICK, round(round(stop/OM.MIN_TICK)*OM.MIN_TICK, 2))
    risk = entry-stop
    if risk <= 0:
        return None
    cost = OM.round_cost(entry, lot, exchange, spread)
    tg = [round(round((entry+k*risk)/OM.MIN_TICK)*OM.MIN_TICK, 2) for k in (1, 2, 3)]
    lv = dict(entry=round(entry, 2), stop=stop, targets=tg, risk_per_unit=round(risk, 2),
                risk_per_lot=round(risk*lot+cost, 0), reward_per_lot=[round((t-entry)*lot-cost, 0) for t in tg],
                rr=[1., 2., 3.], lot=lot, cost_per_lot=round(cost, 0), atr=round(atr, 2),
                model='stop under the last 5-minute swing low of the option (or 1.5 ATR); targets 1R, 2R and 3R')
    if chart_stop:
        return lv
    from insights.expiry import stops as ST
    return dict(ST.two(ST.small(lv)), model='smallest stop that still works: at most 15% of the premium; targets from the option\'s own chart')


class StrikeOI:
    def __init__(self, service, tab, is_open, clock=None):
        self.service, self.tab, self.is_open = service, tab, is_open
        self.clock = clock or (lambda: datetime.now(IST))
        self.lock = threading.Lock()
        self.cache, self.ta, self.ta_running, self.last = {}, {}, set(), {}
        self.ta_gate = threading.Lock()                              # one index after the other: six at once would hold up the page
        self.home = Path(service.root)/'technical'

    # Technical Analysis of the index runs in the background; the latest result is used when it is ready.
    def index_ta(self, symbol):
        with self.lock:
            got = self.ta.get(symbol)
            due = (not got or time.monotonic()-got[0] > TA_EVERY) and symbol not in self.ta_running
            if due:
                self.ta_running.add(symbol)
        if due:
            threading.Thread(target=self._run_ta, args=(symbol,), daemon=True, name='StrikeIndexTA').start()
        return got[1] if got else None

    def _run_ta(self, symbol):
        try:
            with self.ta_gate:
                r = self.tab.analyse(symbol)
            plan = next((p for p in r.get('plans') or [] if p.get('style') == 'intraday'), {}) or {}
            d = r.get('decision') or {}
            summary = dict(side=plan.get('side'), status=plan.get('status'), entry=plan.get('entry'), stop=plan.get('stop'),
                           reason=plan.get('reason') or plan.get('how'), decision=d.get('primary'), built=r.get('built'))
        except Exception as exc:                                     # Shown as unavailable; the other evidence still counts.
            summary = dict(error=type(exc).__name__)
        with self.lock:
            self.ta[symbol] = (time.monotonic(), summary)
            self.ta_running.discard(symbol)

    def analyse(self, index, strike=None, expiry=None, now=None):
        now = (now or self.clock()).astimezone(IST)
        crude = ''.join(c for c in str(index or '').upper() if c.isalnum()) in CRUDE
        item = self._crude(now, expiry) if crude else index_item(index)
        if item is None:
            raise ValueError('Choose NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX or CRUDEOIL.')
        name = item['symbol']
        key = (name, _f(strike), expiry)
        with self.lock:
            hit = self.cache.get(key)
            if hit and time.monotonic()-hit[0] < KEEP:
                return dict(hit[1], index_ta=self.ta.get(name, (0, None))[1] or hit[1].get('index_ta'))
        broker = self.service.broker
        expiries = sorted({str(x)[:10] for x in broker.expiry_list(item) if str(x)[:10] >= now.date().isoformat()})
        if not expiries:
            raise ValueError('Dhan lists no current expiry for ' + name + '.')
        # As on the option cards, an expiry is not picked on its own day (it can still be chosen from the list).
        expiry = expiry if expiry in expiries else next((x for x in expiries if x > now.date().isoformat()), expiries[0])
        chain = broker.option_chain(item, expiry)
        rows = OPT.chain_rows(chain)
        spot = _f((chain or {}).get('last_price'))
        strikes = sorted(rows)
        if crude:                                                    # the chain can quote another month: the strike follows the future behind these options
            fut = broker.history(item, now, 5, 2)
            spot = _f(fut.close.iloc[-1]) if fut is not None and len(fut) else spot
        if not strikes or not spot:
            raise ValueError('The option chain could not be read from Dhan just now; try again.')
        atm = OM.nearest_strike(strikes, spot)
        want = _f(strike) or atm
        if want not in rows:
            near = OM.nearest_strike(strikes, want)
            raise ValueError(f'{name} has no {want:g} strike on the {expiry} expiry; the nearest is {near:g}.')
        ce, pe = rows[want].get('CE') or {}, rows[want].get('PE') or {}
        if not ce.get('security_id') or not pe.get('security_id'):
            raise ValueError(f'The {want:g} CE or PE is missing from the chain.')
        exchange = 'MCX' if crude else 'BSE' if name == 'SENSEX' else 'NSE'
        seg = 'MCX_COMM' if crude else OPT.SEGMENT[exchange]
        kind = 'OPTFUT' if crude else 'OPTIDX'

        def leg(x):
            last, prev = _f(x.get('last_price')), _f(x.get('previous_close_price'))
            oi, poi = _f(x.get('oi')), _f(x.get('previous_oi'))
            return dict(security_id=str(x.get('security_id')), last=last, prev_close=prev, change=round(last-prev, 2) if last and prev else None,
                        change_pct=round(100*(last/prev-1), 2) if last and prev else None, oi=oi, prev_oi=poi,
                        oi_change=oi-poi if oi is not None and poi is not None else None, bid=_f(x.get('top_bid_price')),
                        ask=_f(x.get('top_ask_price')), iv=_f(x.get('implied_volatility')), volume=_f(x.get('volume')))
        c, p = leg(ce), leg(pe)
        day = dict(ce_price=c['last'], ce_change=c['change'], ce_change_pct=c['change_pct'], put_oi_change=p['oi_change'],
                   pe_price=p['last'], pe_change=p['change'], pe_change_pct=p['change_pct'], call_oi_change=c['oi_change'],
                   reading=sheet_side(p['oi_change'], c['change'], c['oi_change'], p['change']),
                   ce_buildup=buildup(c['change'], c['oi_change']), pe_buildup=buildup(p['change'], p['oi_change']))
        parts, why = {}, {}
        parts['sheet'] = sheet_score(p['oi_change'], c['oi_change'], c['change_pct'], p['change_pct'])
        why['sheet'] = (f"Since yesterday: put OI {p['oi_change'] or 0:+,.0f}, CE {c['change_pct'] or 0:+.1f}%; "
                        f"call OI {c['oi_change'] or 0:+,.0f}, PE {p['change_pct'] or 0:+.1f}%. "
                        + ({'CE': 'Put writing with the CE rising: the CE side.', 'PE': 'Call writing with the PE rising: the PE side.',
                            'Both': 'Both sides are being written and both premiums rose: no side.'}.get(day['reading'], 'Neither the CE nor the PE condition holds.')))
        # Five-minute candles of the CE, the PE and the index: the sheet table, the last 30 minutes and the charts.
        table, fce, fpe = [], None, None
        try:
            fce = broker.history(dict(segment=seg, id=c['security_id'], instrument=kind, kind='option'), now, 5, 4, oi=True)
            fpe = broker.history(dict(segment=seg, id=p['security_id'], instrument=kind, kind='option'), now, 5, 4, oi=True)
            try:
                fidx = broker.history(item, now, 5, 2)
            except Exception:
                fidx = None
            table = rows_table(fce, fpe, fidx, now.date())
            w = table[-RECENT_BARS-1:]
            if len(w) >= 3:
                put_oi, call_oi = w[-1]['pe_oi']-w[0]['pe_oi'], w[-1]['ce_oi']-w[0]['ce_oi']
                ce_ret, pe_ret = 100*(w[-1]['ce']/w[0]['ce']-1), 100*(w[-1]['pe']/w[0]['pe']-1)
                parts['recent'] = sheet_score(put_oi, call_oi, ce_ret, pe_ret)
                why['recent'] = (f"Last {5*(len(w)-1)} minutes: put OI {put_oi:+,.0f}, CE {ce_ret:+.1f}%; call OI {call_oi:+,.0f}, "
                                 f"PE {pe_ret:+.1f}%.")
            sc, wc = chart_strength(fce, now.date())
            sp, wp = chart_strength(fpe, now.date())
            if sc is not None and sp is not None:
                parts['charts'] = (sc-sp)/2
                why['charts'] = f"{want:g} CE: {', '.join(wc)}. {want:g} PE: {', '.join(wp)}."
            else:
                why['charts'] = f"Not enough five-minute candles of the {want:g} CE and PE today ({wc[0]} / {wp[0]})."
            if len(table) < 3:
                why['recent'] = f'Too few five-minute candles of the {want:g} CE and PE today: little or no trading at this strike.'
        except Exception as exc:
            why['recent'] = why['charts'] = f'Five-minute candles with OI could not be read from Dhan ({type(exc).__name__}).'
        ta = self.index_ta(name)
        if ta and ta.get('side') in (1, -1):
            wgt = 1. if ta.get('status') in ('Confirmed', 'Developing') else .5 if ta.get('status') == 'Watchlist' else .25
            parts['index'] = ta['side']*wgt
            why['index'] = (f"Technical Analysis of {name}: intraday {'buy' if ta['side'] > 0 else 'sell'} plan, "
                            f"{(ta.get('status') or 'no status').lower()}" + (f" ({ta['decision']})" if ta.get('decision') else '') + '.')
        elif ta and ta.get('error'):
            why['index'] = f'Technical Analysis of {name} failed just now ({ta["error"]}); it is tried again in 5 minutes.'
        elif ta:
            why['index'] = f'Technical Analysis of {name}: no intraday plan now' + (f" ({ta['decision']})." if ta.get('decision') else '.')
            parts['index'] = 0.
        else:
            why['index'] = f'Technical Analysis of {name} is running in the background; it joins the verdict in about half a minute.'
        used = {k: v for k, v in parts.items() if v is not None}
        total = sum(WEIGHTS[k] for k in used)
        score = round(100*sum(WEIGHTS[k]*v for k, v in used.items())/total) if total else 0
        sheet_sign = np.sign(parts.get('sheet') or 0)
        if score >= LEAN and sheet_sign >= 0:
            side, verdict = 'CE', f'Leans CE: {want:g} CE, watch-only'
        elif score <= -LEAN and sheet_sign <= 0:
            side, verdict = 'PE', f'Leans PE: {want:g} PE, watch-only'
        else:
            side = None
            verdict = ('Wait: the sheet reading points the other way' if abs(score) >= LEAN else 'Wait: the evidence is mixed')
        if len(table) < 3 and 'charts' not in parts:
            side, verdict = None, 'Wait: too little trading at this strike today to read it; try a strike nearer the ATM'
        # The user's rule of 18 Dec 2026, as in the Expiry tool: on an index's expiry day no option is bought, on any expiry.
        gate = EXPIRY_DAY if expiries[0] == now.date().isoformat() else None
        held = held_sides(fce, fpe, ((c['prev_close'], c['prev_oi']), (p['prev_close'], p['prev_oi'])), now.date()) if fpe is not None else []
        if side and gate:
            verdict = f'No trade today, expiry day: the reading leans {side}'
        lot = OPT.CRUDE_LOT if crude else self._lot(item, ce if side != 'PE' else pe, want, side or 'CE', expiry)
        when = datetime.fromisoformat(expiry).strftime('%d %b').upper()
        card = None
        if side and not gate:
            x, f = (c, fce) if side == 'CE' else (p, fpe if fce is not None else None)
            entry = x['ask'] or x['last']
            spread = x['ask']-x['bid'] if x['ask'] and x['bid'] else None
            lv = premium_levels(f, entry, lot or 1, exchange, spread) if f is not None and entry else None
            if lv and not lot:                                       # Rupees per lot are unknown until the lot size is.
                lv.update(risk_per_lot=None, risk2_per_lot=None, reward_per_lot=[None]*3, cost_per_lot=None)
            card = dict(style='intraday', side=side, status='Selected', action=f'BUY {side}', contract=f'{name} {when} {want:g} {side}',
                        strike=want, expiry=expiry, premium=x['last'], bid=x['bid'], ask=x['ask'], iv=x['iv'], lot=lot,
                        levels=lv, security_id=x['security_id'], segment=seg, kind='commodity' if crude else 'index', exchange=exchange, underlying=name,
                        underlying_stop=None, square_off=self._square_off(crude, now), tested=CRUDE_TESTED if crude else TESTED)
        out = dict(built=now.isoformat(timespec='seconds'), symbol=name, index=name, strike=want, atm=atm, expiry=expiry,
                   expiries=expiries[:6], spot=spot, ce=c, pe=p, day=day, table=table[-80:], parts={k: round(v, 2) for k, v in used.items()},
                   why=why, weights=WEIGHTS, score=score, lean=LEAN, side=side, verdict=verdict, gate=gate, lot=lot, card=card,
                   options=[card] if card else [], underlying_id=item['id'], underlying_segment=item['segment'], index_ta=ta, held=held,
                   market='LIVE' if self.is_open(item, now) else 'CLOSED', tested=CRUDE_TESTED if crude else TESTED,
                   method=('As in the sheet: put OI change beside the CE price, call OI change beside the PE price. Put '
                           'writing with a rising CE points to the CE; call writing with a rising PE points to the PE. '
                           f'Weights: sheet since yesterday {WEIGHTS["sheet"]}, last 30 minutes {WEIGHTS["recent"]}, '
                           f'Technical Analysis of the index {WEIGHTS["index"]}, the strike\'s CE and PE charts {WEIGHTS["charts"]}. '
                           f'A side needs a score of {LEAN} or more and the sheet reading not against it.'))
        out['record'] = self._journal(out, now)
        with self.lock:
            self.cache = {k: v for k, v in self.cache.items() if time.monotonic()-v[0] < 600}
            self.cache[key] = (time.monotonic(), out)
            if strike is None and expiry is None or want == atm and expiry == next((x for x in expiries if x > now.date().isoformat()), expiries[0]):
                self.last[name] = out
        return out

    def kept(self, index, now=None):
        """The last reading at the ATM strike, made every five minutes in the background, or None when it is too old."""
        from insights.ready import usable
        now = (now or self.clock()).astimezone(IST)
        crude = ''.join(c for c in str(index or '').upper() if c.isalnum()) in CRUDE
        item = dict(kind='commodity') if crude else index_item(index)
        with self.lock:
            r = self.last.get('CRUDEOIL' if crude else item['symbol']) if item else None
        age = usable(r['built'], r['market'], self.is_open(item, now), now, 400) if r else None
        return None if age is None else dict(r, kept=age)

    def _crude(self, now, expiry=None):
        """The MCX future behind the chosen crude options."""
        from insights.expiry.engine import mcx_item
        load = getattr(self.service, 'instruments', None)
        if callable(load):
            load()
        item, why = mcx_item(now, 'CRUDEOIL', expiry)
        if item is None:
            raise ValueError(why)
        return item

    @staticmethod
    def _square_off(crude, now):
        if not crude:
            return '15:15'
        from insights.technical import data as DA
        m = DA.mcx_close(now.date())-15
        return f'{m//60:02d}:{m % 60:02d}'

    def _lot(self, item, leg, strike, side, expiry):
        """Lot size from the app's instrument master, or the copy saved on disk while that one is loading; None if neither has it."""
        try:
            import data as legacy
            master = getattr(legacy, '_MASTER', None)
        except Exception:
            master = None
        masters = [master] if master is not None else [OPT.saved_master(self.service.root)]
        return OPT.lot_size(masters, item, leg.get('security_id'), expiry, strike, side)

    def _journal(self, r, now):
        """Keep a verdict when it changes (or every 15 minutes) and report how earlier verdicts of today did."""
        path = self.home/'strike_oi_journal.json'
        try:
            rows = json.loads(path.read_text('utf-8'))
        except (OSError, ValueError):
            rows = []
        day = now.date().isoformat()
        mine = [x for x in rows if x['day'] == day and x['index'] == r['index'] and x['strike'] == r['strike'] and x['expiry'] == r['expiry']]
        last = mine[-1] if mine else None
        stamp = now.isoformat(timespec='seconds')
        if r['market'] == 'LIVE' and (not last or last['side'] != r['side'] or
                                      (now-datetime.fromisoformat(last['at'])).total_seconds() >= 900):
            rows.append(dict(day=day, at=stamp, index=r['index'], strike=r['strike'], expiry=r['expiry'], side=r['side'],
                             score=r['score'], spot=r['spot'], ce=r['ce']['last'], pe=r['pe']['last']))
            try:
                self.home.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(rows[-3000:]), 'utf-8')
            except OSError:
                pass
            mine = mine+[rows[-1]]
        out = []
        for x in mine[-12:]:
            px = r['ce']['last'] if x['side'] == 'CE' else r['pe']['last'] if x['side'] == 'PE' else None
            was = x['ce'] if x['side'] == 'CE' else x['pe'] if x['side'] == 'PE' else None
            out.append(dict(at=x['at'][11:16], side=x['side'], score=x['score'], spot=x['spot'], premium=was, now=px,
                            move_pct=round(100*(px/was-1), 1) if px and was else None))
        return out
