"""Breakout, retest and failed-breakout alerts on candle closes, for every drawing (drawing-engine Phase 4).

Each drawing carries triggers: a direction (+1 up, -1 down), the level on the last completed candle, its slope per
candle (0 for a flat level) and the target the drawing gives for that direction. The level on candle k is
    price + slope * (k - last)
so sloped lines are judged at their value on each candle, never at a fixed price.

BREAKOUT   a candle that CLOSES more than TOL ATR beyond the level, after a close that was not beyond it
           (harmonics call this REVERSAL: the close back out of the reversal zone on the reversal side).
RETEST     within RETEST_WINDOW candles after it, a candle that reaches back to within TOUCH ATR of the level and still
           closes on the breakout side.
FAILED     within RETEST_WINDOW candles after it, a close more than TOL ATR back on the old side: a fake breakout.
After a retest, a failure or the window, the trigger is armed again (a new breakout needs a close back on the old side
first). Wicks never trigger anything. The same functions are used live (insights/drawings.py, the last LOOK candles)
and in the back-test (insights/drawing_study.py), so the alerts shown are the alerts tested.
"""
from __future__ import annotations

TOL = .1
TOUCH = .25
RETEST_WINDOW = 8
LOOK = 16


def level(trigger, last, k):
    return trigger['price'] + trigger.get('slope', 0.) * (k - last)


def crossed(trigger, c, atr, last, k):
    d, tol = trigger['dir'], TOL * atr
    return d * (c[k] - level(trigger, last, k)) > tol and d * (c[k - 1] - level(trigger, last, k - 1)) <= tol


def follow(trigger, c, h, l, atr, broke, last, end):
    """After a breakout on candle `broke`: the first RETEST or FAILED within RETEST_WINDOW candles (up to `end`)."""
    d = trigger['dir']
    tol, touch = TOL * atr, TOUCH * atr
    for k in range(broke + 1, min(end, broke + RETEST_WINDOW) + 1):
        lv = level(trigger, last, k)
        if d * (c[k] - lv) < -tol:
            return dict(kind='FAILED', i=k, level=lv, close=c[k])
        reach = (l[k] <= lv + touch) if d > 0 else (h[k] >= lv - touch)
        if reach and d * (c[k] - lv) > 0:
            return dict(kind='RETEST', i=k, level=lv, close=c[k])
    return None


def scan(trigger, c, h, l, atr, start, end, last, follow_end=None):
    """Events for one trigger: breakouts on candles start..end, each followed up to `follow_end` (default `end`)."""
    first = 'REVERSAL' if trigger.get('kind') == 'reversal' else 'BREAKOUT'
    follow_end = end if follow_end is None else follow_end
    events, k = [], max(start, 1)
    while k <= end:
        if crossed(trigger, c, atr, last, k):
            events.append(dict(kind=first, i=k, level=level(trigger, last, k), close=c[k]))
            f = follow(trigger, c, h, l, atr, k, last, follow_end)
            if f:
                events.append(f)
            k = (f['i'] if f else k + RETEST_WINDOW) + 1
            continue
        k += 1
    return events


def recent(drawings, x, look=LOOK):
    """Alerts in the last `look` completed candles, newest first, for the guide and the Chart Reader."""
    out = []
    start = max(1, x.last - look + 1)
    for d in drawings:
        for tr in d.get('triggers') or []:
            for e in scan(tr, x.c, x.h, x.l, x.atr, start, x.last, x.last):
                up = tr['dir'] > 0
                word = {'BREAKOUT': 'closed above' if up else 'closed below',
                        'REVERSAL': 'reversed up out of' if up else 'reversed down out of',
                        'RETEST': 'came back to and held above' if up else 'came back to and held below',
                        'FAILED': 'fell back below' if up else 'went back above'}[e['kind']]
                out.append(dict(kind=e['kind'], dir=tr['dir'], drawing=d.get('id'), layer=d.get('layer'), name=d.get('name'),
                                at=x.point(e['i'], e['close']), level=round(e['level'], 2), label=tr.get('label'),
                                text=f"{e['kind']}: {x.when(e['i'])} {word} {tr.get('label') or d.get('name')} at "
                                     f"{e['level']:,.2f} (close {e['close']:,.2f})."))
    out.sort(key=lambda a: (-a['at']['t'], a['kind']))
    return out[:10]
