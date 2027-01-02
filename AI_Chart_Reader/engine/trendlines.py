"""The Trendlines button: every kind of trendline on one chart, the support and resistance they give, and the direction.

Works on any list of completed candles (o, h, l, c): Dhan's when the picture was matched to the BharatSignal app, else the candles
read off the picture. The rules are fixed and were not fitted to any result:

  swings      main swings are the highest high or lowest low of 5 candles each side, short-term ones of 2 candles each side
  lines       through two swing lows (support) or two swing highs (resistance) at least 5 candles apart, with no close between
              them more than a tenth of the ATR beyond the line. All slopes count: an uptrend line, a downtrend line, falling support,
              rising resistance and flat lines. For the main and the short-term swings the line with the best score is kept:
              touches, length, how recent it is and how cleanly price respected it
  break       a close more than a tenth of the ATR beyond the line. A break of the last 20 candles that still holds is kept, because
              the line now works from its other side: broken resistance is support, broken support is resistance
  shape       the main support and resistance lines together: a channel when they run side by side, a wedge or triangle when they
              close in, a broadening shape when they open up
  regression  the straight line that fits the last 100 closes best, with a band two standard deviations wide
  levels      flat zones where at least two swings met within a third of the ATR
  S and R     every line's price at the newest candle and every zone, merged when closer than a third of the ATR, nearest first
  direction   points for and against: the main swings 2, a main line that holds 1, a line broken in the last 20 candles 2, the shape 1,
              the regression line 1, each higher timeframe 1. Three or more points one way is UP or DOWN, else SIDEWAYS
"""
from __future__ import annotations

MAIN, SHORT = 5, 2
MIN_CANDLES = 30
TOL, TOUCH, JOIN = .1, .25, .35            # ATR
GAP, RECENT, LOOK, FIT = 5, 20, 8, 100      # candles, candles, swings, candles
NEAR = 10.                                  # ATR: lines further from the price are left out
FLAT = .02                                  # ATR a candle: less slope than this is a flat line
# insights/trendline_study.py, run 31 Dec 2026 with these rules: 84,113 readings of 15-minute charts. After UP the price was higher a session later 50%
# of the time (Jan 2024 to Nov 2025) and 47% (since), after DOWN lower 49% and 49%; the average move was no better than that of all readings.
TESTED = ('The direction says what the chart shows now, not what comes next: on 84,113 past readings it was right a session later only 47 to 50% of the time. '
          'Closes through trendlines lost after costs in an earlier test. Use the lines as places to watch, not as a buy or sell signal.')


def fmt(v):
    return f'{v:,.2f}'.rstrip('0').rstrip('.')


def atr(c, n=14):
    trs = [max(b['h']-b['l'], abs(b['h']-a['c']), abs(b['l']-a['c'])) for a, b in zip(c, c[1:])][-n:]
    return sum(trs)/len(trs) if trs else 0.


def swings(c, k):
    out = []
    for i in range(k, len(c)-k):
        left, right = c[i-k:i], c[i+1:i+k+1]
        if c[i]['h'] > max(x['h'] for x in left) and c[i]['h'] >= max(x['h'] for x in right):
            out.append(('H', i, c[i]['h']))
        if c[i]['l'] < min(x['l'] for x in left) and c[i]['l'] <= min(x['l'] for x in right):
            out.append(('L', i, c[i]['l']))
    return out


def _line(c, a, kind, A, B, touches):
    """One line through two swings, with its touches, its break and its score; None when price closed through it between them."""
    (_, i1, p1), (_, i2, p2) = A, B
    s, n = (1 if kind == 'L' else -1), len(c)
    slope = (p2-p1)/(i2-i1)
    at = lambda i: p1+slope*(i-i1)
    if any(s*(c[i]['c']-at(i)) < -TOL*a for i in range(i1, i2+1)):
        return None
    brk = next((i for i in range(i2+1, n) if s*(c[i]['c']-at(i)) < -TOL*a), None)
    if brk is not None and (n-1-brk > RECENT or any(s*(c[i]['c']-at(i)) > TOL*a for i in range(brk+1, n))):
        return None                                                          # an old break, or one that failed
    end = brk if brk is not None else n-1
    hit = {i for k, i, p in touches if k == kind and i1 <= i <= end and abs(p-at(i)) <= TOUCH*a} | {i1, i2}
    wick = sum(1 for i in range(i1, i2+1) if s*((c[i]['l'] if kind == 'L' else c[i]['h'])-at(i)) < -TOL*a)
    now = at(n-1)
    if abs(now-c[-1]['c']) > NEAR*a or now <= 0:
        return None
    score = min(len(hit), 5)*8+20*min(1., (end-i1)/80)+(20 if n-1-i2 <= 40 else 10 if n-1-i2 <= 120 else 0)+(20 if not wick else 10 if wick <= 2 else 0)
    retest = brk is not None and any((c[i]['h'] >= at(i)-TOUCH*a if kind == 'L' else c[i]['l'] <= at(i)+TOUCH*a) for i in range(brk+1, n))
    return dict(kind=kind, i1=i1, p1=p1, i2=i2, p2=p2, slope=slope, now=now, next=now+slope, broken=brk, retested=retest, touches=len(hit), score=round(score))


def _name(kind, slope, a):
    if abs(slope) < FLAT*a:
        return 'Flat support line' if kind == 'L' else 'Flat resistance line'
    return {('L', True): 'Uptrend line', ('L', False): 'Falling support line', ('H', False): 'Downtrend line', ('H', True): 'Rising resistance line'}[kind, slope > 0]


def lines(c, a, main, short):
    out = []
    for scale, sw in (('Main', main), ('Short-term', short)):
        for kind in ('L', 'H'):
            pts = [s for s in sw if s[0] == kind][-LOOK:]
            got = [x for i, A in enumerate(pts) for B in pts[i+1:] if B[1]-A[1] >= GAP for x in [_line(c, a, kind, A, B, short)] if x]
            for group in ([x for x in got if x['broken'] is None], [x for x in got if x['broken'] is not None]):
                if not group:
                    continue
                x = max(group, key=lambda x: (x['score'], x['i2']))
                if any(y['kind'] == kind and abs(y['now']-x['now']) <= .2*a and abs(y['slope']-x['slope']) <= .02*a for y in out):
                    continue                                                 # the short-term line is the main one
                up = kind == 'L'
                x['scale'], x['name'] = scale, f'{scale} {_name(kind, x["slope"], a).lower()}'
                x['role'] = ('support' if up else 'resistance') if x['broken'] is None else ('resistance' if up else 'support')
                word = 'below' if up else 'above'
                x['status'] = 'HOLDS' if x['broken'] is None else 'BROKEN, RETESTED' if x['retested'] else 'BROKEN'
                x['text'] = (f"{x['name']} at {fmt(x['now'])}, {x['touches']} touches. A close {word} {fmt(x['next'])} breaks it." if x['broken'] is None else
                             f"{x['name']} was broken {len(c)-1-x['broken'] or 'on this'} candle{'s' if len(c)-1-x['broken'] != 1 else ''}{' ago' if len(c)-1-x['broken'] else ''}"
                             f"{' and retested' if x['retested'] else ''}. It is {x['role']} at {fmt(x['now'])} now.")
                out.append(x)
    return out


def shape(got, a, n):
    lo = next((x for x in got if x['kind'] == 'L' and x['scale'] == 'Main' and x['broken'] is None), None)
    hi = next((x for x in got if x['kind'] == 'H' and x['scale'] == 'Main' and x['broken'] is None), None)
    if not lo or not hi or hi['now'] <= lo['now']:
        return None
    start = max(lo['i1'], hi['i1'])
    back = n-1-start
    before = (hi['now']-hi['slope']*back)-(lo['now']-lo['slope']*back)
    now = hi['now']-lo['now']
    if back < 2*GAP or before <= 0:
        return None
    flat = lambda x: abs(x['slope']) < FLAT*a
    ratio = now/before
    tilt = 1 if lo['slope']+hi['slope'] > 2*FLAT*a else -1 if lo['slope']+hi['slope'] < -2*FLAT*a else 0
    if ratio > 1.3:
        name, lean = 'Broadening shape', 0
    elif ratio >= .75:
        name, lean = {1: 'Rising channel', -1: 'Falling channel', 0: 'Sideways channel'}[tilt], tilt
    elif flat(hi) and lo['slope'] > 0:
        name, lean = 'Ascending triangle', 0
    elif flat(lo) and hi['slope'] < 0:
        name, lean = 'Descending triangle', 0
    elif lo['slope'] > 0 > hi['slope']:
        name, lean = 'Symmetrical triangle', 0
    else:
        name, lean = 'Rising wedge' if tilt > 0 else 'Falling wedge' if tilt < 0 else 'Narrowing range', 0
    return dict(name=name, lean=lean, low=lo['now'], high=hi['now'], text=f"{name}: {fmt(lo['now'])} to {fmt(hi['now'])}. A close outside it ends it.")


def regression(c, a):
    y = [x['c'] for x in c[-FIT:]]
    n = len(y)
    mx, my = (n-1)/2, sum(y)/n
    sxx = sum((i-mx)**2 for i in range(n))
    slope = sum((i-mx)*(v-my) for i, v in enumerate(y))/sxx
    res = [v-(my+slope*(i-mx)) for i, v in enumerate(y)]
    tot = sum((v-my)**2 for v in y)
    r2 = 1-sum(v*v for v in res)/tot if tot else 0.
    sd = (sum(v*v for v in res)/n)**.5
    mid = my+slope*(n-1-mx)
    lean = 0 if r2 < .4 or abs(slope*n) < 2*a else 1 if slope > 0 else -1
    word = {1: 'rising', -1: 'falling', 0: 'no clear slope'}[lean]
    return dict(i1=len(c)-n, p1=my-slope*mx, slope=slope, mid=mid, band=2*sd, r2=round(r2, 2), lean=lean, candles=n, text=f'Best-fit line of the last {n} closes: {word}, now {fmt(mid)}, band {fmt(mid-2*sd)} to {fmt(mid+2*sd)}.')


def zones(sw, a):
    out = []
    for kind, i, p in sorted(sw, key=lambda s: s[2]):
        if out and p-out[-1][-1][2] <= JOIN*a and p-out[-1][0][2] <= 2*JOIN*a:
            out[-1].append((kind, i, p))
        else:
            out.append([(kind, i, p)])
    return [dict(low=z[0][2], high=z[-1][2], mid=(z[0][2]+z[-1][2])/2, touches=len(z), first=min(s[1] for s in z)) for z in out if len(z) >= 2]


def ladder(price, a, got, flat, reg):
    """({'support': [...], 'resistance': [...]}), nearest first, at most three each."""
    rows = [dict(price=x['now'], why=x['name'].lower() if x['broken'] is None else 'broken '+x['name'].lower(), touches=x['touches'], score=x['score']) for x in got]
    rows += [dict(price=z['mid'], why=f"flat zone with {z['touches']} swings", touches=z['touches'], score=20+8*min(z['touches'], 5)) for z in flat]
    rows += [dict(price=reg['mid']+s*reg['band'], why='edge of the best-fit band', touches=0, score=20) for s in (-1, 1)] if reg['lean'] else []
    out = {}
    for side, s in (('support', -1), ('resistance', 1)):
        near = sorted((r for r in rows if s*(r['price']-price) > 0 and abs(r['price']-price) <= NEAR*a), key=lambda r: abs(r['price']-price))
        merged = []
        for r in near:
            if merged and abs(r['price']-merged[-1]['price']) <= JOIN*a:
                m = merged[-1]
                m['why'] += ' and '+r['why']
                m['touches'], m['score'] = m['touches']+r['touches'], m['score']+r['score']//2
            else:
                merged.append(dict(r))
        out[side] = [dict(price=round(r['price'], 2), why=r['why'], strength='strong' if r['score'] >= 80 else 'medium' if r['score'] >= 50 else 'weak', away_pct=round(100*(r['price']/price-1), 2))
                     for r in merged[:3]]
    return out


def direction(main, got, form, reg, higher, price):
    votes = []
    hs, ls = [s[2] for s in main if s[0] == 'H'][-2:], [s[2] for s in main if s[0] == 'L'][-2:]
    if len(hs) == 2 and len(ls) == 2:
        if hs[1] > hs[0] and ls[1] > ls[0]:
            votes.append((2, f'Higher high {fmt(hs[1])} and higher low {fmt(ls[1])}'))
        elif hs[1] < hs[0] and ls[1] < ls[0]:
            votes.append((-2, f'Lower high {fmt(hs[1])} and lower low {fmt(ls[1])}'))
        else:
            votes.append((0, 'The main highs and lows do not agree'))
    for x in got:
        up = x['kind'] == 'L'
        if x['broken'] is not None:
            votes.append(((-2 if up else 2) if x['scale'] == 'Main' else (-1 if up else 1), f"{x['name']} was broken {'downwards' if up else 'upwards'}"))
        elif x['scale'] == 'Main' and (x['slope'] > 0) == up:
            votes.append((1 if up else -1, f"{x['name']} holds"))
    if form and form['lean']:
        votes.append((form['lean'], form['name']))
    if reg['lean']:
        votes.append((reg['lean'], f"Best-fit line is {'rising' if reg['lean'] > 0 else 'falling'}"))
    for tf, t in (higher or {}).items():
        if t:
            votes.append((1 if t > 0 else -1, f"{tf} trend is {'up' if t > 0 else 'down'}"))
    total = sum(v for v, _ in votes)
    word = 'UP' if total >= 3 else 'DOWN' if total <= -3 else 'SIDEWAYS'
    return dict(word=word, points=total, strong=abs(total) >= 5, votes=[dict(points=v, text=t) for v, t in votes])


def analyse(candles, higher=None, tf=None, source=None):
    c = [x for x in candles or [] if all(isinstance(x.get(k), (int, float)) for k in 'ohlc')]
    if len(c) < MIN_CANDLES:
        return dict(status='DATA INSUFFICIENT', reason=f'{len(c)} completed candles; {MIN_CANDLES} are needed.')
    a = atr(c)
    if a <= 0:
        return dict(status='DATA INSUFFICIENT', reason='The candles do not move.')
    price = c[-1]['c']
    main, short = swings(c, MAIN), swings(c, SHORT)
    got = lines(c, a, main, short)
    form, reg, flat = shape(got, a, len(c)), regression(c, a), zones(short, a)
    sr = ladder(price, a, got, flat, reg)
    d = direction(main, got, form, reg, higher, price)
    s1, r1 = (sr['support'] or [None])[0], (sr['resistance'] or [None])[0]
    if d['word'] == 'UP':
        turn = f"A close below {fmt(s1['price'])} would weaken it." if s1 else None
    elif d['word'] == 'DOWN':
        turn = f"A close above {fmt(r1['price'])} would weaken it." if r1 else None
    else:
        turn = f"Between {fmt(s1['price'])} and {fmt(r1['price'])}: wait for a close outside." if s1 and r1 else None
    return dict(status='READ', tf=tf, source=source, candles=len(c), price=round(price, 2), atr=round(a, 2), direction=d, turn=turn, support=sr['support'], resistance=sr['resistance'],
                lines=got, shape=form, regression=reg, tested=TESTED)


COLOURS = dict(support='#22c55e', resistance='#f87171', fit='#94a3b8')


def place(t, x_of, pitch, y_of, pane):
    """The analysis as shapes in the picture's pixels. x_of(candle number), pitch (pixels a candle) and y_of(price); pane = left, top, right, bottom."""
    if t.get('status') != 'READ':
        return []
    left, top, right, bottom = pane
    if not pitch or pitch <= 0:
        return []
    out = []

    def seg(i1, p1, slope, color, dash, label, from_edge=False):
        x1 = left if from_edge else max(left, x_of(i1))
        at = lambda x: p1+slope*((x-x_of(i1))/pitch)
        if x1 >= right:
            return
        y1, y2 = y_of(at(x1)), y_of(at(right))
        if None in (y1, y2) or y1 != y1 or y2 != y2 or max(y1, y2) < top or min(y1, y2) > bottom:
            return
        out.append(dict(layer='tl', type='seg', x1=round(x1, 1), y1=round(y1, 1), x2=round(right, 1), y2=round(y2, 1), color=color, dash=dash, label=label))
    marks, on_line = [(f'{mark}{k}', side, z) for side, mark in (('support', 'S'), ('resistance', 'R')) for k, z in enumerate(t[side], 1)], set()
    for x in t['lines']:                                         # a line that is a support or resistance carries its number; no second line there
        m = next((name for name, side, z in marks if name not in on_line and side == x['role'] and abs(z['price']-x['now']) <= JOIN*t['atr']), None)
        on_line.add(m)
        seg(x['i1'], x['p1'], x['slope'], COLOURS[x['role']], [] if x['broken'] is None else [6, 4], f"{m+' · ' if m else ''}{x['name']}{'' if x['broken'] is None else ' (broken)'} {fmt(x['now'])}")
    r = t['regression']
    if r['lean']:
        for k, name in ((0, 'Best-fit line'), (-1, None), (1, None)):
            seg(r['i1'], r['p1']+k*r['band'], r['slope'], COLOURS['fit'], [2, 4], f"{name} {fmt(r['mid'])}" if name else None)
    for name, side, z in marks:
        if name not in on_line:
            seg(0, z['price'], 0., COLOURS[side], [2, 3], f"{name} {fmt(z['price'])}", True)
    return out
