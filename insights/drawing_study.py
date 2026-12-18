"""Back-test of the drawing alerts (drawing-engine Phase 4) on saved Dhan five-minute candles.

Written on 18 December 2026, with the rules and the yardstick below fixed before the first run.

Data         research/retest_study/min5: 120 F&O shares (picked on Oct-Nov 2023 turnover, before the test, so later
             winners are not chosen with hindsight), the five indices (NIFTY, BANK NIFTY, SENSEX, FINNIFTY, MIDCAP NIFTY)
             and two MCX crude oil futures (Aug-Dec 2026 only: crude is in LATER only). Fifteen-minute candles are built
             from the five-minute ones, counted from each session's open, as the live link builds them.
Walk-forward Every REBUILD (4) candles the drawings are built from the last WINDOW (300) completed candles only, with the
             live code (insights/drawings.build). The next four candles are judged against them on their closes by the
             live alert rules (insights/drawing_alerts.scan); a breakout is followed for its retest or failure for up to
             RETEST_WINDOW candles, past the next rebuild. Nothing after a candle's close decides anything about it.
Trades       One per alert: BREAKOUT, RETEST and the harmonic REVERSAL (the same layer, direction and candle counted
             once). Entry at the next candle's open, in the same session, with no entry after the session close less
             45 minutes (14:45 on NSE). Stop STOP_ATR (0.5) ATR beyond the level on the alert candle; skipped when the
             entry is more than MAX_RISK_ATR (3) ATR from the stop. Target: the drawing's own target for that direction
             when it is at least 1R away, otherwise 2R. Exit at the stop (first when both are touched in one candle; at
             the open when a candle opens past it), at the target, or at the close of the candle that starts 30 minutes
             before the session close (15:00 on NSE): intraday only.
Costs        Per round trip, slippage included: 0.04% index futures, 0.10% shares, 0.05% crude futures (as
             insights/renko_study.py).
Yardstick    Per layer and alert kind, on EARLIER (2024-01-01..2025-11-30): trades, win rate, average net % of the price,
             average R and profit factor. A group WORKS only with 100 or more trades, an average net above zero after
             costs and a profit factor of at least 1.1 on EARLIER. LATER (2025-12-01..2026-12-11) is then read once and
             only reported. Groups that do not work stay watch-only, with their numbers shown. Quality-score bands are
             reported for information only; no rule or threshold is changed after seeing these results.

RESULTS (run 18 Dec 2026, 129 instruments, 33 minutes, saved in research/drawing_study/result.json)
    EARLIER: 682,734 trades, 36.8% won, -0.076% of the price per trade after costs, -0.22R, profit factor 0.75.
    LATER:   364,019 trades, 36.4% won, -0.081% per trade, profit factor 0.72.
    Every group (each layer x BREAKOUT / RETEST / REVERSAL) lost after costs on EARLIER, profit factor 0.70 to 0.81, and
    again on LATER (0.66 to 0.88), so none WORKS by the yardstick and every alert is shown as watch-only.
    Before costs each group made a little, +0.01% to +0.04% per trade (channel breakouts the most), less than the
    0.04% (indices) and 0.10% (shares) a round trip costs. Indices: -0.024% net per trade on both periods; crude oil
    (later months only): -0.031%. Higher quality scores did not do dependably better. About a third of breakouts failed
    within 8 candles (zones: 62,941 failures for 189,490 breakouts on EARLIER).
    No rule was changed after these results; a variant chosen now would need a new hold-out period.

    python -m insights.drawing_study [workers]
"""
from __future__ import annotations

import hashlib
import json
import sys
import time as clock
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from insights import drawing_alerts as AL, drawings as DR, retest_study as RS
from insights.config import IST
from insights.technical import data as DA

TF, MINUTES = '15m', 15
WINDOW, REBUILD = 300, 4
STOP_ATR, MAX_RISK_ATR, MIN_R, DEFAULT_R = .5, 3., 1., 2.
COST = dict(INDEX=.04, EQUITY=.10, FUTCOM=.05)            # % of the price per round trip, slippage included
EARLIER, LATER = RS.EARLIER, RS.LATER
MIN_TRADES, MIN_PF = 100, 1.1
HOME = RS.folder().parent.parent/'drawing_study'
OUT = HOME/'result.json'
PARTS = HOME/'parts'


def universe():
    out = json.loads((RS.folder().parent/'shares.json').read_text('utf-8'))
    have = {p.name for p in RS.folder().glob('*.npz')}
    rows = [dict(id=str(x['id']), instrument=x['instrument'], symbol=x.get('symbol') or x['id']) for x in out]
    rows = [x for x in rows if RS.name(x) in have]
    for p in RS.folder().glob('MCX-*.npz'):
        rows.append(dict(id=p.stem[4:], instrument='FUTCOM', symbol='CRUDEOIL ' + p.stem[4:]))
    return rows


def _code_key():
    h = hashlib.sha256()
    for mod in (DR, AL, sys.modules[__name__]):
        h.update(Path(mod.__file__).read_bytes())
    from insights import drawing_patterns as DP
    h.update(Path(DP.__file__).read_bytes())
    return h.hexdigest()[:16]


def _item(x):
    return dict(kind='commodity') if x['instrument'] == 'FUTCOM' else dict(segment='IDX_I' if x['instrument'] == 'INDEX' else 'NSE_EQ')


def candles(x):
    f5 = RS.load(x)
    item = _item(x)
    open_, close = DA.hours(item, f5.index[-1].date())
    f = DA.bucket(f5, MINUTES, f5.index[-1]+pd.Timedelta(days=1), open_, close)
    days = sorted(set(f.index.date))
    shut = {d: DA.hours(item, d)[1] for d in days}
    return f, shut


def trade(f, arr, j, d, lv, atr, target, cost, shut):
    """The trade after an alert on candle j: entry at the next open, same session, intraday."""
    o, h, l, c, mins, day = arr
    e = j+1
    if e >= len(c) or day[e] != day[j]:
        return None
    close = shut[f.index[e].date()]
    if mins[e] > close-45:
        return None
    entry = o[e]
    stop = lv-d*STOP_ATR*atr
    risk = d*(entry-stop)
    if risk <= 0 or risk > MAX_RISK_ATR*atr:
        return None
    tgt = target if target is not None and d*(target-entry) >= MIN_R*risk else entry+d*DEFAULT_R*risk
    px, why = None, None
    for m in range(e, len(c)):
        if day[m] != day[e]:
            px, why = c[m-1], 'session end'
            break
        hit_stop = l[m] <= stop if d > 0 else h[m] >= stop
        if hit_stop:
            gap = m > e and (o[m] <= stop if d > 0 else o[m] >= stop)
            px, why = (o[m] if gap else stop), 'stop'
            break
        hit_t = h[m] >= tgt if d > 0 else l[m] <= tgt
        if hit_t:
            gap = m > e and (o[m] >= tgt if d > 0 else o[m] <= tgt)
            px, why = (o[m] if gap else tgt), 'target'
            break
        if mins[m] >= close-30:
            px, why = c[m], 'square-off'
            break
    if px is None:
        return None
    gross = d*(px-entry)/entry*100
    return dict(entry=round(entry, 2), exit=round(px, 2), why=why, net=round(gross-cost, 4),
                r=round(d*(px-entry)/risk-cost/100*entry/risk, 3), bars=m-e+1)


def instrument(args):
    x, key = args
    part = PARTS/f"{x['instrument']}-{x['id']}.json"
    if part.exists():
        try:
            saved = json.loads(part.read_text('utf-8'))
            if saved.get('key') == key:
                return saved['rows'], saved['failed']
        except (OSError, ValueError):
            pass
    f, shut = candles(x)
    o, h, l, c = (f[k].to_numpy(float) for k in ('open', 'high', 'low', 'close'))
    mins = (f.index.hour*60+f.index.minute).to_numpy()
    day = np.array([d.toordinal() for d in f.index.date])
    arr = (o, h, l, c, mins, day)
    cost = COST[x['instrument']]
    rows, failed, seen = [], {}, set()
    n = len(f)
    for b in range(WINDOW, n-1, REBUILD):            # drawings from candles b-WINDOW .. b-1; judged on b .. b+REBUILD-1
        out = DR.build(f.iloc[b-WINDOW:b], TF)
        if out.get('status') != 'READ':
            continue
        last, atr = b-1, out['atr']
        end = min(b+REBUILD-1, n-2)
        for dwg in out['drawings']:
            for tr in dwg.get('triggers') or []:
                for e in AL.scan(tr, c, h, l, atr, b, end, last, follow_end=n-2):
                    if e['kind'] == 'FAILED':
                        day_ = f.index[e['i']].date().isoformat()
                        period = 'EARLIER' if EARLIER[0] <= day_ <= EARLIER[1] else 'LATER' if LATER[0] <= day_ <= LATER[1] else None
                        if period:
                            fk = f"{period}|{dwg['layer']}"
                            failed[fk] = failed.get(fk, 0)+1
                        continue
                    k = (dwg['layer'], e['kind'], tr['dir'], e['i'])
                    if k in seen:
                        continue
                    seen.add(k)
                    t = trade(f, arr, e['i'], tr['dir'], e['level'], atr, tr.get('target'), cost, shut)
                    if t:
                        rows.append(dict(t=f.index[e['i']].isoformat(), sid=x['id'], inst=x['instrument'],
                                         layer=dwg['layer'], kind=e['kind'], dir=tr['dir'],
                                         q=dwg['quality']['score'], **t))
    PARTS.mkdir(parents=True, exist_ok=True)
    tmp = part.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(key=key, rows=rows, failed=failed)), 'utf-8')
    tmp.replace(part)
    return rows, failed


# ---------------------------------------------------------------------------------------------------------- summary
def stats(rows):
    if not rows:
        return dict(n=0)
    net = np.array([r['net'] for r in rows])
    r = np.array([r['r'] for r in rows])
    win, loss = net[net > 0].sum(), -net[net <= 0].sum()
    return dict(n=int(len(net)), win=round(100*float((net > 0).mean()), 1), avg_net=round(float(net.mean()), 4),
                avg_r=round(float(r.mean()), 3), pf=round(float(win/loss), 2) if loss > 0 else None,
                se=round(float(net.std(ddof=1)/np.sqrt(len(net))), 4) if len(net) > 1 else None,
                exits={k: int(sum(1 for x in rows if x['why'] == k)) for k in sorted({x['why'] for x in rows})})


def summarise(rows, failed_by_period):
    out = {}
    for name, (a, b) in (('EARLIER', EARLIER), ('LATER', LATER)):
        part = [r for r in rows if a <= r['t'][:10] <= b]
        groups = {}
        for r in part:
            groups.setdefault(f"{r['layer']} {r['kind']}", []).append(r)
        out[name] = dict(all=stats(part), groups={k: stats(v) for k, v in sorted(groups.items())},
                         by_instrument={k: stats([r for r in part if r['inst'] == k]) for k in COST},
                         quality_bands={k: {band: stats([r for r in v if lo <= r['q'] < hi])
                                            for band, (lo, hi) in (('below 50', (0, 50)), ('50-69', (50, 70)),
                                                                   ('70 and up', (70, 101)))}
                                        for k, v in sorted(groups.items())},
                         failed_breakouts=failed_by_period.get(name, {}))
    return out


def decide(summary):
    """The yardstick written before the run: EARLIER decides, LATER is only reported."""
    verdicts = {}
    for k, s in summary['EARLIER']['groups'].items():
        later = summary['LATER']['groups'].get(k, dict(n=0))
        works = s['n'] >= MIN_TRADES and s['avg_net'] > 0 and (s['pf'] or 0) >= MIN_PF
        why = ('works on the earlier period' if works else
               f"only {s['n']} trades on the earlier period" if s['n'] < MIN_TRADES else
               'lost after costs on the earlier period' if s['avg_net'] <= 0 else
               f"profit factor {s['pf']} is below {MIN_PF}")
        verdicts[k] = dict(works=works, why=why, earlier=s, later=later,
                           later_note=('later year: ' + (f"{later['n']} trades, {later['avg_net']:+.3f}% net per trade, "
                                                         f"PF {later['pf']}" if later.get('n') else 'no trades')))
    for k, s in summary['LATER']['groups'].items():
        if k not in verdicts:
            verdicts[k] = dict(works=False, why='no trades on the earlier period (crude oil has only the later months)',
                               earlier=dict(n=0), later=s, later_note=f"later year: {s['n']} trades")
    return verdicts


def run(workers=10):
    t0 = clock.time()
    key = _code_key()
    todo = universe()
    rows, failed_by_period = [], {}
    with ProcessPoolExecutor(workers) as pool:
        for i, (got, failed) in enumerate(pool.map(instrument, [(x, key) for x in todo])):
            rows.extend(got)
            for fk, n in failed.items():
                period, layer = fk.split('|')
                failed_by_period.setdefault(period, {}).setdefault(layer, 0)
                failed_by_period[period][layer] += n
            if i % 10 == 9:
                print(f'{i+1} of {len(todo)} instruments, {len(rows)} trades, {clock.time()-t0:.0f} s', flush=True)
    summary = summarise(rows, failed_by_period)
    result = dict(written=datetime.now(IST).isoformat(timespec='seconds'), instruments=len(todo), tf=TF,
                  rules=dict(window=WINDOW, rebuild=REBUILD, stop_atr=STOP_ATR, max_risk_atr=MAX_RISK_ATR,
                             min_r=MIN_R, default_r=DEFAULT_R, cost_pct=COST, min_trades=MIN_TRADES, min_pf=MIN_PF),
                  periods=dict(EARLIER=EARLIER, LATER=LATER), summary=summary, verdicts=decide(summary),
                  seconds=round(clock.time()-t0))
    HOME.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, indent=1), 'utf-8')
    return result


def verdicts():
    """The saved verdicts by group ('zones BREAKOUT' ...), or {} before the study has run."""
    try:
        return json.loads(OUT.read_text('utf-8')).get('verdicts') or {}
    except (OSError, ValueError):
        return {}


if __name__ == '__main__':
    r = run(int(sys.argv[1]) if len(sys.argv) > 1 else 10)
    for k, v in r['verdicts'].items():
        e = v['earlier']
        print(f"{k:28s} {'WORKS' if v['works'] else 'no':5s} earlier n={e.get('n')} net={e.get('avg_net')} pf={e.get('pf')} "
              f"| {v['later_note']}")
