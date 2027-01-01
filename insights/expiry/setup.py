"""The 100-point institutional confidence score, the BUY CE / BUY PE / NO TRADE decision and the signal card.

Weights (each part is shown with its points):
  higher-timeframe trend 10, structure BOS/CHoCH 15, liquidity 10, volume and divergence 15, futures OI 15,
  option chain 15, gamma and IV 5, execution and risk/reward 10, data quality and freshness 5.
  85-100 strong setup (subject to the entry trigger), 75-84 high quality, 65-74 developing (wait), below 65 no trade.

The score is a checklist total, not a probability of winning: it has not been calibrated on out-of-sample results.
A gate (missing or stale data, conflicting sides, the higher timeframe strongly against without a confirmed reversal,
a fresh opposite CHoCH, a wide spread, an inflated premium, no definable stop, poor risk/reward, a choppy market, late
expiry day) forces NO TRADE whatever the score.
"""
from __future__ import annotations

import math
from datetime import datetime, time as dtime

from insights.expiry import traps as TR
from insights.expiry import diverge as DIV, futures as FU, stops as ST
from insights.technical.option_math import MIN_TICK, round_cost
from insights.option_math import price as bs_price

WEIGHTS = dict(htf=10, structure=15, liquidity=10, volume=15, futures=15, chain=15, gamma_iv=5, execution=10, data=5)
NAMES = dict(htf='Higher-timeframe trend', structure='Market structure (BOS/CHoCH)', liquidity='Liquidity', volume='Volume and divergence',
             futures='Futures OI positioning', chain='Option-chain confirmation', gamma_iv='Gamma and IV', execution='Execution and risk/reward',
             data='Data quality and freshness')
MAX_SPREAD = dict(index=1.0, share=2.5, commodity=2.0)        # % of the premium
HOLD_DAYS = .1                                                 # Intraday: a tenth of a day passes before stop or target.
NOT_PROVEN = ('Watch-only. The score is a checklist total, not a win probability. Back-tested on NIFTY weekly ATM options, '
              'price-action part only (Dhan keeps no history of futures OI or the full chain): Jan 2024 to Nov 2025, 562 trades, '
              '25% won, -1.8% of the premium per trade after costs; Dec 2025 to Dec 2026, 322 trades, 20% won, -4.1%. Expiry days '
              'were by far the worst (-6.6% and -14.7%), so no option is bought then; without them it was -1.0% and -2.3%, still '
              'a loss. (Corrected on 30 Dec 2026: the option candles used before mixed two strikes and made it look worse.) Use the '
              'card as a checklist, not as a signal to trade blindly; the live record under Performance follows every BUY card.')
EXPIRY_DAY_NOTE = ('Expiry day: on past NIFTY expiry days these entries lost 6.6% and 14.7% of the premium per trade (the two test '
                   'periods) as time decay and gamma work against option buyers. The trap check removed about half of them '
                   '(those averaged -8.8% and -13.0%); the rest still lost 5.0% and 16.4%, so no new option buy is made today.')
# Approved by the user on 18 Dec 2026 after the trap back-test (insights/expiry/trap_study.py): on the day an underlying
# has an expiry, no new option buy at all, whichever expiry is picked.
EXPIRY_DAY_GATE = ('Expiry day: no new option buys today, on any expiry. In the back-test, even with every trap filtered out, '
                   'NIFTY options bought on expiry day lost 5.0% and 16.4% of the premium per trade in the two test periods')


def clamp(x, lo=0., hi=1.):
    return max(lo, min(hi, x))


def grade(score):
    return ('Strong setup, subject to execution confirmation' if score >= 85 else 'High-quality setup' if score >= 75 else
            'Developing setup: wait for confirmation' if score >= 65 else 'No trade')


def _fresh_events(sm, side, bars):
    return [e for e in (sm or {}).get('events', []) if e['bars_ago'] <= bars and (e['dir'] == 'up') == (side > 0)]


def _radar(radar, side, names=None, state=None):
    want = 'bullish' if side > 0 else 'bearish'
    return [r for r in radar if r['side'] == want and (names is None or r['name'] in names) and (state is None or r['state'] in state)]


def components(side, P, fut, ch, div_rows, radar, data, kind):
    """{part: (points, max, [reasons])} for one side (+1 CE, -1 PE) and the gates that block it."""
    s = side
    out, gates = {}, []
    # Higher-timeframe trend
    h = P.get('htf')
    rev = _radar(radar, s, ('Liquidity sweep then CHoCH', 'Failed breakout, then reversal'), ('CONFIRMED',))
    if h is None:
        out['htf'] = (0., ['15-minute and 60-minute candles unavailable'])
    elif s*h <= -40 and not rev:
        out['htf'] = (0., [f"15m/60m bias {P['htf_word'].lower()} ({h:+d}) is against this side"])
        gates.append('The 15m/60m trend strongly contradicts this side and no reversal is confirmed')
    elif s*h <= -40:
        out['htf'] = (4., [f"15m/60m bias {h:+d} is against, but a reversal is confirmed ({rev[0]['name']})"])
    else:
        out['htf'] = (10*clamp(s*h/60), [f"15m/60m bias {P['htf_word'].lower()} ({h:+d})"])
    # Structure
    pts, why = 0., []
    e15 = _fresh_events(P.get('smc15'), s, 8)
    e5 = _fresh_events(P.get('smc5'), s, 12)
    if e15:
        pts += 8
        why.append(f"15m {e15[0]['kind']} {e15[0]['dir']} at {e15[0]['level']}")
    if e5:
        pts += 7
        why.append(f"5m {e5[0]['kind']} {e5[0]['dir']} at {e5[0]['level']}")
    if not e15 and P.get('smc15') and P['smc15']['trend'] == s:
        pts += 4
        why.append('15m structure trending this way (no fresh break)')
    opp = [e for e in _fresh_events(P.get('smc5'), -s, 6) if e['kind'] == 'CHoCH']
    if opp:
        pts = min(pts, 3.)
        why.append(f"fresh opposite 5m CHoCH at {opp[0]['level']}")
        gates.append(f"A fresh 5-minute CHoCH {opp[0]['dir']} ({opp[0]['bars_ago']} candles ago) is against this side")
    out['structure'] = (min(15., pts), why or ['no fresh BOS or CHoCH this way'])
    # Liquidity
    pts, why = 0., []
    sw = [w for w in (P.get('smc5') or {}).get('sweeps', []) if (w['side'] == 'bullish') == (s > 0) and w['state'] != 'INVALIDATED']
    if sw:
        pts += 5 if sw[-1]['state'] == 'CONFIRMED' else 3
        why.append(f"{'sell' if s > 0 else 'buy'}-side liquidity swept at {sw[-1]['level']} ({sw[-1]['state'].lower()})")
    zone = ((P.get('smc15') or {}).get('range') or {}).get('zone')
    good = 'Discount' if s > 0 else 'Premium'
    if zone == good:
        pts += 3
        why.append(f'price in the 15m {good.lower()} zone')
    elif zone == 'Equilibrium':
        pts += 1.5
        why.append('price near 15m equilibrium')
    elif zone:
        why.append(f'price in the 15m {zone.lower()} zone (against this side)')
    room = [x for x in P.get('liquidity', []) if (x['side'] == 'BSL') == (s > 0)]
    if room and abs(room[0]['distance_pct'] or 0) >= .25:
        pts += 2
        why.append(f"room to the next {'buy' if s > 0 else 'sell'}-side level {room[0]['level']} ({room[0]['distance_pct']:+.2f}%)")
    out['liquidity'] = (min(10., pts), why or ['no liquidity evidence for this side'])
    # Volume and divergence
    ds = DIV.score(div_rows, s)
    pts = 9*ds
    why = [f"{sum(1 for r in div_rows if r['bias'] == s)} divergence rows for, {sum(1 for r in div_rows if r['bias'] == -s)} against"]
    vrows = [r for r in div_rows if r['indicator'].startswith('Volume')]
    if any(r['type'] in ('Relative volume expansion',) and r['bias'] == s for r in vrows):
        pts += 6
        why.append('volume expanded with the move')
    elif not vrows:
        pts += 2
        why.append('no volume data for this underlying' if not P.get('volume_source') else 'no unusual volume')
    out['volume'] = (min(15., pts), why)
    # Futures OI
    fb, ftext = FU.agreement(fut)
    out['futures'] = (15*clamp(s*fb), [ftext])
    # Option chain
    pts, why = 0., []
    cb = ((ch or {}).get('bias') or {}).get('score') or 0.
    pts += 8*clamp(s*cb/.4)
    why.append(f'chain positioning {cb:+.2f} (-1 bearish to +1 bullish)')
    pc = (ch or {}).get('pcr') or {}
    if pc.get('oi') and pc.get('previous'):
        up = pc['oi'] > pc['previous']
        if up == (s > 0):
            pts += 2
        why.append(f"PCR {pc['previous']} -> {pc['oi']}")
    mg = (ch or {}).get('migration') or {}
    if mg.get('support_shift') and (mg['support_shift'] > 0) == (s > 0) and s > 0:
        pts += 3
        why.append(mg['text'])
    elif mg.get('resistance_shift') and mg['resistance_shift'] < 0 and s < 0:
        pts += 3
        why.append(mg['text'])
    w = (ch or {}).get('walls') or {}
    wall = w.get('resistance') if s > 0 else w.get('support')
    if wall and P.get('price'):
        dist = abs(wall['strike']/P['price']-1)*100
        if dist >= .3:
            pts += 2
            why.append(f"{'call' if s > 0 else 'put'} wall {wall['strike']:g} is {dist:.2f}% away")
        else:
            why.append(f"{'call' if s > 0 else 'put'} wall {wall['strike']:g} is close ({dist:.2f}%)")
    out['chain'] = (min(15., pts), why)
    # Gamma and IV
    pts, why = 0., []
    iv = (ch or {}).get('iv_rank') or {}
    pct = iv.get('percentile')
    if pct is None:
        pts += 1
        why.append('IV percentile unavailable (too little history)')
    elif pct < 70:
        pts += 2
        why.append(f'ATM IV at the {pct:.0f}th percentile (not inflated)')
    elif pct <= 90:
        pts += 1
        why.append(f'ATM IV at the {pct:.0f}th percentile (rich)')
    else:
        why.append(f'ATM IV at the {pct:.0f}th percentile (inflated)')
        gates.append(f'The premium is inflated: ATM IV is at the {pct:.0f}th percentile of its history')
    ivc = (ch or {}).get('iv_change')
    if ivc is None or ivc > -10:
        pts += 1
    else:
        why.append(f'IV down {abs(ivc):.0f}% since the first snapshot (crush risk)')
    if _radar(radar, s, ('Gamma-sensitive strike breakout',)) or ((ch or {}).get('gamma') or {}).get('net_sign') == 'negative':
        pts += 1
        why.append('gamma can speed the move')
    if (ch or {}).get('pinning'):
        why.append(ch['pinning']['text'])
    else:
        pts += 1
    out['gamma_iv'] = (min(5., pts), why)
    # Data quality and freshness
    pts, why = 0., []
    for key, p, text in (('chain_fresh', 1.5, 'option chain'), ('candles_fresh', 1.5, 'candles'), ('futures_oi', 1., 'futures OI'), ('greeks', 1., 'greeks')):
        if data.get(key):
            pts += p
        else:
            why.append(f'{text} missing or stale')
    out['data'] = (pts, why or ['all inputs present and fresh'])
    out['execution'] = (0., ['worked out with the levels'])
    return out, gates


def pick_strike(tab, spot, side, kind):
    """The ATM strike of the side, or the nearest liquid one when the ATM fails the spread, OI or volume check."""
    opt = 'ce' if side > 0 else 'pe'
    rows = {r['strike']: r for r in tab['rows']}
    atm, step = tab['atm'], tab['step']
    if atm is None:
        return None, None, 'No ATM strike'
    near = [r for r in tab['rows'] if step and abs(r['strike']-atm) <= 5*step+1e-9 and r[opt].get('oi')]
    ois = sorted(r[opt]['oi'] for r in near)
    typical = ois[len(ois)//2] if ois else 0
    limit = MAX_SPREAD.get(kind, 2.)

    def ok(r):
        l = r[opt]
        why = []
        if not l.get('mid'):
            why.append('no price')
        if l.get('spread_pct') is not None and l['spread_pct'] > limit:
            why.append(f"spread {l['spread_pct']}% of the premium")
        if not l.get('vol'):
            why.append('no volume today')
        if typical and (l.get('oi') or 0) < .2*typical:
            why.append('thin open interest')
        return why
    r = rows.get(atm)
    bad = ok(r) if r else ['missing']
    if not bad:
        return r, atm, None
    order = [atm-side*step, atm+side*step, atm-2*side*step, atm+2*side*step] if step else []   # in the money first
    for k in order:
        alt = rows.get(min(rows, key=lambda x: abs(x-k))) if rows else None
        if alt and abs(alt['strike']-k) < 1e-6 and not ok(alt):
            return alt, atm, f"ATM {atm:g} {opt.upper()} skipped ({', '.join(bad)}); the nearest liquid strike {alt['strike']:g} is used."
    return r, atm, f"ATM {atm:g} {opt.upper()} has {', '.join(bad)} and no liquid strike within two steps."


def trigger(P, radar, side):
    """(name, underlying entry, underlying stop, why) for the freshest valid entry trigger, or None."""
    F = P['frames']['A']['5m']['f']
    a = float(F.atr.iloc[-1]) if math.isfinite(float(F.atr.iloc[-1])) else None
    if not a:
        return None
    price = float(F.close.iloc[-1])
    s = side
    low = float(F.low.tail(6).min()) if s > 0 else float(F.high.tail(6).max())
    pad = .2*a
    for b in P['breakouts']:
        if b['verdict'] == 1 and b['retest'] and (b['direction'] == 'up') == (s > 0) and b['bars_ago'] <= 12:
            stop = min(low, b['level']-.5*a) if s > 0 else max(low, b['level']+.5*a)
            return 'Breakout and retest', price, stop, f"{b['state']} of {b['name']} {b['level']}"
    for z in (P.get('smc5') or {}).get('fvgs', []):
        if z['state'].startswith('Rejected') and (z['side'] == 'bullish') == (s > 0) and z['bars_ago'] <= 30:
            stop = z['low']-pad if s > 0 else z['high']+pad
            return 'FVG retest', price, stop, f"{z['type']} {z['low']}-{z['high']} held"
    for z in (P.get('smc5') or {}).get('blocks', []):
        if z['state'] == 'Retest holding' and (z['side'] == 'bullish') == (s > 0):
            stop = z['low']-pad if s > 0 else z['high']+pad
            return 'Order-block retest', price, stop, f"{z['type']} {z['low']}-{z['high']} held"
    vw = P.get('vwap') or {}
    if vw.get('event') and (vw['event'].startswith(('Reclaimed', 'Held')) == (s > 0)) and vw.get('vwap'):
        # The VWAP is the future's for an index: move it by the basis so the stop is an index level.
        basis = (vw.get('price') or price)-price
        level = vw['vwap']-basis
        stop = min(low, level-.5*a) if s > 0 else max(low, level+.5*a)
        return 'VWAP ' + ('reclaim' if s > 0 else 'rejection'), price, stop, f"{vw['event']} ({vw['vwap']})"
    for w in (P.get('smc5') or {}).get('sweeps', []):
        if w['state'] == 'CONFIRMED' and (w['side'] == 'bullish') == (s > 0):
            stop = w['extreme']-pad if s > 0 else w['extreme']+pad
            return 'Liquidity sweep reversal', price, stop, f"sweep of {w['level']} with displacement and CHoCH"
    mom = _radar(radar, s, ('OI build-up with breakout', 'Short covering with bullish displacement', 'Long unwinding with bearish displacement',
                            'Volume expansion after consolidation', 'Opening range breakout', 'Opening range breakdown',
                            'Gamma-sensitive strike breakout'), ('CONFIRMED',))
    if mom:
        stop = low-pad if s > 0 else low+pad
        return 'Confirmed momentum expansion', price, stop, mom[0]['name']
    return None


def targets(P, ch, side, entry, stop):
    """Three underlying targets: the next liquidity levels and option walls at 1R, 2R and 3R or beyond."""
    r = abs(entry-stop)
    s = side
    cands = [x['level'] for x in P.get('liquidity', []) if x['level'] and (x['level']-entry)*s > 0]
    w = (ch or {}).get('walls') or {}
    for key in (('resistance',) if s > 0 else ('support',)):
        if w.get(key):
            cands.append(w[key]['strike'])
    for x in (w.get('max_call_oi') if s > 0 else w.get('max_put_oi')) or []:
        if (x['strike']-entry)*s > 0:
            cands.append(x['strike'])
    am = (ch or {}).get('atm') or {}
    rng = am.get('range_iv')
    if rng:
        cands.append(rng[1] if s > 0 else rng[0])
    cands = sorted({round(c, 2) for c in cands if (c-entry)*s > 0}, key=lambda c: abs(c-entry))
    out, last = [], entry
    for k in (1, 2, 3):
        need = entry+s*k*r
        pick = next((c for c in cands if (c-need)*s >= 0 and (c-last)*s >= .5*r), None)
        t = pick if pick is not None and abs(pick-entry) <= (k+1.5)*r else need
        src = 'level' if pick is not None and t == pick else f'{k}R'
        if (t-last)*s < .5*r:                       # Keep T1 < T2 < T3: a far level for T2 pushes T3 one R past it.
            t, src = last+s*r, f'T{k-1} + 1R'
        out.append(dict(price=round(t, 2), r=round(abs(t-entry)/r, 2), source=src))
        last = t
    return out


def premium_levels(leg, strike, opt, fwd, spot, years, entry_u, stop_u, tgts, lot, exchange, chart_stop=False):
    """Option premium at the underlying entry, stop and targets (Black's formula at the strike's IV), with costs. The stop is then
    made as small as stops.py allows; chart_stop=True keeps the setup's own (the back-test in study.py)."""
    prem, sigma = leg.get('mid'), leg.get('sigma')
    if not prem:
        return None
    side = 1 if opt == 'CE' else -1
    if sigma and years > 0:
        base = bs_price(fwd, strike, years, sigma, opt)

        def worth(u, days):
            left = max(years-days/365, years/2)         # on expiry day a floor of half a day used to make the option dearer than it is
            est = prem+bs_price(fwd+u-spot, strike, left, sigma, opt)-base
            return max(MIN_TICK, round(est/MIN_TICK)*MIN_TICK)
        model = "Black's formula at the strike's IV"
    else:
        d, g, th = leg.get('delta') or .5*side, leg.get('gamma') or 0., leg.get('theta') or 0.

        def worth(u, days):
            x = u-spot
            est = prem+d*x+.5*g*x*x+th*days
            return max(MIN_TICK, round(est/MIN_TICK)*MIN_TICK)
        model = 'delta and gamma'
    e = worth(entry_u, 0.)
    st = worth(stop_u, HOLD_DAYS/2)
    ts = [worth(t['price'], HOLD_DAYS/2) for t in tgts]
    risk = e-st
    if risk <= 0:
        return None
    spread = leg.get('spread') or .005*e
    cost = round_cost(e, lot, exchange, spread)
    risk_lot = risk*lot+cost
    lv = dict(entry=round(e, 2), entry_low=round(max(MIN_TICK, e-spread/2), 2), entry_high=round(e+spread/2, 2),
                no_chase=round(e+.3*(ts[0]-e), 2) if ts else None, stop=round(st, 2), targets=[round(t, 2) for t in ts],
                risk_per_lot=round(risk_lot, 0), reward_per_lot=[round((t-e)*lot-cost, 0) for t in ts],
                rr=[round((t-e)/risk, 2) for t in ts], rr_net=[round(((t-e)*lot-cost)/risk_lot, 2) for t in ts],
              cost_per_lot=cost, lot=lot, model=model)
    return lv if chart_stop else ST.two(ST.small(lv, leg.get('delta')))


def decide(name, kind, P, fut, ch, radar, trap, div_rows, data, ctx):
    """The signal card. `ctx` carries spot, futures price, expiry, years, lot, exchange, live, now and close minute."""
    now = ctx['now']
    base = dict(instrument=name, expiry=ctx.get('expiry'), spot=ctx.get('spot'), futures=(fut or {}).get('price'), kind=kind,
                market='LIVE' if ctx.get('live') else 'CLOSED', built=now.isoformat(timespec='seconds'), weights=WEIGHTS, names=NAMES,
                not_proven=NOT_PROVEN)
    if not P.get('available') or not (ch or {}).get('table', {}).get('rows'):
        base.update(signal='NO TRADE', direction='NEUTRAL', classification='DATA UNAVAILABLE', score=None,
                    reasons=[P.get('reason') or (ch or {}).get('reason') or 'Option chain unavailable'])
        return base
    sides = {}
    for s in (1, -1):
        comp, gates = components(s, P, fut, ch, div_rows, radar, data, kind)
        sides[s] = dict(comp=comp, gates=gates)
    # Execution and risk/reward for each side
    tab = ch['table']
    for s in (1, -1):
        opt = 'CE' if s > 0 else 'PE'
        row, atm, note = pick_strike(tab, ctx['spot'], s, kind)
        trg = trigger(P, radar, s)
        pts, why, lv = 0., [], None
        if note:
            why.append(note)
        leg = row[opt.lower()] if row else {}
        if trg:
            pts += 3
            why.append(f'trigger: {trg[0]} ({trg[3]})')
            name_, entry_u, stop_u, _ = trg
            a5 = float(P['frames']['A']['5m']['f'].atr.iloc[-1])
            dist = abs(entry_u-stop_u)
            if dist < .8*a5:                                 # Closer than 0.8 ATR is inside the candles' noise.
                stop_u = entry_u-s*.8*a5
                dist = .8*a5
            if dist > 4*a5:
                sides[s]['gates'].append(f'The setup only fails {dist/a5:.1f} ATR from here: price has run too far from where the setup fails, so it is late to enter')
            tg = targets(P, ch, s, entry_u, stop_u)
            u_entry, u_stop = entry_u+ctx.get('basis', 0.), stop_u+ctx.get('basis', 0.)
            lv = premium_levels(leg, row['strike'], opt, tab['forward'] or ctx['spot'], ctx['opt_spot'], ctx['years'], u_entry, u_stop,
                                [dict(t, price=t['price']+ctx.get('basis', 0.)) for t in tg], ctx['lot'] or 1, ctx['exchange'], ctx.get('chart_stop', False)) if row else None
            if lv:
                lv.update(underlying_entry=round(entry_u, 2), underlying_stop=round(stop_u, 2), underlying_targets=tg, trigger=name_)
                rr2 = lv['rr_net'][1] if len(lv['rr_net']) > 1 else 0
                if rr2 >= 2:
                    pts += 5
                elif rr2 >= 1.5:
                    pts += 3
                else:
                    sides[s]['gates'].append(f'Risk/reward to target 2 after costs is only {rr2}')
                why.append(f"RR after costs {lv['rr_net']} (before costs {lv['rr']})")
            else:
                sides[s]['gates'].append('The premium stop could not be set below the entry')
        else:
            why.append('no entry trigger yet (breakout-retest, FVG or order-block retest, VWAP reclaim, sweep reversal or confirmed momentum)')
        if leg.get('spread_pct') is not None and leg['spread_pct'] <= MAX_SPREAD.get(kind, 2.):
            pts += 2
        elif leg.get('spread_pct') is not None:
            sides[s]['gates'].append(f"The {opt} spread is {leg['spread_pct']}% of the premium")
        if note and 'no liquid strike' in note:
            sides[s]['gates'].append('Option liquidity is insufficient near the money')
        sides[s]['comp']['execution'] = (min(10., pts), why)
        sides[s].update(row=row, atm=atm, levels=lv, trigger=trg, opt=opt, leg=leg)
        sides[s]['score'] = round(sum(v[0] for v in sides[s]['comp'].values()))
    # Market-wide gates
    common = []
    if not data.get('chain_fresh') or not data.get('candles_fresh'):
        common.append('Data is stale: ' + ', '.join(k for k in ('chain', 'candles') if not data.get(k+'_fresh')))
    r5 = (P.get('regimes') or {}).get('5m', {})
    r15 = (P.get('regimes') or {}).get('15m', {})
    if r5.get('label') == 'Sideways consolidation' and r15.get('label') in ('Sideways consolidation', 'Volatility contraction') and (r5.get('adx') or 0) < 18:
        common.append('The market is choppy: 5m and 15m are sideways with weak ADX')
    # The timeframes disagreeing blocks a trade, except on the side of a confirmed reversal (sweep then CHoCH, or a failed
    # breakout that reversed): there the lower timeframe is expected to turn first.
    conflict_text = (f"Higher timeframe ({P['htf']:+d}) and execution timeframe ({P['exec']:+d}) point opposite ways"
                     if P.get('conflict') else None)
    days = ctx.get('days_left')
    if ctx.get('expiry_day'):                       # the underlying has an expiry today
        common.append(EXPIRY_DAY_GATE)
    elif days is not None and days < 1 and kind != 'commodity' and now.time() >= dtime(14, 30):
        common.append('Expiry day after 14:30: gamma and time decay are extreme; no new option buys')
    if not ctx.get('live'):
        common.append('The market is closed: levels are for review, re-check after the open')
    ce, pe = sides[1], sides[-1]
    best = 1 if ce['score'] >= pe['score'] else -1
    b = sides[best]
    conflict = ce['score'] >= 65 and pe['score'] >= 65
    if conflict:
        common.append(f"Both sides score 65 or more (CE {ce['score']}, PE {pe['score']}): signals conflict")
    if conflict_text:
        exec_side = 1 if (P.get('exec') or 0) > 0 else -1
        rev = _radar(radar, exec_side, ('Liquidity sweep then CHoCH', 'Failed breakout, then reversal'), ('CONFIRMED',))
        if best != exec_side or not rev:
            common.append(conflict_text)
        else:
            b['comp']['htf'][1].append('timeframes disagree, allowed because a reversal is confirmed')
    xt = ctx.get('expiry_traps') or []
    blocked = TR.against(xt, best)
    if ctx.get('expiry_day') and blocked:            # expiry day: a trap on this side means no new option buy
        common.extend(f"Expiry-day trap: {t['text']}" for t in blocked[:3])
    gates = common+b['gates']
    sc = b['score']
    signal = f"BUY {b['opt']}" if sc >= 75 and not gates and b['levels'] else 'NO TRADE'
    direction = ('BULLISH' if best > 0 else 'BEARISH') if sc >= 65 else 'NEUTRAL'
    leg, row = b['leg'] or {}, b['row']
    lv = b['levels']
    trap_text = dict(buyers='; '.join(trap.get('buyers', [])[:2]) or 'None detected', sellers='; '.join(trap.get('sellers', [])[:2]) or 'None detected',
                     sweep='; '.join(trap.get('sweeps', [])[:2]) or 'None', false_breakout='; '.join(trap.get('false_breakout_risk', [])[:2]) or 'Low',
                     options=trap.get('options', [])[:3])
    w = ch.get('walls') or {}
    smc5 = P.get('smc5') or {}
    ev = smc5.get('events') or []
    reasons = []
    for k in ('htf', 'structure', 'liquidity', 'volume', 'futures', 'chain', 'gamma_iv', 'execution'):
        pts_, why = b['comp'][k]
        if pts_ >= .6*WEIGHTS[k] and why:
            reasons.append(f"{NAMES[k]}: {why[0]}")
    inval_u = lv['underlying_stop'] if lv else None
    base.update(
        signal=signal, direction=direction, side=b['opt'], score=sc, classification=grade(sc) if not gates or sc < 65 else 'No trade (gated)',
        scores=dict(CE=ce['score'], PE=pe['score']), gates=gates,
        components=[dict(key=k, name=NAMES[k], points=round(v[0], 1), max=WEIGHTS[k], why=v[1]) for k, v in b['comp'].items()],
        other_side=dict(side=sides[-best]['opt'], score=sides[-best]['score'], gates=sides[-best]['gates']),
        underlying=dict(spot=ctx.get('spot'), futures=(fut or {}).get('price'), trend=f"15m/60m {P.get('htf_word')}, 3m/5m {P.get('exec_word')}",
                        structure=(f"5m {ev[0]['kind']} {ev[0]['dir']} at {ev[0]['level']} ({ev[0]['bars_ago']} candles ago)" if ev else 'no recent break') +
                        (f"; 15m range {((P.get('smc15') or {}).get('range') or {}).get('zone', '')}" if (P.get('smc15') or {}).get('range') else ''),
                        liquidity=_liq_text(P)),
        option=dict(atm=b['atm'], strike=row['strike'] if row else None, type=b['opt'], symbol=_symbol(name, ctx.get('expiry'), row, b['opt']),
                    security_id=leg.get('sid'), premium=leg.get('mid'), ltp=leg.get('ltp'), bid=leg.get('bid'), ask=leg.get('ask'),
                    spread=leg.get('spread'), spread_pct=leg.get('spread_pct'), delta=leg.get('delta'), gamma=leg.get('gamma'),
                    theta=leg.get('theta'), iv=leg.get('iv'), oi=leg.get('oi'), oi_chg=leg.get('oi_chg'), volume=leg.get('vol'),
                    lot=ctx.get('lot'), greeks_source=leg.get('greeks')),
        levels=lv,
        evidence=dict(futures=FU.agreement(fut)[1], positioning=_pos_text(ch), pcr=(ch.get('pcr') or {}).get('oi'),
                      highest_call_oi=(w.get('max_call_oi') or [{}])[0].get('strike'), highest_put_oi=(w.get('max_put_oi') or [{}])[0].get('strike'),
                      volume=_vol_text(div_rows), divergence=_div_text(div_rows, best), smc=_smc_text(P, best),
                      gamma_iv=_giv_text(ch)),
        traps=trap_text,
        expiry_traps=dict(enforced=bool(ctx.get('expiry_day')), items=xt, shown_only=list(TR.SHOWN_ONLY),
                          note=('Expiry day: no new option buys today; a trap on the card\'s side is listed with the reasons.'
                                if ctx.get('expiry_day') else 'Shown for review; on expiry day no new option buy is made at all.')),
        invalidation=dict(underlying=inval_u, premium=lv['stop'] if lv else None,
                          conditions=_cancel(best, P, lv, ctx)),
        reasons=reasons if signal != 'NO TRADE' else (gates or [f"Score {sc} is below 75"])+reasons[:3],
        trigger=b['trigger'][0] if b['trigger'] else None, actionable=signal != 'NO TRADE' and bool(ctx.get('live')))
    return base


def _symbol(name, expiry, row, opt):
    if not row or not expiry:
        return None
    return f"{name} {datetime.fromisoformat(expiry).strftime('%d %b').upper()} {row['strike']:g} {opt}"


def _liq_text(P):
    sw = [w for w in (P.get('smc5') or {}).get('sweeps', []) if w['state'] != 'INVALIDATED']
    near = (P.get('liquidity') or [])[:2]
    parts = [f"{w['took']} liquidity swept at {w['level']} ({w['state'].lower()})" for w in sw[-1:]]
    parts += [f"{x['name']} {x['level']} ({x['distance_pct']:+.2f}%)" for x in near]
    return '; '.join(parts) or 'No nearby liquidity mapped'


def _pos_text(ch):
    b = (ch or {}).get('bias') or {}
    top = list((b.get('buckets') or {}).items())[:3]
    return ', '.join(f'{k} {v:+,.0f}' for k, v in top) or 'No clear option positioning'


def _vol_text(rows):
    v = [r for r in rows if r['indicator'].startswith('Volume')]
    return '; '.join(f"{r['type']} ({r['timeframe']})" for r in v[:3]) or 'No unusual volume'


def _div_text(rows, side):
    d = [r for r in rows if 'divergence' in r['type'].lower()]
    return '; '.join(f"{r['type']} on {r['indicator']} {r['timeframe']}" for r in d[:3]) or 'None'


def _smc_text(P, side):
    sm = P.get('smc5') or {}
    parts = []
    if sm.get('mss'):
        parts.append(sm['mss']['text'])
    for z in sm.get('fvgs', [])[:1]:
        parts.append(f"{z['type']} {z['low']}-{z['high']}: {z['state'].lower()}")
    for z in sm.get('blocks', [])[:1]:
        parts.append(f"{z['type']} {z['low']}-{z['high']}: {z['state'].lower()}")
    return '; '.join(parts) or 'No SMC confirmation'


def _giv_text(ch):
    am = (ch or {}).get('atm') or {}
    g = (ch or {}).get('gamma') or {}
    iv = (ch or {}).get('iv_rank') or {}
    parts = []
    if am.get('iv'):
        parts.append(f"ATM IV {am['iv']}%" + (f" ({iv['percentile']:.0f}th percentile)" if iv.get('percentile') is not None else ''))
    if am.get('move_straddle'):
        parts.append(f"expected move about {am['move_straddle']} to expiry")
    if g.get('sensitive'):
        parts.append(f"gamma-sensitive strike {g['sensitive'][0]['strike']:g}")
    if g.get('flip'):
        parts.append(f"theoretical gamma flip {g['flip']}")
    return '; '.join(parts) or 'Unavailable'


def _cancel(side, P, lv, ctx):
    out = []
    if lv:
        out.append(f"A 5-minute close {'below' if side > 0 else 'above'} {lv['underlying_stop']} on the underlying")
        out.append(f"The premium trading at or {'below'} {lv['stop']}")
        out.append(f"Entry premium above {lv['no_chase']}: do not chase; wait for a pullback")
    out.append(f"A fresh 5-minute CHoCH {'down' if side > 0 else 'up'}")
    out.append('Futures OI turning to ' + ('short build-up' if side > 0 else 'long build-up'))
    if ctx.get('kind') != 'commodity':
        out.append('No fill by 14:30 (square off by 15:15)')
    return out
