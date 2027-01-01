"""Back-test of the weekly watchlist (smart_money/weekly_watch.py), written down on 1 January 2027 before any result was seen.

  Data      every NSE share of the app's daily panel (splits taken out). EARLIER 1 July 2024 - 30 November 2025 chooses, LATER from 1 December 2025 is read once.
  List      on the last session of each week, the 5 or 10 shares with the highest relative strength that meet the picture.
  Trade     next week (5 sessions) the first day trading above the trigger buys; an open more than 3% above is skipped, a stop touched first cancels. 20 sessions
            at most, 0.5% costs. A share listed again the week after is the same trade. As the other swing setups (own_setups_study.trades).
  As it is  ten shares, above the day's high, stop at the low of the last five sessions, 3R
  Repairs   stop: five-session low, lower band, Super Trend line, 2 or 3 ATR; stage 2 with RS 70 or more, a rising market, or both; 5 or 10 shares; the entry at the
            first touch or after a close above it; target none, 2R or 3R; out on a close under the lower band, under the Super Trend, or neither: 720 versions
  Compared  with every share that trades 6 crore a day or more, and with the ten strongest of them, bought and stopped in the same way, each week counted anew
  REPAIR    a second round, written after the first and before LATER was read, still on EARLIER only: MACD above its signal line, crossed above it in the last five
            sessions, or its histogram rising for three; the list by relative strength, by the calmest share (lowest ATR), or by the nearest to the band; above
            the day's or the week's high; 20, 40 or 60 sessions; stop at the Super Trend line or 3 ATR; with and without the filter; 864 versions

RESULT, average net per cent a trade (trades, won; 95% range), LATER read once on 1 January 2027:
                                                              EARLIER                              LATER
    as it is                                                  -2.29 (343, 32%; -3.6 to -1.0)       -0.99 (257, 40%; -2.5 to +0.5)
    five nearest to the band, above the week's high, 3 ATR,
    out on a close under the band, 3R (chosen)                +0.50 (105, 42%; -1.8 to +2.8)       +0.64 (79, 41%; -1.8 to +3.1)
    ten nearest, 3 ATR, no band exit                          -0.21 (218, 45%)                     +0.33 (167, 43%)
  0 of 405 versions of the first round and 9 of 1,620 of the second were above zero on EARLIER, so the chosen one may be luck; on LATER it was 0.14% a trade behind
  the average share. The ten strongest shares by RS alone, without the picture, did better than the picture's ten in both periods. Watch only.

  python -m insights.weekly_watch_study EARLIER | REPAIR | LATER
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from insights.config import ROOT
from insights.own_setups_study import stats, trades
from insights.smart_money import panel as P, scans as S, weekly_watch as W
from insights.smart_money.study import EARLIER, LATER, market_ok

CHOICE = Path(ROOT)/'smart_money'/'weekly_watch_choice.json'
AS_IS = dict(top=10, stop='low', filter='none', confirm=False, line='none', target=3.)


def ready():
    pn = P.Panel.load(Path(ROOT)/'smart_money'/'panel.npz')
    t = S.everything(pn)
    p = W.parts(t)
    x = t['x']
    frame = lambda a: pd.DataFrame(a, index=x['c'].index, columns=x['c'].columns)
    ok = frame(np.repeat(market_ok(x)['market'].to_numpy()[:, None], len(pn.symbols), 1))
    strong = (t['stage'] == 2) & (t['rs'] >= 70)
    on, tg, low = W.rule(p)
    c = p['c']
    return dict(pn=pn, p=p, on=on, week_high=p['h'].rolling(5, min_periods=3).max().to_numpy(), rank=dict(rs=p['rs'], calm=-p['a14']/c, near=-(c-p['top']).abs()/p['a14']), tg=tg.to_numpy(), arr={k: x[k].to_numpy() for k in 'ohlc'}, mkt=x['market'].to_numpy(), end=W.week_ends(pn.days, False)[:, None],
                filters=dict(none=frame(True), strong=strong, market=ok, both=strong & ok),
                stops=dict(low=low, band=p['bot'], trend=p['line'], atr2=tg-2*p['a14'], atr3=tg-3*p['a14']), lines=dict(none=None, band=p['bot'].to_numpy(), trend=p['line'].to_numpy()))


def go(g, lo, hi, top, stop, flt, confirm, line, targets, on=None, hold=20, by='rs', high='day', gap=5):
    on = g['on'] if on is None else on
    pick = W.best((on & g['filters'][flt]).fillna(False).astype(bool), g['rank'][by], top).to_numpy() & g['end']
    tg = g['tg'] if high == 'day' else g['week_high']
    return trades(g['arr'], pick, tg, g['stops'][stop].to_numpy(), lo, hi, hold=hold, risk=(.5, 15.), gap=gap, line=g['lines'][line], targets=targets, confirm=confirm)


_G = {}


def _job(job):
    if not _G:
        g = ready()
        p = g['p']
        hist, c = p['macd']-p['sig'], p['c']
        base = p['liquid'] & (c > p['mid'])
        for k, v in W.checks(p).items():
            if k != 'momentum':
                base = base & v
        fresh = (hist > 0) & (hist.shift(5) <= 0)
        rising = (hist > hist.shift(1)) & (hist.shift(1) > hist.shift(2)) & (hist.shift(2) > hist.shift(3))
        g['mom'] = dict(above=g['on'], fresh=(base & fresh).fillna(False).astype(bool), rising=(base & rising).fillna(False).astype(bool))
        _G.update(g)
    (mom, by, high, hold, stop, flt, top, line), lo, hi = job
    got = go(_G, lo, hi, top, stop, flt, False, line, (None, 3.), _G['mom'][mom], hold, by, high)
    return [dict(momentum=mom, by=by, over=high, hold=hold, stop=stop, filter=flt, top=top, line=line, target=k or 0., **stats(rows, _G['pn'].days, _G['mkt'])) for k, rows in got.items()]


def repair(lo, hi):
    from concurrent.futures import ProcessPoolExecutor
    from itertools import product
    jobs = [(x, lo, hi) for x in product(('above', 'fresh', 'rising'), ('rs', 'calm', 'near'), ('day', 'week'), (20, 40, 60), ('trend', 'atr3'), ('none', 'strong'), (5, 10), ('none', 'band'))]
    with ProcessPoolExecutor(5) as pool:
        d = pd.DataFrame([r for part in pool.map(_job, jobs, chunksize=12) for r in part])
    ok = d[d.n >= 100].sort_values('mean', ascending=False)
    print(len(d), 'versions,', len(ok), f"with 100+ trades, average {ok['mean'].mean():+.2f}%, {int((ok['mean'] > 0).sum())} above zero")
    print(ok.drop(columns=['how']).head(8).to_string(index=False))
    b = ok.iloc[0]
    c = {k: (b[k].item() if hasattr(b[k], 'item') else b[k]) for k in ('momentum', 'by', 'over', 'hold', 'stop', 'filter', 'top', 'line', 'target')}
    CHOICE.write_text(json.dumps(c), 'utf-8')
    print('chosen', c)


def run(period):
    if period == 'REPAIR':
        days = P.Panel.load(Path(ROOT)/'smart_money'/'panel.npz').days
        return repair(*(int(np.searchsorted(days, d, side=s)) for d, s in zip(EARLIER, ('left', 'right'))))
    g = ready()
    lo, hi = (int(np.searchsorted(g['pn'].days, d, side=s)) for d, s in zip(dict(EARLIER=EARLIER, LATER=LATER)[period], ('left', 'right')))
    say = lambda name, rows: print(f'{name:34}', stats(rows, g['pn'].days, g['mkt']))
    one = lambda c, on=None, gap=5: go(g, lo, hi, c['top'], c['stop'], c['filter'], c['confirm'], c['line'], (c['target'] or None,), on, gap=gap)[c['target'] or None]
    weeks = g['on'].to_numpy()[lo:hi][g['end'][lo:hi, 0]].sum(1)
    print(period, 'weeks', len(weeks), 'shares meeting the picture a week: median', int(np.median(weeks)), 'weeks with none', int((weeks == 0).sum()))
    say('as it is', one(AS_IS))
    liquid = g['p']['liquid'].fillna(False).astype(bool)
    say('each week anew: as it is', one(AS_IS, gap=1))
    say('each week anew: any liquid share', one(dict(AS_IS, top=10**6), liquid, 1))
    say('each week anew: ten strongest', one(AS_IS, liquid, 1))
    # Named before LATER was read: the list on the screen takes the ten nearest to the band and buys above the week's high.
    for name, stop, line in (('on the screen, five-session low', 'low', 'none'), ('on the screen, 3 ATR', 'atr3', 'none')):
        say(name, go(g, lo, hi, 10, stop, 'none', False, line, (3.,), by='near', high='week')[3.])
    if period == 'LATER':
        c = json.loads(CHOICE.read_text('utf-8'))
        print('chosen on EARLIER', c)
        got = _job(((c['momentum'], c['by'], c['over'], c['hold'], c['stop'], c['filter'], c['top'], c['line']), lo, hi))
        return print('chosen', next(x for x in got if x['target'] == c['target']))
    out = []
    for top in (5, 10):
        for stop in g['stops']:
            for flt in g['filters']:
                for confirm in (False, True):
                    for line in g['lines']:
                        for k, rows in go(g, lo, hi, top, stop, flt, confirm, line, (None, 2., 3.)).items():
                            out.append(dict(top=top, stop=stop, filter=flt, confirm=confirm, line=line, target=k or 0., **stats(rows, g['pn'].days, g['mkt'])))
    d = pd.DataFrame(out)
    ok = d[d.n >= 100].sort_values('mean', ascending=False)
    print(len(d), 'versions,', len(ok), f"with 100+ trades, average {ok['mean'].mean():+.2f}%, {int((ok['mean'] > 0).sum())} above zero")
    print(ok.drop(columns=['how']).head(8).to_string(index=False))
    b = ok.iloc[0]
    c = {k: (b[k].item() if hasattr(b[k], 'item') else b[k]) for k in AS_IS}
    print('best of this round', c)


if __name__ == '__main__':
    pd.set_option('display.width', 220, 'display.max_columns', 30)
    run(sys.argv[1])
