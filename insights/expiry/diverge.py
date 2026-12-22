"""The divergence table: price against momentum, traded volume, futures OI and option positioning.

Volume rows read actual traded volume per candle (the index future's for an index, as Dhan's index candles carry none).
Candle volume says how much traded, not who was the aggressor: bid/ask delta and footprints need tick data, so they are
never inferred here.
"""
from __future__ import annotations

import numpy as np

from insights.technical import diverge as DV

IMPLY = {
    'Regular bearish': 'Momentum is not confirming the new high: buyers are tiring (possible distribution).',
    'Regular bullish': 'Momentum is not confirming the new low: sellers are tiring (possible accumulation).',
    'Hidden bullish': 'A higher low with weaker momentum in an uptrend: pullback buyers are active (continuation).',
    'Hidden bearish': 'A lower high with stronger momentum in a downtrend: rallies are being sold (continuation).',
}


def _row(indicator, tf, price, volume, kind, status, implication, bias):
    return dict(indicator=indicator, timeframe=tf, price=price, volume=volume, type=kind, status=status, implication=implication, bias=bias)


def momentum(A, tfs=('5m', '15m', '1h'), volume=False):
    rows = []
    for t in tfs:
        if t not in A:
            continue
        F, S = A[t]['f'], A[t]['s']
        found = DV.find(F, S['swings'], t, recent=20, volume=volume)
        if t == '5m' and 'rsi7' in F:
            G = F.copy()
            G['rsi'] = F['rsi7']
            found += [dict(d, indicator='RSI 7') for d in DV.find(G, S['swings'], t, recent=20, volume=False) if d['indicator'] == 'RSI']
        for d in found:
            name = 'RSI 14' if d['indicator'] == 'RSI' else d['indicator']
            rows.append(_row(name, t, ('Lower low' if d['kind'] == 'Regular bullish' else 'Higher high' if d['kind'] == 'Regular bearish'
                                       else 'Higher low' if d['kind'] == 'Hidden bullish' else 'Lower high'), None, f"{d['kind']} divergence",
                             d['state'], IMPLY[d['kind']], 1 if d['bullish'] else -1))
    return rows


def volume_rows(V, tf='5m', source='own'):
    """Volume against price on candles that carry volume: weakening volume at new extremes, climax, absorption, effort
    against result, low-volume pullbacks, high-volume rejection candles and relative-volume expansion."""
    if not V or tf not in V:
        return []
    F, S = V[tf]['f'], V[tf]['s']
    if F.volume.tail(30).sum() <= 0 or len(F) < 30:
        return []
    c, o, h, l, v = (F[k].to_numpy(float) for k in ('close', 'open', 'high', 'low', 'volume'))
    atr, rv = F.atr.to_numpy(float), F.rvol.to_numpy(float)
    n, rows, label = len(c), [], f'Volume ({source})'

    def leg_vol(i):
        return float(np.nanmean(v[max(0, i-3):i+1]))
    hs = [s for s in S['swings'] if s['kind'] == 'H']
    ls = [s for s in S['swings'] if s['kind'] == 'L']
    if len(hs) >= 2 and hs[-1]['i'] >= n-30 and hs[-1]['price'] > hs[-2]['price']:
        a, b = leg_vol(hs[-2]['i']), leg_vol(hs[-1]['i'])
        if a > 0 and b < .8*a:
            rows.append(_row(label, tf, 'Higher high', f'{100*(b/a-1):.0f}% less volume', 'Bearish volume divergence', 'Confirmed',
                             'The new high came on thinner volume: buyers are less committed; watch for trapped buyers.', -1))
    if len(ls) >= 2 and ls[-1]['i'] >= n-30 and ls[-1]['price'] < ls[-2]['price']:
        a, b = leg_vol(ls[-2]['i']), leg_vol(ls[-1]['i'])
        if a > 0 and b < .8*a:
            rows.append(_row(label, tf, 'Lower low', f'{100*(b/a-1):.0f}% less volume', 'Bullish volume divergence', 'Confirmed',
                             'The new low came on lighter selling: sellers are exhausting; weak hands may be done.', 1))
    look = range(max(1, n-8), n)
    for i in look:
        a = atr[i] if np.isfinite(atr[i]) else 0
        if not a or not np.isfinite(rv[i]):
            continue
        rng, body = h[i]-l[i], abs(c[i]-o[i])
        up_wick, dn_wick = h[i]-max(o[i], c[i]), min(o[i], c[i])-l[i]
        when = f'{n-1-i} candles ago' if n-1-i else 'last candle'
        hi30, lo30 = h[max(0, i-30):i].max() if i > 0 else h[i], l[max(0, i-30):i].min() if i > 0 else l[i]
        if rv[i] >= 3 and rng >= 1.5*a and (h[i] >= hi30 or l[i] <= lo30):
            top = h[i] >= hi30
            rows.append(_row(label, tf, 'New extreme', f'{rv[i]:.1f}x average', 'Volume climax', when,
                             ('Climax buying at a high: late buyers may be trapped if the next candles fail.' if top else
                              'Climax selling at a low: capitulation; late sellers may be trapped.'), -1 if top else 1))
        elif rv[i] >= 2 and rng <= .6*a:
            rows.append(_row(label, tf, 'Little progress', f'{rv[i]:.1f}x average', 'Absorption (effort without result)', when,
                             'Heavy trading without a move: someone is absorbing the other side; a turn may be near.', 0))
        elif rv[i] >= 2 and rng > 0 and max(up_wick, dn_wick) >= .6*rng:
            top = up_wick > dn_wick
            rows.append(_row(label, tf, 'Rejected ' + ('higher' if top else 'lower') + ' prices', f'{rv[i]:.1f}x average', 'High-volume rejection candle', when,
                             'Supply hit the high on volume (bearish).' if top else 'Demand defended the low on volume (bullish).', -1 if top else 1))
        elif i == n-1 and rv[i] >= 2 and body >= .8*a:
            up = c[i] > o[i]
            rows.append(_row(label, tf, 'Up' if up else 'Down', f'{rv[i]:.1f}x average', 'Relative volume expansion', when,
                             'Volume and range expanded together: a real move, not a drift.', 1 if up else -1))
    trend = S['trend']
    if trend and n >= 6:
        pull = c[-1] < c[-4] if trend > 0 else c[-1] > c[-4]
        quiet = np.nanmean(rv[-3:]) < .8
        if pull and quiet:
            rows.append(_row(label, tf, 'Pullback ' + ('down' if trend > 0 else 'up'), 'below average', 'Low-volume pullback', 'Now',
                             'The pullback is on light volume: profit-taking, not reversal; continuation is favoured.', 1 if trend > 0 else -1))
    for text in DV.volume_price(F):
        rows.append(_row(label, tf, '', '', 'Price/volume note', 'Now', text,
                         -1 if 'distribution' in text or 'losing participation' in text else 1 if 'accumulation' in text or 'drying up' in text else 0))
    return rows


def oi_rows(fut, chain_bias):
    """Futures price against futures OI, and futures positioning against option positioning."""
    rows = []
    if fut and fut.get('available'):
        d = fut['day']
        if d['label'] == 'Short covering':
            rows.append(_row('Futures OI', 'day', f"Up {d['price_pct']}%", f"OI {d['oi_pct']}%", 'Price up, OI down', 'Now',
                             'A short-covering rally: shorts are exiting; strong while it lasts but not fresh buying.', 1))
        elif d['label'] == 'Long unwinding':
            rows.append(_row('Futures OI', 'day', f"Down {d['price_pct']}%", f"OI {d['oi_pct']}%", 'Price down, OI down', 'Now',
                             'Long liquidation: weak hands exiting; not fresh shorting.', -1))
        r = fut['recent']
        if d['bias'] and r['bias'] and (d['bias'] > 0) != (r['bias'] > 0):
            rows.append(_row('Futures OI', '30 min', f"{r['price_pct']}%", f"OI {r['oi_pct']}%", 'Day and last 30 minutes disagree', 'Now',
                             f"{d['label']} for the day but {r['label'].lower()} now: positioning is turning.", 1 if r['bias'] > 0 else -1))
    fb = (fut or {}).get('day', {}).get('bias', 0) if fut and fut.get('available') else 0
    cb = (chain_bias or {}).get('score') or 0
    if fb and abs(cb) >= .2 and (fb > 0) != (cb > 0):
        rows.append(_row('Futures vs options', 'day', 'Futures ' + ('long' if fb > 0 else 'short') + ' side',
                         'Options ' + ('bullish' if cb > 0 else 'bearish') + f' ({cb:+.2f})', 'Futures and options positioning disagree', 'Now',
                         'One side is hedging or trapped; wait for price to choose.', 0))
    return rows


def table(A, V, fut, chain_bias, index_like):
    rows = momentum(A, volume=not index_like)
    rows += volume_rows(V if index_like else A, '5m', 'index future' if index_like else 'own')
    rows += oi_rows(fut, chain_bias)
    return rows


def score(rows, side):
    """0..1 for how far the divergence rows back `side` (+1 CE, -1 PE): agreeing rows add, opposing rows subtract."""
    pro = sum(1 for r in rows if r['bias'] == side)
    con = sum(1 for r in rows if r['bias'] == -side)
    if not pro and not con:
        return .5
    return max(0., min(1., .5+.2*(pro-con)))
