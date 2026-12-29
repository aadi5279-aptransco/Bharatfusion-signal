"""Reads one chart picture: price scale, current-price tag, time labels, candles, volume and indicator lines, with
cross-checks against what the page itself showed (legend, page-text labels) and one overall confidence.

Rules kept here:
- A value is 'observed' only when it is printed on the chart (a label or price tag read by OCR, or page text).
- Candle prices are 'calculated' from pixel rows through the fitted scale, and carry their one-pixel precision.
- Anything that cannot be read is DATA INSUFFICIENT with the reason; nothing is filled in.
"""
from __future__ import annotations

import math
import re
import time

import cv2
import numpy as np

from . import ocr
from .candles import background, dist_to, find_candles, find_lines, find_volume, rgb_hex
from .scale import columns, fit, numeric_texts, regular_steps

VERSION = 1


def insufficient(reason, **extra):
    return {'status': 'DATA INSUFFICIENT', 'reason': reason, 'confidence': 0, **extra}


def _decimals(labels, precision):
    d = max([t.get('decimals', 0) for t in labels] or [0])
    if precision and precision > 0:
        d = max(d, min(4, max(0, math.ceil(-math.log10(precision)) + 1)))
    return d


def _beside_colour(rgb, t):
    """Colour just left and right of a piece of text on its middle rows: a price tag's fill, or the axis colour."""
    H, W = rgb.shape[:2]
    y0, y1 = max(0, int(round(t['cy'])) - 1), min(H, int(round(t['cy'])) + 2)
    xl, xr = int(t['x0']), int(math.ceil(t['x1']))
    parts = [rgb[y0:y1, max(0, xl - 3):max(0, xl - 1)], rgb[y0:y1, min(W, xr + 1):min(W, xr + 3)]]
    px = np.concatenate([p.reshape(-1, 3) for p in parts if p.size]) if any(p.size for p in parts) else None
    if px is None or len(px) < 2:
        return None
    return tuple(int(v) for v in np.median(px, axis=0))


def _fill_colour(rgb, t):
    """The colour a piece of text stands on: the most common colour inside its box. On Dhan's chart a tag is hardly wider
    than its text, so the pixels beside the text are the plain scale again (seen live, 29 Dec 2026)."""
    H, W = rgb.shape[:2]
    y0, y1 = max(0, int(t['y0']) + 2), min(H, int(math.ceil(t['y1'])) - 2)
    x0, x1 = max(0, int(t['x0']) + 1), min(W, int(math.ceil(t['x1'])) - 1)
    if y1 - y0 < 3 or x1 - x0 < 6:
        return None
    vals, counts = np.unique(rgb[y0:y1, x0:x1].reshape(-1, 3), axis=0, return_counts=True)
    return tuple(int(v) for v in vals[counts.argmax()]) if counts.max() >= 0.3 * counts.sum() else None


def _tag_left(rgb, t, colour):
    y = int(round(t['cy']))
    x = int(t['x0'])
    if not (0 <= y < rgb.shape[0]):
        return x
    row = rgb[y].astype(np.int32)
    while x > 0 and np.sqrt(((row[x - 1] - np.array(colour)) ** 2).sum()) < 45:
        x -= 1
    return x


def _grid_row(rgb, bg, cy, x0, x1):
    """The faint grid line under a label gives its exact height; None when the chart has no grid. Candles and
    lines cross grid rows, so the row is judged by how much of it is one colour that is not the background."""
    H = rgb.shape[0]
    best, best_frac = None, 0.0
    for r in range(max(0, int(cy) - 5), min(H, int(cy) + 6)):
        row = rgb[r, x0:x1]
        if len(row) < 20:
            return None
        on = dist_to(row[None], bg)[0] > 5
        if on.mean() < 0.4:
            continue
        vals, counts = np.unique(row[on], axis=0, return_counts=True)
        mode = vals[counts.argmax()]
        frac = float((dist_to(row[None], mode)[0] <= 6).mean())
        if frac >= 0.4 and (best is None or abs(r + 0.5 - cy) < abs(best + 0.5 - cy)):
            best, best_frac = r, frac               # nearest qualifying row: a pane border nearby is not the grid
    return None if best is None else best + 0.5


def _ink_centre(rgb, t, axis_bg):
    """Height of a label from its ink, steadier than the OCR box (which pads unevenly)."""
    H, W = rgb.shape[:2]
    x0, x1 = max(0, int(t['x0'])), min(W, int(math.ceil(t['x1'])))
    y0, y1 = max(0, int(t['y0']) - 1), min(H, int(math.ceil(t['y1'])) + 1)
    box = rgb[y0:y1, x0:x1]
    if box.size == 0:
        return t['cy']
    ink = np.clip((dist_to(box, axis_bg) - 30) / 90, 0, 1).sum(axis=1)
    if ink.sum() <= 0:
        return t['cy']
    return y0 + float((ink * (np.arange(len(ink)) + 0.5)).sum() / ink.sum())


def _line_colour(rgb, y, x0, x1, bg):
    """The colour of the line drawn along a row, or None."""
    row = rgb[int(y), x0:x1] if 0 <= int(y) < rgb.shape[0] else rgb[:0, 0]
    row = row[dist_to(row[None], bg)[0] > 5] if len(row) else row
    if len(row) < 20:
        return None
    vals, counts = np.unique(row, axis=0, return_counts=True)
    return vals[counts.argmax()].astype(float)


def _separators(rgb, bg, x0, x1, y0, y1, avoid, unsure=(), grid=None):
    """Rows that are a solid line across the whole plot (pane borders), away from price-label heights. unsure: heights of
    labels that are not on the price scale; a line there is a border when it is not drawn in the grid's colour (the border
    can cut the top label of the pane below in half: Dhan's chart, seen live on 29 Dec 2026)."""
    out = []
    for r in range(y0, y1):
        row = rgb[r, x0:x1]
        diff = dist_to(row[None], bg)[0] > 12
        if diff.mean() >= 0.92 and row[diff].std(axis=0).max() < 20 and all(abs(r + 0.5 - a) > 3 for a in avoid):
            if any(abs(r + 0.5 - a) <= 3 for a in unsure):
                own = _line_colour(rgb, r, x0, x1, bg)
                if grid is None or own is None or np.linalg.norm(own - grid) <= 10:
                    continue
            out.append(r)
    return out


def _time_row(texts, H, below):
    band = [t for t in texts if t['cy'] > max(below, 0.75 * H) and (ocr.is_time_label(t['text']))]
    if not band:
        return None
    rows = {}
    for t in band:
        rows.setdefault(round(t['cy'] / 6), []).append(t)
    row = max(rows.values(), key=len)
    if len(row) < 2:
        return None
    return sorted(row, key=lambda t: t['cx'])


def read_picture(data, parsed=None, meta=None):
    t_start = time.perf_counter()
    parsed = parsed if isinstance(parsed, dict) else {}
    meta = meta if isinstance(meta, dict) else {}
    bgr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None
    if bgr is None:
        return insufficient('The picture could not be opened.')
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    H, W = rgb.shape[:2]
    try:
        texts = ocr.read_texts(bgr)
    except ocr.OcrUnavailable as exc:
        return insufficient(str(exc))
    looks = ['whole picture']

    def best_axis(texts):
        best = None
        for col in columns(numeric_texts(texts), W)[:4]:
            for t in col['items']:
                t['y'] = t['cy']
            got = fit(col['items'])
            if got and (best is None or len(got[1]) > len(best[1][1])):
                best = (col, got)
        return best

    axis = best_axis(texts)
    if axis is None or len(axis[1][1]) < 4:          # a closer look at both edges, twice the size
        for side in ('right', 'left'):
            x0, x1 = (int(W * 0.7), W) if side == 'right' else (0, int(W * 0.3))
            texts = ocr.merge(texts, ocr.read_texts(bgr[:, x0:x1], offset=(x0, 0), upscale=2.0))
        looks.append('both edges at 2x')
        axis = best_axis(texts)
    manual = None
    if axis is None:
        from ..coords import calibration_for
        cal_map, cal_edge, cal_side, cal_why = calibration_for(meta.get('_calibration'), rgb)
        if cal_map is None:
            return insufficient('No price scale found: fewer than two price labels could be read on the chart edge. '
                                'You can calibrate this chart by hand on the captures page (two prices on the scale).'
                                + (' ' + cal_why if meta.get('_calibration') else ''),
                                texts_read=len(texts), looks=looks, ms=round((time.perf_counter() - t_start) * 1000))
        manual = dict(map=cal_map, edge=cal_edge, side=cal_side, record=meta['_calibration'])
    if manual:
        scale, right = manual['map'], manual['side'] == 'right'
        inliers, outliers, rms, labels, tags, refined = [], [], 0.0, [], [], 0
        col = {'x0': manual['edge'], 'x1': W - 1} if right else {'x0': 0, 'x1': manual['edge']}
        px0, px1 = (0, manual['edge']) if right else (manual['edge'], W)
        times = _time_row(texts, H, 0)
        py1 = max(10, int(min(t['y0'] for t in times)) - 3) if times else H
        plot_bg = background(rgb[0:py1, px0:px1])
        ys = [p['y'] for p in manual['record']['points']]
        seps = _separators(rgb, plot_bg, px0, px1, 0, py1, ys)
        below = [r for r in seps if r > max(ys)]
        above = [r for r in seps if r < min(ys)]
        pt, pb = (above[-1] + 1 if above else 0), (below[0] if below else py1)
    else:
        col, (scale, inliers, outliers, rms) = axis
        right = col['right']

    if not manual:
        # Coloured boxes on the scale are price tags (last price, indicator values), not tick labels.
        strip = rgb[:, max(0, int(col['x0']) - 2):min(W, int(col['x1']) + 3)]
        axis_bg = background(strip, 1)
        tags, labels = [], []
        for t in texts:
            if t['x1'] < col['x0'] - 4 or t['x0'] > col['x1'] + 4:
                continue
            ring = next((c for c in (_fill_colour(rgb, t), _beside_colour(rgb, t))
                         if c and np.linalg.norm(np.array(c) - np.array(axis_bg)) > 60), None)
            if ring:
                got = ocr.axis_number(t['text'])
                tags.append({**t, 'colour': ring, 'value': got[0] if got else None, 'decimals': got[1] if got else 0})
        tag_ids = {id(t) for t in tags}
        labels = [t for t in col['items'] if not any(abs(t['cy'] - g['cy']) < 2 and abs(t['cx'] - g['cx']) < 4 for g in tags)]

        # Plot area: left of the scale (or right of a left scale), above the time labels.
        edge = min([int(col['x0'])] + [_tag_left(rgb, g, g['colour']) for g in tags]) if right else \
            max([int(math.ceil(col['x1']))] + [int(g['x1']) for g in tags])
        px0, px1 = (0, max(10, edge - 3)) if right else (min(W - 10, edge + 3), W)
        times = _time_row(texts, H, max(t['cy'] for t in labels) if labels else 0)
        py1 = max(10, int(min(t['y0'] for t in times)) - 3) if times else H
        plot_bg = background(rgb[0:py1, px0:px1])

        # Refit on the exact grid rows when the chart has grid lines.
        refined = 0
        for t in labels:
            t['ink_y'] = _ink_centre(rgb, t, axis_bg)
            g = _grid_row(rgb, plot_bg, t['ink_y'], px0, px1)
            t['y'] = g if g is not None else t['ink_y']
            refined += g is not None
        if refined < 0.6 * len(labels):
            for t in labels:
                t['y'] = t['ink_y']
        elif refined < len(labels):                       # put labels without a grid row on the same footing
            shift = float(np.median([t['y'] - t['ink_y'] for t in labels if t['y'] != t['ink_y']]))
            for t in labels:
                if t['y'] == t['ink_y']:
                    t['y'] = t['ink_y'] + shift
        got = fit(labels) if len(labels) >= 2 else None
        if got is None:
            return insufficient('The price labels found do not agree on one price scale.', ms=round((time.perf_counter() - t_start) * 1000))
        scale, inliers, outliers, rms = got

        ys = [t['y'] for t in inliers]
        # Where labels are, or would be (a tag can hide one). A label that is not on the price scale counts where its text
        # stands: the top label of a pane below can snap to the pane's border, which must still be found (Dhan, 29 Dec 2026).
        on_scale = {id(t) for t in inliers}
        ticks = [t['y'] for t in inliers]
        unsure = [t['ink_y'] for t in labels if id(t) not in on_scale]
        lines_at = [c for c in (_line_colour(rgb, t['y'], px0, px1, plot_bg) for t in inliers if t['y'] != t['ink_y']) if c is not None]
        grid_colour = np.median(lines_at, axis=0) if len(lines_at) >= 3 else None
        vals = sorted(t['value'] for t in inliers)
        step = min((b - a for a, b in zip(vals, vals[1:]) if b > a), default=None)
        if step and scale.kind == 'linear':
            for k in range(1, 60):
                for v in (vals[0] - k * step, vals[-1] + k * step, *(a + step for a in vals)):
                    y = scale.y(v)
                    if 0 <= y <= py1:
                        ticks.append(y)
        seps = _separators(rgb, plot_bg, px0, px1, 0, py1, ticks, unsure, grid_colour)
        below = [r for r in seps if r > max(ys)]
        above = [r for r in seps if r < min(ys)]
        pt, pb = (above[-1] + 1 if above else 0), (below[0] if below else py1)

    ok = np.ones((pb - pt, px1 - px0), bool)
    for t in texts:                                   # legend and other writing inside the chart is not price data
        if t['x1'] < px0 or t['x0'] > px1 or t['y1'] < pt or t['y0'] > pb:
            continue
        ok[max(0, int(t['y0']) - 2 - pt):max(0, int(math.ceil(t['y1'])) + 2 - pt),
           max(0, int(t['x0']) - 2 - px0):max(0, int(math.ceil(t['x1'])) + 2 - px0)] = False
    pane = rgb[pt:pb, px0:px1]
    candles, masks, bg, sat = find_candles(pane, scale, y_offset=pt, x_offset=px0, ok=ok)
    colours = {k: (tuple(int(candles['colours'][k][i:i + 2], 16) for i in (1, 3, 5)) if candles['colours'][k] else None)
               for k in ('up', 'down')}
    cmask = masks['up'] | masks['down']
    cmask_wide = cv2.dilate(cmask.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    volume, vmask = find_volume(pane, bg, colours, candles, ok & ~cmask, x_offset=px0, y_offset=pt)
    if pb < py1 - 12:                                 # a pane under the price pane: volume may live there
        lower = rgb[pb + 2:py1, px0:px1]
        own, _ = find_volume(lower, background(lower), colours, candles, None, x_offset=px0, y_offset=pb + 2,
                             separate=True)
        if own.get('status') == 'READ' and own.get('matched_to_candles', 0) > volume.get('matched_to_candles', 0):
            volume, vmask = own, None
    exclude = cmask_wide | (vmask if vmask is not None else False)
    lines = find_lines(pane, bg, scale, sat, exclude, ok, candles, y_offset=pt, x_offset=px0)

    # ------------------------------------------------------------ current price and other tags
    items = candles.get('items', [])
    last = items[-1] if items else None
    precision = scale.per_px(last['y']['top'] if last else (pt + pb) / 2)
    decimals = _decimals(inliers, precision)
    checks = []
    current = insufficient('No price tag on the scale was read.')
    cur_tags = []
    # The price tag sits where the last candle closes. Position decides before colour: on Angel One's chart six tags stood
    # on the scale (Ichimoku, EMA, OI profile) and the price's teal was close enough to an Ichimoku line's green to be
    # handed to that line, so an Ichimoku value was read as the price (seen live, 21 Dec 2026).
    # A tag can only be the price when it belongs to the price pane and stands at its own value on the scale: an indicator
    # in a pane below (Squeeze Momentum, -3.67) or a tag pushed aside by its neighbours cannot be it.
    at_close, others = None, []

    def candle_like(g):
        return min((float(np.linalg.norm(np.array(g['colour']) - np.array(c))) for c in colours.values() if c), default=999.)
    for g in tags:
        g['scale_px'] = abs(scale.y(g['value']) - g['cy']) if g['value'] is not None else None
        g['own_place'] = g['scale_px'] is not None and g['scale_px'] <= 4 and pt <= g['cy'] <= pb
    if last and last['c'] is not None:
        close_y = last['y']['top'] if last['dir'] == 'up' else last['y']['bottom']
        near = [g for g in tags if g['own_place'] and abs(g['cy'] - close_y) <= 4]
        if near:
            at_close = min(near, key=lambda g: (abs(g['cy'] - close_y) > 2, candle_like(g), abs(g['cy'] - close_y)))
    for g in tags:
        if g['value'] is None or not pt <= g['cy'] <= pb or g['scale_px'] > 80:      # another pane's tag, or misread
            continue
        if g is at_close:
            cur_tags.append(g)
            continue
        near_candle = candle_like(g) < 70
        line = next((ln for ln in lines if np.linalg.norm(np.array(g['colour']) - np.array(ln['rgb'])) < 70), None)
        if line is not None and not near_candle:
            if 'tag_value' not in line or abs(line['last_value'] - g['value']) < abs(line['last_value'] - line['tag_value']):
                line['tag_value'] = g['value']                    # two green tags, one green line: the nearer value is its own
                line['tag_check'] = abs(line['last_value'] - g['value']) <= 3 * precision
        elif g['own_place']:
            (cur_tags if near_candle else others).append(g)
    if not cur_tags and len(others) == 1:             # the only tag there is, in a colour of its own
        cur_tags = others
    if not cur_tags and (others or any(g['scale_px'] is not None for g in tags)):
        current = insufficient('The price tag could not be told apart from the indicator tags on the scale.')
    if cur_tags:
        if last and last['c'] is not None:
            close_y = last['y']['top'] if last['dir'] == 'up' else last['y']['bottom']
            cur_tags.sort(key=lambda g: abs(g['cy'] - close_y))
        g = cur_tags[0]
        current = {'status': 'READ', 'value': round(g['value'], max(decimals, g['decimals'])), 'basis': 'observed',
                   'source': 'price tag on the price scale (OCR)', 'ocr_conf': g['conf'], 'y': round(g['cy'], 1),
                   'colour': rgb_hex(g['colour'])}
        checks.append({'what': 'Price tag sits at its own price on the fitted scale',
                       'ok': g['scale_px'] <= 3, 'detail': f"{g['scale_px']:.1f} px away"})
        if last and last['c'] is not None:
            close_y = last['y']['top'] if last['dir'] == 'up' else last['y']['bottom']
            checks.append({'what': 'Price tag level matches the last candle close',
                           'ok': abs(g['cy'] - close_y) <= 3, 'detail': f"{abs(g['cy'] - close_y):.1f} px apart"})

    # ------------------------------------------------------------ against what the page itself showed
    legend = parsed.get('legend_ohlc') if isinstance(parsed.get('legend_ohlc'), dict) else {}
    legend_ok = legend.get('status') == 'READ' or (legend.get('basis') == 'observed' and all(
        isinstance(legend.get(k), (int, float)) for k in ('open', 'high', 'low', 'close')))
    pointer_over = parsed.get('pointer_over_chart')
    if legend_ok and last:
        if pointer_over:
            checks.append({'what': 'Legend vs last candle', 'ok': None,
                           'detail': 'skipped: the mouse was over the chart, so the legend shows another candle'})
        else:
            for k, name in (('h', 'high'), ('l', 'low'), ('o', 'open'), ('c', 'close')):
                if last.get(k) is None or legend.get(name) is None:
                    continue
                gap = abs(last[k] - legend[name]) / precision
                checks.append({'what': f'Last candle {name} vs chart legend', 'ok': gap <= 2.0,
                               'detail': f'{gap:.1f} px apart'})
            if current.get('status') == 'READ' and legend.get('close') is not None:
                checks.append({'what': 'Price tag vs legend close', 'ok': abs(current['value'] - legend['close']) <= max(0.011, abs(legend['close']) * 1e-6) + 10 ** -decimals,
                               'detail': f"{current['value']} vs {legend['close']}"})
            if legend.get('close') is not None and legend.get('open') is not None and legend['close'] != legend['open']:
                checks.append({'what': 'Candle colour agrees with the legend (green = up)',
                               'ok': (legend['close'] > legend['open']) == (last['dir'] == 'up'), 'detail': last['dir']})
    page_scale = parsed.get('price_scale') or {}
    if page_scale.get('status') == 'READ' and page_scale.get('price_per_px') and scale.kind == 'linear':
        a, b = page_scale['price_per_px'], abs(scale.b)
        checks.append({'what': 'OCR scale vs page-text scale', 'ok': abs(a - b) <= 0.02 * a, 'detail': f'{b:.4g} vs {a:.4g} per px'})
    for ln in lines:
        if 'tag_check' in ln:
            checks.append({'what': f"Line {ln['colour']} end vs its price tag", 'ok': ln['tag_check'],
                           'detail': f"{ln['last_value']:.{decimals}f} vs {ln['tag_value']}"})
    # Lines named from the page's own legend: indicator values are printed in the line's colour.
    colored = (meta.get('texts') or {}).get('colored_texts') if isinstance(meta.get('texts'), dict) else None
    for ln in lines:
        for ct in colored if isinstance(colored, list) else []:
            ink = ct.get('color') if isinstance(ct, dict) else None
            if not (isinstance(ink, list) and len(ink) == 3 and all(isinstance(v, (int, float)) for v in ink)):
                continue
            if np.linalg.norm(np.array(ink, float) - np.array(ln['rgb'], float)) > 60:
                continue
            got = ocr.axis_number(str(ct.get('text', '')))
            if got and 'legend_value' not in ln:
                ln['legend_value'] = got[0]
                row = str(ct.get('row') or '').replace(str(ct.get('text', '')), ' ')
                ln['name'] = re.sub(r'\s+', ' ', row).strip(' ·:|')[:40] or None
                ln['name_source'] = 'chart legend (page text in the same colour)'
        if 'legend_value' in ln:
            if pointer_over:
                checks.append({'what': f"Line {ln.get('name') or ln['colour']} vs its legend value", 'ok': None,
                               'detail': 'skipped: the mouse was over the chart'})
            else:
                gap = abs(ln['last_value'] - ln['legend_value']) / precision
                checks.append({'what': f"Line {ln.get('name') or ln['colour']} vs its legend value", 'ok': gap <= 3,
                               'detail': f'{gap:.1f} px apart'})
    steps_ok = regular_steps([t['value'] for t in inliers])
    if not manual:
        checks.append({'what': 'Price labels step evenly', 'ok': steps_ok if scale.kind == 'linear' else None,
                       'detail': 'linear scale' if scale.kind == 'linear' else 'log scale: steps are not even by design'})

    # ------------------------------------------------------------ confidence
    n = len(inliers)
    if manual:
        s_conf = 0.7                                   # two points you set: right only while the scale does not move
    else:
        s_conf = {2: 0.45, 3: 0.8, 4: 0.92}.get(n, 1.0 if n >= 5 else 0.0)
        s_conf *= 1.0 if rms <= 0.8 else 0.9 if rms <= 1.5 else 0.75
        s_conf *= sum(t['conf'] for t in inliers) / n
    if steps_ok is False and scale.kind == 'linear':
        s_conf *= 0.8
    count = candles.get('count', 0)
    c_conf = 0 if not count else 1.0 if count >= 10 else 0.8 if count >= 3 else 0.5
    if count:
        c_conf *= count / (count + candles.get('dropped_off_grid', 0))
        if candles.get('warning'):
            c_conf *= 0.85
    done = [c for c in checks if c['ok'] is not None]
    k_conf = (sum(1 for c in done if c['ok']) / len(done)) if done else 0.8
    confidence = round(100 * (0.45 * s_conf + 0.35 * c_conf + 0.20 * k_conf))
    status = 'READ' if count and s_conf >= 0.5 else 'PARTIAL'
    warnings = [candles['warning']] if candles.get('warning') else []
    if isinstance(parsed.get('data_delay'), dict) and parsed['data_delay'].get('note'):
        warnings.append(parsed['data_delay']['note'])
    if manual and manual['record'].get('blank_edge'):
        warnings.append('The price scale strip shows no writing, so a scroll or zoom cannot be noticed: calibrate again '
                        'after moving the chart up or down or zooming.')
    if any(c['ok'] is False and ('chart legend' in c['what'] or c['what'].startswith('Price tag vs legend'))
           for c in checks):
        confidence = min(confidence, 60)             # the page itself disagrees with the picture: do not sound sure
        warnings.append('The picture and the chart legend disagree about the last candle. Another chart may be on '
                        'screen, the legend may show the candle under the mouse, or this reading is wrong: treat the '
                        'candle prices as unconfirmed.')

    def rp(v):
        return None if v is None else round(v, decimals)

    for c in items:
        for k in 'ohlc':
            c[k] = rp(c[k])
        c['y'] = {k: round(v, 1) for k, v in c['y'].items()}
    if last:
        last['note'] = 'the right-most candle may still be forming'
    for ln in lines:
        ln['last_value'] = rp(ln['last_value'])
        for v in ln['at_candles']:
            v['value'] = rp(v['value'])
    for t in times or []:
        near = min(items, key=lambda c: abs(c['x'] - t['cx'])) if items else None
        t['candle'] = near['i'] if near and abs(near['x'] - t['cx']) <= max(4, candles.get('pitch_px') or 4) else None

    return {
        'status': status, 'version': VERSION, 'confidence': confidence, 'warnings': warnings,
        'confidence_parts': {'price_scale': round(100 * s_conf), 'candles': round(100 * c_conf),
                             'cross_checks': round(100 * k_conf)},
        'engine': ocr.ENGINE_NAME, 'looks': looks, 'size': [W, H],
        'layout': {'plot': [px0, 0, px1, py1], 'price_pane': [px0, pt, px1, pb], 'axis_side': 'right' if right else 'left',
                   'axis_x': [round(col['x0']), round(col['x1'])], 'time_axis_y': py1 if times else None},
        'price_scale': {'status': 'READ', 'basis': 'user-calibrated' if manual else 'calculated',
                        'source': (f"manual calibration: two prices you set at {time.strftime('%d %b %H:%M', time.localtime(manual['record'].get('saved', 0)))}"
                                   if manual else f'OCR of {n} price labels on the {"right" if right else "left"} scale'),
                        'scale': scale.kind, 'price_per_px': round(precision, 6),
                        'top_price': rp(scale.price(pt)), 'bottom_price': rp(scale.price(pb)),
                        'fit_error_px': round(rms, 2), 'grid_refined': refined >= 0.6 * len(labels),
                        'labels': [{'text': t['text'], 'value': t['value'], 'y': round(t['y'], 1), 'used': t in inliers,
                                    'conf': t['conf']} for t in labels],
                        'map': scale.as_dict(), 'confidence': round(100 * s_conf)},
        'current_price': current,
        'tags': [{'text': g['text'], 'value': g['value'], 'y': round(g['cy'], 1), 'colour': rgb_hex(g['colour'])} for g in tags],
        'time_labels': [{'text': t['text'], 'x': round(t['cx'], 1), 'candle': t['candle']} for t in times or []],
        'time_note': 'Times of single candles are not read yet: only the printed time labels and the candle each sits under.',
        'candles': {**{k: v for k, v in candles.items() if k != 'items'}, 'precision': rp(precision),
                    'basis': 'calculated from pixel rows through the price scale (± one pixel)',
                    'direction_basis': 'colour: green = up, red = down', 'items': items},
        'volume': volume,
        'lines': [{k: v for k, v in ln.items() if k != 'rgb'} for ln in lines],
        'cross_checks': checks,
        'ms': round((time.perf_counter() - t_start) * 1000),
    }
