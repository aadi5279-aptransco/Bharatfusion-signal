"""Futures price and open interest: the primary long/short build-up classification.

    price up   + OI up    long build-up      bullish
    price down + OI up    short build-up     bearish
    price up   + OI down  short covering     bullish, weaker (positions are closing, not opening)
    price down + OI down  long unwinding     bearish, weaker

Read twice from Dhan's five-minute futures candles with OI: for the day (against the previous session's last candle)
and for the last 30 minutes. Moves smaller than the instrument's flat band count as no clear build-up.
"""
from __future__ import annotations

import math

FLAT = dict(index=(.10, .5, .05, .15), share=(.30, 1., .10, .3), commodity=(.20, .5, .08, .2))   # day price %, day OI %, 30-min price %, 30-min OI %
NAMES = {(1, 1): ('Long build-up', 1.), (-1, 1): ('Short build-up', -1.), (1, -1): ('Short covering', .7), (-1, -1): ('Long unwinding', -.7)}


def classify(price_pct, oi_pct, flat_price, flat_oi):
    if price_pct is None or oi_pct is None:
        return dict(label='Data unavailable', bias=0., price_pct=price_pct, oi_pct=oi_pct)
    p = 1 if price_pct >= flat_price else -1 if price_pct <= -flat_price else 0
    o = 1 if oi_pct >= flat_oi else -1 if oi_pct <= -flat_oi else 0
    label, b = NAMES.get((p, o), ('No clear build-up', 0.))
    return dict(label=label, bias=b, price_pct=round(price_pct, 2), oi_pct=round(oi_pct, 2))


def _last_oi(s):
    s = s[s > 0]
    return float(s.iloc[-1]) if len(s) else None


def read(f, kind='index', spot=None, bars=6):
    """Day and 30-minute build-up from futures candles with an 'oi' column (several sessions, oldest first)."""
    if f is None or not len(f) or 'oi' not in f:
        return dict(available=False, reason='Futures candles with open interest are unavailable.')
    f = f.sort_index()
    days = f.index.normalize()
    today = f[days == days[-1]]
    before = f[days < days[-1]]
    fp, fo, ip, io = FLAT.get(kind, FLAT['index'])
    price = float(today.close.iloc[-1])
    oi = _last_oi(today.oi)
    out = dict(available=True, price=round(price, 2), oi=oi, asof=today.index[-1].isoformat(), bars_today=len(today))
    if len(before):
        prev_close, prev_oi = float(before.close.iloc[-1]), _last_oi(before.oi)
        out.update(prev_close=round(prev_close, 2), prev_oi=prev_oi)
        out['day'] = classify(100*(price/prev_close-1) if prev_close else None,
                              100*(oi/prev_oi-1) if oi and prev_oi else None, fp, fo)
    else:
        out['day'] = classify(None, None, fp, fo)
    if len(today) > bars:
        p0, o0 = float(today.close.iloc[-1-bars]), _last_oi(today.oi.iloc[:-bars])
        out['recent'] = classify(100*(price/p0-1) if p0 else None, 100*(oi/o0-1) if oi and o0 else None, ip, io)
    else:
        out['recent'] = classify(None, None, ip, io)
    if spot:
        out['basis'] = round(price-spot, 2)
        out['basis_pct'] = round(100*(price/spot-1), 3)
    # OI path today: where it peaked and how far it has come off (fresh positions versus closing).
    if oi and len(today.oi[today.oi > 0]):
        hi = float(today.oi[today.oi > 0].max())
        out['oi_off_high_pct'] = round(100*(oi/hi-1), 2) if hi else None
    if 'volume' in today and len(before):
        vt = float(today.volume.sum())
        n = len(today)
        prior = [float(g.volume.iloc[:n].sum()) for _, g in before.groupby(before.index.normalize())]
        prior = [v for v in prior if v > 0]
        out['rvol_session'] = round(vt/(sum(prior)/len(prior)), 2) if prior else None
    return out


def agreement(fut):
    """-1..+1 from the day and 30-minute readings; both must agree for full weight."""
    if not fut or not fut.get('available'):
        return 0., 'Futures OI unavailable'
    d, r = fut['day']['bias'], fut['recent']['bias']
    if d and r and math.copysign(1, d) == math.copysign(1, r):
        return (d+r)/2, f"{fut['day']['label']} today and {fut['recent']['label'].lower()} in the last 30 minutes"
    if d and r:
        return (d+r)/4, f"{fut['day']['label']} today but {fut['recent']['label'].lower()} in the last 30 minutes (mixed)"
    if d:
        return d*.6, f"{fut['day']['label']} today; no clear change in the last 30 minutes"
    if r:
        return r*.5, f"{fut['recent']['label']} in the last 30 minutes; no clear build-up for the day"
    return 0., 'No clear futures build-up'
