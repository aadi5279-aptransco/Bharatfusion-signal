"""Back-test of the strike reading (strike_oi.py) on NIFTY's expired near-week options, five-minute candles with OI.

Data: Dhan's /charts/rollingoption, strikes ATM-4 to ATM+4, nearest expiry, 2024-01-01 to the last session. The strike a
user enters by default is the ATM at that moment, so every five minutes from 09:45 to 14:00 the reading is taken at the
ATM strike of that moment, with what was known then:

  sheet    OI and price of that strike's CE and PE against the previous session's close (same contract)
  recent   the same over the last 30 minutes
  charts   each option's VWAP, 9/21 EMA and 09:15-09:30 range

The Technical Analysis part of the live reading is not in the test (it would need the whole analysis re-run on each
past day). Days after an expiry are left out: the nearest contract changed overnight, so "since yesterday" has no
same-contract close in this data.

The trade: the first side of the day, bought at the next candle's open, the stop and the 1R/2R/3R targets of
strike_oi.premium_levels, stop to entry after T1 and to T1 after T2, out at T3, the stop or 15:15. Costs: brokerage,
taxes and fees, and half a per cent of the premium for the spread (option_math.round_cost).

Variants are chosen on EARLIER only; LATER is read once, after the choice is written below.

RESULT (29 Dec 2026). EARLIER: all ten variants lost, from -3.32% (PF 0.80) to -6.73% (PF 0.60) of the premium a trade; the
live one, first in VARIANTS, -5.81% (-9.73 to -1.89), 362 trades, 20.2% won, PF 0.64. Choice: none; the live setting stays as
it is, marked watch-only. LATER, read once for the record: all ten lost, the live one -5.40% (-10.94 to +0.14), 190 trades,
18.9% won, PF 0.65.

CORRECTED (30 Dec 2026) on repaired candles (see repair()): EARLIER all ten lost, from -1.09% to -3.99%; the live one -3.12% (-6.58 to
+0.34), 361 trades, 26% won, PF 0.78. LATER all ten lost, the live one -3.84% (-9.06 to +1.38), 189 trades, 22% won, PF 0.73.
"""
from __future__ import annotations

import json
import sys
import time as clock
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import IST, ROOT
from insights.technical import option_math as OM, strike_oi as SO

HOME = Path(ROOT)/'technical'/'strike_study'
EARLIER, LATER = ('2024-01-01', '2025-11-30'), ('2025-12-01', '2026-12-16')
STEPS = ['ATM']+[f'ATM{s}{n}' for n in range(1, 5) for s in '+-']
FIELDS = ['open', 'high', 'low', 'close', 'volume', 'oi', 'iv', 'strike', 'spot']
FIRST, LAST_ENTRY, SQUARE = time(9, 45), time(14, 0), time(15, 15)
VARIANTS = [dict(sheet=40, recent=20, charts=20, lean=30), dict(sheet=40, recent=20, charts=20, lean=50),
            dict(sheet=20, recent=40, charts=20, lean=30), dict(sheet=20, recent=40, charts=20, lean=50),
            dict(sheet=0, recent=50, charts=50, lean=30), dict(sheet=0, recent=50, charts=50, lean=50),
            dict(sheet=100, recent=0, charts=0, lean=30), dict(sheet=0, recent=100, charts=0, lean=30),
            dict(sheet=0, recent=0, charts=100, lean=30), dict(sheet=50, recent=50, charts=0, lean=30)]


def lot_on(d):
    """NIFTY's lot size on a day (exchange circulars): 50, then 25 from 26 Apr 2024, 75 from 27 Dec 2024, 65 from 30 Dec 2025."""
    return 50 if d < date(2024, 4, 26) else 25 if d < date(2024, 12, 27) else 75 if d < date(2025, 12, 30) else 65


# ------------------------------------------------------------------------------------------------------------- data
def collect(credentials, until, rate=1., workers=3, progress=print):
    """Dhan serves this endpoint one or two days a request (fromDate to toDate, both included), so Mon-Tue, Wed-Thu and
    Fri are asked separately. Safe to stop and start again: each strike distance is saved as it goes."""
    import threading
    from concurrent.futures import ThreadPoolExecutor
    from insights.data_layer.transport import LIMITS, Bucket, DataError, Transport
    from insights.gap_study import Patience
    HOME.mkdir(parents=True, exist_ok=True)
    wire = Transport(HOME, lambda: credentials, buckets={k: Bucket(min(v, rate)) for k, v in LIMITS.items()})
    patient = Patience(progress)
    last = date.fromisoformat(until)
    spans, a = [], date.fromisoformat(EARLIER[0])
    while a <= last:
        if a.weekday() < 5:
            b = a+timedelta(days=1) if a.weekday() in (0, 2) and a < last else a
            spans.append((a, b))
            a = b
        a += timedelta(days=1)
    count, lock = [0], threading.Lock()

    def one(job):
        kind, step = job
        path = HOME/f'NIFTY_{kind}_{step}.pkl'
        old = pd.read_pickle(path) if path.is_file() else None
        done = set() if old is None else set(old.attrs.get('asked', []))
        parts, asked = ([old] if old is not None else []), sorted(done)
        for i, (a, b) in enumerate(spans):
            if a.isoformat() in done:
                continue
            body = dict(exchangeSegment='NSE_FNO', interval='5', securityId='13', instrument='OPTIDX', expiryFlag='WEEK',
                        expiryCode=1, strike=step, drvOptionType=kind, requiredData=FIELDS, fromDate=a.isoformat(), toDate=b.isoformat())

            def call():
                try:
                    return wire.request('POST', '/charts/rollingoption', body)
                except DataError as exc:
                    if exc.code in ('DH-907', 'DH-905'):
                        return {}
                    raise
            d = ((patient(call) or {}).get('data') or {}).get('ce' if kind == 'CALL' else 'pe') or {}
            if d.get('timestamp'):
                parts.append(pd.DataFrame({k: d[k] for k in FIELDS if k in d},
                                          index=pd.to_datetime(d['timestamp'], unit='s', utc=True).tz_convert(IST)))
            if b < last-timedelta(days=1):
                asked.append(a.isoformat())
            with lock:
                count[0] += 1
                if count[0] % 250 == 0:
                    progress(f'{count[0]} requests')
            if i % 60 == 59 or i == len(spans)-1:
                f = pd.concat(parts) if parts else pd.DataFrame(columns=FIELDS)
                f = f[~f.index.duplicated(keep='last')].sort_index() if len(f) else f
                f.attrs['asked'] = asked
                f.to_pickle(path)
                parts = [f]
        return job
    with ThreadPoolExecutor(workers) as pool:
        for job in pool.map(one, [(k, s) for s in STEPS for k in ('CALL', 'PUT')]):     # Near strikes of both sides first.
            progress(f'{job[0]} {job[1]} done')
    return count[0]


def black(spot, strike, years, sigma, call):
    """Black's price for arrays, no interest: only differences of it are used."""
    from scipy.special import ndtr
    sd = np.maximum(sigma*np.sqrt(years), 1e-6)
    d1 = np.log(spot/strike)/sd+sd/2
    d2 = d1-sd
    c = spot*ndtr(d1)-strike*ndtr(d2)
    return c if call else c-spot+strike


def repair(f, index, expiry, call):
    """Dhan names its past option candles by the distance from the money, so when the index crosses the middle between two strikes
    inside a candle, the open, high and low belong partly to the neighbouring strike (found on 30 Dec 2026: 44% of the candles; in
    those nearly half of the opens were more than 5% off the last close, in the others 0.1%). The strike, the close, the OI
    and the IV are those of the candle's end and stay. The other three are worked out again: the close moved by what Black's
    formula gives for the index's own open, high and low."""
    i = index[['open', 'high', 'low', 'close']].reindex(f.index).to_numpy(float)
    step = lambda x: np.round(x/50)
    mixed = np.isfinite(i).all(1) & (step(i[:, 1]) != step(i[:, 2]))
    ends = pd.Series({pd.Timestamp(d): pd.Timestamp(datetime.combine(e, time(15, 30))) for d, e in expiry.items()})
    local = f.index.tz_localize(None)
    end = pd.DatetimeIndex(ends.reindex(local.normalize()).to_numpy())
    years = np.maximum((end-local).total_seconds().to_numpy(float)-300, 600)/(365*86400)
    sigma = f.iv.to_numpy(float)/100
    ok = mixed & np.isfinite(years) & (sigma > .01) & (sigma < 2)
    k, close = f.strike.to_numpy(float), f.close.to_numpy(float)
    at = lambda n: np.maximum(.05, close+black(i[:, n], k, years, sigma, call)-black(i[:, 3], k, years, sigma, call))
    o, a, b = at(0), at(1), at(2)
    # The same strike's last close, when the candle before exists, is closer to the true open than the formula.
    order = np.lexsort((f.index.asi8, k))
    kk, cc = k[order], close[order]
    follows = np.r_[False, (kk[1:] == kk[:-1]) & (f.index[order][1:]-f.index[order][:-1] == pd.Timedelta(minutes=5))]
    before = np.full(len(f), np.nan)
    before[order] = np.where(follows, np.r_[np.nan, cc[:-1]], np.nan)
    o = np.where(np.isfinite(before), before, o)
    out = f.copy()
    out['open'] = np.where(ok, o, f.open)
    out['high'] = np.where(ok, np.maximum.reduce([o, a, b, close]), f.high)
    out['low'] = np.where(ok, np.minimum.reduce([o, a, b, close]), f.low)
    out['rebuilt'] = ok
    return out


def load(raw=False):
    """Per side: every five-minute candle of every strike, indexed by time, with the strike as a column. Candles that mix two
    strikes are rebuilt (repair()); raw=True gives them as Dhan sent them."""
    out = {}
    for kind in ('CALL', 'PUT'):
        parts = [pd.read_pickle(p) for p in HOME.glob(f'NIFTY_{kind}_*.pkl')]
        f = pd.concat(parts)
        f = f[(f.close > 0) & (f.strike > 0)]
        f = f.reset_index().rename(columns={'index': 'time'})
        f = f.drop_duplicates(['time', 'strike']).set_index('time').sort_index()
        out[kind] = f
    if raw:
        return out
    from insights import retest_study as RS
    from insights.expiry.study import expiry_days
    idx = RS.load(dict(id='13', instrument='INDEX'))
    n = pd.Series(1, index=idx.index).groupby(idx.index.date).sum()
    ends = expiry_days(sorted(d for d, c in n.items() if c >= 60))
    return {kind: repair(f, idx, ends, kind == 'CALL') for kind, f in out.items()}


# ------------------------------------------------------------------------------------------------------------- test
def strike_frames(side, k):
    f = side[side.strike == k]
    return f[['open', 'high', 'low', 'close', 'volume', 'oi']]


def walk(f, entry, lv):
    """Exit price of one bought option along its candles after entry."""
    stop, tg, stage = lv['stop'], lv['targets'], 0
    for t, r in f.iterrows():
        if t.time() >= SQUARE:
            return float(r.open), 'square-off'
        if r.low <= stop:
            return stop, 'stop' if stage == 0 else f'trail after T{stage}'
        while stage < 3 and r.high >= tg[stage]:
            stage += 1
            if stage == 3:
                return tg[2], 'T3'
            stop = entry if stage == 1 else tg[0]
    return (float(f.close.iloc[-1]), 'data ended') if len(f) else (entry, 'no data')


def day_signals(day, ce_all, pe_all, prev_close):
    """Every five-minute reading of one day at the ATM strike of that moment: list of (time, strike, parts)."""
    out = []
    ce_day, pe_day = ce_all[ce_all.index.date == day], pe_all[pe_all.index.date == day]
    if not len(ce_day):
        return out
    spot = ce_day.spot
    step = 50.
    for t in pd.date_range(datetime.combine(day, FIRST, IST), datetime.combine(day, LAST_ENTRY, IST), freq='5min'):
        before = spot[spot.index < t]
        if not len(before):
            continue
        k = round(float(before.iloc[-1])/step)*step
        pc = prev_close.get(k)
        if not pc:
            continue
        hist_ce = strike_frames(ce_all[(ce_all.index < t) & (ce_all.index >= t-pd.Timedelta(days=6))], k)
        hist_pe = strike_frames(pe_all[(pe_all.index < t) & (pe_all.index >= t-pd.Timedelta(days=6))], k)
        c, p = hist_ce[hist_ce.index.date == day], hist_pe[hist_pe.index.date == day]
        if len(c) < 4 or len(p) < 4:
            continue
        parts = {}
        (cc, coi), (pcl, poi) = pc
        parts['sheet'] = SO.sheet_score(float(p.oi.iloc[-1])-poi, float(c.oi.iloc[-1])-coi,
                                        100*(float(c.close.iloc[-1])/cc-1), 100*(float(p.close.iloc[-1])/pcl-1))
        both = c[['close', 'oi']].join(p[['close', 'oi']], lsuffix='_ce', rsuffix='_pe', how='inner')
        w = both.iloc[-SO.RECENT_BARS-1:]
        if len(w) >= 3:
            parts['recent'] = SO.sheet_score(w.oi_pe.iloc[-1]-w.oi_pe.iloc[0], w.oi_ce.iloc[-1]-w.oi_ce.iloc[0],
                                             100*(w.close_ce.iloc[-1]/w.close_ce.iloc[0]-1), 100*(w.close_pe.iloc[-1]/w.close_pe.iloc[0]-1))
        sc, _ = SO.chart_strength(hist_ce)
        sp, _ = SO.chart_strength(hist_pe)
        if sc is not None and sp is not None:
            parts['charts'] = (sc-sp)/2
        out.append((t, k, parts, hist_ce, hist_pe))
    return out


def decide(parts, v):
    used = {k: x for k, x in parts.items() if v[k]}
    total = sum(v[k] for k in used)
    if not total:
        return None
    score = 100*sum(v[k]*x for k, x in used.items())/total
    s = np.sign(parts.get('sheet') or 0) if v['sheet'] else 0
    return 'CE' if score >= v['lean'] and s >= 0 else 'PE' if score <= -v['lean'] and s <= 0 else None


def recent_rows(f, since, day):
    """The rows of `f` (sorted by time) from the start of `since` to the end of `day`: all that one day's test looks at."""
    a = f.index.searchsorted(pd.Timestamp(datetime.combine(since, time(0), IST)))
    return f.iloc[a:f.index.searchsorted(pd.Timestamp(datetime.combine(day+timedelta(days=1), time(0), IST)))]


def run(period, only=None):
    data = load()
    ce_full, pe_full = data['CALL'], data['PUT']
    sessions = sorted(set(ce_full.index.date))
    days = [d for d in sessions if period[0] <= d.isoformat() <= period[1]]
    days = days if only is None else [days[i] for i in only]
    trades = {i: [] for i in range(len(VARIANTS))}
    skipped = dict(after_expiry=0, no_close=0)
    for day in days:
        i = sessions.index(day)
        if i == 0:
            continue
        prev = sessions[i-1]
        since = min(prev, day-timedelta(days=8))                # The readings look back six days at most.
        ce_all, pe_all = recent_rows(ce_full, since, day), recent_rows(pe_full, since, day)
        pce, ppe = ce_all[ce_all.index.date == prev], pe_all[pe_all.index.date == prev]
        last_ce, last_pe = pce[pce.index == pce.index.max()], ppe[ppe.index == ppe.index.max()]
        if not len(last_ce) or not len(last_pe):
            skipped['no_close'] += 1
            continue
        spot = float(last_ce.spot.iloc[0])
        k0 = round(spot/50)*50
        straddle = float(last_ce[last_ce.strike == k0].close.sum()+last_pe[last_pe.strike == k0].close.sum())
        if straddle and straddle/spot < .002:                   # Yesterday was an expiry day: a new contract today.
            skipped['after_expiry'] += 1
            continue
        closes = {}
        for k in set(last_ce.strike) & set(last_pe.strike):
            a, b = last_ce[last_ce.strike == k].iloc[0], last_pe[last_pe.strike == k].iloc[0]
            closes[float(k)] = ((float(a.close), float(a.oi)), (float(b.close), float(b.oi)))
        sig = day_signals(day, ce_all, pe_all, closes)
        lot = lot_on(day)
        for vi, v in enumerate(VARIANTS):
            for t, k, parts, hce, hpe in sig:
                side = decide(parts, v)
                if not side:
                    continue
                src = ce_all if side == 'CE' else pe_all
                f = strike_frames(src[(src.index.date == day) & (src.index >= t)], k)
                if not len(f) or f.index[0] != t:
                    break
                entry = float(f.open.iloc[0])
                hist = hce if side == 'CE' else hpe
                lv = SO.premium_levels(hist, entry, lot, 'NSE', None, chart_stop=True)
                if not lv or entry <= 0:
                    break
                out, why = walk(f, entry, lv)
                cost = OM.round_cost(entry, lot, 'NSE', None)/lot
                trades[vi].append(dict(day=day.isoformat(), at=t.strftime('%H:%M'), side=side, strike=k, entry=entry, exit=out, how=why,
                                       net=(out-entry-cost)/entry, r=(out-entry-cost)/lv['risk_per_unit']))
                break                                           # First side of the day only.
    rows = []
    for vi, v in enumerate(VARIANTS):
        t = pd.DataFrame(trades[vi])
        if not len(t):
            rows.append(dict(v, trades=0))
            continue
        se = t.net.std(ddof=1)/np.sqrt(len(t)) if len(t) > 1 else np.nan
        rows.append(dict(v, trades=len(t), won=round(100*float((t.net > 0).mean()), 1), net=round(100*float(t.net.mean()), 2),
                         low=round(100*float(t.net.mean()-1.96*se), 2), high=round(100*float(t.net.mean()+1.96*se), 2),
                         r=round(float(t.r.mean()), 3), ce=int((t.side == 'CE').sum()), pe=int((t.side == 'PE').sum()),
                         ce_net=round(100*float(t[t.side == 'CE'].net.mean()), 2) if (t.side == 'CE').any() else None,
                         pe_net=round(100*float(t[t.side == 'PE'].net.mean()), 2) if (t.side == 'PE').any() else None,
                         exits=t.how.value_counts().to_dict()))
    return dict(period=period, days=len(days), skipped=skipped, variants=rows, trades={str(i): trades[i][:400] for i in trades})


if __name__ == '__main__':
    what = sys.argv[1] if len(sys.argv) > 1 else 'earlier'
    if what == 'collect':
        from dotenv import dotenv_values
        env = dotenv_values(Path(__file__).resolve().parents[2]/'.env')
        start = clock.monotonic()
        n = collect((env.get('DHAN_CLIENT_ID'), env.get('DHAN_ACCESS_TOKEN')), sys.argv[2] if len(sys.argv) > 2 else LATER[1],
                    rate=float(sys.argv[3]) if len(sys.argv) > 3 else 1.)     # The app shares Dhan's limit: stay well under it.
        print(f'{n} requests in {clock.monotonic()-start:.0f} s')
    else:
        res = run(EARLIER if what == 'earlier' else LATER)
        HOME.mkdir(parents=True, exist_ok=True)
        (HOME/f'{what}.json').write_text(json.dumps(res, default=str, indent=1), 'utf-8')
        print('days', res['days'], 'skipped', res['skipped'])
        for r in res['variants']:
            print(r)
