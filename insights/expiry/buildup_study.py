"""Does heavy call buildup or heavy put buildup tell which way NIFTY goes, and do the OI walls hold? (The user, 29 Dec 2026:
"check for call buildup or put buildup is heavy and analyse the support and resistance and guide the trades accordingly
which way smart money is".)

Rules written before any result was seen.

Data: Dhan's five-minute candles with OI and IV of NIFTY's nearest weekly options at ATM-4 to ATM+4 (strike_oi_study),
EARLIER 2024-01-01 to 2025-11-30 and LATER 2025-12-01 to 2026-12-16. EARLIER chooses; LATER is read once for the choice.
This option data had not been used for an OI rule before; the Expiry tool's card had read NIFTY's LATER prices for its
price rules on 17 Dec 2026. At a moment t only candles that ended by t are used. Expiry days are left out of the trades
(the app buys no options on expiry day) but kept, separately, in the direction test.

Stage 1, direction. Legs: the strikes seen at t (up to nine), CE and PE, against one of three bases:
  day    the previous session's last candle of the same contract (not on the day after an expiry)
  open   today's first five-minute candle
  hour   60 minutes earlier
read three ways (buildup.READINGS: writers, premium, iv), a side when |lean| >= 0.3 or >= 0.6: 18 variants. The first
side of each day between 09:45 and 14:00 is scored by NIFTY's move over the next 60 minutes in that direction (also to
15:15). The variant with the largest |t| of the 60-minute move, on 100 days or more, is chosen; a negative mean means the
crowd reading is wrong way round and the side is flipped. It counts as a real edge only with |t| >= 2.5 (18 tries).

Stage 2, trades with the chosen reading, first signal of the day, ATM option bought at the next candle's open, index stop
and target from buildup.index_levels checked on five-minute closes, out at the next open or at 15:15, costs
option_math.round_cost (fees plus half a per cent for the spread). Three entries:
  now      as soon as the side appears
  bounce   the side appears and the price is within 0.25% of the wall behind it (support for CE, resistance for PE)
  break    the side appears and the close has just crossed the wall ahead (resistance for CE, support for PE)
Pass: 100+ trades, average net > 0 and profit factor >= 1.1 on EARLIER, then the same on LATER.

Round 2 (written after EARLIER's first round, where no entry passed and `bounce` came closest at PF 1.06; LATER still
unread): the same chosen reading and three entries, with the option at the money or one or two strikes in the money (less
of the premium is time value), and either no further check or one other reading on the chosen side: the same reading since
the open, or the writers reading over the last hour. 27 variants, the same pass mark, the highest profit factor chosen.
LATER is then read once: the direction of the reading, and the chosen variant (or the best one, for the record).

Stage 3, the walls themselves. At 10:00 the support is the strike below with the most put OI and the resistance the strike
above with the most call OI. The first time NIFTY touches a strike after that, does it turn back 0.15% (held) or close
0.15% beyond (broke) within 60 minutes? The walls are compared with the other strikes touched on the same side, and walls
still being built (OI up since the open) with walls being cut.

RESULT (29 Dec 2026; LATER read once, after the choice). Nothing passed; the panel is watch-only.
  Direction, EARLIER: best was `hour`, `premium`, 0.6: +0.030% in the next hour, right on 56.8% of 470 days, t 2.34 (under
  the 2.5 asked for 18 tries). LATER: -0.016%, right on 49.0% of 257 days, t -1.30.
  Trades, EARLIER: now 380 trades PF 0.87, bounce 342 PF 1.06, break 222 PF 0.85. Round 2: best bounce one strike in the
  money, 342 trades, 40.4% won, +0.95% (-3.15 to +5.05), PF 1.07; none of 27 passed. LATER, the same variant: 194 trades,
  37.1% won, -0.05% (-5.27 to +5.17), PF 1.00.
  Walls, held of the decided touches: support EARLIER 44.3% against 48.1% for other strikes, LATER 48.4% against 46.0%;
  resistance EARLIER 46.2% against 44.1%, LATER 47.5% against 50.0%. The big OI strikes hold like any other strike.

CORRECTED (30 Dec 2026) on repaired option candles (strike_oi_study.repair): the direction and the walls are the same. Trades, EARLIER:
now PF 0.85, bounce 0.96, break 0.88; best of the 27 again bounce one strike in the money, -0.33% (-4.42 to +3.76), PF 0.98; LATER the
same variant -1.12% (-6.01 to +3.76), PF 0.92. Still nothing passed.

  python -m insights.expiry.buildup_study earlier|later
"""
from __future__ import annotations

import json
import sys
from datetime import time
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import ROOT
from insights.expiry import buildup as BU
from insights.technical import option_math as OM, strike_oi_study as ST

OUT = Path(ROOT)/'expiry'/'study'
EARLIER, LATER = ('2024-01-01', '2025-11-30'), ('2025-12-01', '2026-12-16')
BASES, CUTS = ('day', 'open', 'hour'), (.3, .6)
FIRST, LAST = 6, 57                 # decision after the bar 09:40 (09:45) to the bar 13:55 (14:00): bars known so far
BARS = 75                           # 09:15 to 15:25
SQUARE = 72                         # the 15:15 bar
STEP = 50.


def panels():
    """{day: dict(strikes, spot[75], CE/PE -> oi/close/open/iv arrays [75, strikes])}."""
    data = ST.load()
    out = {}
    split = {}
    for side, f in (('CE', data['CALL']), ('PE', data['PUT'])):
        f = f[(f.index.time >= time(9, 15)) & (f.index.time <= time(15, 25))]
        split[side] = {d: g for d, g in f.groupby(f.index.normalize())}
    for day in sorted(set(split['CE']) & set(split['PE'])):
        c, p = split['CE'][day], split['PE'][day]
        strikes = sorted(set(c.strike) & set(p.strike))
        grid = pd.date_range(day+pd.Timedelta(hours=9, minutes=15), periods=BARS, freq='5min')
        if len(strikes) < 5 or len(set(c.index)) < 60:
            continue
        x = dict(strikes=np.array(strikes))
        x['spot'] = c.groupby(level=0).spot.first().reindex(grid).ffill().to_numpy(float)
        for side, f in (('CE', c), ('PE', p)):
            x[side] = {k: f.pivot(columns='strike', values=k).reindex(index=grid, columns=strikes).to_numpy(float)
                       for k in ('open', 'close', 'oi', 'iv')}
        out[day] = x
    return out


def straddle_share(x):
    """The last ATM straddle of the day as a share of the price: near nothing on an expiry day."""
    i = BARS-1
    while i > 0 and not np.isfinite(x['CE']['close'][i]).any():
        i -= 1
    k = int(np.argmin(np.abs(x['strikes']-x['spot'][i])))
    a, b = x['CE']['close'][i, k], x['PE']['close'][i, k]
    return (a+b)/x['spot'][i] if np.isfinite(a) and np.isfinite(b) else np.nan


def last_row(x, side, key):
    """The last value of each strike in the final half hour (the previous session's close)."""
    return pd.DataFrame(x[side][key][-6:]).ffill().iloc[-1].to_numpy(float)


def legs_at(x, i, base, prev):
    """The legs known after bar i, against the base; [] when the base is missing."""
    if base == 'hour' and i < 12:
        return []
    out = []
    atm = round(x['spot'][i]/STEP)*STEP
    for j, k in enumerate(x['strikes']):
        for side in ('CE', 'PE'):
            now = [x[side][f][i, j] for f in ('oi', 'close', 'iv')]
            if not np.isfinite(now[0]):
                continue
            if base == 'day':
                then = prev.get((side, k)) if prev else None
            else:
                b = 0 if base == 'open' else i-12
                then = [x[side][f][b, j] for f in ('oi', 'close', 'iv')]
            if then is None or not np.isfinite(then[0]):
                continue
            prem = 100*(now[1]/then[1]-1) if then[1] and np.isfinite(then[1]) and np.isfinite(now[1]) else None
            iv = 100*(now[2]/then[2]-1) if np.isfinite(then[2]) and np.isfinite(now[2]) and then[2] > 0 and now[2] > 0 else None
            out.append(BU.leg(side, now[0]-then[0], then[0], prem, iv, (k-atm)/STEP, k))
    return out if len(out) >= 8 else []


def previous(x):
    out = {}
    for side in ('CE', 'PE'):
        v = [last_row(x, side, f) for f in ('oi', 'close', 'iv')]
        for j, k in enumerate(x['strikes']):
            if np.isfinite(v[0][j]):
                out[(side, k)] = [v[0][j], v[1][j], v[2][j]]
    return out


def walls_at(x, i):
    seen = np.isfinite(x['CE']['oi'][i]) & np.isfinite(x['PE']['oi'][i])
    return BU.walls(list(x['strikes'][seen]), list(x['CE']['oi'][i][seen]), list(x['PE']['oi'][i][seen]), x['spot'][i])


def leans(pan, period):
    """One row per day, decision bar, base and reading."""
    days = sorted(pan)
    expiry = {d: straddle_share(pan[d]) < .002 for d in days}
    rows = []
    for n, d in enumerate(days):
        if not period[0] <= str(d.date()) <= period[1]:
            continue
        x = pan[d]
        prev = previous(pan[days[n-1]]) if n and not expiry[days[n-1]] else None
        for i in range(FIRST-1, LAST):
            for base in BASES:
                if base == 'day' and prev is None:
                    continue
                legs = legs_at(x, i, base, prev)
                if not legs:
                    continue
                for r in BU.READINGS:
                    v, ce, pe = BU.lean(legs, r)
                    if v is not None:
                        rows.append((d, i, base, r, v, ce, pe, expiry[d]))
    return pd.DataFrame(rows, columns=['day', 'i', 'base', 'reading', 'lean', 'ce', 'pe', 'expiry'])


def stats(x):
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    if len(x) < 2:
        return dict(n=len(x))
    se = x.std(ddof=1)/np.sqrt(len(x))
    return dict(n=len(x), bps=round(1e4*x.mean(), 2), t=round(x.mean()/se, 2) if se else None, right=round(100*(x > 0).mean(), 1))


def direction(pan, L, base, reading, cut):
    """The first side of each day and NIFTY's move in that direction."""
    f = L[(L.base == base) & (L.reading == reading) & (L.lean.abs() >= cut)].sort_values(['day', 'i']).groupby('day').first().reset_index()
    s = np.sign(f['lean'].to_numpy())
    spot = [pan[d]['spot'] for d in f.day]
    f['side'] = s
    f['m60'] = [a*(p[min(i+12, SQUARE)]/p[i]-1) for a, p, i in zip(s, spot, f.i)]
    f['mclose'] = [a*(p[SQUARE]/p[i]-1) for a, p, i in zip(s, spot, f.i)]
    return f


def stage1(pan, L):
    rows = []
    for base in BASES:
        for r in BU.READINGS:
            for cut in CUTS:
                f = direction(pan, L, base, r, cut)
                if not len(f):
                    continue
                a, b = stats(f.m60), stats(f.mclose)
                rows.append(dict(base=base, reading=r, cut=cut, **a, close_bps=b.get('bps'), close_t=b.get('t'),
                                 up=int((f.side > 0).sum()), down=int((f.side < 0).sum()),
                                 up_bps=stats(f.m60[f.side > 0]).get('bps'), down_bps=stats(f.m60[f.side < 0]).get('bps'),
                                 no_expiry_t=stats(f.m60[~f.expiry]).get('t')))
    return pd.DataFrame(rows)


def lot_on(d):
    return ST.lot_on(d.date())


def one_trade(x, i, side, day, itm=0):
    """The ATM option bought at the open of bar i+1 and its exit, net of costs, or None when it cannot be priced."""
    spot = x['spot'][i]
    s = 1 if side == 'CE' else -1
    j = int(np.argmin(np.abs(x['strikes']-(round(spot/STEP)*STEP-s*itm*STEP))))
    o, c = x[side]['open'][:, j], x[side]['close'][:, j]
    entry = o[i+1]
    if not np.isfinite(entry) or entry < 5:
        return None
    sup, res = walls_at(x, i)
    lv = BU.index_levels(side, spot, sup, res)
    out, how = None, None
    for t in range(i+1, SQUARE):
        p = x['spot'][t]
        hit = 'stop' if s*(p-lv['stop']) <= 0 else 'target' if s*(p-lv['target']) >= 0 else None
        if hit:
            out, how = o[t+1], hit
            if not np.isfinite(out):
                out = c[t]
            break
        if not np.isfinite(c[t]):                    # the strike left the nine kept: out at its last price
            last = c[i+1:t][np.isfinite(c[i+1:t])]
            out, how = (last[-1] if len(last) else None), 'left the window'
            break
    if out is None or not np.isfinite(out):
        last = np.concatenate([[entry], c[i+1:SQUARE]])
        out, how = (o[SQUARE] if np.isfinite(o[SQUARE]) else last[np.isfinite(last)][-1]), how or '15:15'
    lot = lot_on(day)
    cost = OM.round_cost(entry, lot, 'NSE', None)/lot
    return dict(day=str(day.date()), bar=i, side=side, strike=float(x['strikes'][j]), entry=round(entry, 2), exit=round(float(out), 2), how=how,
                net=100*(out-entry-cost)/entry, rr=lv['rr'])


AGREE = dict(none=None, open=('open', 'premium'), writers=('hour', 'writers'))


def trades(pan, L, base, reading, cut, sign, entry, itm=0, agree='none'):
    f = L[(L.base == base) & (L.reading == reading) & (L.lean.abs() >= cut) & ~L.expiry].sort_values(['day', 'i'])
    other = None
    if AGREE[agree]:
        b2, r2 = AGREE[agree]
        o = L[(L.base == b2) & (L.reading == r2)]
        other = dict(zip(zip(o.day, o.i), o['lean']))
    out = []
    for d, g in f.groupby('day'):
        x = pan[d]
        for i, v in zip(g.i, g['lean']):
            side = 'CE' if sign*v > 0 else 'PE'
            if other is not None and other.get((d, i), 0.)*v <= 0:
                continue
            sup, res = walls_at(x, i)
            if entry == 'bounce':
                w = sup if side == 'CE' else res
                if w is None or abs(x['spot'][i]/w-1) > .0025:
                    continue
            if entry == 'break':
                s0, r0 = walls_at(x, i-1)
                w = r0 if side == 'CE' else s0
                if w is None or not (x['spot'][i] > w if side == 'CE' else x['spot'][i] < w):
                    continue
            t = one_trade(x, i, side, d, itm)
            if t:
                out.append(t)
                break
    return pd.DataFrame(out)


def money(t):
    if not len(t):
        return dict(trades=0)
    n = t.net
    se = n.std(ddof=1)/np.sqrt(len(n)) if len(n) > 1 else np.nan
    g, l = n[n > 0].sum(), -n[n < 0].sum()
    return dict(trades=len(n), won=round(100*(n > 0).mean(), 1), net=round(n.mean(), 2), low=round(n.mean()-1.96*se, 2),
                high=round(n.mean()+1.96*se, 2), pf=round(g/l, 2) if l else None, ce=int((t.side == 'CE').sum()), pe=int((t.side == 'PE').sum()),
                exits=t.how.value_counts().to_dict())


def index_bars():
    with np.load(Path(ROOT)/'research'/'retest_study'/'min5'/'IDX-13.npz') as z:
        f = pd.DataFrame({k: z[k] for k in ('high', 'low', 'close')}, index=pd.to_datetime(z['time'], unit='s', utc=True).tz_convert('Asia/Kolkata'))
    return {d: g for d, g in f.groupby(f.index.normalize())}


def stage3(pan, period, decide=8):
    """First touches of strikes after 10:00: did they hold? decide = the 09:55 bar."""
    ix, rows = index_bars(), []
    for d, x in pan.items():
        if not period[0] <= str(d.date()) <= period[1] or d not in ix:
            continue
        b = ix[d].reindex(pd.date_range(d+pd.Timedelta(hours=9, minutes=15), periods=BARS, freq='5min'))
        hi, lo, cl = (b[k].to_numpy(float) for k in ('high', 'low', 'close'))
        spot = x['spot'][decide]
        sup, res = walls_at(x, decide)
        for j, k in enumerate(x['strikes']):
            up = k > spot
            side = 'CE' if up else 'PE'
            if not np.isfinite(x[side]['oi'][decide, j]):
                continue
            t = next((t for t in range(decide+1, 60) if (hi[t] >= k if up else lo[t] <= k)), None)
            if t is None:
                continue
            s, end = (1 if up else -1), None
            for u in range(t, min(t+13, BARS)):
                away = s*(cl[u]/k-1)
                if away >= .0015:
                    end = 'broke'
                    break
                if away <= -.0015 and u > t:
                    end = 'held'
                    break
            o0, o1 = x[side]['oi'][0, j], x[side]['oi'][t-1, j]
            rows.append(dict(day=str(d.date()), side='resistance' if up else 'support', wall=k == (res if up else sup), end=end or 'neither',
                             building=bool(o1 > o0) if np.isfinite(o0) and np.isfinite(o1) else None, away=100*abs(k/spot-1)))
    return pd.DataFrame(rows)


def hold(t):
    d = t[t.end != 'neither']
    return dict(touches=len(t), held=round(100*(d.end == 'held').mean(), 1) if len(d) else None, decided=len(d))


def walls_report(t):
    out = {}
    for s in ('support', 'resistance'):
        g = t[t.side == s]
        out[s] = dict(wall=hold(g[g.wall]), other=hold(g[~g.wall]), wall_building=hold(g[g.wall & (g.building == True)]),   # noqa: E712
                      wall_cut=hold(g[g.wall & (g.building == False)]))                                                      # noqa: E712
    return out


def main(what):
    pan = panels()
    period = EARLIER if what == 'earlier' else LATER
    L = leans(pan, period)
    OUT.mkdir(parents=True, exist_ok=True)
    pd.set_option('display.width', 220, 'display.max_columns', 30)
    choice_file = OUT/'buildup_choice.json'
    res = dict(period=period, days=int(L.day.nunique()))
    if what == 'earlier':
        s1 = stage1(pan, L)
        print(s1.to_string(index=False))
        ok = s1[s1.n >= 100]
        best = ok.loc[ok.t.abs().idxmax()]
        choice = dict(base=best.base, reading=best.reading, cut=float(best['cut']), sign=1 if best.t > 0 else -1, t=float(best.t),
                      edge=bool(abs(best.t) >= 2.5))
        entries = {e: money(trades(pan, L, choice['base'], choice['reading'], choice['cut'], choice['sign'], e)) for e in ('now', 'bounce', 'break')}
        passing = {e: m for e, m in entries.items() if m.get('trades', 0) >= 100 and m['net'] > 0 and (m['pf'] or 0) >= 1.1}
        choice['entry'] = max(passing, key=lambda e: passing[e]['pf']) if passing else None
        rows = [dict(entry=e, itm=m, agree=a, **{k: v for k, v in money(trades(pan, L, choice['base'], choice['reading'], choice['cut'], choice['sign'], e, m, a)).items() if k != 'exits'})
                for e in ('now', 'bounce', 'break') for m in (0, 1, 2) for a in AGREE]
        r2 = pd.DataFrame(rows).sort_values('pf', ascending=False)
        print('\nround 2')
        print(r2.to_string(index=False))
        good = r2[(r2.trades >= 100) & (r2.net > 0) & (r2.pf >= 1.1)]
        top = (good if len(good) else r2[r2.trades >= 100]).iloc[0]
        choice['round2'] = dict(entry=top.entry, itm=int(top.itm), agree=top.agree, passed=bool(len(good)), passing=int(len(good)))
        res['round2'] = rows
        print('\nchoice', choice)
        res.update(stage1=s1.to_dict('records'), choice=choice)
        choice_file.write_text(json.dumps(choice), 'utf-8')
    else:
        choice = json.loads(choice_file.read_text('utf-8'))
        f = direction(pan, L, choice['base'], choice['reading'], choice['cut'])
        res['direction'] = dict(m60=stats(choice['sign']*f.m60), close=stats(choice['sign']*f.mclose),
                                up=stats((choice['sign']*f.m60)[choice['sign']*f.side > 0]), down=stats((choice['sign']*f.m60)[choice['sign']*f.side < 0]))
        print('direction', res['direction'])
        v = choice['round2']
        entries = {f"{v['entry']} itm{v['itm']} agree {v['agree']}": money(trades(pan, L, choice['base'], choice['reading'], choice['cut'], choice['sign'],
                                                                                  v['entry'], v['itm'], v['agree']))}
    for e, m in entries.items():
        print(e, m)
    res['entries'] = entries
    w = walls_report(stage3(pan, period))
    for s, m in w.items():
        print(s, m)
    res['walls'] = w
    (OUT/f'buildup_{what}.json').write_text(json.dumps(res, default=str, indent=1), 'utf-8')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'earlier')
