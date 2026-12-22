"""Market phase, in Wyckoff's terms, from structure, trend, range and volume.

Trading range   ADX under 20 and the last 40 candles inside 9 ATR. The move before the range and the volume evidence
                decide which kind: after a fall, accumulation (buying evidence) or re-distribution (selling evidence);
                after a rise, re-accumulation or distribution. Price pressed into the top (bottom) quarter of the range
                while the last 10 candles contract to under 45% of it is breakout (breakdown) preparation.
Trend           EMA50 above EMA200, close above EMA50 and an up-structure is markup; a dip below EMA9 or RSI under 50
                that still holds EMA50 is a bullish pullback. The same the other way round for markdown.
Volume evidence one point each, for or against: up-volume over down-volume (40 candles, 1.2x), OBV over 40 candles, the
                VSA balance, delivery on up days against down days, and 3-month strength against NIFTY 50 (3 points).
"""
from __future__ import annotations

import numpy as np

from insights.technical.ta import num

GROUP = {'Accumulation': 'Accumulation', 'Re-Accumulation': 'Accumulation', 'Markup': 'Markup', 'Distribution': 'Distribution',
         'Re-Distribution': 'Distribution', 'Markdown': 'Markdown', 'Bullish Pullback': 'Pullback', 'Bearish Pullback': 'Pullback',
         'Breakout Preparation': 'Accumulation', 'Breakdown Preparation': 'Distribution'}


def evidence(f, vsa_bias=0, delivery_read=None, rs=None, look=40):
    g = f.tail(look)
    up = g.volume[g.close > g.close.shift()].sum()
    dn = g.volume[g.close < g.close.shift()].sum()
    pts, why = 0, []
    if dn > 0 and up/dn >= 1.2:
        pts += 1
        why.append(f'Up candles carried {up/dn:.1f}x the volume of down candles (last {look})')
    elif up > 0 and dn/up >= 1.2:
        pts -= 1
        why.append(f'Down candles carried {dn/up:.1f}x the volume of up candles (last {look})')
    tot = g.volume.sum()
    if tot > 0:
        slope = (g.obv.iloc[-1]-g.obv.iloc[0])/tot
        if slope > .1:
            pts += 1
            why.append('OBV rising: volume flowing in')
        elif slope < -.1:
            pts -= 1
            why.append('OBV falling: volume flowing out')
    if vsa_bias >= 2:
        pts += 1
        why.append('VSA signs lean to accumulation')
    elif vsa_bias <= -2:
        pts -= 1
        why.append('VSA signs lean to distribution')
    if delivery_read and 'accumulation' in delivery_read:
        pts += 1
        why.append('Higher delivery on up days')
    elif delivery_read and 'distribution' in delivery_read:
        pts -= 1
        why.append('Higher delivery on down days')
    if rs is not None and np.isfinite(rs):
        if rs >= 3:
            pts += 1
            why.append(f'Beating NIFTY 50 by {rs:.1f} points over 3 months')
        elif rs <= -3:
            pts -= 1
            why.append(f'Lagging NIFTY 50 by {-rs:.1f} points over 3 months')
    return pts, why


def classify(f, s, vsa_bias=0, delivery_read=None, rs=None, look=40):
    """One phase with its range, evidence, what confirms it, what cancels it and the likely next move."""
    if len(f) < 60:
        return dict(phase='Not enough candles', group='Sideways')
    x = f.iloc[-1]
    c, a = float(x.close), float(x.atr)
    g = f.tail(look)
    hi, lo = float(g.high.max()), float(g.low.min())
    width = (hi-lo)/a if a > 0 else np.inf
    adx = float(x.adx) if np.isfinite(x.adx) else 0.
    ranging = adx < 20 and width <= 9
    start = f.close.iloc[-min(len(f), look+80)]
    prior = f.close.iloc[-look]/start-1 if start > 0 else 0.
    pts, why = evidence(f, vsa_bias, delivery_read, rs, look)
    pos = (c-lo)/(hi-lo) if hi > lo else .5
    tight = (f.high.iloc[-10:].max()-f.low.iloc[-10:].min()) < .45*(hi-lo)
    e9, e21, e50, e200 = (float(x[k]) if np.isfinite(x[k]) else np.nan for k in ('ema9', 'ema21', 'ema50', 'ema200'))
    up = e50 > e200 and c > e50 and s['trend'] > 0
    down = e50 < e200 and c < e50 and s['trend'] < 0
    strong = (s.get('strong') or {}).get('price')
    weak = (s.get('weak') or {}).get('price')
    why = list(why)
    if ranging:
        why.insert(0, f'Range-bound: last {look} candles inside {width:.1f} ATR with ADX {adx:.0f}')
        if pos > .75 and tight and pts >= 1:
            phase = 'Breakout Preparation'
        elif pos < .25 and tight and pts <= -1:
            phase = 'Breakdown Preparation'
        elif prior < -.05:
            phase = 'Accumulation' if pts >= 0 else 'Re-Distribution'
        elif prior > .05:
            phase = 'Re-Accumulation' if pts >= 0 else 'Distribution'
        else:
            phase = 'Accumulation' if pts >= 1 else 'Distribution' if pts <= -1 else ('Re-Accumulation' if c > e200 else 'Re-Distribution')
        rng = (lo, hi)
    elif up:
        why.insert(0, 'Up-trend: EMA50 above EMA200, close above EMA50, higher highs and higher lows')
        phase = 'Bullish Pullback' if (c < e9 or x.rsi < 50) and c > e50*.99 else 'Markup'
        rng = (min(e21, e50), max(e21, e50)) if phase == 'Bullish Pullback' else (strong or lo, weak or hi)
    elif down:
        why.insert(0, 'Down-trend: EMA50 below EMA200, close below EMA50, lower highs and lower lows')
        phase = 'Bearish Pullback' if (c > e9 or x.rsi > 50) and c < e50*1.01 else 'Markdown'
        rng = (min(e21, e50), max(e21, e50)) if phase == 'Bearish Pullback' else (weak or lo, strong or hi)
    else:
        why.insert(0, 'Trend and structure disagree: a transition')
        if s['trend'] > 0:
            phase = 'Accumulation' if c < e200 else 'Re-Accumulation'
        elif s['trend'] < 0:
            phase = 'Distribution' if c > e200 else 'Re-Distribution'
        else:
            phase = 'Accumulation' if pts > 0 else 'Distribution' if pts < 0 else 'Re-Accumulation' if c > e200 else 'Re-Distribution'
        rng = (lo, hi)
    bullish = phase in ('Accumulation', 'Re-Accumulation', 'Breakout Preparation', 'Markup', 'Bullish Pullback')
    if phase in ('Markup',):
        confirm = f'A new higher high above {weak:.2f}' if weak else 'A new higher high'
        cancel = strong or lo
        nxt = 'Up-trend continues; dips to EMA21 or the demand zone are the places to buy, not breakouts far from support'
    elif phase == 'Markdown':
        confirm = f'A new lower low below {weak:.2f}' if weak else 'A new lower low'
        cancel = strong or hi
        nxt = 'Down-trend continues; bounces to EMA21 or the supply zone are the places to sell'
    elif phase == 'Bullish Pullback':
        confirm = 'A bullish CHoCH on the lower timeframe or a close back above EMA9 inside the pullback zone'
        cancel = strong or e50
        nxt = 'The up-trend resumes if the pullback holds the zone on falling volume'
    elif phase == 'Bearish Pullback':
        confirm = 'A bearish CHoCH on the lower timeframe or a close back below EMA9 inside the pullback zone'
        cancel = strong or e50
        nxt = 'The down-trend resumes if the bounce fails in the zone on falling volume'
    elif bullish:
        confirm = f'A close above the range high {hi:.2f} on at least 1.5x usual volume (sign of strength), then a held retest'
        cancel = lo
        nxt = 'Markup after a breakout and retest' if phase != 'Breakout Preparation' else 'A breakout of the range high is close'
    else:
        confirm = f'A close below the range low {lo:.2f} on at least 1.5x usual volume (sign of weakness), then a failed retest'
        cancel = hi
        nxt = 'Markdown after a breakdown and retest' if phase != 'Breakdown Preparation' else 'A breakdown of the range low is close'
    return dict(phase=phase, group=GROUP[phase], bullish=bullish, range=[num(rng[0]), num(rng[1])], evidence=why, points=pts,
                confirm=confirm, invalidation=num(cancel), next=nxt, ranging=ranging)
