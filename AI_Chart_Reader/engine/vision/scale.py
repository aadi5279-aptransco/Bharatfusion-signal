"""Price scale from the price labels read off the picture: which labels form the price axis, and the fitted
price <-> pixel mapping (linear or logarithmic), with how well the labels agree with it.

Every label is a price painted at a known height, so two or more labels fix the mapping; the rest check it. Labels
that disagree (a misread digit, a label of a lower indicator pane, a crosshair box) are left out by a consensus fit
and listed, never silently used.
"""
from __future__ import annotations

import math
from itertools import combinations

from .ocr import alternatives, axis_number


class Scale:
    """price = inv(a + b * y). Linear: inv is identity. Log: values are fitted as ln(price)."""

    def __init__(self, kind, a, b):
        self.kind, self.a, self.b = kind, a, b

    def price(self, y):
        v = self.a + self.b * y
        return math.exp(v) if self.kind == 'log' else v

    def y(self, price):
        if self.kind == 'log':
            if price <= 0:
                return float('nan')
            price = math.log(price)
        return (price - self.a) / self.b

    def per_px(self, y):
        return abs(self.price(y + 0.5) - self.price(y - 0.5))

    def as_dict(self):
        return {'kind': self.kind, 'a': self.a, 'b': self.b}


def numeric_texts(texts):
    out = []
    for t in texts:
        got = axis_number(t['text'])
        if got:
            out.append({**t, 'value': got[0], 'decimals': got[1], 'alts': alternatives(t['text'])})
    return out


def columns(nums, width):
    """Numbers stacked in one column near the left or right edge: the candidates for a price axis."""
    items = sorted((t for t in nums if t['cx'] > 0.55 * width or t['cx'] < 0.45 * width), key=lambda t: t['x0'])
    groups = []
    for t in items:
        for g in groups:
            if t['x0'] <= g['x1'] + 3 and t['x1'] >= g['x0'] - 3 and (t['cx'] > width / 2) == g['right']:
                g['items'].append(t)
                g['x0'], g['x1'] = min(g['x0'], t['x0']), max(g['x1'], t['x1'])
                break
        else:
            groups.append({'x0': t['x0'], 'x1': t['x1'], 'right': t['cx'] > width / 2, 'items': [t]})
    for g in groups:
        rows = {}
        for t in g['items']:                         # two reads at the same height: keep the surer one
            key = round(t['cy'] / 4)
            if key not in rows or rows[key]['conf'] < t['conf']:
                rows[key] = t
        g['items'] = sorted(rows.values(), key=lambda t: t['cy'])
    return sorted((g for g in groups if len(g['items']) >= 2), key=lambda g: -len(g['items']))


def _lsq(points):
    n = len(points)
    my = sum(p[0] for p in points) / n
    mv = sum(p[1] for p in points) / n
    syy = sum((p[0] - my) ** 2 for p in points)
    if syy == 0:
        return None
    b = sum((p[0] - my) * (p[1] - mv) for p in points) / syy
    return mv - b * my, b


def fit(labels, tol_px=2.5):
    """Consensus fit over labels [{cy, value, ...}] -> (Scale, inliers, outliers, rms_px) or None."""
    best = None
    for kind in ('linear', 'log'):
        pts = []
        for t in labels:
            v = t['value']
            if kind == 'log':
                if v <= 0:
                    pts = None
                    break
                v = math.log(v)
            pts.append((t['y'], v, t))
        if not pts or len(pts) < 2:
            continue
        for (y1, v1, _), (y2, v2, _) in combinations(pts, 2):
            if y1 == y2 or v1 == v2:
                continue
            b = (v2 - v1) / (y2 - y1)
            if b >= 0:                               # prices must rise towards the top of the picture
                continue
            a = v1 - b * y1
            inl = [p for p in pts if abs((p[1] - a) / b - p[0]) <= tol_px]
            if len(inl) < 2:
                continue
            refit = _lsq([(p[0], p[1]) for p in inl])
            if not refit or refit[1] >= 0:
                continue
            a2, b2 = refit
            res = [abs((p[1] - a2) / b2 - p[0]) for p in inl]
            rms = math.sqrt(sum(r * r for r in res) / len(res))
            key = (len(inl), -rms - (0.35 if kind == 'log' else 0))   # linear wins a tie: log must earn its place
            if best is None or key > best[0]:
                best = (key, Scale(kind, a2, b2), [p[2] for p in inl], rms)
    if best is None:
        return None
    _, scale, inliers, rms = best
    fixed = False
    for t in labels:                                  # a label misread as '26.500' can still be 26,500
        if t in inliers:
            continue
        for alt in t.get('alts') or ():
            if abs(scale.y(alt) - t['y']) <= tol_px:
                t['read_as'], t['value'] = t['value'], alt
                fixed = True
                break
    if fixed:
        return fit([t for t in labels if 'read_as' in t or t in inliers], tol_px) or (scale, inliers, [], rms)
    outliers = [t for t in labels if t not in inliers]
    return scale, inliers, outliers, rms


def regular_steps(values):
    """True when the label prices step evenly (24,000 / 24,100 / 24,200 ...), as real price scales do."""
    vs = sorted(values)
    steps = [b - a for a, b in zip(vs, vs[1:])]
    if len(steps) < 2:
        return None
    base = min(steps)
    return base > 0 and all(abs(s / base - round(s / base)) < 0.02 for s in steps)
