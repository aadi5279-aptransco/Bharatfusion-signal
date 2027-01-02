"""Candles, volume bars and indicator lines found in the pixels of the price pane.

Nothing here invents a value: a candle's open/high/low/close is the price of the pixel rows its body and wick cover,
through the price scale read from the labels, so each is only as exact as one pixel (stated as `precision`).
"""
from __future__ import annotations

import cv2
import numpy as np


def rgb_hex(c):
    return '#%02x%02x%02x' % tuple(int(v) for v in c)


def dist_to(img, colour):
    d = img.astype(np.int32) - np.array(colour, dtype=np.int32)
    return np.sqrt((d * d).sum(axis=2))


def mode_colour(pixels):
    if len(pixels) == 0:
        return None, 0
    p = pixels.astype(np.int32)
    packed = (p[:, 0] << 16) | (p[:, 1] << 8) | p[:, 2]
    vals, counts = np.unique(packed, return_counts=True)
    i = int(counts.argmax())
    v = int(vals[i])
    return (v >> 16 & 255, v >> 8 & 255, v & 255), int(counts[i])


def background(rgb, step=2):
    colour, _ = mode_colour(rgb[::step, ::step].reshape(-1, 3))
    return colour


def _top_colours(pixels, k=8, shift=3):
    """Most common colours, counted in groups of similar shades (JPEG noise splits one colour into many);
    each group is reported as its average colour."""
    p = pixels.astype(np.int32)
    q = p >> shift
    packed = (q[:, 0] << 16) | (q[:, 1] << 8) | q[:, 2]
    vals, inverse, counts = np.unique(packed, return_inverse=True, return_counts=True)
    order = np.argsort(-counts)[:k]
    out = []
    for i in order:
        mean = p[inverse.ravel() == i].mean(axis=0)
        out.append((tuple(int(round(v)) for v in mean), int(counts[i])))
    return out


def _purity(c):
    mx, mn = max(c), min(c)
    return (mx - mn) / 255.0 * (mx / 255.0)


def candle_colours(rgb, bg, ok):
    """The candle colours: the purest common green and the purest common red. Volume bars drawn see-through are
    the same hue but paler (mixed with the background), so the purest common colour is the candle's."""
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    sat = (s >= 60) & (v >= 60) & (dist_to(rgb, bg) > 40) & ok
    found = {}
    for name, fam in (('up', sat & (h >= 35) & (h <= 100)), ('down', sat & ((h <= 12) | (h >= 160)))):
        px = rgb[fam]
        if len(px) < 15:
            found[name] = None
            continue
        tops = _top_colours(px)
        floor = tops[0][1] * 0.15
        found[name] = max((c for c, n in tops if n >= floor), key=_purity)
    return found, sat


def _components(mask):
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=8)
    comps = []
    for k in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[k])
        comps.append({'labels': [k], 'x0': x, 'x1': x + w - 1, 'y0': y, 'y1': y + h - 1, 'area': area})
    return lab, comps


def _merge_stacked(comps):
    """Pieces of one candle cut apart by a line drawn across it share the same columns: join them."""
    out = []
    for c in sorted(comps, key=lambda c: (c['x0'], c['y0'])):
        for g in out:
            overlap = min(g['x1'], c['x1']) - max(g['x0'], c['x0']) + 1
            gap = max(c['y0'] - g['y1'], g['y0'] - c['y1']) - 1
            if overlap >= 0.6 * min(g['x1'] - g['x0'] + 1, c['x1'] - c['x0'] + 1) and gap <= 4:
                g['labels'] += c['labels']
                g['x0'], g['x1'] = min(g['x0'], c['x0']), max(g['x1'], c['x1'])
                g['y0'], g['y1'] = min(g['y0'], c['y0']), max(g['y1'], c['y1'])
                g['area'] += c['area']
                break
        else:
            out.append(dict(c, labels=list(c['labels'])))
    return out


def _drop_dotted_lines(comps):
    """The dotted 'last price' line is drawn in the candle colour: many flat pieces on one row. Not candles."""
    flat = [c for c in comps if c['y1'] - c['y0'] <= 1]
    rows = {}
    for c in flat:
        rows.setdefault(c['y0'], []).append(c)
    dotted = set()
    for y, items in rows.items():
        near = items + rows.get(y - 1, []) + rows.get(y + 1, [])
        if len(near) >= 4:
            dotted.update(id(c) for c in near)
    widths = sorted(c['x1'] - c['x0'] + 1 for c in comps if id(c) not in dotted) or [1]
    wide = 5 * widths[len(widths) // 2]
    return [c for c in comps if id(c) not in dotted and not (c['y1'] - c['y0'] <= 2 and c['x1'] - c['x0'] + 1 > wide)]


def _extend_wick(faint, top, bottom, x0, x1, limit=400):
    """Follows a wick past the solid colour where it is drawn faint (smoothed or JPEG-blurred): only while the faint
    colour stays as thin as a wick. A row as wide as the body (a volume bar, a line) ends it. Candles 1-3 px wide have
    no separate wick to follow."""
    H, W = faint.shape
    width = x1 - x0 + 1
    if width < 4:
        return top, bottom
    thin = 2
    cx = (x0 + x1) // 2
    a, b = max(0, cx - 1), min(W, cx + 2)
    wa, wb = max(0, x0 - 1), min(W, x1 + 2)
    y = top
    while y > 0 and top - y < limit and faint[y - 1, a:b].any() and faint[y - 1, wa:wb].sum() <= thin:
        y -= 1
    new_top = y
    y = bottom
    while y < H and y - bottom < limit and faint[y, a:b].any() and faint[y, wa:wb].sum() <= thin:
        y += 1
    return new_top, y


def _pitch(centres):
    if len(centres) < 3:
        return None
    d = np.diff(np.sort(np.array(centres, dtype=float)))
    d = d[d >= 1.5]
    return float(np.median(d)) if len(d) else None


def _on_grid(candles, pitch, body_w):
    """Keeps the pieces that stand on the chart's even candle grid. Returns (kept, spacing, dropped).

    The spacing is rarely a whole number of pixels (12.15 px on a TradingView 1-hour chart, 6.1 px on a 5-minute one), so
    measuring every candle from one end with a rounded spacing drifts off the grid within a few dozen candles, and one
    stray piece at that end (a marker, a label, a sliver of a volume bar) shifts the whole grid: both threw out most of
    the real candles. Here the spacings within 0.6 px of the measured one are tried as a rhythm: each candle votes with its
    place inside the spacing, and votes that point the same way add up. The steps are fine enough that the last of
    hundreds of candles is still in time: with steps of 0.02 px, 349 candles at 4.23 px were taken for 3.44 px (Dhan's
    chart, seen live on 29 Dec 2026). The spacing and position are then fitted to all the candles on the grid."""
    cx = np.array([c['cx'] for c in candles], float)
    wt = np.minimum(np.array([c['w'] for c in candles], float), float(max(1, body_w)))
    tol = max(1.5, 0.3 * pitch)
    lo, hi = max(1.5, pitch - 0.6), pitch + 0.6
    step = min(0.02, max(0.0002, 0.1 * lo * lo / max(1.0, float(np.ptp(cx)))))
    tries = np.append(np.arange(lo, hi + step / 2, step), pitch)
    turn = np.concatenate([np.exp(2j * np.pi * cx[None, :] / part[:, None]) @ wt
                           for part in np.array_split(tries, 1 + len(tries) // 500)])
    best = int((np.abs(turn) * (1 - 0.02 * np.abs(tries - pitch) / 0.6)).argmax())     # equally good: the nearer one
    p = float(tries[best])
    ref = float(np.angle(turn[best]) / (2 * np.pi) * p)
    k = np.round((cx - ref) / p)
    on = np.abs(cx - ref - k * p) <= tol
    if on.sum() >= 3 and np.ptp(k[on]) > 0:           # fit the spacing and the grid's position to every candle on it
        p, ref = (float(v) for v in np.polyfit(k[on], cx[on], 1))
        k = np.round((cx - ref) / p)
        on = np.abs(cx - ref - k * p) <= tol
    return [c for c, o in zip(candles, on) if o], p, int((~on).sum())


def find_candles(rgb, scale, *, y_offset=0, x_offset=0, ok=None):
    """rgb: the price pane only. Returns (result dict, masks used) - masks let volume and line finders skip candles."""
    H, W = rgb.shape[:2]
    ok = np.ones((H, W), bool) if ok is None else ok
    bg = background(rgb)
    colours, sat = candle_colours(rgb, bg, ok)
    masks, faint = {}, {}
    raw = []
    for name, colour in colours.items():
        if colour is None:
            masks[name] = np.zeros((H, W), bool)
            continue
        contrast = float(np.linalg.norm(np.array(colour, float) - np.array(bg, float)))
        faint[name] = alpha_mask(rgb, bg, colour, 0.3, 1.6, max(45.0, 0.45 * contrast))[0] & ok
        tol = max(30.0, 0.15 * float(np.linalg.norm(np.array(colour) - np.array(bg))))
        m = (dist_to(rgb, colour) <= tol) & ok
        masks[name] = m
        lab, comps = _components(m)
        for c in _merge_stacked(_drop_dotted_lines(comps)):
            c.update(dir=name, lab=lab)
            raw.append(c)
    raw = [c for c in raw if c['area'] >= 2]
    result = {'status': 'DATA INSUFFICIENT', 'count': 0, 'items': [], 'bg': rgb_hex(bg),
              'colours': {k: (rgb_hex(v) if v else None) for k, v in colours.items()}}
    if not raw:
        result['note'] = 'No green/red candles found in the price pane.'
        return result, masks, bg, sat
    centres = [(c['x0'] + c['x1']) / 2 for c in raw]
    pitch = _pitch(centres)
    widths = sorted(c['x1'] - c['x0'] + 1 for c in raw)
    body_w = widths[len(widths) // 2]
    # The true spacing first (3.5 px, not the 4 px between most neighbours): two touching candles are 6 px wide there, and
    # with the rounded spacing they passed for one piece that stands off the grid.
    singles = [{'cx': x, 'w': c['x1'] - c['x0'] + 1} for x, c in zip(centres, raw) if pitch and c['x1'] - c['x0'] + 1 <= 1.6 * pitch]
    exact = _on_grid(singles, pitch, body_w)[1] if len(singles) >= 5 else None
    pitch = exact or pitch
    one = min(body_w, max(1, int(pitch))) if pitch else body_w          # n touching candles: n-1 spacings and one body wide
    candles = []
    for c in raw:                                     # touching candles of one colour (zoomed far out): split evenly
        w = c['x1'] - c['x0'] + 1
        parts = 1 + int(round((w - one) / pitch)) if pitch and w >= pitch + one - 1 else 1
        for k in range(max(1, parts)):
            x0 = c['x0'] + int(round(k * w / parts)) if parts > 1 else c['x0']
            x1 = c['x0'] + int(round((k + 1) * w / parts)) - 1 if parts > 1 else c['x1']
            sub = np.isin(c['lab'][c['y0']:c['y1'] + 1, x0:x1 + 1], c['labels'])
            cols = sub.any(axis=0)
            if not cols.any():
                continue
            sub = sub[:, cols]
            tops = sub.argmax(axis=0)
            bots = sub.shape[0] - 1 - sub[::-1].argmax(axis=0)
            hi_y, lo_y = int(tops.min()), int(bots.max()) + 1
            body_top, body_bot = float(np.median(tops)), float(np.median(bots)) + 1
            hi_y, lo_y = _extend_wick(faint[c['dir']], c['y0'] + hi_y, c['y0'] + lo_y, x0, x1)
            hi_y, lo_y = hi_y - c['y0'], lo_y - c['y0']
            y_a, y_b = max(0, c['y0'] - 2), min(H, c['y1'] + 3)
            hidden = not ok[y_a:y_b, max(0, x0 - 1):min(W, x1 + 2)].all()
            candles.append({'dir': c['dir'], 'x0': x0, 'x1': x1, 'cx': (x0 + x1) / 2, 'w': int(cols.sum()), 'hidden': hidden,
                            'hi_y': c['y0'] + hi_y, 'lo_y': c['y0'] + lo_y, 'bt_y': c['y0'] + body_top,
                            'bb_y': c['y0'] + body_bot})
    candles.sort(key=lambda c: c['cx'])
    slivers = 0
    if body_w >= 4:      # a 1-2 px sliver beside 5 px bodies is the edge of a price or volume tag, legend text or a candle
        keep = [c for c in candles if c['w'] >= 0.5 * body_w or c['hidden']]       # cut by the picture's edge, not a candle
        slivers, candles = len(candles) - len(keep), keep
    pitch = exact or _pitch([c['cx'] for c in candles]) or pitch
    dropped = 0
    if pitch and len(candles) >= 5:                   # candles sit on an even grid; pieces off the grid are not candles
        candles, pitch, dropped = _on_grid(candles, pitch, body_w)
    wicks = sum(1 for c in candles if c['hi_y'] < c['bt_y'] - 0.5 or c['lo_y'] > c['bb_y'] + 0.5)
    items = []
    for i, c in enumerate(candles):
        Y = lambda y: y + y_offset
        hi, lo = scale.price(Y(c['hi_y'])), scale.price(Y(c['lo_y']))
        top, bot = scale.price(Y(c['bt_y'])), scale.price(Y(c['bb_y']))
        separable = c['w'] >= 3
        o, cl = (bot, top) if c['dir'] == 'up' else (top, bot)
        item = {'i': i, 'x': round(c['cx'] + x_offset, 1), 'dir': c['dir'], 'o': o if separable else None,
                      'h': hi, 'l': lo, 'c': cl if separable else None, 'w_px': c['w'],
                      'y': {'h': Y(c['hi_y']), 'l': Y(c['lo_y']), 'top': Y(c['bt_y']), 'bottom': Y(c['bb_y'])}}
        if c['hidden']:
            item['partly_hidden'] = 'touches writing on the chart (legend or label): its prices may be cut'
        items.append(item)
    result.update(status='READ' if items else 'DATA INSUFFICIENT', count=len(items), items=items,
                  pitch_px=round(pitch, 2) if pitch else None, body_px=body_w, dropped_off_grid=dropped,
                  slivers_left_out=slivers, wicks_seen=wicks)
    if items and wicks == 0 and len(items) >= 10:
        result['warning'] = 'No wicks seen in the candle colour: high/low may be the body ends (wicks drawn grey?).'
    if items and items[-1]['o'] is None:
        result['warning'] = 'Candles are 1-2 px wide (zoomed far out): open/close cannot be told apart, only high/low.'
    return result, masks, bg, sat


def alpha_mask(rgb, bg, colour, lo, hi, resid_max):
    """Pixels that are `colour` laid over the background at partial strength (see-through bars, smoothed lines)."""
    d = rgb.astype(np.float32) - np.array(bg, np.float32)
    cv = np.array(colour, np.float32) - np.array(bg, np.float32)
    n2 = float((cv * cv).sum()) or 1.0
    a = (d @ cv) / n2
    resid = np.sqrt(np.maximum(0, (d * d).sum(axis=2) - (a * a) * n2))
    return (a >= lo) & (a <= hi) & (resid <= resid_max), a


def find_volume(rgb, bg, colours, candles, ok, *, x_offset=0, y_offset=0, separate=False):
    """Volume bars: see-through bars at the bottom of the price pane (TradingView style), or solid bars in their own
    pane (separate=True, rgb is that pane). Each bar is measured under its candle, column by column, so a wick drawn
    across the bar does not cut it. Heights are relative: the picture prints no volume numbers, so none are claimed."""
    H, W = rgb.shape[:2]
    ok = np.ones((H, W), bool) if ok is None else ok
    mask = np.zeros((H, W), bool)
    which = np.zeros((H, W), np.int8)
    for k, (name, colour) in enumerate(colours.items(), start=1):
        if colour is None:
            continue
        m = (dist_to(rgb, colour) <= 30) if separate else alpha_mask(rgb, bg, colour, 0.15, 0.85, 22)[0]
        m &= ok
        mask |= m
        which[m] = k
    rows = mask.sum(axis=1)
    if rows.max(initial=0) < 3:
        return {'status': 'not found', 'note': 'No volume bars seen.'}, mask
    base = int(np.where(rows >= 0.5 * rows.max())[0].max())          # bars stand on one common base line
    limit = 0 if separate else int(base - 0.5 * H)                     # overlays use the lower part of the pane only
    bars = []
    for c in candles.get('items', []):
        half = max(0, (c.get('w_px') or 1) // 2)
        cx = int(round(c['x'] - x_offset))
        cols = range(max(0, cx - half), min(W, cx + half + 1))
        tops, kinds = [], []
        for x in cols:
            ys = np.where(mask[max(0, limit):base + 1, x])[0]
            if len(ys) and ys.max() + max(0, limit) >= base - 1:       # reaches the base: part of a bar
                tops.append(int(ys.min()) + max(0, limit))
                kinds.append(int(np.bincount(which[max(0, limit):base + 1, x][ys]).argmax()))
        if len(tops) >= max(1, len(cols) // 3):
            top = int(np.median(tops))
            kind = max(set(kinds), key=kinds.count)
            bars.append({'candle': c['i'], 'x': c['x'], 'dir': list(colours)[kind - 1], 'height_px': base - top + 1})
    if len(bars) < 3:
        return {'status': 'not found', 'note': 'No row of volume bars on a common base line.'}, mask
    tallest = max(b['height_px'] for b in bars)
    for b in bars:
        b['relative'] = round(b['height_px'] / tallest, 3)
    by_candle = {c['i']: c['dir'] for c in candles.get('items', [])}
    same = sum(1 for b in bars if by_candle.get(b['candle']) == b['dir'])
    return {'status': 'READ', 'placement': 'own pane' if separate else 'see-through, inside the price pane',
            'count': len(bars), 'matched_to_candles': len(bars), 'colour_agrees_with_candle': same,
            'basis': 'calculated from bar heights - relative only (the picture shows no volume numbers)',
            'base_y': base + y_offset, 'bars': bars}, mask


def find_lines(rgb, bg, scale, sat, exclude, ok, candles, *, y_offset=0, x_offset=0, min_cover=0.2):
    """Indicator lines (moving averages, VWAP ...): long thin runs of one colour that is not a candle colour."""
    H, W = rgb.shape[:2]
    rest = sat & ok & ~exclude
    px = rgb[rest]
    if len(px) < 20:
        return []
    picked = []
    for colour, n in _top_colours(px, 12):
        if n < max(20, 0.05 * W):
            break
        if any(np.linalg.norm(np.array(colour) - np.array(p)) < 60 for p in picked):
            continue
        picked.append(colour)
    lines, kept = [], []
    cand_x = [(c['x'], c['i']) for c in candles.get('items', [])]
    for colour in picked:
        m, a = alpha_mask(rgb, bg, colour, 0.45, 1.6, 40)
        m &= ok & ~exclude
        cols = np.where(m.any(axis=0))[0]
        if len(cols) < max(15, min_cover * W):
            continue
        pts = {}
        for x in cols:
            ys = np.where(m[:, x])[0]
            if ys.max() - ys.min() > 40:              # a column cut by something tall: skip it
                continue
            w = a[ys, x]
            pts[int(x)] = float((ys * w).sum() / w.sum()) + 0.5
        if len(pts) < max(15, min_cover * W):
            continue
        xs = sorted(pts)
        jumps = sum(1 for p, q in zip(xs, xs[1:]) if q - p <= 2 and abs(pts[q] - pts[p]) > 25)
        if jumps > 0.1 * len(xs):                     # not a continuous line
            continue
        shade = False                                 # the soft edge of a line already found, in a lighter shade
        for other in kept:
            shared = [x for x in xs if x in other]
            if len(shared) >= 0.5 * len(xs) and sum(abs(pts[x] - other[x]) <= 2 for x in shared) >= 0.7 * len(shared):
                shade = True
                break
        if shade:
            continue
        kept.append(pts)
        values = []
        for cx, i in cand_x:
            x = int(round(cx - x_offset))             # candle centres are in full-picture x
            near = [k for k in (x, x - 1, x + 1, x - 2, x + 2) if k in pts]
            if near:
                values.append({'candle': i, 'value': scale.price(pts[near[0]] + y_offset)})
        last_x = xs[-1]
        lines.append({'colour': rgb_hex(colour), 'rgb': list(colour), 'points': len(xs),
                      'cover': round(len(xs) / W, 3), 'from_x': xs[0] + x_offset, 'to_x': last_x + x_offset,
                      'last_value': scale.price(pts[last_x] + y_offset), 'last_y': pts[last_x] + y_offset,
                      'at_candles': values,
                      'path': [[x + x_offset, round(pts[x] + y_offset, 1)] for x in xs[::max(1, len(xs) // 120)]]})
    return lines
