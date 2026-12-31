"""Adds candle times, period levels and drawings to a picture reading, from the BharatSignal app (engine/link.py).

chart_link   whether the chart could be linked (symbol and timeframe the app knows) and why not
chart_map    the picture's candles matched to the app's: times, exact prices, a refined price scale (engine/coords.py)
levels       previous week / day, current day, opening range, previous month / quarter: values from the app, each with
             where it is drawn on the picture (y, from which candle) and whether it is inside the visible price range
drawings     zones, trendlines, channels, a pitchfork and Fibonacci from the app (insights/drawings.py), each placed on
             the picture: a point (candle time, price) goes to x through the matched candles, counted in candles, so a
             line keeps its slope per candle; prices go to y through the scale. A guide says what to watch.
             Without the app's drawings (app stopped, link off, or a chart the app does not read: any broker, TradingView,
             options, foreign markets) engine/standalone.py draws from the picture's own candles, labelled picture-only.
company      for an NSE share: the app's fundamental report and technical analysis combined (Phase 9).
options      for an index or crude oil chart, or a chart of its options: call buildup against put buildup and the OI
             support and resistance from the app (watch-only: its back-test did not pass).
"""
from __future__ import annotations

import re
from bisect import bisect_right
from datetime import datetime

from . import config, signals as SG, standalone, trendlines as TL, verdict as VD
from .coords import ChartMap, Map, app_symbol, app_timeframe, match

FINISHED = ('previous_week', 'previous_day', 'previous_month', 'previous_quarter')
OPTION_ROOTS = ('NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX', 'CRUDEOIL')   # what the app reads chains of
LAYERS = ('zones', 'trendlines', 'channels', 'pitchfork', 'fibonacci', 'patterns', 'harmonics')
DRAW_COUNT = 400


def tf_seconds(code):
    m = re.fullmatch(r'(\d+)(m|h)', str(code or ''))
    if m:
        return int(m[1]) * (3600 if m[2] == 'h' else 60)
    return {'1D': 86400, '1W': 7 * 86400, '1Mo': 31 * 86400}.get(code)


TF_SECONDS = {k: tf_seconds(k) for k in ('1m', '3m', '5m', '15m', '30m', '1h', '4h', '1D', '1W', '1Mo')}


def _day_start(d):
    y, m, dd = (int(v) for v in str(d)[:10].split('-'))
    return int(datetime(y, m, dd, tzinfo=config.IST).timestamp())


def _x_from(cmap, group, x_left, app_times):
    """Where a level line starts: a finished period's levels from the first candle after it (last week's high is drawn
    across this week), today's from today's first candle. app_times: the app's candle times, which reach further left
    than the picture."""
    if not cmap.slots:
        return x_left, 'no candle dates: drawn across the whole chart'
    start = _day_start(group['last']) + 86400 if group['id'] in FINISHED else _day_start(group['first'])
    after = [t for t in app_times if t >= start]
    note = None
    if not after and group['id'] in FINISHED:       # the next session is not on the picture yet (before the open)
        after = [t for t in app_times if t >= _day_start(group['first'])]
        note = 'the next session has not started: drawn from the period itself'
    if not after:
        return None, 'starts after the last candle on the picture'
    if after[0] < cmap.slots[0]['t']:
        return x_left, note or 'starts before the first candle on the picture'
    hit = next((r for r in cmap.slots if r['t'] == after[0]), None)
    return (hit['x'], note) if hit else (None, 'starts after the last matched candle')


class Placer:
    """x of a drawing's point. Points come as (t, back): the candle's start time and how many candles before the last
    completed one it is. A point on a matched candle takes that candle's x; any other point is placed by its candle
    number on a straight line fitted through all matched candles (x against candle number), so points to the left of
    the picture still give a line its true slope."""

    def __init__(self, cmap, app_rows, last_t):
        self.cmap = cmap
        self.idx = {r['t']: k for k, r in enumerate(app_rows or [])}
        self.k_last = self.idx.get(last_t)
        self.slot_x = {r['t']: r['x'] for r in cmap.slots or [] if r['t'] in self.idx}
        ks = [self.idx[t] for t in self.slot_x]
        xs = list(self.slot_x.values())
        self.pitch, self.a = cmap.pitch, None
        if len(ks) >= 2 and max(ks) > min(ks):
            n = len(ks)
            mk, mx = sum(ks) / n, sum(xs) / n
            b = sum((k - mk) * (x - mx) for k, x in zip(ks, xs)) / sum((k - mk) ** 2 for k in ks)
            self.pitch, self.a = b, mx - b * mk
        self.ok = bool(self.a is not None and self.pitch and self.pitch > 0)

    def k(self, pt):
        k = self.idx.get(pt.get('t'))
        if k is None and self.k_last is not None:
            k = self.k_last - int(pt.get('back') or 0)
        return k

    def x(self, pt):
        """x of a point, or None when its candle is in neither list (a newer candle came between the two reads)."""
        if pt.get('t') in self.slot_x:
            return self.slot_x[pt['t']]
        k = self.k(pt)
        return None if k is None else self.a + self.pitch * k

    def x_or(self, pt, default):
        x = self.x(pt) if self.ok else None
        return default if x is None else max(x, default)


def _seg(placer, cmap, line, x_left, x_right):
    """A straight line from its first point to the right edge, cut at the left edge."""
    p1, slope = line['p1'], float(line.get('slope') or 0)
    x1 = placer.x(p1)
    if x1 is None:
        return None
    price_at = lambda x: p1['price'] + slope * (x - x1) / placer.pitch
    xa = max(x1, x_left)
    if xa >= x_right:
        return None
    ya, yb = cmap.y(price_at(xa)), cmap.y(price_at(x_right))
    if ya is None or yb is None or ya != ya or yb != yb:
        return None
    return {'x1': round(xa, 1), 'y1': round(ya, 1), 'x2': round(x_right, 1), 'y2': round(yb, 1),
            'price_right': round(price_at(x_right), 2), 'role': line.get('role')}


def place_drawings(got, cmap, placer, pane):
    """Each drawing from the app with `draw` (where it goes on this picture) and `visible`."""
    x_left, top, x_right, bottom = pane
    inside = lambda *ys: any(y is not None and top <= y <= bottom for y in ys)
    out = []
    for d in got.get('drawings') or []:
        d = dict(d)
        kind = d.get('type')
        d['draw'], d['visible'] = None, False
        if kind == 'zone':
            b = d['boundaries']
            x1 = placer.x_or(d['start'], x_left)
            y1, y2 = cmap.y(b['high']), cmap.y(b['low'])
            if y1 is not None and y2 is not None and y1 == y1 and y2 == y2:
                d['draw'] = {'shape': 'rect', 'x1': round(x1, 1), 'x2': x_right, 'y1': round(y1, 1), 'y2': round(y2, 1)}
                d['visible'] = bool(y2 >= top and y1 <= bottom)
        elif kind == 'fibonacci':
            x1 = placer.x_or(d['start'], x_left)
            rows = []
            for lv in d.get('levels') or []:
                y = cmap.y(lv['price'])
                if y is not None and y == y:
                    rows.append({'y': round(y, 1), 'label': lv['label'], 'price': lv['price'], 'kind': lv['kind'],
                                 'visible': bool(top <= y <= bottom)})
            d['draw'] = {'shape': 'levels', 'x1': round(x1, 1), 'x2': x_right, 'rows': rows}
            d['visible'] = any(r['visible'] for r in rows)
        elif kind == 'harmonic':
            z = (d.get('boundaries') or {}).get('prz') or {}
            pts = (d.get('boundaries') or {}).get('points') or []
            y1, y2 = cmap.y(z.get('high')), cmap.y(z.get('low'))
            xc = placer.x_or(pts[-1], x_left) if pts else x_left
            rect = ({'x1': round(xc, 1), 'x2': x_right, 'y1': round(y1, 1), 'y2': round(y2, 1)}
                    if y1 is not None and y2 is not None and y1 == y1 and y2 == y2 else None)
            poly = []
            if placer.ok:
                for p in pts:
                    xp, yp = placer.x(p), cmap.y(p['price'])
                    if xp is not None and yp is not None and yp == yp:
                        poly.append({'x': round(xp, 1), 'y': round(yp, 1), 'label': p.get('label')})
            d['draw'] = {'shape': 'harmonic', 'points': poly, 'prz': rect}
            d['visible'] = bool(rect and rect['y2'] >= top and rect['y1'] <= bottom) or any(top <= q['y'] <= bottom for q in poly)
            if not placer.ok:
                d['not_drawn'] = 'Only the reversal zone is drawn: the swing points need candle times.'
        elif not placer.ok:
            d['not_drawn'] = 'Sloped lines need candle times: the picture was not matched to the app\'s candles.'
        else:
            segs = [s for s in (_seg(placer, cmap, ln, x_left, x_right) for ln in d.get('boundaries') or []) if s]
            d['draw'] = {'shape': 'lines', 'segments': segs}
            d['visible'] = any(inside(s['y1'], s['y2']) for s in segs)
        out.append(d)
    return out


HTF_FIB = ('0%', '38.2%', '50%', '61.8%', '78.6%', '100%')


def place_htf(frame, cmap, pane, matched):
    """A higher timeframe's zones, lines and Fibonacci on this chart. Zones and Fibonacci go by price. A line is measured
    in the higher timeframe's candles, so each of this chart's candles is placed at the fraction of the higher candle it
    falls in (a daily line moves once a day); its value there is drawn as a polyline through this chart's candles."""
    x_left, top, x_right, bottom = pane
    times = frame.get('times') or []
    sec = tf_seconds(frame.get('tf')) or 60
    daily = sec >= 86400
    idx = {t: k for k, t in enumerate(times)}
    k_last = idx.get((frame.get('last_completed') or {}).get('t'))
    slots = cmap.slots if matched else []
    first_t = slots[0]['t'] if slots else None

    def kk(t):
        j = bisect_right(times, t) - 1
        if j < 0:
            return None
        return j if daily else j + min(max((t - times[j]) / sec, 0.0), 0.999)

    def kp(pt):
        k = idx.get(pt.get('t'))
        if k is None and k_last is not None:
            k = k_last - int(pt.get('back') or 0)
        return k

    def x_start(pt):
        if not slots or pt.get('t') is None or pt['t'] <= first_t:
            return x_left
        hit = next((r for r in slots if r['t'] >= pt['t']), None)
        return hit['x'] if hit else None

    out = []
    for d in frame.get('drawings') or []:
        d = {**d, 'htf': frame.get('tf'), 'draw': None, 'visible': False}
        kind = d.get('type')
        if kind == 'zone':
            b = d['boundaries']
            y1, y2 = cmap.y(b['high']), cmap.y(b['low'])
            x1 = x_start(d['start'])
            if x1 is not None and y1 is not None and y2 is not None and y1 == y1 and y2 == y2:
                d['draw'] = {'shape': 'rect', 'x1': round(x1, 1), 'x2': x_right, 'y1': round(y1, 1), 'y2': round(y2, 1)}
                d['visible'] = bool(y2 >= top and y1 <= bottom)
        elif kind == 'fibonacci':
            rows = []
            for lv in d.get('levels') or []:
                if lv['label'] not in HTF_FIB:
                    continue
                y = cmap.y(lv['price'])
                if y is not None and y == y:
                    rows.append({'y': round(y, 1), 'label': lv['label'], 'price': lv['price'], 'kind': lv['kind'],
                                 'visible': bool(top <= y <= bottom)})
            d['draw'] = {'shape': 'levels', 'x1': x_left, 'x2': x_right, 'rows': rows}
            d['visible'] = any(r['visible'] for r in rows)
        elif kind in ('trendline', 'channel') and slots and times:
            for line in d.get('boundaries') or []:
                k1 = kp(line['p1'])
                if k1 is None:
                    continue
                slope = float(line.get('slope') or 0)
                step = max(1, len(slots) // 40)
                pts = []
                for r in slots[::step] + ([slots[-1]] if (len(slots) - 1) % step else []):
                    k = kk(r['t'])
                    if k is None or k < k1:
                        continue                          # the line starts at its first point
                    y = cmap.y(line['p1']['price'] + slope * (k - k1))
                    if y is not None and y == y:
                        pts.append({'x': r['x'], 'y': round(y, 1)})
                if len(pts) >= 2:
                    a, b = pts[-2], pts[-1]
                    if b['x'] < x_right and b['x'] > a['x']:
                        pts.append({'x': x_right, 'y': round(b['y'] + (b['y'] - a['y']) * (x_right - b['x']) / (b['x'] - a['x']), 1)})
                    price_right = cmap.price(pts[-1]['y'])
                    piece = dict(d, draw={'shape': 'poly', 'points': pts, 'price_right': round(price_right, 2) if price_right else None},
                                 visible=any(top <= q['y'] <= bottom for q in pts))
                    out.append(piece)
            continue
        out.append(d)
    return out


def _mtf(link, sym, tf, cmap, pane, matched):
    if not hasattr(link, 'mtf'):
        return {'status': 'DATA INSUFFICIENT', 'reason': 'This link cannot ask for other timeframes.', 'items': []}
    got, err = link.mtf(sym, tf)
    if not got or not got.get('ok'):
        return {'status': 'DATA INSUFFICIENT', 'reason': err or (got or {}).get('error') or 'No answer.', 'items': []}
    items, frames = [], []
    for f in got.get('frames') or []:
        frames.append({k: f.get(k) for k in ('tf', 'status', 'reason', 'structure', 'summary', 'resistance', 'support',
                                              'alerts', 'price')})
        if f.get('status') == 'READ' and f.get('tf') != tf:
            items += place_htf(f, cmap, pane, matched)
    return {'status': 'READ', 'alignment': got.get('alignment'), 'frames': frames, 'items': items,
            'placed_with': 'matched candle times' if matched else 'prices only: higher-timeframe lines need candle times',
            'as_of': got.get('as_of')}


def _levels(link, sym, opening, cmap, pane, app_times, matched):
    x_left, top, x_right, bottom = pane
    got, err = link.levels(sym, opening)
    if not got or not got.get('ok'):
        return {'status': 'DATA INSUFFICIENT', 'reason': err or (got or {}).get('error') or 'The app gave no levels.',
                'groups': []}
    groups = []
    for g in got.get('groups') or []:
        g = dict(g)
        if g.get('status') == 'READ':
            x0, note = _x_from(cmap, g, x_left, app_times)
            draws = []
            for lv in g.get('levels') or []:
                y = cmap.y(lv['value'])
                draws.append({**lv, 'y': round(y, 1) if y == y else None,
                              'visible': bool(y == y and top <= y <= bottom and x0 is not None),
                              'x_from': x0, 'x_to': x_right})
            g['levels'] = draws
            if note:
                g['draw_note'] = note
        groups.append(g)
    return {'status': 'READ', 'source': got.get('source'), 'as_of': got.get('as_of'),
            'opening_minutes': got.get('opening_minutes'), 'notes': got.get('notes') or [],
            'drawn_with': 'matched scale' if matched else 'picture scale', 'groups': groups}


def _drawings(link, sym, tf, cmap, app_rows, pane, matched):
    if not hasattr(link, 'drawings'):
        return {'status': 'DATA INSUFFICIENT', 'reason': 'This link cannot ask for drawings.', 'items': [], 'guide': None}
    got, err = link.drawings(sym, tf, DRAW_COUNT)
    if not got or not got.get('ok'):
        return {'status': 'DATA INSUFFICIENT', 'reason': err or (got or {}).get('error') or 'The app gave no drawings.',
                'items': [], 'guide': None}
    if got.get('status') != 'READ':
        return {'status': 'DATA INSUFFICIENT', 'reason': got.get('reason'), 'items': [], 'guide': None}
    placer = Placer(cmap, app_rows if matched else None, (got.get('last_completed') or {}).get('t'))
    placer.ok = placer.ok and matched
    items = place_drawings(got, cmap, placer, pane)
    return {'status': 'READ', 'tf': got.get('tf'), 'as_of': got.get('as_of'), 'source': got.get('source'),
            'counts': got.get('counts'), 'atr': got.get('atr'), 'swings': got.get('swings'),
            'last_completed': got.get('last_completed'), 'guide': got.get('guide'), 'items': items,
            'alerts': got.get('alerts') or [],
            'placed_with': ('matched candle times and the matched scale' if placer.ok else
                            'prices only (the picture was not matched to the app\'s candles): zones and Fibonacci are '
                            'drawn across the chart, sloped lines are not drawn'),
            'notes': got.get('notes') or []}


def link_reading(reading, parsed, link, *, opening=None):
    """Adds chart_link, chart_map, levels, drawings and the option writers' view to `reading` in place; returns it."""
    _link_reading(reading, parsed, link, opening=opening)
    reading['options'] = _options(link, reading, parsed)
    return reading


def option_root(instrument):
    """The index (or CRUDEOIL) whose option chain belongs to this chart, or None. An option's or a future's own chart counts."""
    ins = instrument if isinstance(instrument, dict) else {}
    if ins.get('status') != 'READ' or ins.get('kind') == 'equity':
        return None
    u = str(ins.get('underlying') or ins.get('symbol') or '').upper()
    u = 'CRUDEOIL' if u.startswith('CRUDE') else u
    return u if u in OPTION_ROOTS else None


def _options(link, reading, parsed):
    ins = (parsed or {}).get('instrument') if isinstance(parsed, dict) else None
    root = option_root(ins)
    if root is None:
        return None
    if link is None or not getattr(link, 'enabled', False) or not hasattr(link, 'options'):
        return {'status': 'DATA INSUFFICIENT', 'symbol': root,
                'reason': (getattr(link, 'why_off', None) or 'The link to the BharatSignal app is off.') + ' Open interest cannot be read from a picture.'}
    got, err = link.options(root)
    if not got or got.get('error') or not got.get('available'):
        got = got or {}
        return {'status': 'DATA INSUFFICIENT', 'symbol': root, 'preparing': bool(got.get('preparing')),
                'reason': err or got.get('error') or got.get('reason') or 'No answer.'}
    out = {k: got.get(k) for k in ('buildup', 'side', 'agree', 'day', 'hour', 'support', 'resistance', 'pin', 'where', 'action', 'why', 'plans',
                                   'text', 'spot', 'live', 'expiry', 'expiry_day', 'built', 'stale')}
    out.update(status='READ', symbol=root, tested=(got.get('tested') or {}).get('label'), watch_only=True)
    # The two OI strikes are drawn only on the index's or crude oil's own chart, and only while its price agrees with the
    # app's: a future or another contract month trades at another price, so its lines would be in the wrong place.
    price, spot = (reading.get('current_price') or {}).get('value'), got.get('spot')
    own = (ins or {}).get('kind') in ('index', 'commodity', 'commodity_future')
    out['draw'] = bool(own and isinstance(price, (int, float)) and isinstance(spot, (int, float)) and spot > 0 and abs(price / spot - 1) <= .005)
    return out


def _link_reading(reading, parsed, link, *, opening=None):
    opening = int(opening or config.OPENING_MINUTES)
    parsed = parsed if isinstance(parsed, dict) else {}
    scale_d = (reading.get('price_scale') or {}).get('map')
    if not scale_d:
        reading['chart_link'] = {'status': 'NOT LINKED', 'reason': 'No price scale on this picture.'}
        reading['verdict'] = {'call': 'NO TRADE', 'why': ['The price scale could not be read, so no level can be given.']}
        return reading
    sym, why_s = app_symbol(parsed.get('instrument'))
    tf, why_t = app_timeframe(parsed.get('timeframe'))
    reading['signals'] = picture_signals(reading, tf or (parsed.get('timeframe') or {}).get('code'))   # from the chart's own candles, always
    state = {'status': 'LINKED', 'symbol': sym, 'timeframe': tf, 'app': getattr(link, 'url', None)}
    if link is None or not getattr(link, 'enabled', False):
        state.update(status='OFF', reason=getattr(link, 'why_off', None) or 'The link to the BharatSignal app is off.')
    elif why_s or why_t:
        state.update(status='NOT LINKED', reason=why_s or why_t)
    reading['chart_link'] = state
    tf_label = tf or (parsed.get('timeframe') or {}).get('label') or (parsed.get('timeframe') or {}).get('code')
    if state['status'] != 'LINKED':
        reading['levels'] = {'status': 'DATA INSUFFICIENT', 'groups': [],
                             'reason': state['reason'] + ' Period levels need the app (the picture shows no dates).'}
        # Standalone: any chart on any site still gets zones, a trendline, Fibonacci and a guide from its own candles.
        reading['drawings'] = standalone.analyse(reading, tf_label, state['reason'])
        reading['mtf'] = {'status': 'DATA INSUFFICIENT', 'items': [], 'reason': state['reason']}
        reading['company'] = None if (parsed.get('instrument') or {}).get('kind') != 'equity' else \
            {'status': 'DATA INSUFFICIENT', 'reason': state['reason'] + ' The company view needs the BharatSignal app.'}
        reading['verdict'] = VD.decide(reading, None, tf_label, parsed.get('instrument'), why_no_app=state['reason'])
        reading['trendlines'] = trend_view(reading, tf_label)
        return reading

    candles = reading.get('candles') or {}
    items = candles.get('items') or []
    pitch = candles.get('pitch_px')
    scale = Map.from_dict(scale_d)
    pane = (reading.get('layout') or {}).get('price_pane') or [0, 0, 0, 0]
    got, err = link.candles(sym, tf, max(DRAW_COUNT, min(1000, len(items) + 100)))
    m = {'status': 'NOT MATCHED', 'reason': err or 'No candles from the app.'}
    if got and got.get('ok') and got.get('candles'):
        m = match(items, got['candles'], scale, pitch,
                  use_body=bool(candles.get('count', 0) >= 10 and candles.get('wicks_seen') == 0))
    matched = m.get('status') == 'MATCHED'
    cmap = ChartMap(Map.from_dict(m['map']) if matched else scale, pitch, items[-1]['x'] if items else None,
                    m.get('slots') if matched else None, tf_seconds(tf))
    by_i = {r['i']: r for r in m.get('slots') or []}
    for c in items:
        r = by_i.get(c.get('i'))
        if r:
            c['time'] = r['t']
            c['app'] = {k: r[k] for k in ('o', 'h', 'l', 'c')}
    reading['chart_map'] = {**cmap.as_dict(), 'status': m['status'], 'reason': m.get('reason'),
                            'pairs': m.get('pairs'), 'miss_px': m.get('miss_px'), 'next_px': m.get('next_px'),
                            'source': 'picture candles matched by shape to Dhan candles from the BharatSignal app',
                            'last_app_candle_forming': bool(got and got.get('last_forming'))}
    if matched:
        reading.setdefault('cross_checks', []).append(
            {'what': f"Picture candles match the app's {tf} candles (Dhan)", 'ok': True, 'detail': m['reason']})
        if items and 'time' in items[-1]:
            reading['time_note'] = 'Each matched candle has its start time (IST) from the app.'
    elif m.get('pairs') and (m.get('miss_px') or 0) > 3:
        reading.setdefault('warnings', []).append(
            f"The picture's candles do not match the app's {sym} {tf} candles ({m.get('reason')}). The chart may show "
            'another symbol, timeframe or session than the page title says.')

    app_rows = ((got or {}).get('candles') or []) if matched else []
    app_times = [c['t'] for c in app_rows]
    reading['levels'] = _levels(link, sym, opening, cmap, pane, app_times, matched)
    reading['drawings'] = _drawings(link, sym, tf, cmap, app_rows, pane, matched)
    if reading['drawings'].get('status') != 'READ':          # the app gave none: draw from the picture itself
        reading['drawings'] = standalone.analyse(reading, tf_label, reading['drawings'].get('reason'))
    reading['mtf'] = _mtf(link, sym, tf, cmap, pane, matched)
    reading['company'] = _company(link, sym, parsed.get('instrument'))
    reading['verdict'] = _verdict(link, sym, reading, tf_label, parsed.get('instrument'))
    reading['trendlines'] = trend_view(reading, tf_label, app_rows, cmap, bool(got and got.get('last_forming')), tf)
    return reading


def trend_view(reading, tf_label, app_rows=None, cmap=None, forming=False, tf=None):
    """The Trendlines button (engine/trendlines.py): on Dhan's candles when the picture was matched to them, else on the picture's own."""
    pane = (reading.get('layout') or {}).get('price_pane')
    if not pane:
        return {'status': 'DATA INSUFFICIENT', 'reason': 'No price area on this picture.', 'shapes': []}
    trends = ((reading.get('mtf') or {}).get('alignment') or {}).get('trends') or {}
    higher = {k: v for k, v in trends.items() if k != tf}
    if app_rows:
        placer = Placer(cmap, app_rows, None)
        if placer.ok:
            got = TL.analyse(app_rows[:-1] if forming else app_rows, higher, tf_label, "Dhan candles from the BharatSignal app")
            got['shapes'] = TL.place(got, lambda k: placer.a + placer.pitch * k, placer.pitch, cmap.y, pane)
            return got
    candles, scale = reading.get('candles') or {}, (reading.get('price_scale') or {}).get('map')
    items = [c for c in candles.get('items') or [] if isinstance(c.get('x'), (int, float))]
    if not scale or len(items) < 2:
        return {'status': 'DATA INSUFFICIENT', 'reason': 'No price scale or candles on this picture.', 'shapes': []}
    done = items[:-1] if 'forming' in str(items[-1].get('note') or '') else items
    pitch = candles.get('pitch_px') or (items[-1]['x'] - items[0]['x']) / max(1, len(items) - 1)
    got = TL.analyse(done, higher, tf_label, 'candles read off the picture (no older candles than the ones on screen)')
    got['shapes'] = TL.place(got, lambda k: done[max(0, min(len(done) - 1, k))]['x'], pitch, Map.from_dict(scale).y, pane)
    return got


def _verdict(link, sym, reading, tf_label, instrument):
    """STRONG BUY / STRONG SELL / NO TRADE (engine/verdict.py) from the app's tested lists and the picture."""
    app, err = (link.verdict(sym) if hasattr(link, 'verdict') else (None, 'This link cannot ask for the tested lists.'))
    if app is not None and app.get('error'):
        app, err = None, app['error']
    return VD.decide(reading, app, tf_label, instrument, why_no_app=err)


def picture_signals(reading, tf=None):
    """Trap and trend-change checks (engine/signals.py) on the picture's completed candles, placed on the picture."""
    candles = reading.get('candles') or {}
    items = [c for c in candles.get('items') or [] if all(isinstance(c.get(k), (int, float)) for k in ('o', 'h', 'l', 'c', 'x'))]
    if items and 'forming' in str(items[-1].get('note') or ''):
        items = items[:-1]
    scale = (reading.get('price_scale') or {}).get('map')
    if len(items) < 30 or not scale:
        return {'status': 'DATA INSUFFICIENT', 'items': [], 'reason': f'{len(items)} completed candles on the picture; 30 are needed.' if scale else 'No price scale.'}
    bars = {b.get('candle'): b.get('relative') for b in ((reading.get('volume') or {}).get('bars') or [])}
    vol = [bars.get(c.get('i')) for c in items]
    vol = vol if all(isinstance(v, (int, float)) for v in vol) else None
    found, ctx = SG.scan(items, vol, last=3)
    m = Map.from_dict(scale)
    out = []
    for e in found:
        c = items[e['i']]
        y = m.y(e['level']) if e.get('level') is not None else None
        verdict = SG.verdict(e['kind'], tf)
        out.append({**e, 'x': c['x'], 'y': round(y, 1) if y is not None and y == y else None,
                    'y_low': round(m.y(e['low']), 1) if e.get('low') is not None else None,
                    'y_high': round(m.y(e['high']), 1) if e.get('high') is not None else None,
                    'tested': verdict, 'candles_ago': len(items) - 1 - e['i']})
    return {'status': 'READ', 'items': out, 'context': ctx, 'volume': 'picture bars (relative)' if vol else 'none read',
            'source': 'the candles on the picture (engine/signals.py); works without the BharatSignal app',
            'tested': SG.TESTED}


def _company(link, sym, instrument):
    """For a share: the app's combined view, trimmed to what the popup shows. Indices and crude oil have no company."""
    if (instrument or {}).get('kind') != 'equity':
        return None
    if not hasattr(link, 'company'):
        return {'status': 'DATA INSUFFICIENT', 'reason': 'This link cannot ask for the company view.'}
    got, err = link.company(sym)
    if not got or got.get('error') or not got.get('investment'):
        return {'status': 'DATA INSUFFICIENT', 'reason': err or (got or {}).get('error') or 'No answer.'}
    inv, f, t = got['investment'], got.get('fundamental') or {}, got.get('technical') or {}
    return {'status': 'READ', 'symbol': got.get('symbol'), 'name': got.get('name'), 'built': got.get('built'),
            'summary': [x for x in got.get('summary') or [] if x.get('label') not in ('INVESTMENT DECISION', 'TIME HORIZON')],
            'investment': {k: inv.get(k) for k in ('decision', 'horizon', 'rule', 'entry_zone', 'stop_loss', 'conviction')} | {'why': (inv.get('why') or [])[:4]},
            'trading': [{k: x.get(k) for k in ('style', 'signal', 'note', 'watch_only', 'horizon')} for x in got.get('trading') or []],
            'fundamental': f.get('available', False), 'fundamental_reason': None if f.get('available') else f.get('reason'),
            'technical': t.get('available', False), 'technical_reason': None if t.get('available') else t.get('reason'),
            'preparing': bool(got.get('preparing')), 'note': got.get('note')}
