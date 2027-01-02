"""Picture-only technical analysis (Phase 9 standalone mode).

When the BharatSignal app cannot give drawings (it is not running, the link is off, or the chart is one the app does
not read, such as an option), the Chart Reader works out a few drawings from the candles it read off the picture itself:

  structure    the last two swing highs and lows (a swing is the highest high or lowest low of 3 candles each side):
               higher highs and higher lows = up-trend, lower highs and lower lows = down-trend, else a range
  zones        support and resistance where at least two swing points sit within a quarter of the average range
               (ATR 14) of each other; the nearest two above and below the last close are kept
  trendline    up-trend: through the last two rising swing lows; down-trend: through the last two falling swing highs;
               BROKEN when a later close went through it
  fibonacci    retracements of the last swing leg, measured in the trend's direction
  guide        where the price is, and the closes that would break something; alerts when the last completed candle
               closed through a zone

Everything is in the picture's own pixels and prices (each price within one pixel of the scale), with no candle dates:
period levels and higher timeframes still need the app. The zone alerts were back-tested (insights/standalone_study.py)
and lost after costs on both periods, so they are watch-only, as the app's drawing alerts. No orders.
"""
from __future__ import annotations

K = 3                   # candles each side of a swing point
MIN_CANDLES = 30
ZONE_TOL = .25          # swing points within this many ATRs make one zone
FIBS = ((0, '0%'), (.236, '23.6%'), (.382, '38.2%'), (.5, '50%'), (.618, '61.8%'), (.786, '78.6%'), (1, '100%'))
# insights/standalone_study.py, run 19 Dec 2026 on saved Dhan 15-minute candles of 129 instruments, rules fixed before the run
TESTED = ('Picture-only drawings from the candles read off the screenshot (each price within one pixel, no dates). '
          'Back-test of closes through these zones: lost after costs on both periods (2024-25: 155,035 trades, -0.080% a trade, '
          'profit factor 0.72; Dec 2025-Dec 2026: -0.085%, 0.69). Watch-only: use the zones as context, not as signals.')
WORKS = False


def _p(v):
    return f'{v:,.2f}'.rstrip('0').rstrip('.')


def atr(items, n=14):
    trs = []
    for a, b in zip(items, items[1:]):
        trs.append(max(b['h'] - b['l'], abs(b['h'] - a['c']), abs(b['l'] - a['c'])))
    use = trs[-n:] or [items[-1]['h'] - items[-1]['l']]
    return sum(use) / len(use)


def swings(items, k=K):
    out = []
    for i in range(k, len(items) - k):
        win = items[i - k:i + k + 1]
        if items[i]['h'] >= max(c['h'] for c in win) and items[i]['h'] > max(c['h'] for c in win[:k]):
            out.append(dict(kind='H', i=i, price=items[i]['h'], x=items[i]['x']))
        if items[i]['l'] <= min(c['l'] for c in win) and items[i]['l'] < min(c['l'] for c in win[:k]):
            out.append(dict(kind='L', i=i, price=items[i]['l'], x=items[i]['x']))
    return out


def structure(sw):
    hs, ls = [s for s in sw if s['kind'] == 'H'], [s for s in sw if s['kind'] == 'L']
    if len(hs) < 2 or len(ls) < 2:
        return 'range', 'fewer than two swing highs and lows on the picture'
    hh, hl = hs[-1]['price'] > hs[-2]['price'], ls[-1]['price'] > ls[-2]['price']
    if hh and hl:
        return 'up-trend', f"higher high {_p(hs[-1]['price'])} and higher low {_p(ls[-1]['price'])}"
    if not hh and not hl:
        return 'down-trend', f"lower high {_p(hs[-1]['price'])} and lower low {_p(ls[-1]['price'])}"
    return 'range', 'swing highs and lows do not agree'


def zones(sw, a, close, precision):
    tol = max(ZONE_TOL * a, 2 * (precision or 0))
    pts = sorted(sw, key=lambda s: s['price'])
    groups, cur = [], []
    for s in pts:
        if cur and s['price'] - cur[0]['price'] > tol:
            groups.append(cur)
            cur = []
        cur.append(s)
    if cur:
        groups.append(cur)
    out = []
    for g in groups:
        if len(g) < 2:
            continue
        lo, hi = min(s['price'] for s in g), max(s['price'] for s in g)
        pad = max(0.0, (0.1 * a - (hi - lo)) / 2)
        lo, hi = lo - pad, hi + pad
        role = 'inside' if lo <= close <= hi else 'resistance' if lo > close else 'support'
        out.append(dict(low=lo, high=hi, touches=len(g), role=role, first=min(s['i'] for s in g), first_x=min(s['x'] for s in g)))
    above = sorted([z for z in out if z['role'] == 'resistance'], key=lambda z: z['low'])[:2]
    below = sorted([z for z in out if z['role'] == 'support'], key=lambda z: -z['high'])[:2]
    inside = [z for z in out if z['role'] == 'inside'][:1]
    return inside + above + below


def trendline(sw, trend, items):
    kind = 'L' if trend == 'up-trend' else 'H' if trend == 'down-trend' else None
    if not kind:
        return None
    pts = [s for s in sw if s['kind'] == kind]
    if len(pts) < 2:
        return None
    a, b = pts[-2], pts[-1]
    if (kind == 'L' and b['price'] <= a['price']) or (kind == 'H' and b['price'] >= a['price']) or b['i'] == a['i']:
        return None
    slope = (b['price'] - a['price']) / (b['i'] - a['i'])                  # price per candle
    at = lambda i: a['price'] + slope * (i - a['i'])
    broken = any((c['c'] < at(j) if kind == 'L' else c['c'] > at(j)) for j, c in enumerate(items[:-1]) if j > b['i'])
    return dict(a=a, b=b, slope=slope, at=at, role='support' if kind == 'L' else 'resistance', broken=broken)


def analyse(reading, tf=None, why=None):
    """A drawings answer in the same form as engine/enrich._drawings, from the picture alone."""
    candles = reading.get('candles') or {}
    items = [c for c in candles.get('items') or [] if all(isinstance(c.get(k), (int, float)) for k in ('o', 'h', 'l', 'c', 'x'))]
    scale = (reading.get('price_scale') or {}).get('map')
    pane = (reading.get('layout') or {}).get('price_pane')
    base = {'source': 'picture', 'app_reason': why, 'items': [], 'alerts': [], 'guide': None}
    if not scale or not pane:
        return dict(base, status='DATA INSUFFICIENT', reason='No price scale on this picture.')
    if len(items) < MIN_CANDLES:
        return dict(base, status='DATA INSUFFICIENT', reason=f'Only {len(items)} candles read off the picture; {MIN_CANDLES} are needed.')
    from .coords import Map
    m = Map.from_dict(scale)
    x_left, top, x_right, bottom = pane
    pitch = candles.get('pitch_px') or ((items[-1]['x'] - items[0]['x']) / max(1, len(items) - 1))
    done = items[:-1] if 'forming' in str(items[-1].get('note') or '') else items
    a = atr(done)
    sw = swings(done)
    trend, trend_why = structure(sw)
    close = done[-1]['c']
    label = f"{tf or 'this chart'} (picture)"
    out_items, watch, summary, alerts = [], [], [f"Structure on {label}: {trend} ({trend_why})."], []

    def y(price):
        v = m.y(price)
        return round(v, 1) if v == v else None

    for z in zones(sw, a, close, candles.get('precision')):
        y1, y2 = y(z['high']), y(z['low'])
        if y1 is None or y2 is None:
            continue
        name = {'resistance': 'Resistance zone', 'support': 'Support zone', 'inside': 'Zone around the price'}[z['role']]
        out_items.append(dict(type='zone', layer='zones', name=f"{name} ({z['touches']} swing points)", role=z['role'], source='picture',
                              boundaries=dict(low=round(z['low'], 2), high=round(z['high'], 2)), touches=z['touches'],
                              draw={'shape': 'rect', 'x1': round(max(x_left, z['first_x']), 1), 'x2': x_right, 'y1': y1, 'y2': y2},
                              visible=bool(y2 >= top and y1 <= bottom)))
        if z['role'] == 'resistance':
            watch.append(dict(side='above', level=round(z['high'], 2), text=f"a close above {_p(z['high'])} breaks the resistance {_p(z['low'])}-{_p(z['high'])}"))
        elif z['role'] == 'support':
            watch.append(dict(side='below', level=round(z['low'], 2), text=f"a close below {_p(z['low'])} breaks the support {_p(z['low'])}-{_p(z['high'])}"))
        else:
            summary.append(f"The price is inside the zone {_p(z['low'])}-{_p(z['high'])}.")
        prev = done[-2]['c'] if len(done) > 1 else close
        if z['role'] in ('inside', 'support') and prev > z['low'] >= close:
            alerts.append(dict(kind='BREAKDOWN', dir=-1, level=round(z['low'], 2), text=f"Closed below the zone {_p(z['low'])}-{_p(z['high'])} (picture)", tested={'works': WORKS}))
        if z['role'] in ('inside', 'resistance') and prev < z['high'] <= close:
            alerts.append(dict(kind='BREAKOUT', dir=1, level=round(z['high'], 2), text=f"Closed above the zone {_p(z['low'])}-{_p(z['high'])} (picture)", tested={'works': WORKS}))
    res = [w for w in watch if w['side'] == 'above']
    sup = [w for w in watch if w['side'] == 'below']
    if res or sup:
        summary.append('Price ' + _p(close) + (f" sits below resistance {_p(res[0]['level'])}" if res else ' has no resistance zone above it on the picture')
                       + (f" and above support {_p(sup[0]['level'])}." if sup else ' and no support zone below it on the picture.'))
    tl = trendline(sw, trend, done)
    if tl:
        last_i = len(items) - 1
        xa = max(tl['a']['x'], x_left)
        ia = tl['a']['i'] + (xa - tl['a']['x']) / pitch
        price_right = tl['at'](last_i + (x_right - items[-1]['x']) / pitch)
        ya, yb = y(tl['at'](ia)), y(price_right)
        if ya is not None and yb is not None:
            status = 'BROKEN' if tl['broken'] else 'ACTIVE'
            out_items.append(dict(type='trendline', layer='trendlines', name=f"{'Rising' if tl['role'] == 'support' else 'Falling'} trendline (picture)",
                                  role=tl['role'], status=status, source='picture',
                                  boundaries=[dict(p1=dict(price=round(tl['a']['price'], 2)), slope=round(tl['slope'], 4), role=tl['role'])],
                                  draw={'shape': 'lines', 'segments': [{'x1': round(xa, 1), 'y1': ya, 'x2': x_right, 'y2': yb,
                                                                         'price_right': round(price_right, 2), 'role': tl['role']}]},
                                  visible=any(top <= v <= bottom for v in (ya, yb))))
            now_at = tl['at'](last_i)
            if status == 'ACTIVE':
                watch.append(dict(side='below' if tl['role'] == 'support' else 'above', level=round(now_at, 2),
                                  text=f"a close {'below' if tl['role'] == 'support' else 'above'} the {'rising' if tl['role'] == 'support' else 'falling'} trendline (about {_p(now_at)} now)"))
            else:
                summary.append(f"The {'rising' if tl['role'] == 'support' else 'falling'} trendline has been broken by a close.")
    hs, ls = [s for s in sw if s['kind'] == 'H'], [s for s in sw if s['kind'] == 'L']
    start = None
    if hs and ls and trend == 'up-trend':                   # the last leg up: the swing low before the last swing high
        hi = hs[-1]
        lo = next((s for s in reversed(ls) if s['i'] < hi['i']), None)
        if lo:
            start, end, x0 = lo['price'], hi['price'], lo['x']
    elif hs and ls and trend == 'down-trend':               # the last leg down: the swing high before the last swing low
        lo = ls[-1]
        hi = next((s for s in reversed(hs) if s['i'] < lo['i']), None)
        if hi:
            start, end, x0 = hi['price'], lo['price'], hi['x']
    if True:
        if start is not None:
            rows = []
            for f, lab in FIBS:
                price = end - (end - start) * f
                yy = y(price)
                if yy is not None:
                    rows.append({'y': yy, 'label': lab, 'price': round(price, 2), 'kind': 'retracement', 'visible': bool(top <= yy <= bottom)})
            out_items.append(dict(type='fibonacci', layer='fibonacci', name='Fibonacci of the last leg (picture)', source='picture',
                                  boundaries=dict(start=round(start, 2), end=round(end, 2)),
                                  draw={'shape': 'levels', 'x1': round(max(x_left, x0), 1), 'x2': x_right, 'rows': rows},
                                  visible=any(r['visible'] for r in rows)))
    counts = {}
    for d in out_items:
        counts[d['layer']] = counts.get(d['layer'], 0) + 1
    note = 'From the candles on the picture only' + (f': {why}' if why else '.')
    return dict(base, status='READ', tf=label, counts=counts, atr=round(a, 2), swings=len(sw), items=out_items, alerts=alerts[:3],
                guide={'summary': summary[:3], 'watch': sorted(watch, key=lambda w: abs(w['level'] - close))[:4], 'tested': TESTED, 'note': note},
                placed_with='picture candles and the picture scale (no dates)', notes=[TESTED])
