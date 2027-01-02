"""Back-test of the AI Chart Reader's picture-only zone alerts (Phase 9 standalone mode) on saved Dhan candles.

Written on 19 December 2026, with the rules and the yardstick below fixed before the first run.

What is tested  AI_Chart_Reader/engine/standalone.py, the code the Chart Reader runs when the BharatSignal app gives no
                drawings: swing points of 3 candles each side, support and resistance zones where two or more swing
                points sit within a quarter ATR, and an alert when a completed candle closes through a zone
                (BREAKOUT above a resistance zone or the zone around the price, BREAKDOWN below a support zone or it).
                The module is loaded from its file; nothing in it is changed for the test.
Data            The same as insights/drawing_study.py: 120 F&O shares picked on Oct-Nov 2023 turnover, the five indices
                and the MCX crude oil futures (later months only), fifteen-minute candles built from saved five-minute
                ones.
Walk-forward    A picture shows about WINDOW (120) candles: every REBUILD (4) candles the zones are rebuilt from the last
                120 completed candles only, and the next four candles are judged on their closes. The picture's own
                price error (within a pixel) is not added: this tests the rules on exact prices.
Trades          As the drawing study (insights/drawing_study.trade): entry at the next candle's open in the same session,
                none after 14:45 on NSE; stop 0.5 ATR beyond the zone edge; target 2R (picture zones carry no target);
                exit at the stop, the target or the 15:00 square-off. Costs per round trip, slippage included: 0.04%
                indices, 0.10% shares, 0.05% crude.
Yardstick       On EARLIER (2024-01-01..2025-11-30) a kind WORKS only with 100 or more trades, an average net above zero
                after costs and a profit factor of at least 1.1. LATER (2025-12-01..2026-12-11) is then read once and only
                reported. Kinds that do not work are shown as watch-only with their numbers; no rule is changed after
                seeing them.

RESULTS (run 19 Dec 2026, 129 instruments, about a minute, saved in research/standalone_study/result.json)
    EARLIER: 155,035 trades, 36.6% won, -0.080% of the price per trade after costs, -0.27R, profit factor 0.72.
             BREAKOUT 75,893 trades, -0.095%, PF 0.68; BREAKDOWN 79,142 trades, -0.065%, PF 0.77.
    LATER:   82,288 trades, 36.3% won, -0.085% per trade, PF 0.69 (BREAKOUT 0.64, BREAKDOWN 0.74).
    Neither kind WORKS by the yardstick: both stay watch-only, like the app's own drawing alerts (PF 0.75). No rule was
    changed after these results; a variant chosen now would need a new hold-out period.

    python -m insights.standalone_study [workers]
"""
from __future__ import annotations

import importlib.util
import json
import sys
import time as clock
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np

from insights import drawing_study as DS, retest_study as RS
from insights.config import IST

WINDOW, REBUILD = 120, 4
HOME = RS.folder().parent.parent/'standalone_study'
OUT = HOME/'result.json'
CODE = Path(__file__).resolve().parents[1]/'AI_Chart_Reader'/'engine'/'standalone.py'


def engine():
    spec = importlib.util.spec_from_file_location('chart_reader_standalone', CODE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def alerts(S, items, c, b, end):
    """The picture-only alerts on candles b..end from the zones of items (the window before b)."""
    a = S.atr(items)
    zs = S.zones(S.swings(items), a, items[-1]['c'], 0)
    out = []
    for j in range(b, end+1):
        for z in zs:
            if z['role'] in ('inside', 'resistance') and c[j-1] <= z['high'] < c[j]:
                out.append(('BREAKOUT', 1, j, z['high']))
            if z['role'] in ('inside', 'support') and c[j-1] >= z['low'] > c[j]:
                out.append(('BREAKDOWN', -1, j, z['low']))
    return out, a


def instrument(x):
    S = engine()
    f, shut = DS.candles(x)
    o, h, l, c = (f[k].to_numpy(float) for k in ('open', 'high', 'low', 'close'))
    mins = (f.index.hour*60+f.index.minute).to_numpy()
    day = np.array([d.toordinal() for d in f.index.date])
    arr = (o, h, l, c, mins, day)
    cost = DS.COST[x['instrument']]
    rows, seen, n = [], set(), len(f)
    for b in range(WINDOW, n-1, REBUILD):
        items = [dict(i=i, x=float(i), o=o[k], h=h[k], l=l[k], c=c[k]) for i, k in enumerate(range(b-WINDOW, b))]
        found, a = alerts(S, items, c, b, min(b+REBUILD-1, n-2))
        for kind, d, j, lv in found:
            if (kind, j) in seen:
                continue
            seen.add((kind, j))
            t = DS.trade(f, arr, j, d, lv, a, None, cost, shut)
            if t:
                rows.append(dict(t=f.index[j].isoformat(), sid=x['id'], inst=x['instrument'], layer='picture zones', kind=kind, dir=d, q=0, **t))
    return rows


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
        out[name] = dict(all=DS.stats(part), groups={k: DS.stats([r for r in part if r['kind'] == k]) for k in ('BREAKOUT', 'BREAKDOWN')},
                         by_instrument={k: DS.stats([r for r in part if r['inst'] == k]) for k in DS.COST})
    verdicts = {}
    for k in ('BREAKOUT', 'BREAKDOWN'):
        e, lt = out['EARLIER']['groups'][k], out['LATER']['groups'][k]
        works = e.get('n', 0) >= DS.MIN_TRADES and e.get('avg_net', 0) > 0 and (e.get('pf') or 0) >= DS.MIN_PF
        verdicts[k] = dict(works=works, earlier=e, later=lt,
                           why='works on the earlier period' if works else f"only {e.get('n', 0)} trades on the earlier period"
                           if e.get('n', 0) < DS.MIN_TRADES else 'lost after costs on the earlier period' if e.get('avg_net', 0) <= 0
                           else f"profit factor {e.get('pf')} is below {DS.MIN_PF}")
    result = dict(written=datetime.now(IST).isoformat(timespec='seconds'), instruments=len(todo), tf=DS.TF,
                  rules=dict(window=WINDOW, rebuild=REBUILD, stop_atr=DS.STOP_ATR, target_r=DS.DEFAULT_R, cost_pct=DS.COST,
                             min_trades=DS.MIN_TRADES, min_pf=DS.MIN_PF),
                  periods=dict(EARLIER=DS.EARLIER, LATER=DS.LATER), summary=out, verdicts=verdicts, seconds=round(clock.time()-t0))
    HOME.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=1), 'utf-8')
    return result


if __name__ == '__main__':
    r = run(int(sys.argv[1]) if len(sys.argv) > 1 else 10)
    for name in ('EARLIER', 'LATER'):
        print(name, r['summary'][name]['all'])
        for k, s in r['summary'][name]['groups'].items():
            print('  ', k, s)
    print({k: (v['works'], v['why']) for k, v in r['verdicts'].items()})
