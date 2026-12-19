"""Big Move Radar and trap detection.

Each pattern is reported with a state:
  EARLY WARNING  one piece of evidence (a sweep, an OI build-up, a squeeze) without the move
  DEVELOPING     price has started (a break, a reclaim, a CHoCH) but volume or OI has not confirmed it
  CONFIRMED      price evidence plus volume or OI evidence pointing the same way
  INVALIDATED    price closed back beyond the level that defined it
A single candle or a single OI change is never enough for CONFIRMED.
"""
from __future__ import annotations

import numpy as np

from insights.expiry import futures as FU

STATES = ('EARLY WARNING', 'DEVELOPING', 'CONFIRMED', 'INVALIDATED')


def _item(name, side, state, evidence, level=None, why=None):
    return dict(name=name, side=side, state=state, evidence=[e for e in evidence if e], level=level, why=why)


def _confirm(price_ok, extra):
    return 'CONFIRMED' if price_ok and extra else 'DEVELOPING' if price_ok else 'EARLY WARNING'


def _vol_last(V, bars=3):
    """Highest relative volume of the last `bars` five-minute candles of the volume frame, or None."""
    if not V or '5m' not in V:
        return None
    rv = V['5m']['f'].rvol.to_numpy(float)[-bars:]
    rv = rv[np.isfinite(rv)]
    return float(rv.max()) if len(rv) else None


def _displacement(F, side, bars=6):
    c, o = F.close.to_numpy(float)[-bars:], F.open.to_numpy(float)[-bars:]
    a = F.atr.to_numpy(float)[-bars:]
    for ci, oi, ai in zip(c, o, a):
        if np.isfinite(ai) and ai > 0 and side*(ci-oi) >= ai:
            return True
    return False


def _near_strikes(tab, lo_steps, hi_steps):
    atm, step = tab.get('atm'), tab.get('step')
    if atm is None or not step:
        return []
    return [r for r in tab['rows'] if atm+lo_steps*step-1e-9 <= r['strike'] <= atm+hi_steps*step+1e-9]


def _cut(rows, side):
    """Fraction of the previous OI cut today across these strikes (negative = OI fell)."""
    prev = sum(r[side].get('prev_oi') or 0 for r in rows)
    chg = sum(r[side].get('oi_chg') or 0 for r in rows)
    return chg/prev if prev else None


def scan(P, fut, ch, V):
    """The radar list for one underlying. P is price.analyse(), fut futures.read(), ch the engine's chain dict."""
    out = []
    if not P.get('available'):
        return out
    F = P['frames']['A']['5m']['f']
    price = float(F.close.iloc[-1])
    fb, ftext = FU.agreement(fut)
    rv = _vol_last(V if V else P['frames']['A'], 3)
    vol_ok = rv is not None and rv >= 1.5
    vtext = f'relative volume {rv:.1f}x' if rv is not None else None
    tab = (ch or {}).get('table') or {}
    exe = P.get('exec') or 0
    # 1. Liquidity sweep followed by a CHoCH
    seen = set()
    for w in [w for w in P['smc5']['sweeps'] if w['bars_ago'] <= 24][-3:]:
        if (w['side'], w['level']) in seen:
            continue
        seen.add((w['side'], w['level']))
        side = w['side']
        sgn = 1 if side == 'bullish' else -1
        if w['state'] == 'INVALIDATED':
            out.append(_item('Liquidity sweep then CHoCH', side, 'INVALIDATED', [f"Price closed back beyond the sweep extreme {w['extreme']}"], w['extreme']))
            continue
        extra = (w['stop_hunt'] or vol_ok or (fb and (fb > 0) == (sgn > 0)))
        st = 'CONFIRMED' if w['state'] == 'CONFIRMED' and extra else 'DEVELOPING' if w['state'] in ('CONFIRMED', 'DEVELOPING') else 'EARLY WARNING'
        out.append(_item('Liquidity sweep then CHoCH', side, st,
                         [f"Swept {w['took']} liquidity at {w['level']} {w['bars_ago']} candles ago",
                          'displacement candle' if w['displacement'] else None, 'CHoCH after the sweep' if w['choch'] else None,
                          'stop hunt on high volume' if w['stop_hunt'] else None, ftext if fb and (fb > 0) == (sgn > 0) else None], w['level']))
    # 2. OI build-up with a directional breakout
    day = (fut or {}).get('day') or {}
    recent_brk = [b for b in P['breakouts'] if b['bars_ago'] <= 12]
    for label, sgn, side in (('Long build-up', 1, 'bullish'), ('Short build-up', -1, 'bearish')):
        if day.get('label') != label:
            continue
        cand = sorted((b for b in recent_brk if (b['direction'] == 'up') == (sgn > 0)), key=lambda b: (-b['verdict'], b['bars_ago']))
        b = cand[0] if cand else None
        if b and b['verdict'] == -1:
            out.append(_item('OI build-up with breakout', side, 'INVALIDATED', [f"{label} but the break of {b['name']} {b['level']} failed"], b['level']))
        elif b:
            out.append(_item('OI build-up with breakout', side, 'CONFIRMED' if b['verdict'] == 1 else 'DEVELOPING',
                             [f"{label}: futures {day['price_pct']}%, OI {day['oi_pct']}%", f"{b['state']} of {b['name']} {b['level']}"], b['level']))
        else:
            out.append(_item('OI build-up with breakout', side, 'EARLY WARNING', [f"{label}: futures {day['price_pct']}%, OI {day['oi_pct']}%", 'no breakout yet']))
    # 3/4. Call unwinding with bullish futures, put unwinding with bearish futures
    if tab.get('rows'):
        cc = _cut(_near_strikes(tab, 0, 3), 'ce')
        pc = _cut(_near_strikes(tab, -3, 0), 'pe')
        if cc is not None and cc <= -.05:
            fut_ok = fb > 0
            st = 'CONFIRMED' if fut_ok and exe > 0 else 'DEVELOPING' if fut_ok or exe > 0 else 'EARLY WARNING'
            out.append(_item('Call unwinding with bullish futures', 'bullish', st,
                             [f'Call OI at the ATM and 3 strikes above cut {abs(100*cc):.0f}% today', ftext if fut_ok else 'futures not confirming yet',
                              'short-term trend up' if exe > 0 else None]))
        if pc is not None and pc <= -.05:
            fut_ok = fb < 0
            st = 'CONFIRMED' if fut_ok and exe < 0 else 'DEVELOPING' if fut_ok or exe < 0 else 'EARLY WARNING'
            out.append(_item('Put unwinding with bearish futures', 'bearish', st,
                             [f'Put OI at the ATM and 3 strikes below cut {abs(100*pc):.0f}% today', ftext if fut_ok else 'futures not confirming yet',
                              'short-term trend down' if exe < 0 else None]))
    # 5/6. Short covering with bullish displacement, long unwinding with bearish displacement
    for label, sgn, side in (('Short covering', 1, 'bullish'), ('Long unwinding', -1, 'bearish')):
        hit = [(k, (fut or {}).get(k, {})) for k in ('day', 'recent') if ((fut or {}).get(k) or {}).get('label') == label]
        if hit:
            disp = _displacement(F, sgn)
            out.append(_item(f"{label} with {'bullish' if sgn > 0 else 'bearish'} displacement", side, 'CONFIRMED' if disp else 'EARLY WARNING',
                             [f"Futures {label.lower()} ({'today' if hit[0][0] == 'day' else 'last 30 minutes'}: price {hit[0][1].get('price_pct')}%, OI {hit[0][1].get('oi_pct')}%)",
                              'a displacement candle of at least one ATR in the last 30 minutes' if disp else 'no displacement candle yet']))
    # 7. Volume expansion after consolidation
    w = F.bb_w.to_numpy(float)
    if len(F) >= 60 and np.isfinite(w[-60:]).sum() >= 40:
        hist = w[-100:]
        hist = hist[np.isfinite(hist)]
        box = F.iloc[-15:-3]
        sq = np.nanmin(w[-15:-3]) <= np.nanpercentile(hist, 20)
        if sq:
            hi, lo = float(box.high.max()), float(box.low.min())
            c = float(F.close.iloc[-1])
            if c > hi or c < lo:
                sgn = 1 if c > hi else -1
                out.append(_item('Volume expansion after consolidation', 'bullish' if sgn > 0 else 'bearish', _confirm(True, vol_ok or (fb and (fb > 0) == (sgn > 0))),
                                 [f'Bollinger squeeze, then a close {"above" if sgn > 0 else "below"} the {lo:.2f}-{hi:.2f} box', vtext], hi if sgn > 0 else lo))
            else:
                out.append(_item('Volume expansion after consolidation', 'neutral', 'EARLY WARNING',
                                 [f'Bollinger squeeze: range {lo:.2f}-{hi:.2f} is coiling; a break either way can run'], None))
    # 8. VWAP reclaim or rejection
    vw = P.get('vwap') or {}
    ev = vw.get('event')
    if ev:
        sgn = 1 if ev.startswith(('Reclaimed', 'Held')) else -1
        out.append(_item('VWAP reclaim / rejection', 'bullish' if sgn > 0 else 'bearish', _confirm(True, vol_ok or (fb and (fb > 0) == (sgn > 0))),
                         [f"{ev} at {vw.get('vwap')}" + (' (index future)' if P.get('volume_source') == 'index future' else ''), vtext], vw.get('vwap')))
    # 9. FVG retest with continuation
    trend = P['smc5']['trend']
    for z in P['smc5']['fvgs']:
        if z['state'].startswith('Rejected') and z['bars_ago'] <= 30:
            sgn = 1 if z['side'] == 'bullish' else -1
            if trend and trend != sgn:
                continue
            out.append(_item('FVG retest with continuation', z['side'], _confirm(True, vol_ok or (fb and (fb > 0) == (sgn > 0))),
                             [f"Price tapped the {z['type']} {z['low']}-{z['high']} and closed back out", vtext], z['ce']))
            break
    # 10. Failed breakout followed by reversal; 11/12 opening range breakout and breakdown
    for b in recent_brk:
        up = b['direction'] == 'up'
        if b['name'] in ('ORH', 'ORL'):
            name = 'Opening range breakout' if up else 'Opening range breakdown'
            sgn = 1 if up else -1
            if b['verdict'] == -1:
                out.append(_item(name, 'bullish' if up else 'bearish', 'INVALIDATED', [f"{b['state']} at {b['level']}"], b['level']))
            else:
                out.append(_item(name, 'bullish' if up else 'bearish',
                                 'CONFIRMED' if b['verdict'] == 1 and (vol_ok or b['volume'] or (fb and (fb > 0) == (sgn > 0))) else
                                 'DEVELOPING' if b['verdict'] == 1 else 'EARLY WARNING',
                                 [f"{b['state']} of the opening range {'high' if up else 'low'} {b['level']}",
                                  'displacement' if b['displacement'] else None, 'retested' if b['retest'] else None, vtext], b['level']))
        if b['verdict'] == -1:
            sgn = -1 if up else 1
            ch_ = any(e['kind'] == 'CHoCH' and (e['dir'] == 'up') == (sgn > 0) and e['bars_ago'] <= b['bars_ago'] for e in P['smc5']['events'])
            out.append(_item('Failed breakout, then reversal', 'bearish' if up else 'bullish',
                             _confirm(ch_, vol_ok or (fb and (fb > 0) == (sgn > 0))) if ch_ else 'EARLY WARNING',
                             [f"Break {'above' if up else 'below'} {b['name']} {b['level']} closed back inside", 'CHoCH the other way' if ch_ else None, vtext], b['level']))
    # 13. Gamma-sensitive strike breakout
    gm = (ch or {}).get('gamma') or {}
    if gm.get('available') and gm.get('sensitive'):
        k = gm['sensitive'][0]['strike']
        c = F.close.to_numpy(float)
        crossed_up = len(c) > 6 and (c[-6:-1] < k).any() and c[-1] > k
        crossed_dn = len(c) > 6 and (c[-6:-1] > k).any() and c[-1] < k
        row = next((r for r in tab.get('rows', []) if r['strike'] == k), None)
        if crossed_up or crossed_dn:
            side_key = 'ce' if crossed_up else 'pe'
            writers_out = row is not None and (row[side_key].get('oi_chg') or 0) < 0
            out.append(_item('Gamma-sensitive strike breakout', 'bullish' if crossed_up else 'bearish', _confirm(True, writers_out or vol_ok),
                             [f"Crossed {k:g}, the strike with the most gamma x OI ({gm['sensitive'][0]['share_pct']}%)",
                              f"{side_key.upper()} OI at {k:g} falling (writers covering)" if writers_out else None, vtext], k))
        elif abs(price/k-1) <= .0015:
            out.append(_item('Gamma-sensitive strike breakout', 'neutral', 'EARLY WARNING',
                             [f'Price is at {k:g}, the strike where premiums react fastest; a break can speed up'], k))
    return out


def traps(P, fut, ch, flows=None, first=None):
    """Who is trapped: buyers above a failed break or sweep, sellers below one, option writers whose strike was crossed,
    and option buyers losing to time decay on a flat day; plus sudden OI cuts between snapshots."""
    t = dict(buyers=[], sellers=[], sweeps=[], false_breakout_risk=[], options=[])
    if not P.get('available'):
        return t
    price = P['price']
    for w in P['smc5']['sweeps']:
        if w['state'] == 'INVALIDATED':
            continue
        text = f"Swept {w['took']} liquidity at {w['level']} ({w['bars_ago']} candles ago, state {w['state'].lower()})"
        t['sweeps'].append(text)
        if w['side'] == 'bearish':
            t['buyers'].append(f"Breakout buyers above {w['level']} are trapped while price stays below it")
        else:
            t['sellers'].append(f"Breakdown sellers below {w['level']} are trapped while price stays above it")
    for b in P['breakouts']:
        if b['verdict'] == -1 and b['bars_ago'] <= 24:
            (t['buyers'] if b['direction'] == 'up' else t['sellers']).append(
                f"Failed {'breakout above' if b['direction'] == 'up' else 'breakdown below'} {b['name']} {b['level']}: traders who chased it are offside")
        elif b['verdict'] == 0 and b['bars_ago'] <= 6:
            t['false_breakout_risk'].append(f"The {'break above' if b['direction'] == 'up' else 'break below'} {b['name']} {b['level']} has no displacement, volume or follow-through yet")
    walls = (ch or {}).get('walls') or {}
    am = (ch or {}).get('atm') or {}
    rng = am.get('range_straddle')
    if rng and (price > rng[1] or price < rng[0]):
        t['false_breakout_risk'].append(f"Price is outside the range the straddle priced ({rng[0]}-{rng[1]}); extended moves often snap back")
    res, sup = walls.get('resistance'), walls.get('support')
    if res and 0 <= res['strike']-price <= .003*price:
        t['false_breakout_risk'].append(f"Heavy call OI at {res['strike']:g} sits just above; a first push into it often fails")
    if sup and 0 <= price-sup['strike'] <= .003*price:
        t['false_breakout_risk'].append(f"Heavy put OI at {sup['strike']:g} sits just below; a first push into it often fails")
    F = P['frames']['A']['5m']['f']
    c = F.close.to_numpy(float)
    pdc = (P.get('levels') or {}).get('PDC')
    # OI added at a strike that was out of the money at yesterday's close is mostly written; once price closes beyond it
    # those writers are losing and their covering can add to the move.
    for x in walls.get('max_call_add', [])[:2]:
        if pdc and x['strike'] > pdc and len(c) >= 2 and c[-1] > x['strike'] and c[-2] > x['strike']:
            t['options'].append(f"Call-writing trap: {x['value']:,.0f} call OI was added at {x['strike']:g} (out of the money at yesterday's close, usually written) and price now closes above it; covering can fuel a rise")
            break
    for x in walls.get('max_put_add', [])[:2]:
        if pdc and x['strike'] < pdc and len(c) >= 2 and c[-1] < x['strike'] and c[-2] < x['strike']:
            t['options'].append(f"Put-writing trap: {x['value']:,.0f} put OI was added at {x['strike']:g} (out of the money at yesterday's close, usually written) and price now closes below it; covering can fuel a fall")
            break
    if first and am.get('straddle') and first.get('straddle') and first.get('spot'):
        drop = am['straddle']/first['straddle']-1
        moved = abs(price/first['spot']-1)
        if drop <= -.10 and moved <= .003:
            t['options'].append(f"Option-buyer trap: the ATM straddle has lost {abs(100*drop):.0f}% since {first['time']} while price moved only {100*moved:.2f}% (time decay / IV fall)")
    for k, (dc, dp) in (flows or {}).items():
        row = next((r for r in ((ch or {}).get('table') or {}).get('rows', []) if r['strike'] == k), None)
        if not row:
            continue
        for d, side in ((dc, 'ce'), (dp, 'pe')):
            base = row[side].get('oi')
            if d is not None and base and d < 0 and abs(d) >= .15*(base-d):
                t['options'].append(f"Sudden {side.upper()} OI unwinding at {k:g}: {abs(d):,.0f} ({abs(100*d/(base-d)):.0f}%) cut since the previous snapshot")
    return {k: list(dict.fromkeys(v)) for k, v in t.items()}       # The same level can be swept on two scopes.
