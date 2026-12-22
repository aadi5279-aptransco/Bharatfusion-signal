"""Zones, breakout checks and trade plans.

Buy zone       The best valid bullish order block, breaker, mitigation block or unfilled bullish FVG below the price.
               Points: in discount 2, inside OTE 1, a block (not only a gap) 1, a gap and a block overlapping 1, within
               half an ATR of EMA50, EMA200 or the volume POC/VAL 1, sell-side liquidity swept within 30 candles 1, an
               up-break of structure after the zone formed 1, volume evidence for buyers 1. The sell zone is the mirror.
Pullback zone  The two closest supports under the price within 2.5 ATR (EMA9/21/50, VWAP on intraday charts, the last
               broken swing high being retested, the middle of a bullish FVG), at most 1.5 ATR wide.
Stop           A quarter ATR beyond the zone (half an ATR beyond a pullback zone).
Targets        Liquidity first: the untaken highs, equal highs, dealing-range middle and high, previous day/week/month
               high and the value-area high above the entry (lows below it for a sell). T1 is the first at least 1R away,
               T2 at least 2R, T3 at least 3R; when there is no level that far, the R multiple itself is used and says so.
Trade or wait  A plan needs the bias timeframes to agree (weighted score of 25 or more), reward to T2 of at least 1.5R,
               volatility under twice its usual level, and no strong higher timeframe against it. "Confirmed" when price
               is in the zone and the lower timeframe has turned with it; "Developing" when price is within 1 ATR of the
               zone; otherwise "Watchlist" (a level to wait for). Confidence is a rule score, not a probability.
"""
from __future__ import annotations

import numpy as np

from insights import fake_breakout
from insights.technical.ta import num

HOLD = dict(intraday='Same day; exit by 15:15 IST', swing='A few days to 4 weeks (20 sessions at most)',
            positional='Weeks to months (60 sessions at most)')
TRAIL = dict(intraday='After T1, move the stop to entry, then trail it under each new 5-minute higher low (above each lower high for a sell) or VWAP.',
             swing='After T1, move the stop to entry, then trail it under the last daily higher low, or exit on a daily close beyond EMA21.',
             positional='After T1, move the stop to entry, then trail it under the last weekly higher low, or exit on a weekly close beyond the weekly EMA21.')
PARTIAL = 'Book one third at T1 and move the stop to entry; book one third at T2; let the last third run to T3 under the trailing stop.'


def _overlap(a, b):
    return a['low'] <= b['high'] and b['low'] <= a['high']


def zone_pick(f, s, side, prof=None, volume_points=0):
    """The best buy (side +1) or sell (side -1) zone with its points and reasons, or None."""
    x = f.iloc[-1]
    c, a = float(x.close), float(x.atr)
    dr = s.get('range') or {}
    cands = [z for z in s['blocks'] if z['side'] == side and z['valid']]
    cands += [dict(z, valid=True) for z in s['fvgs'] if z['side'] == side and not z['filled']]
    cands = [z for z in cands if (z['low'] < c if side > 0 else z['high'] > c) and abs((z['high']+z['low'])/2-c) <= 8*a]
    if not cands:
        return None
    refs = [float(x[k]) for k in ('ema50', 'ema200') if np.isfinite(x[k])]
    if prof:
        refs += [v for v in (prof.get('poc'), prof.get('val') if side > 0 else prof.get('vah')) if v]
    sweeps = [w for w in s['liquidity']['sweeps'] if w['side'] == ('SSL' if side > 0 else 'BSL')]
    best = None
    for z in cands:
        mid = (z['low']+z['high'])/2
        pts, why = 0, []
        eq = dr.get('eq')
        if eq and ((side > 0 and mid < eq) or (side < 0 and mid > eq)):
            pts += 2
            why.append('in ' + ('discount' if side > 0 else 'premium'))
        ote = dr.get('ote_long' if side > 0 else 'ote_short')
        if ote and z['low'] <= max(ote) and min(ote) <= z['high']:
            pts += 1
            why.append('inside OTE (62-79%)')
        if 'block' in z['type']:
            pts += 1
            why.append(z['type'].lower())
        others = [o for o in cands if o is not z and _overlap(o, z) and ('FVG' in o['type']) != ('FVG' in z['type'])]
        if others:
            pts += 1
            why.append('order block and FVG overlap')
        if any(abs(r-mid) <= .5*a for r in refs):
            pts += 1
            why.append('next to EMA50/EMA200 or the volume POC')
        if any((w['level'] <= z['high'] + a) if side > 0 else (w['level'] >= z['low'] - a) for w in sweeps):
            pts += 1
            why.append('liquidity swept on the ' + ('sell' if side > 0 else 'buy') + ' side')
        made = z.get('made', z.get('bar', 0))
        if any(e['dir'] == side and e['t'] > made for e in s['events']+s['internal_events']):
            pts += 1
            why.append(('bullish' if side > 0 else 'bearish') + ' structure break after it formed')
        if volume_points*side > 0:
            pts += 1
            why.append('volume evidence for ' + ('buyers' if side > 0 else 'sellers'))
        dist = abs(mid-c)
        if best is None or (pts, -dist) > (best[0], -best[1]):
            best = (pts, dist, z, why, others)
    pts, _, z, why, others = best
    lo, hi = min([z['low']]+[o['low'] for o in others]), max([z['high']]+[o['high'] for o in others])
    if hi-lo > 2*a:                                       # Keep a zone tradable: at most 2 ATR deep, from its near edge.
        lo, hi = (hi-2*a, hi) if side > 0 else (lo, lo+2*a)
    return dict(name='Buy zone' if side > 0 else 'Sell zone', side=side, low=lo, high=hi, kind=z['type'], points=pts, reasons=why,
                inside=lo <= c <= hi)


def pullback_zone(f, s, side, intraday=False):
    x = f.iloc[-1]
    c, a = float(x.close), float(x.atr)
    lv = []
    for k in ('ema9', 'ema21', 'ema50') + (('vwap',) if intraday and 'vwap' in f else ()):
        v = float(x[k]) if np.isfinite(x[k]) else None
        if v:
            lv.append((v, k.upper()))
    br = [e for e in s['events']+s['internal_events'] if e['dir'] == side]
    if br:
        lv.append((br[-1]['level'], 'retest of the broken swing ' + ('high' if side > 0 else 'low')))
    for g in s['fvgs']:
        if g['side'] == side and not g['filled']:
            lv.append((g['ce'], 'middle of a ' + ('bullish' if side > 0 else 'bearish') + ' FVG'))
    lv = [(v, n) for v, n in lv if (v < c if side > 0 else v > c) and abs(v-c) <= 2.5*a]
    if not lv:
        return None
    lv.sort(key=lambda t: abs(t[0]-c))
    near = lv[:2]
    lo, hi = min(v for v, _ in near), max(v for v, _ in near)
    if hi-lo > 1.5*a:
        near = near[:1]
        lo = hi = near[0][0]
    if hi-lo < .2*a:
        lo, hi = (hi-.2*a, hi) if side > 0 else (lo, lo+.2*a)
    return dict(name='Bullish pullback zone' if side > 0 else 'Bearish pullback zone', side=side, low=lo, high=hi,
                kind='pullback', points=len(near), reasons=[n for _, n in near], inside=lo <= c <= hi)


def targets(entry, stop, side, levels):
    """T1, T2 and T3 at liquidity at least 1R, 2R and 3R away; R multiples when no level is far enough."""
    r = abs(entry-stop)
    if r <= 0:
        return []
    ahead = sorted({round(v, 2) for v in levels if v and (v-entry)*side > 0}, key=lambda v: abs(v-entry))
    out, last = [], entry
    for k in (1, 2, 3):
        # Each target at least kR from the entry and at least half an R past the one before.
        need = entry+side*max(k*r, abs(last-entry)+(.5*r if out else 0))
        lv = next((v for v in ahead if (v-need)*side >= 0), None)
        if lv is not None and abs(lv-entry) <= (k+1.5)*r:
            out.append(dict(price=num(lv), r=num(abs(lv-entry)/r, 1), source='liquidity / level'))
        else:
            lv = need
            out.append(dict(price=num(lv), r=num(abs(lv-entry)/r, 1), source=f'{abs(lv-entry)/r:.1f}R measured move'))
        last = lv
    return out


def breakout(f, s, tf, kind='share', look=10, volume=True):
    """The latest close through the 20-candle high or low within `look` candles, and how good it was. Without volume
    (index candles) the volume check is shown as not available and the other three decide."""
    n = len(f)
    if n < 30:
        return None
    c, h, l = (f[x].to_numpy(float) for x in ('close', 'high', 'low'))
    hit = None
    for j in range(n-1, max(21, n-look)-1, -1):
        hi20, lo20 = h[j-20:j].max(), l[j-20:j].min()
        if c[j] > hi20 and c[j-1] <= hi20:
            hit = (j, 1, hi20)
            break
        if c[j] < lo20 and c[j-1] >= lo20:
            hit = (j, -1, lo20)
            break
    sweeps = [w for w in s['liquidity']['sweeps'] if w['bar'] >= n-5]
    if hit is None:
        if sweeps:
            w = sweeps[-1]
            return dict(type=('Liquidity grab above ' if w['side'] == 'BSL' else 'Liquidity grab below ')+f"{w['level']:.2f}",
                        side=-1 if w['side'] == 'BSL' else 1, level=num(w['level']), when=w['when'], checks=[],
                        note='A wick through the level closed back inside: stops were taken, the move did not hold.')
        return None
    j, side, level = hit
    x = f.iloc[j]
    rng = x.high-x.low
    body = abs(x.close-x.open)/rng if rng > 0 else 0
    after = f.iloc[j+1:]
    back = bool(((after.close-level)*side < 0).any()) if len(after) else False
    a = float(x.atr) if np.isfinite(x.atr) else 0.
    retest = bool(len(after) and not back and (((after.low <= level+.3*a) & (after.close > level)).any() if side > 0
                                               else ((after.high >= level-.3*a) & (after.close < level)).any()))
    checks = [
        ('Strong close beyond the level', bool((x.clv >= .7 if side > 0 else x.clv <= .3) and body >= .5)),
        ('Volume at least 1.5x usual', bool(np.isfinite(x.rvol) and x.rvol >= 1.5) if volume else None),
        ('Market structure agrees', s['trend'] == side),
        ('Momentum agrees (RSI and MACD)', bool((x.rsi >= 55 and x.macd_hist > 0) if side > 0 else (x.rsi <= 45 and x.macd_hist < 0))),
        ('No close back inside since', not back),
    ]
    fb = fake_breakout.frame_check(f, n-1, j, side, level, fake_breakout.group(tf, kind))
    need = sum(ok is not None for _, ok in checks[:4])
    passed = sum(bool(ok) for _, ok in checks[:4])
    word = 'Breakout' if side > 0 else 'Breakdown'
    if back:
        kind_ = 'Bull trap (failed breakout)' if side > 0 else 'Bear trap (failed breakdown)'
    elif retest:
        kind_ = f'{word} retest opportunity'
    elif passed >= need and not fb.get('avoid'):
        kind_ = f'Genuine {word.lower()}'
    else:
        kind_ = f'Unconfirmed {word.lower()} ({passed}/{need} checks)'
    return dict(type=kind_, side=side, level=num(level), when=f.index[j].isoformat(), checks=[dict(name=k, ok=v) for k, v in checks],
                retest=retest, failed=back, warnings=fb.get('warnings', []), avoid=bool(fb.get('avoid')), bars_ago=n-1-j)


def _levels(s, side, extra, prof):
    liq = s['liquidity']
    dr = s.get('range') or {}
    if side > 0:
        lv = [x['level'] for x in liq['bsl']]+[x['level'] for x in liq['equal_highs']]+[dr.get('eq'), dr.get('high')]
        lv += [(s.get('weak') or {}).get('price'), (prof or {}).get('vah')]
    else:
        lv = [x['level'] for x in liq['ssl']]+[x['level'] for x in liq['equal_lows']]+[dr.get('eq'), dr.get('low')]
        lv += [(s.get('weak') or {}).get('price'), (prof or {}).get('val')]
    return [v for v in lv+list(extra) if v]


def plan(style, side, f, s, zone, pull, brk, conf_turned, extra_levels=(), prof=None, conflicts=(), alignment=0, volume_points=0):
    """One trade plan (or a reason to wait) for a style in direction `side` on the trading timeframe's analysis."""
    x = f.iloc[-1]
    c, a = float(x.close), float(x.atr)
    word = 'Buy' if side > 0 else 'Sell'
    base = dict(style=style, direction=word, side=side, holding=HOLD[style], trailing=TRAIL[style], partial=PARTIAL)
    atrp = f.atr/f.close
    usual = float(atrp.tail(100).median()) if len(atrp.dropna()) >= 30 else np.nan
    if np.isfinite(usual) and usual > 0 and float(atrp.iloc[-1]) > 2*usual:
        return dict(base, status='No trade', reason=f'Volatility is {float(atrp.iloc[-1])/usual:.1f}x its usual level; stops would be too wide.')
    use, how = None, None
    if brk and brk['side'] == side and brk.get('retest') and not brk.get('avoid'):
        lv = brk['level']
        use = dict(name='Breakout retest', low=lv-.3*a, high=lv+.3*a, points=4, reasons=['broken level held on the retest'], inside=True)
        how = 'limit'
    for z in (pull, zone):
        if use is None and z and z.get('inside'):
            use, how = z, 'market'
    if use is None:
        options = [z for z in (pull, zone) if z]
        if options:
            use = min(options, key=lambda z: abs((z['low']+z['high'])/2-c))
            if s['trend'] == side and pull and zone and use is zone and abs((pull['low']+pull['high'])/2-c) <= 3*a:
                use = pull
            how = 'limit'
    if use is None:
        return dict(base, status='No trade', reason='No ' + ('demand' if side > 0 else 'supply') + ' zone, pullback level or breakout retest to trade from.')
    lo, hi = float(use['low']), float(use['high'])
    ideal = (lo+hi)/2
    if how == 'market':
        ideal = c
    deep = .5 if use.get('kind') == 'pullback' else .25
    stop = lo-deep*a if side > 0 else hi+deep*a
    if (ideal-stop)*side <= 0:
        return dict(base, status='No trade', reason='The price is already beyond the zone; the plan is void.')
    tg = targets(ideal, stop, side, _levels(s, side, extra_levels, prof))
    r = abs(ideal-stop)
    rr = [num(abs(t['price']-ideal)/r, 1) for t in tg]
    aggressive = hi if side > 0 else lo
    if how == 'market':
        aggressive = c
    conservative = (hi+.1*a) if side > 0 else (lo-.1*a)
    near = abs((lo+hi)/2-c) <= a or use.get('inside')
    if use.get('inside') and conf_turned:
        status, how_txt = 'Confirmed', 'Price is in the zone and the lower timeframe has turned ' + ('up' if side > 0 else 'down')
    elif near:
        status, how_txt = 'Developing', 'Price is at or within 1 ATR of the zone; wait for the lower timeframe to turn ' + ('up' if side > 0 else 'down')
    else:
        status, how_txt = 'Watchlist', f'Wait for price to come back to {lo:.2f}-{hi:.2f}'
    reason = None
    if rr and rr[1] is not None and rr[1] < 1.5:
        status, reason = 'No trade', f'Reward to T2 is only {rr[1]}R; at least 1.5R is needed.'
    if alignment*side < 25:
        status, reason = 'No trade', 'The bias timeframes do not agree on a ' + word.lower() + f' (score {alignment:+.0f}).'
    if conflicts:
        status, reason = 'No trade', 'A higher timeframe points the other way: ' + '; '.join(conflicts)
    conf = 40+min(abs(alignment), 100)*.25+use.get('points', 0)*4+max(volume_points*side, 0)*4+(min(rr[1], 4) if rr and rr[1] else 0)*3
    conf -= 15*len(conflicts)
    conf = int(max(5, min(95, conf)))
    trigger = (f'On a close back above {hi:.2f} after a bullish candle or a lower-timeframe CHoCH up inside the zone' if side > 0 else
               f'On a close back below {lo:.2f} after a bearish candle or a lower-timeframe CHoCH down inside the zone')
    strong = (s.get('strong') or {}).get('price')
    inval = f'A close {"below" if side > 0 else "above"} {stop:.2f}' + (f', or a {"bearish" if side > 0 else "bullish"} CHoCH through the protected level {strong:.2f}' if strong else '')
    return dict(base, status=status, reason=reason, how=how_txt, order=how, zone=dict(name=use.get('name'), low=num(lo), high=num(hi),
                reasons=use.get('reasons', [])), entry=num(ideal), aggressive=num(aggressive), conservative=num(conservative),
                stop=num(stop), targets=tg, rr=rr, risk_pct=num(100*r/ideal), confidence=conf, trigger=trigger, invalidation=inval,
                stop_logic=f'{deep:g} ATR beyond the far side of the zone, where the idea is wrong if price closes there.')
