"""Chart coordinates: price <-> y and candle time <-> x for one chart picture.

Price <-> y comes from the price scale (OCR of the scale labels, or two points you set by hand: manual calibration).
Time <-> x needs dates, which a picture does not show for each candle: the picture's candles are matched, by shape,
to the same chart's candles from the BharatSignal app on this PC (Dhan, read-only). The match slides the picture's
candles along the app's and keeps the one place where every candle's high and low land on the picture's pixels
(within 1.5 px), and only when no other place comes close. Then each picture candle has its time and exact
open/high/low/close, and the price scale is refined from all of them.

Nothing is guessed: no match, no times; no scale, no prices (DATA INSUFFICIENT with the reason).
"""
from __future__ import annotations

import re

import math
import time

import numpy as np

MAX_PX = 1.5          # median miss of a match, in pixels
MIN_PAIRS = 10        # candles that must line up
CLEAR_PX = 0.75       # the next best place must miss by this much more (or by 1.8x)
SCALE_SLACK = 0.05    # a matched scale may differ from the OCR scale by 5%
WINDOW = 60           # the newest candles that fix the match; older ones get times only while they keep lining up
AHEAD = 2                     # candles the chart may be newer than the app's last one

APP_TIMEFRAMES = {'1m': '1m', '3m': '3m', '5m': '5m', '15m': '15m', '30m': '30m', '1h': '1h', '4h': '4h', '1D': '1D',
                  '1W': '1W', '1Mo': '1Mo'}
LINKED_KINDS = ('equity', 'index')


class Map:
    """price = inv(a + b*y), inv = identity (linear) or exp (log)."""

    def __init__(self, kind, a, b):
        self.kind, self.a, self.b = kind, float(a), float(b)

    @classmethod
    def from_dict(cls, d):
        return cls(d['kind'], d['a'], d['b']) if d else None

    @classmethod
    def from_points(cls, points, kind='linear'):
        (y1, p1), (y2, p2) = [(float(p['y']), float(p['price'])) for p in points]
        f = math.log if kind == 'log' else float
        if y1 == y2 or p1 == p2 or kind == 'log' and min(p1, p2) <= 0:
            raise ValueError('Two different prices at two different heights are needed.')
        b = (f(p1)-f(p2))/(y1-y2)
        if b >= 0:
            raise ValueError('The higher price must be higher up on the chart.')
        return cls(kind, f(p1)-b*y1, b)

    def price(self, y):
        v = self.a+self.b*y
        return math.exp(v) if self.kind == 'log' else v

    def y(self, price):
        if self.kind == 'log':
            if price <= 0:
                return float('nan')
            price = math.log(price)
        return (price-self.a)/self.b

    def per_px(self, y):
        return abs(self.price(y+0.5)-self.price(y-0.5))

    def as_dict(self):
        return {'kind': self.kind, 'a': self.a, 'b': self.b}


# ------------------------------------------------------------------------------------------------ what can be linked
def app_symbol(instrument):
    """(symbol for the BharatSignal app, None) or (None, reason)."""
    ins = instrument if isinstance(instrument, dict) else {}
    kind = ins.get('kind')
    if ins.get('status') not in ('READ',) or not ins.get('symbol'):
        return None, 'The chart\'s instrument was not read from the page, so the app\'s candles cannot be asked for.'
    if kind in LINKED_KINDS:
        return str(ins.get('underlying') or ins['symbol']), None
    if kind in ('commodity', 'commodity_future') and str(ins.get('underlying') or '').upper().startswith('CRUDE'):
        return 'CRUDEOIL', None
    if kind in ('option', 'future', 'commodity_option'):
        return None, ('Option and futures charts are not linked: their candles depend on the contract. Open the underlying '
                      'share or index chart for dates and period levels.')
    return None, f"{ins.get('display') or 'This instrument'} is not one the app reads (NSE shares, indices and MCX crude oil)."


def app_timeframe(timeframe):
    tf = timeframe if isinstance(timeframe, dict) else {}
    code = tf.get('code')
    if not code:
        return None, 'The chart\'s timeframe was not read from the page.'
    if code in APP_TIMEFRAMES:
        return APP_TIMEFRAMES[code], None
    m = re.fullmatch(r'(\d+)(m|h)', str(code))
    if m and 1 <= int(m[1])*(60 if m[2] == 'h' else 1) <= 720:
        return str(code), None                     # any minute or hour chart: the app builds it from Dhan's candles
    label = tf.get('label') or code
    if str(code).endswith('s'):
        return None, f'Dhan has no seconds candles, so a {label} chart cannot be linked.'
    return None, f'The app builds any minute or hour timeframe up to 12 hours, 1D, 1W and 1Mo, not {label}.'


# ------------------------------------------------------------------------------------------------ matching
def _slots(items, pitch):
    """Slot of each picture candle counted back from the right-most (0). The pitch is known to a hundredth of a pixel or so;
    on a zoomed-out chart that adds up to a whole candle after a day (3.50 for 3.493 px, seen live on 29 Dec 2026). So the
    spacing is fitted again on the candles already placed, a little further back each time."""
    back = items[-1]['x']-np.array([c['x'] for c in items], float)
    step, first, reach = float(pitch), 0., 24.
    last = float(back.max())/pitch
    while reach < 1.5*last:
        near = back <= reach*step
        k = np.round((back[near]-first)/step)
        if near.sum() >= 12 and np.ptp(k) >= 10:
            b, a = np.polyfit(k, back[near], 1)
            fit = np.abs(back[near]-(a+b*k)) <= .35*step               # two candles read as one stand between slots
            if fit.sum() >= 12 and np.ptp(k[fit]) >= 10:
                b, a = np.polyfit(k[fit], back[near][fit], 1)
            if abs(b/pitch-1) <= .02 and abs(a) <= .5*pitch:
                step, first = float(b), float(a)
        reach *= 1.4
    return [int(round((v-first)/step)) for v in back]


def match(items, app, scale=None, pitch=None, *, use_body=False, max_px=MAX_PX, min_pairs=MIN_PAIRS):
    """items: picture candles (reader output: x, y.h/l/top/bottom, dir). app: [{t, o, h, l, c}] oldest first.
    scale: the OCR or calibrated Map, or None (then the fit is free, but must be one clear best place).
    Returns dict(status MATCHED or NOT MATCHED, reason, offset, pairs, miss_px, next_px, map, slots)."""
    items = [c for c in items or [] if not c.get('partly_hidden')]
    if not pitch or len(items) < min_pairs+1 or len(app or []) < min_pairs+1:
        return dict(status='NOT MATCHED', reason=f'Too few candles to match (picture {len(items)}, app {len(app or [])}; '
                                                f'{min_pairs+1} each needed).')
    slots = _slots(items, pitch)
    kind = scale.kind if scale else 'linear'
    f = np.log if kind == 'log' else (lambda v: v)
    if use_body:
        y_hi = np.array([c['y']['top'] for c in items], float)
        y_lo = np.array([c['y']['bottom'] for c in items], float)
        p_hi = f(np.array([max(c['o'], c['c']) for c in app], float))
        p_lo = f(np.array([min(c['o'], c['c']) for c in app], float))
    else:
        y_hi = np.array([c['y']['h'] for c in items], float)
        y_lo = np.array([c['y']['l'] for c in items], float)
        p_hi = f(np.array([c['h'] for c in app], float))
        p_lo = f(np.array([c['l'] for c in app], float))
    k = np.array(slots)
    # The right-most candle may still be forming: not used. Only the newest WINDOW candles fix the place: the chart's data
    # and Dhan's can differ weeks back (seen live on 21 Dec 2026: a 1-hour NIFTY chart agreed with Dhan bar for bar for 70
    # bars, then a day where the two sources have a different 15:15 bar shifted everything older), and that must not
    # cost today's candles their times.
    use = (k > 0) & (k <= max(WINDOW, min_pairs+1))
    N = len(app)
    tried = []
    # The chart can be ahead of the app: a broker draws the candle that is forming at once, Dhan's candles can still end one
    # or two before it (seen live on 29 Dec 2026, nothing matched then). d < 0 are those places.
    for d in range(-AHEAD, N-min_pairs):
        j = N-1-d-k
        ok = use & (j >= 0) & (j < N)
        if ok.sum() < min_pairs:
            if d < 0:
                continue
            break
        Y = np.concatenate([y_hi[ok], y_lo[ok]])
        P = np.concatenate([p_hi[j[ok]], p_lo[j[ok]]])
        if np.ptp(P) <= 0:
            continue
        B, A = np.polyfit(P, Y, 1)                    # y = A + B*price
        for _ in range(2):                            # one bad pair (a candle cut at the picture's edge or under the
            r = np.abs(Y-(A+B*P))                     # legend) must not tilt the line for all the others: seen live,
            keep = r <= max(3*float(np.median(r)), 2.0)   # one 288 px miss pushed 157 good pairs 3.4 px off
            if keep.all() or keep.sum() < 2*min_pairs or np.ptp(P[keep]) <= 0:
                break
            B, A = np.polyfit(P[keep], Y[keep], 1)
        if B >= 0:
            continue
        if scale is not None and abs((1/B)/scale.b-1) > SCALE_SLACK:
            continue
        miss = float(np.median(np.abs(Y-(A+B*P))))
        tried.append((miss, d, A, B, int(ok.sum())))
    if not tried:
        return dict(status='NOT MATCHED', reason='No place in the app\'s candles fits the picture\'s price scale.')
    tried.sort()
    miss, d, A, B, n = tried[0]
    nxt = next((t[0] for t in tried[1:] if abs(t[1]-d) > 0), None)
    out = dict(offset=d, pairs=n, miss_px=round(miss, 2), next_px=round(nxt, 2) if nxt is not None else None)
    if miss > max_px:
        return dict(out, status='NOT MATCHED', reason=f'The best place misses by {miss:.1f} px (at most {max_px} allowed): the app\'s '
                                                      'candles are not the chart on screen (another symbol, timeframe or session?).')
    if nxt is not None and not (nxt-miss >= CLEAR_PX or nxt >= 1.8*max(miss, .05)):
        return dict(out, status='NOT MATCHED', reason=f'Two places fit almost equally ({miss:.2f} and {nxt:.2f} px): not sure which '
                                                      'candle is which, so no times are given.')
    m = Map(kind, -A/B, 1/B)                          # price = (y - A)/B
    # Going back from the newest, candles keep their times while they still line up. On a zoomed-out chart an indicator's
    # line glues neighbours together: one end is then wrong and the other exact, so an exact end counts. Three misses in a
    # row, or three among eight, end it: where the chart's data is another one, or a bar off, about every third misses.
    limit, exact = max(3*max_px, 4.0), max(max_px, 3*miss)
    resid = {}
    for c, s in zip(items, slots):
        j = N-1-d-s
        if s > 0 and 0 <= j < N:
            a = app[j]
            yh, yl = (c['y']['top'], c['y']['bottom']) if use_body else (c['y']['h'], c['y']['l'])
            ph, pl = (max(a['o'], a['c']), min(a['o'], a['c'])) if use_body else (a['h'], a['l'])
            ends = abs(yh-(A+B*f(ph))), abs(yl-(A+B*f(pl)))
            hit = max(ends) <= limit or min(ends) <= exact
            resid[s] = resid.get(s, False) or hit     # two pieces in one slot: the one that fits
    cutoff, seen = None, []
    for s in sorted(resid):
        seen.append((s, resid[s]))
        missed = [q for q, hit in seen[-8:] if not hit]
        if len(missed) >= 3:
            cutoff = max([q for q, hit in seen if hit and q < missed[0]], default=0)
            break
    rows = []
    for c, s in zip(items, slots):
        j = N-1-d-s
        if 0 <= j < N and (cutoff is None or s <= cutoff):
            a = app[j]
            rows.append(dict(i=c.get('i'), x=c['x'], t=a['t'], o=a['o'], h=a['h'], l=a['l'], c=a['c']))
    reason = f'{n} candles line up within {miss:.2f} px' + (f' (next best place {nxt:.2f} px)' if nxt is not None else '')
    if cutoff is not None:
        reason += (f'; {sum(1 for s in resid if s > cutoff)} older candles do not line up clearly with the '
                   'app\'s, so they get no times')
    return dict(out, status='MATCHED', map=m.as_dict(), slots=rows, timed_back=cutoff, reason=reason)


class ChartMap:
    """Price <-> y and time <-> x for one picture."""

    def __init__(self, scale, pitch=None, ref_x=None, slots=None, tf_seconds=None):
        self.scale, self.pitch, self.ref_x = scale, pitch, ref_x
        self.slots = sorted(slots or [], key=lambda r: r['x'])
        self.tf_seconds = tf_seconds

    def y(self, price):
        return self.scale.y(price) if self.scale else None

    def price(self, y):
        return self.scale.price(y) if self.scale else None

    def x(self, t):
        """x of the candle that holds time t (seconds), or None when it is outside the matched candles."""
        if not self.slots:
            return None
        ts = [r['t'] for r in self.slots]
        if t < ts[0] or t > ts[-1]+(self.tf_seconds or 0):
            return None
        i = int(np.searchsorted(ts, t, side='right'))-1
        return self.slots[max(0, i)]['x']

    def time(self, x):
        if not self.slots or not self.pitch:
            return None
        best = min(self.slots, key=lambda r: abs(r['x']-x))
        return best['t'] if abs(best['x']-x) <= self.pitch/2 else None

    def as_dict(self):
        return {'price_map': self.scale.as_dict() if self.scale else None, 'pitch_px': self.pitch, 'right_candle_x': self.ref_x,
                'times': bool(self.slots), 'first_time': self.slots[0]['t'] if self.slots else None,
                'last_time': self.slots[-1]['t'] if self.slots else None}


# ------------------------------------------------------------------------------------------------ manual calibration
def edge_signature(rgb, side='right', frac=0.12):
    """A small fingerprint of the price-scale strip: grey writing only (coloured price tags move with the price and are
    left out). It changes when the scale's labels move, that is when the chart is scrolled or zoomed up or down."""
    import cv2
    H, W = rgb.shape[:2]
    w = max(8, int(W*frac))
    strip = rgb[:, W-w:] if side == 'right' else rgb[:, :w]
    hsv = cv2.cvtColor(strip, cv2.COLOR_RGB2HSV)
    grey = cv2.cvtColor(strip, cv2.COLOR_RGB2GRAY).astype(float)
    bg = float(np.median(grey))
    grey[(hsv[..., 1] > 60) & (hsv[..., 2] > 60)] = bg
    small = cv2.resize(np.abs(grey-bg), (6, 48), interpolation=cv2.INTER_AREA)
    return [int(v) for v in np.clip(small/8, 0, 15).astype(int).ravel()]


def same_edge(a, b, tolerance=0.06):
    if not a or not b or len(a) != len(b):
        return False
    a, b = np.array(a), np.array(b)
    return float((np.abs(a-b) > 2).mean()) <= tolerance


def calibration_record(points, rgb, *, kind='linear', side='right', frame_id=None):
    """Checks two points and returns what is saved for one chart."""
    if not isinstance(points, list) or len(points) != 2:
        raise ValueError('Give exactly two points.')
    clean = []
    H, W = rgb.shape[:2]
    for p in points:
        try:
            y, price = float(p['y']), float(p['price'])
            x = float(p.get('x', W-1 if side == 'right' else 0))
        except (KeyError, TypeError, ValueError):
            raise ValueError('Each point needs a height (y) on the picture and a price.')
        if not (0 <= y < H and 0 <= x < W) or not math.isfinite(price) or price <= 0:
            raise ValueError('A point is outside the picture or its price is not a positive number.')
        clean.append({'x': x, 'y': y, 'price': price})
    if abs(clean[0]['y']-clean[1]['y']) < 20:
        raise ValueError('Put the two points at least 20 px apart (further apart is more exact).')
    if kind not in ('linear', 'log'):
        raise ValueError('The scale is linear or log.')
    if side not in ('right', 'left'):
        raise ValueError('The price scale is on the right or the left.')
    Map.from_points(clean, kind)
    xs = [p['x'] for p in clean]
    edge = int(max(10, min(xs)-30)) if side == 'right' else int(min(W-10, max(xs)+30))
    sig = edge_signature(rgb, side)
    return {'points': clean, 'kind': kind, 'side': side, 'size': [W, H], 'edge': edge, 'signature': sig,
            'blank_edge': sum(1 for v in sig if v > 2) < 3, 'frame_id': frame_id, 'saved': int(time.time())}


def calibration_for(record, rgb):
    """(Map, plot edge, side, None) when the saved points still fit this picture, else (None, None, None, reason)."""
    if not record:
        return None, None, None, 'No manual calibration saved for this chart.'
    H, W = rgb.shape[:2]
    if list(record.get('size') or []) != [W, H]:
        return None, None, None, 'The picture size changed since you calibrated: calibrate again.'
    if not same_edge(record.get('signature'), edge_signature(rgb, record.get('side', 'right'))):
        return None, None, None, ('The price scale moved since you calibrated (scrolled or zoomed, or the mouse is over the '
                                  'scale): calibrate again.')
    return Map.from_points(record['points'], record.get('kind', 'linear')), record['edge'], record.get('side', 'right'), None
