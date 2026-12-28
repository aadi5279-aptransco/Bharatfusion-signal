"""The 25%-from-the-20-day-average rule held for a week, for the Swing Trades tab (the user's request, 28 December 2026).

Same signal as the 09:30 list (stretch_study.py): a share 25% or more ABOVE the average of its previous 20 closes is a SELL,
25% or more BELOW is a BUY, on the same tradeable shares, with splits and bonuses taken out.

Written before any split by side, stop or target was looked at (the pooled no-stop EARLIER result, 58% won and +0.73%, was known):

  in         the day's open (the live list uses the 09:30 price)
  out        the close of the fifth session, the entry day counting as the first
  costs      0.5% for the round trip
  one trade  a share already in a trade gives no second one until the first is out; without this one long run in a single
             share would be counted many times
  locked     if the exit day closes at a 5/10/20% circuit against the trade, it goes out at the next session's open
  SELL       a short in an ordinary share cannot be held overnight in India, so SELL counts only F&O shares (futures or a PE).
             The F&O list is today's list used for every past day: past members that left are missed. SELL in all other
             shares is reported once as 'not allowed' and never listed.

Variants, each side on its own: no stop; a stop 5%, 8% or 10% from the entry (a gap through it fills at the open; on a day
that touches both, the stop counts first); and each of them with or without taking profit at the 20-day average of the entry
day. Chosen per side on EARLIER (2024-01-01 to 2025-11-30): best average per trade with at least 100 trades for BUY and 40 for
SELL (F&O shares stretch this far rarely). A side is shown as a trade only if its choice has a profit factor of 1.1 or more on
both periods; otherwise it is watch-only. LATER (2025-12-01 to 2026-12-18) is read once for the chosen variant. The no-stop,
overlapping version of LATER was already printed on 21 December by stretch_study.py, so LATER is not completely unseen.

Changed after EARLIER and before LATER was read: the rule above picked 'no stop, profit at the 20-day average' on both sides,
by 0.10 and 0.06 points a trade over the 8% stop, far inside the noise, while its worst trades lost 40% and 45%. The plan is
therefore the best variant WITH a stop (8% on both sides). LATER is read for both; only the stop version can be listed.

  python -m insights.smart_money.stretch_swing_study EARLIER
  python -m insights.smart_money.stretch_swing_study LATER
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from insights.smart_money.stretch_study import END, PANEL, SPLIT, clean, load, signals, summary

SESSIONS = 5
COST = .5
STOPS = (None, 5, 8, 10)
TARGETS = (False, True)          # take profit at the entry day's 20-day average
MIN_TRADES = dict(BUY=100, SELL=40)
MIN_PF = 1.1
BANDS = (5, 10, 20)
CHOICE = Path(PANEL).parent/'stretch_swing_choice.json'


def locked(p, k, j, side):
    """The day closed at a price band against the trade: a SELL cannot be bought back, a BUY cannot be sold."""
    prev, close = p['close'][k-1, j], p['close'][k, j]
    if not (np.isfinite(prev) and np.isfinite(close)) or prev <= 0:
        return False
    day = 100*(close/prev-1)
    if min(abs(abs(day)-b) for b in BANDS) > .15:
        return False
    return (day > 0 and close >= p['high'][k, j]*.9995) if side == 'SELL' else (day < 0 and close <= p['low'][k, j]*1.0005)


def play(p, i, j, side, stop=None, target=None):
    """(net %, exit day index, why) of one trade entered at day i's open. `target` is a price, `stop` a percentage."""
    entry, sign = p['open'][i, j], 1 if side == 'BUY' else -1
    n, last = len(p['days']), i+SESSIONS-1
    if last >= n or not np.isfinite(entry) or entry <= 0:
        return None
    level = entry*(1-sign*stop/100) if stop else None
    out = why = k = None
    for k in range(i, last+1):
        o, h, l = p['open'][k, j], p['high'][k, j], p['low'][k, j]
        if not np.isfinite(o):
            continue
        if level is not None and (l <= level if side == 'BUY' else h >= level):
            out, why = (min(o, level) if side == 'BUY' else max(o, level)), 'stop'
            break
        if target is not None and (h >= target if side == 'BUY' else l <= target):
            out, why = (max(o, target) if side == 'BUY' else min(o, target)), 'target'
            break
    if out is None:
        k, out, why = last, p['close'][last, j], 'week over'
        if locked(p, k, j, side) and k+1 < n and np.isfinite(p['open'][k+1, j]):
            k, out, why = k+1, p['open'][k+1, j], 'locked, out next open'
    if not np.isfinite(out):
        return None
    return 100*sign*(out/entry-1)-COST, k, why


def trades(p, sig, side, stop=None, target=False):
    """One trade at a time per share, in date order."""
    busy, out = {}, []
    for i, j, dev, s in sig:
        if s != side or i <= busy.get(j, -1):
            continue
        ma = p['open'][i, j]/(1+dev)
        got = play(p, i, j, side, stop, ma if target else None)
        if got:
            busy[j] = got[1]
            out.append((i, j, *got))
    return out


def report(p, rows):
    """summary() plus the average win and loss, the worst trade, the exits and a range that resamples whole weeks."""
    x = np.array([r[2] for r in rows])
    s = summary(x)
    if not len(x):
        return s
    weeks = {}
    for r in rows:
        weeks.setdefault(r[0]//SESSIONS, []).append(r[2])
    w, rng = list(weeks.values()), np.random.default_rng(7)
    boot = [np.concatenate([w[q] for q in rng.integers(0, len(w), len(w))]).mean() for _ in range(2000)]
    why = {}
    for r in rows:
        why[r[4]] = why.get(r[4], 0)+1
    s.update(low=round(float(np.percentile(boot, 2.5)), 3), high=round(float(np.percentile(boot, 97.5)), 3), weeks=len(w),
             avg_win=round(float(x[x > 0].mean()), 2) if (x > 0).any() else None, avg_loss=round(float(x[x <= 0].mean()), 2) if (x <= 0).any() else None,
             worst=round(float(x.min()), 1), exits=why)
    return s


def split_sides(p, fno, period):
    """The period's signals: BUY in every share, SELL in F&O shares, and the SELLs that may not be held overnight."""
    isf = np.array([str(s) in fno for s in p['symbols']])
    sig = [s for s in signals(p) if '2024-01-01' <= p['days'][s[0]] <= END and (p['days'][s[0]] <= SPLIT) == (period == 'EARLIER')]
    return dict(BUY=[s for s in sig if s[3] == 'BUY'], SELL=[s for s in sig if s[3] == 'SELL' and isf[s[1]]],
                NOT_ALLOWED=[s for s in sig if s[3] == 'SELL' and not isf[s[1]]])


def choose(p, fno):
    sides = split_sides(p, fno, 'EARLIER')
    table, choice = [], {}
    for side in ('BUY', 'SELL'):
        for stop in STOPS:
            for target in TARGETS:
                r = report(p, trades(p, sides[side], side, stop, target))
                table.append(dict(side=side, stop=stop, target=target, **r))
        fit = [r for r in table if r['side'] == side and r['n'] >= MIN_TRADES[side]]
        choice[side] = max((r for r in fit if r['stop']), key=lambda r: r['mean'], default=None)
        choice[side+' no stop'] = max((r for r in fit if not r['stop']), key=lambda r: r['mean'], default=None)
    return table, choice, report(p, trades(p, sides['NOT_ALLOWED'], 'SELL'))


def later(p, fno, choice):
    sides = split_sides(p, fno, 'LATER')
    return {k: report(p, trades(p, sides[c['side']], c['side'], c['stop'], c['target'])) for k, c in choice.items() if c}


def fno_now():
    """Today's F&O shares from the app's saved Dhan instrument list, in the panel's spelling."""
    from dotenv import load_dotenv
    load_dotenv('.env', override=False)
    from insights.service import InsightsService, _norm
    service = InsightsService()
    service.instruments()
    names = service.fno_symbols() or set()
    return {str(s) for s in load()['symbols'] if _norm(str(s)) in names}


if __name__ == '__main__':
    which = sys.argv[1] if len(sys.argv) > 1 else 'EARLIER'
    panel, shares = clean(load()), fno_now()
    if which == 'EARLIER':
        rows, best, no = choose(panel, shares)
        for r in rows:
            print(r)
        print('NOT ALLOWED (short in an ordinary share, held a week):', no)
        CHOICE.write_text(json.dumps(best), 'utf-8')
        print('CHOSEN', json.dumps(best, indent=1))
    else:
        if not CHOICE.exists():
            raise SystemExit('Run EARLIER first: the variant is chosen there.')
        for side, r in later(panel, shares, json.loads(CHOICE.read_text('utf-8'))).items():
            print('LATER', side, r)
