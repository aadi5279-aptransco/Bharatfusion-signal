"""Back-test of the AI Chart Reader's trap and trend-change checks (Phase 10, standalone engine) on saved Dhan candles.

Written on 19 December 2026, with the rules and the yardstick below fixed before the first run.

What is tested  AI_Chart_Reader/engine/signals.py, loaded from its file and run unchanged: BULL / BEAR TRAP, SWEEP HIGH /
                LOW, CHOCH UP / DOWN, BULL / BEAR DIVERGENCE, COMPRESSION BREAKOUT UP / DOWN and EXTENDED. Every check at a
                candle uses that candle and earlier ones only (swing points become known 3 candles after them).
Data            As insights/drawing_study.py and insights/standalone_study.py: 120 F&O shares picked on Oct-Nov 2023 turnover,
                the five indices and the MCX crude futures (later months only), fifteen-minute candles from saved five-minute
                ones; share volume from Dhan (indices carry none, so their divergences are price and RSI only).
Trades          One per check, in its own direction (traps and sweeps are faded, a change of character and a compression
                breakout are followed, a divergence trades the turn, EXTENDED fades the stretch): entry at the next candle's
                open in the same session, none after 14:45 on NSE; stop 0.5 ATR beyond the check's level (the trap's or
                sweep's extreme, the broken swing, the divergence swing, the range edge, the close); target 2R; exit at the
                stop, the target or the 15:00 square-off (insights/drawing_study.trade). Costs per round trip, slippage
                included: 0.04% indices, 0.10% shares, 0.05% crude.
Avoiding traps  The picture-zone breakouts of insights/standalone_study.py (zones from the last 120 candles, rebuilt every 4)
                are split into AVOIDED (an opposing trap or trend check fired on that candle or the 4 before it) and KEPT.
                The check HELPS when, on EARLIER, KEPT averages more than AVOIDED by over two standard errors.
Yardstick       On EARLIER (2024-01-01..2025-11-30) a check WORKS only with 100 or more trades, an average net above zero
                after costs and a profit factor of at least 1.1. LATER (2025-12-01..2026-12-11) is read once and only
                reported. A check that does not work is shown as watch-only with its numbers; no rule is changed after
                seeing them (a variant would need a new hold-out period).

Swing horizon  Written before its run, after the intraday results above were seen (19 Dec 2026), as a separate question:
                do the same checks work over days rather than within a session? Daily candles are built from the same
                five-minute ones (one per session). Entry at the next day's open; stop 0.5 daily ATR beyond the level; target
                2R; exit at the stop, the target or the close of the SWING_HOLD (10th) day. The same costs and yardstick.

RESULTS (run 19 Dec 2026, 129 instruments, saved in research/chart_signals_study/result.json)
    Intraday (15-minute): every check lost after costs on EARLIER (profit factor 0.56 to 0.84) and on LATER (0.56 to 0.76):
        traps and sweeps faded -0.08 to -0.13% a trade, changes of character -0.06 to -0.10%, divergences -0.08%,
        compression breakouts -0.05 to -0.08%, EXTENDED -0.11%. None WORKS.
    Avoiding traps: picture-zone breakouts kept after skipping those with an opposing check did slightly worse than the
        skipped ones (EARLIER -0.083% against -0.072%; LATER -0.086% against -0.083%): it does not help.
    Swing (daily, up to 10 days): BEAR TRAP (bought) WORKS on EARLIER, 1,088 trades, +0.40% a trade, PF 1.20; LATER 780
        trades, +0.10%, PF 1.04. SWEEP LOW (bought) WORKS on EARLIER, 793 trades, +0.29%, PF 1.15; LATER 545, 0.00%,
        PF 1.00. Every other check fails on EARLIER. A long on every day with the same rules lost -0.11% (EARLIER) and
        -0.23% (LATER) a trade, so both beat buying on any day, but their later-year edge is small and not significant
        (about one standard error).
    No rule was changed after these results.

    python -m insights.chart_signals_study [workers]
"""
from __future__ import annotations

import importlib.util
import json
import math
import sys
import time as clock
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np

from insights import drawing_study as DS, retest_study as RS, standalone_study as SS
from insights.config import IST

HOME = RS.folder().parent.parent/'chart_signals_study'
OUT = HOME/'result.json'
CODE = Path(__file__).resolve().parents[1]/'AI_Chart_Reader'/'engine'/'signals.py'
KINDS = ('BULL TRAP', 'BEAR TRAP', 'SWEEP HIGH', 'SWEEP LOW', 'CHOCH UP', 'CHOCH DOWN', 'BULL DIVERGENCE', 'BEAR DIVERGENCE',
         'COMPRESSION BREAKOUT UP', 'COMPRESSION BREAKOUT DOWN', 'EXTENDED')
AVOID_LOOK = 5
SWING_HOLD = 10


def daily(x):
    """One candle per session from the saved five-minute candles."""
    f5 = RS.load(x)
    g = f5.groupby(f5.index.date)
    d = g.agg(open=('open', 'first'), high=('high', 'max'), low=('low', 'min'), close=('close', 'last'), volume=('volume', 'sum'))
    return d


def swing_trade(o, h, l, c, j, d, lv, atr, cost):
    e = j+1
    if e >= len(c):
        return None
    entry, stop = o[e], lv-d*DS.STOP_ATR*atr
    risk = d*(entry-stop)
    if risk <= 0 or risk > DS.MAX_RISK_ATR*atr:
        return None
    tgt = entry+d*DS.DEFAULT_R*risk
    last = min(e+SWING_HOLD-1, len(c)-1)
    px, why = c[last], 'held 10 days'
    for m in range(e, last+1):
        if (l[m] <= stop) if d > 0 else (h[m] >= stop):
            px, why = (o[m] if m > e and ((o[m] <= stop) if d > 0 else (o[m] >= stop)) else stop), 'stop'
            break
        if (h[m] >= tgt) if d > 0 else (l[m] <= tgt):
            px, why = (o[m] if m > e and ((o[m] >= tgt) if d > 0 else (o[m] <= tgt)) else tgt), 'target'
            break
    gross = d*(px-entry)/entry*100
    return dict(entry=round(float(entry), 2), exit=round(float(px), 2), why=why, net=round(gross-cost, 4),
                r=round(d*(px-entry)/risk-cost/100*entry/risk, 3), bars=m-e+1)


def swing_instrument(x):
    SG = module()
    f = daily(x)
    if len(f) < 60:
        return []
    o, h, l, c = (f[k].to_numpy(float) for k in ('open', 'high', 'low', 'close'))
    vol = f['volume'].to_numpy(float)
    v = list(vol) if np.isfinite(vol).mean() > .9 and np.nansum(vol) > 0 else None
    cost = DS.COST[x['instrument']]
    S = SG.series(list(o), list(h), list(l), list(c), v)
    kn = SG.Known(S)
    rows = []
    for j in range(30, len(c)-1):
        for e in SG.events(S, j, kn):
            if not e['dir'] or e.get('level') is None:
                continue
            t = swing_trade(o, h, l, c, j, e['dir'], e['level'], S['atr'][j], cost)
            if t:
                rows.append(dict(t=str(f.index[j]), sid=x['id'], inst=x['instrument'], kind=e['kind'], dir=e['dir'], **t))
    return rows


def module():
    spec = importlib.util.spec_from_file_location('chart_reader_signals', CODE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def instrument(x):
    SG, SA = module(), SS.engine()
    f, shut = DS.candles(x)
    o, h, l, c = (f[k].to_numpy(float) for k in ('open', 'high', 'low', 'close'))
    vol = f['volume'].to_numpy(float) if 'volume' in f else None
    v = list(vol) if vol is not None and np.isfinite(vol).mean() > .9 and np.nansum(vol) > 0 else None
    mins = (f.index.hour*60+f.index.minute).to_numpy()
    day = np.array([d.toordinal() for d in f.index.date])
    arr = (o, h, l, c, mins, day)
    cost = DS.COST[x['instrument']]
    S = SG.series(list(o), list(h), list(l), list(c), v)
    kn = SG.Known(S)
    rows, by_j, n = [], {}, len(f)
    for j in range(30, n-1):
        ev = SG.events(S, j, kn)
        if not ev:
            continue
        by_j[j] = ev
        for e in ev:
            if not e['dir'] or e.get('level') is None:
                continue
            t = DS.trade(f, arr, j, e['dir'], e['level'], S['atr'][j], None, cost, shut)
            if t:
                rows.append(dict(t=f.index[j].isoformat(), sid=x['id'], inst=x['instrument'], kind=e['kind'], dir=e['dir'], **t))
    seen = set()
    for b in range(SS.WINDOW, n-1, SS.REBUILD):
        items = [dict(i=i, x=float(i), o=o[k], h=h[k], l=l[k], c=c[k]) for i, k in enumerate(range(b-SS.WINDOW, b))]
        found, a = SS.alerts(SA, items, c, b, min(b+SS.REBUILD-1, n-2))
        for kind, d, j, lv in found:
            if (kind, j) in seen:
                continue
            seen.add((kind, j))
            t = DS.trade(f, arr, j, d, lv, a, None, cost, shut)
            if t:
                opposed = any(e['dir'] == -d and e['group'] in ('trap', 'trend') for jj in range(j-AVOID_LOOK+1, j+1) for e in by_j.get(jj, []))
                rows.append(dict(t=f.index[j].isoformat(), sid=x['id'], inst=x['instrument'], kind='ZONE ' + kind, dir=d, avoided=opposed, **t))
    return rows


def helps(kept, avoided):
    if not kept.get('n') or not avoided.get('n') or kept.get('se') is None or avoided.get('se') is None:
        return False, 'too few trades to compare'
    gap = kept['avg_net']-avoided['avg_net']
    band = 2*math.sqrt(kept['se']**2+avoided['se']**2)
    return gap > band, f"kept {kept['avg_net']:+.3f}% against avoided {avoided['avg_net']:+.3f}% a trade (difference {gap:+.3f}, two standard errors {band:.3f})"


def run(workers=10):
    t0 = clock.time()
    todo = DS.universe()
    rows = []
    with ProcessPoolExecutor(workers) as pool:
        for i, got in enumerate(pool.map(instrument, todo)):
            rows.extend(got)
            if i % 10 == 9:
                print(f'{i+1} of {len(todo)} instruments, {len(rows)} trades, {clock.time()-t0:.0f} s', flush=True)
    out = {}
    for name, (a, b) in (('EARLIER', DS.EARLIER), ('LATER', DS.LATER)):
        part = [r for r in rows if a <= r['t'][:10] <= b]
        groups = {k: DS.stats([r for r in part if r['kind'] == k]) for k in KINDS}
        zone = [r for r in part if r['kind'].startswith('ZONE')]
        out[name] = dict(groups=groups, by_instrument={k: DS.stats([r for r in part if r['inst'] == k and not r['kind'].startswith('ZONE')]) for k in DS.COST},
                         zones=dict(all=DS.stats(zone), kept=DS.stats([r for r in zone if not r['avoided']]), avoided=DS.stats([r for r in zone if r['avoided']])))
    verdicts = {}
    for k in KINDS:
        e, lt = out['EARLIER']['groups'][k], out['LATER']['groups'][k]
        works = e.get('n', 0) >= DS.MIN_TRADES and e.get('avg_net', 0) > 0 and (e.get('pf') or 0) >= DS.MIN_PF
        verdicts[k] = dict(works=works, earlier=e, later=lt,
                           why='works on the earlier period' if works else f"only {e.get('n', 0)} trades on the earlier period"
                           if e.get('n', 0) < DS.MIN_TRADES else 'lost after costs on the earlier period' if e.get('avg_net', 0) <= 0
                           else f"profit factor {e.get('pf')} is below {DS.MIN_PF}")
    swing_rows = []
    with ProcessPoolExecutor(workers) as pool:
        for got in pool.map(swing_instrument, todo):
            swing_rows.extend(got)
    swing = {}
    for name, (a, b) in (('EARLIER', DS.EARLIER), ('LATER', DS.LATER)):
        part = [r for r in swing_rows if a <= r['t'][:10] <= b]
        swing[name] = {k: DS.stats([r for r in part if r['kind'] == k]) for k in KINDS}
    swing_verdicts = {}
    for k in KINDS:
        e, lt = swing['EARLIER'][k], swing['LATER'][k]
        works = e.get('n', 0) >= DS.MIN_TRADES and e.get('avg_net', 0) > 0 and (e.get('pf') or 0) >= DS.MIN_PF
        swing_verdicts[k] = dict(works=works, earlier=e, later=lt,
                                 why='works on the earlier period' if works else f"only {e.get('n', 0)} trades on the earlier period"
                                 if e.get('n', 0) < DS.MIN_TRADES else 'lost after costs on the earlier period' if e.get('avg_net', 0) <= 0
                                 else f"profit factor {e.get('pf')} is below {DS.MIN_PF}")
    ok, why = helps(out['EARLIER']['zones']['kept'], out['EARLIER']['zones']['avoided'])
    later_ok, later_why = helps(out['LATER']['zones']['kept'], out['LATER']['zones']['avoided'])
    avoid = dict(helps=ok, why=why, later=later_why, later_helps=later_ok,
                 kept_works=bool(out['EARLIER']['zones']['kept'].get('avg_net', 0) > 0 and (out['EARLIER']['zones']['kept'].get('pf') or 0) >= DS.MIN_PF))
    result = dict(written=datetime.now(IST).isoformat(timespec='seconds'), instruments=len(todo), tf=DS.TF,
                  rules=dict(stop_atr=DS.STOP_ATR, target_r=DS.DEFAULT_R, cost_pct=DS.COST, min_trades=DS.MIN_TRADES, min_pf=DS.MIN_PF,
                             avoid_look=AVOID_LOOK, zone_window=SS.WINDOW),
                  periods=dict(EARLIER=DS.EARLIER, LATER=DS.LATER), summary=out, verdicts=verdicts, avoid=avoid,
                  swing=dict(summary=swing, verdicts=swing_verdicts, hold_days=SWING_HOLD), seconds=round(clock.time()-t0))
    HOME.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=1), 'utf-8')
    return result


if __name__ == '__main__':
    r = run(int(sys.argv[1]) if len(sys.argv) > 1 else 10)
    for name in ('EARLIER', 'LATER'):
        print(name)
        for k, s in r['summary'][name]['groups'].items():
            print(f"   {k:26} n={s.get('n', 0):6} win={s.get('win')} net={s.get('avg_net')} pf={s.get('pf')}")
        z = r['summary'][name]['zones']
        print('   zone breakouts: all', z['all'].get('avg_net'), z['all'].get('pf'), '| kept', z['kept'].get('n'), z['kept'].get('avg_net'), z['kept'].get('pf'),
              '| avoided', z['avoided'].get('n'), z['avoided'].get('avg_net'), z['avoided'].get('pf'))
    print({k: (v['works'], v['why']) for k, v in r['verdicts'].items()})
    print('avoid traps:', r['avoid'])
    print('SWING (daily, up to 10 days)')
    for name in ('EARLIER', 'LATER'):
        print(name)
        for k, s in r['swing']['summary'][name].items():
            print(f"   {k:26} n={s.get('n', 0):6} win={s.get('win')} net={s.get('avg_net')} pf={s.get('pf')}")
    print({k: (v['works'], v['why']) for k, v in r['swing']['verdicts'].items()})
