"""Option-chain intelligence from one Dhan chain read. Pure arithmetic: no broker calls.

Per strike: CE/PE price, OI, OI change against the previous session (Dhan's previous_oi), volume, IV, greeks (Dhan's,
or Black's formula from the strike's IV when Dhan sends none), bid/ask and spread.

CE and PE legs are classified on their own premium change and OI change, never with the futures rules:
  CE  premium up + OI up    long calls (call buying)             bullish
      premium down + OI up  call writing (short calls)           bearish
      premium up + OI down  call short covering                  bullish
      premium down + OI down call long unwinding                 mildly bearish
  PE  the mirror image: put buying bearish, put writing bullish, put short covering bearish, put long unwinding mildly bullish.

Walls are read dynamically: the biggest call OI above the price is resistance and the biggest put OI below it support,
unless that OI is being cut (then the next one is named). Max pain is shown as a description only. Gamma exposure is
theoretical: it assumes the usual convention (dealers long calls, short puts); real dealer positions are not published.
"""
from __future__ import annotations

import math
from statistics import median

from insights.expiry import greeks as G
from insights.option_math import forward as parity_forward

FLAT_PREMIUM = .01          # A premium change under 1% counts as flat.
FLAT_OI = .02               # An OI change under 2% of the previous OI counts as flat.
LABELS = {('CE', 1, 1): ('Long calls (call buying)', 1.), ('CE', -1, 1): ('Call writing (short calls)', -1.),
          ('CE', 1, -1): ('Call short covering', 1.), ('CE', -1, -1): ('Call long unwinding', -.5),
          ('PE', 1, 1): ('Long puts (put buying)', -1.), ('PE', -1, 1): ('Put writing (short puts)', 1.),
          ('PE', 1, -1): ('Put short covering', -1.), ('PE', -1, -1): ('Put long unwinding', .5)}


def num(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def pos(x):
    v = num(x)
    return v if v is not None and v > 0 else None


def rnd(x, nd=2):
    return None if x is None else round(x, nd)


def strike_step(strikes, near=None):
    xs = sorted({float(s) for s in strikes})
    if len(xs) < 2:
        return None
    if near is not None:
        xs = sorted(xs, key=lambda s: abs(s-near))[:12]
        xs.sort()
    gaps = [b-a for a, b in zip(xs, xs[1:]) if b > a]
    return median(gaps) if gaps else None


def position(side, chg_pct, oi_chg, prev_oi):
    """(label, bias) for one leg, or ('No clear change', 0.) when premium or OI hardly moved."""
    if chg_pct is None or oi_chg is None:
        return 'No data', 0.
    p = 1 if chg_pct >= 100*FLAT_PREMIUM else -1 if chg_pct <= -100*FLAT_PREMIUM else 0
    base = prev_oi if prev_oi and prev_oi > 0 else None
    rel = oi_chg/base if base else (1. if oi_chg > 0 else 0.)
    o = 1 if rel >= FLAT_OI else -1 if rel <= -FLAT_OI else 0
    if not p or not o:
        return 'No clear change', 0.
    return LABELS[(side, p, o)]


def _leg(raw, side, fwd, strike, years, trust=True):
    raw = raw or {}
    ltp, prev = pos(raw.get('last_price')), pos(raw.get('previous_close_price'))
    oi, prev_oi = num(raw.get('oi')), num(raw.get('previous_oi'))
    bid, ask = pos(raw.get('top_bid_price')), pos(raw.get('top_ask_price'))
    mid = (bid+ask)/2 if bid and ask and ask >= bid else ltp
    spread = ask-bid if bid and ask and ask >= bid else None
    iv = pos(raw.get('implied_volatility')) if trust else None
    g = (raw.get('greeks') or {}) if trust else {}
    gk = dict(delta=num(g.get('delta')), gamma=num(g.get('gamma')), theta=num(g.get('theta')), vega=num(g.get('vega')))
    source = 'Dhan' if gk['delta'] is not None and gk['gamma'] else None
    sigma = iv/100 if iv else (G.implied(mid, fwd, strike, years, side) if mid and fwd and years > 0 else None)
    if source is None and sigma:
        calc = G.greeks(fwd, strike, years, sigma, side)
        if calc:
            gk, source = calc, 'computed (Black)'
    chg = ltp-prev if ltp and prev else None
    chg_pct = 100*chg/prev if chg is not None and prev else None
    oi_chg = oi-prev_oi if oi is not None and prev_oi is not None else None
    label, bias = position(side, chg_pct, oi_chg, prev_oi)
    return dict(ltp=ltp, prev=prev, chg=rnd(chg), chg_pct=rnd(chg_pct, 1), oi=oi, prev_oi=prev_oi, oi_chg=oi_chg,
                oi_chg_pct=rnd(100*oi_chg/prev_oi, 1) if oi_chg is not None and prev_oi else None,
                vol=num(raw.get('volume')), prev_vol=num(raw.get('previous_volume')), iv=rnd(iv if iv else (sigma*100 if sigma else None), 2),
                delta=rnd(gk.get('delta'), 3), gamma=gk.get('gamma'), theta=rnd(gk.get('theta')), vega=rnd(gk.get('vega')),
                greeks=source, bid=bid, ask=ask, bid_qty=num(raw.get('top_bid_quantity')), ask_qty=num(raw.get('top_ask_quantity')),
                mid=rnd(mid), spread=rnd(spread), spread_pct=rnd(100*spread/mid, 2) if spread is not None and mid else None,
                sid=str(raw.get('security_id') or '') or None, position=label, bias=bias, sigma=sigma)


def table(rows, spot, years, trust=True):
    """Every strike as dict(strike, ce, pe) sorted by strike, plus the forward and the ATM strike.

    `rows` is insights.technical.options.chain_rows(chain): {strike: {'CE': leg, 'PE': leg}}. With trust=False Dhan's IV
    and greeks are ignored and worked out from the premiums (used when the chain's own underlying price disagrees)."""
    strikes = sorted(rows)
    if not strikes or not spot:
        return dict(rows=[], atm=None, step=None, forward=spot)
    atm = min(strikes, key=lambda s: (abs(s-spot), s))
    step = strike_step(strikes, spot)
    ce, pe = rows[atm].get('CE') or {}, rows[atm].get('PE') or {}

    def mid(l):
        b, a, p = pos(l.get('top_bid_price')), pos(l.get('top_ask_price')), pos(l.get('last_price'))
        return (b+a)/2 if b and a and a >= b else p
    fwd = parity_forward(mid(ce), mid(pe), atm, years, spot) if years > 0 else spot
    out = [dict(strike=s, ce=_leg(rows[s].get('CE'), 'CE', fwd, s, years, trust), pe=_leg(rows[s].get('PE'), 'PE', fwd, s, years, trust))
           for s in strikes]
    return dict(rows=out, atm=atm, step=step, forward=fwd)


def near(rows, atm, step, n):
    if atm is None or not step:
        return rows
    return [r for r in rows if abs(r['strike']-atm) <= n*step+1e-9]


def _sum(rows, side, key):
    return sum(r[side][key] for r in rows if r[side].get(key) is not None)


def pcr(rows, atm=None, step=None):
    ce, pe = _sum(rows, 'ce', 'oi'), _sum(rows, 'pe', 'oi')
    out = dict(oi=rnd(pe/ce, 3) if ce else None)
    ca, pa = _sum(rows, 'ce', 'oi_chg'), _sum(rows, 'pe', 'oi_chg')
    out['change'] = rnd(pa/ca, 3) if ca > 0 and pa > 0 else None
    out['ce_oi_added'], out['pe_oi_added'] = ca, pa
    cv, pv = _sum(rows, 'ce', 'vol'), _sum(rows, 'pe', 'vol')
    out['volume'] = rnd(pv/cv, 3) if cv else None
    if atm is not None and step:
        n = near(rows, atm, step, 5)
        c5, p5 = _sum(n, 'ce', 'oi'), _sum(n, 'pe', 'oi')
        out['atm5'] = rnd(p5/c5, 3) if c5 else None
    prev_ce, prev_pe = _sum(rows, 'ce', 'prev_oi'), _sum(rows, 'pe', 'prev_oi')
    out['previous'] = rnd(prev_pe/prev_ce, 3) if prev_ce else None
    return out


def max_pain(rows):
    """The expiry price at which option buyers as a whole would be paid least. Descriptive, not a forecast."""
    pts = [r for r in rows if r['ce'].get('oi') is not None or r['pe'].get('oi') is not None]
    if len(pts) < 3:
        return None
    best = None
    for x in pts:
        k = x['strike']
        pay = sum((r['ce'].get('oi') or 0)*max(0., k-r['strike'])+(r['pe'].get('oi') or 0)*max(0., r['strike']-k) for r in pts)
        if best is None or pay < best[0]:
            best = (pay, k)
    return best[1]


def walls(rows, spot, step, reach=12):
    """Call and put walls, the biggest additions and cuts, and the support and resistance read from them. Support and
    resistance are looked for within `reach` strikes of the price (the tradable range); the overall maxima are kept too."""
    def top(side, key, sign=1, where=None):
        xs = [r for r in rows if r[side].get(key) is not None and (where is None or where(r['strike']))]
        xs = [r for r in xs if sign*r[side][key] > 0]
        xs.sort(key=lambda r: -sign*r[side][key])
        return [dict(strike=r['strike'], value=r[side][key], oi=r[side].get('oi'), oi_chg=r[side].get('oi_chg')) for r in xs[:3]]
    half = (step or 0)/2
    out = dict(max_call_oi=top('ce', 'oi'), max_put_oi=top('pe', 'oi'), max_call_add=top('ce', 'oi_chg'),
               max_put_add=top('pe', 'oi_chg'), call_unwinding=top('ce', 'oi_chg', -1), put_unwinding=top('pe', 'oi_chg', -1))

    def pick(side, where, word):
        span = reach*step if step else float('inf')
        xs = sorted((r for r in rows if where(r['strike']) and abs(r['strike']-spot) <= span and (r[side].get('oi') or 0) > 0),
                    key=lambda r: -r[side]['oi'])
        if not xs:
            return None, []
        notes, chosen = [], None
        for r in xs[:4]:
            cut = r[side].get('oi_chg')
            base = r[side].get('prev_oi') or 0
            if cut is not None and base > 0 and cut < -.08*base:
                notes.append(f"{word} at {r['strike']:g} is weakening: its {side.upper()} OI fell {abs(100*cut/base):.0f}% today.")
                continue
            chosen = r
            break
        chosen = chosen or xs[0]
        return dict(strike=chosen['strike'], oi=chosen[side]['oi'], oi_chg=chosen[side].get('oi_chg')), notes
    res, rn = pick('ce', lambda k: k >= spot-half, 'Resistance')
    sup, sn = pick('pe', lambda k: k <= spot+half, 'Support')
    out.update(resistance=res, support=sup, notes=rn+sn)
    tc, tp = _sum(rows, 'ce', 'oi'), _sum(rows, 'pe', 'oi')
    out['concentration'] = dict(
        ce_top3=rnd(100*sum(x['value'] for x in out['max_call_oi'])/tc, 1) if tc else None,
        pe_top3=rnd(100*sum(x['value'] for x in out['max_put_oi'])/tp, 1) if tp else None)
    return out


def bias(rows, atm, step):
    """Chain-wide positioning from -1 (bearish) to +1 (bullish): each leg's label weighted by its OI change, strikes near
    the money counting more. Also the OI change in each bucket, in units."""
    num_, den, buckets = 0., 0., {}
    for r in rows:
        w = 1/(1+abs(r['strike']-atm)/(3*step)) if atm is not None and step else 1.
        for side in ('ce', 'pe'):
            l = r[side]
            if l.get('oi_chg') is None:
                continue
            m = abs(l['oi_chg'])
            num_ += w*l['bias']*m
            den += w*m
            if l['bias']:
                buckets[l['position']] = buckets.get(l['position'], 0)+l['oi_chg']
    return dict(score=rnd(num_/den, 3) if den else 0., buckets={k: v for k, v in sorted(buckets.items(), key=lambda kv: -abs(kv[1]))})


def atm_view(tab, spot, years):
    """ATM IV, the straddle, the expected move to expiry from IV and from the straddle, and theta per day."""
    atm = tab['atm']
    r = next((x for x in tab['rows'] if x['strike'] == atm), None)
    if r is None:
        return dict(available=False)
    ce, pe = r['ce'], r['pe']
    ivs = [v for v in (ce.get('iv'), pe.get('iv')) if v]
    iv = sum(ivs)/len(ivs) if ivs else None
    straddle = (ce['mid'] or 0)+(pe['mid'] or 0) if ce.get('mid') and pe.get('mid') else None
    days = years*365
    move_iv = spot*iv/100*math.sqrt(max(days, 1/24)/365) if iv else None
    theta = (ce.get('theta') or 0)+(pe.get('theta') or 0) if ce.get('theta') is not None and pe.get('theta') is not None else None
    return dict(available=True, strike=atm, iv=rnd(iv), ce_iv=ce.get('iv'), pe_iv=pe.get('iv'), skew=rnd((pe.get('iv') or 0)-(ce.get('iv') or 0)) if ivs and len(ivs) == 2 else None,
                straddle=rnd(straddle), move_iv=rnd(move_iv), move_straddle=rnd(straddle*.8) if straddle else None,
                range_iv=[rnd(spot-move_iv), rnd(spot+move_iv)] if move_iv else None,
                range_straddle=[rnd(spot-straddle), rnd(spot+straddle)] if straddle else None, days=rnd(days, 2),
                theta_day=rnd(theta), theta_pct=rnd(-100*theta/straddle, 1) if theta is not None and straddle else None)


def gamma(tab, spot, years):
    """Where gamma times open interest sits (the strikes where premiums react fastest) and a theoretical net exposure.

    Exposure per strike = gamma x OI x spot^2 / 100, calls counted positive and puts negative (the common convention that
    dealers are long the calls and short the puts sold to them). Real dealer positions are not published, so this is a
    model reading. The flip is the price at which that theoretical net turns from negative to positive."""
    rows, fwd = tab['rows'], tab['forward'] or spot
    pts = []
    for r in rows:
        for side, sgn in (('ce', 1), ('pe', -1)):
            l = r[side]
            if l.get('gamma') and l.get('oi'):
                pts.append((r['strike'], side, sgn, l['gamma'], l['oi'], l.get('sigma')))
    if not pts:
        return dict(available=False, note='The chain carries no gamma or open interest.')
    by = {}
    for k, side, sgn, g, oi, _ in pts:
        by.setdefault(k, [0., 0.])
        by[k][0 if sgn > 0 else 1] += g*oi
    total = sum(a+b for a, b in by.values()) or 1.
    step = tab['step'] or 0
    atm = tab['atm']
    conc = sum(a+b for k, (a, b) in by.items() if atm is not None and step and abs(k-atm) <= 2*step+1e-9)/total
    zone = sorted(((k, a+b) for k, (a, b) in by.items() if abs(k/spot-1) <= .02), key=lambda kv: -kv[1])[:3]
    net = sum((a-b) for a, b in by.values())*spot*spot/100

    def net_at(price):
        f = fwd*price/spot
        s = 0.
        for k, side, sgn, g, oi, sigma in pts:
            if not sigma:
                continue
            gg = G.greeks(f, k, years, sigma, side.upper())
            if gg:
                s += sgn*gg['gamma']*oi
        return s
    flip = None
    if years > 0 and any(p[5] for p in pts):
        grid = [spot*(1+i/400) for i in range(-12, 13)]            # +-3% in 0.25% steps
        vals = [net_at(p) for p in grid]
        for (p1, v1), (p2, v2) in zip(zip(grid, vals), zip(grid[1:], vals[1:])):
            if v1 < 0 <= v2 or v1 > 0 >= v2:
                x = p1+(p2-p1)*(0-v1)/(v2-v1) if v2 != v1 else p1
                if flip is None or abs(x-spot) < abs(flip-spot):
                    flip = x
    return dict(available=True, concentration_pct=rnd(100*conc, 1), sensitive=[dict(strike=k, share_pct=rnd(100*v/total, 1)) for k, v in zone],
                net_theoretical=rnd(net, 0), net_crore=rnd(net/1e7, 1), net_sign='positive' if net > 0 else 'negative' if net < 0 else 'flat',
                flip=rnd(flip), note='Theoretical: assumes dealers are long calls and short puts; actual dealer positions are unknown.')


def unusual(rows, atm, step, n=10):
    """Strikes near the money whose volume or OI change stands far above the usual, as plain sentences."""
    xs = near(rows, atm, step, n)
    chg = [abs(r[s]['oi_chg']) for r in xs for s in ('ce', 'pe') if r[s].get('oi_chg')]
    vols = [r[s]['vol'] for r in xs for s in ('ce', 'pe') if r[s].get('vol')]
    typical = median(chg) if chg else None
    vtyp = median(vols) if vols else None
    out = []
    for r in xs:
        for s in ('ce', 'pe'):
            l = r[s]
            why = []
            if l.get('vol') and l.get('prev_vol') and l['vol'] >= 3*l['prev_vol'] and vtyp and l['vol'] >= vtyp:
                why.append(f"volume {l['vol']/l['prev_vol']:.1f}x yesterday's")
            if typical and l.get('oi_chg') and abs(l['oi_chg']) >= 3*typical and abs(l['oi_chg']) >= .1*max(l.get('prev_oi') or 0, 1):
                why.append(f"OI {'added' if l['oi_chg'] > 0 else 'cut'} {abs(l['oi_chg']):,.0f}, {abs(l['oi_chg'])/typical:.1f}x the typical strike")
            if why:
                out.append(dict(strike=r['strike'], side=s.upper(), why=why, position=l.get('position'),
                                size=abs(l.get('oi_chg') or 0)))
    out.sort(key=lambda x: -x['size'])
    return out[:8]


def pinning(tab, spot, days_left, now_minutes=None):
    """On expiry day: the price sits by the strike with the most open interest on both sides, which tends to hold it."""
    if days_left is None or days_left > 1.:
        return None
    best = None
    for r in tab['rows']:
        tot = (r['ce'].get('oi') or 0)+(r['pe'].get('oi') or 0)
        if best is None or tot > best[1]:
            best = (r, tot)
    if not best:
        return None
    r = best[0]
    mc = max((x['ce'].get('oi') or 0) for x in tab['rows']) or 1
    mp = max((x['pe'].get('oi') or 0) for x in tab['rows']) or 1
    close = abs(spot/r['strike']-1) <= .003
    both = (r['ce'].get('oi') or 0) >= .5*mc and (r['pe'].get('oi') or 0) >= .5*mp
    if close and both:
        return dict(strike=r['strike'], text=f"Expiry-day pinning risk: price is within 0.3% of {r['strike']:g}, the strike with heavy call and put OI. "
                                             'Option buyers lose to time decay if it stays pinned.')
    return None


def sensitivity(tab, spot, n=3):
    """How much each premium near the money moves for a 0.5% move in the underlying (delta and gamma)."""
    d = spot*.005
    out = []
    for r in near(tab['rows'], tab['atm'], tab['step'], n):
        row = dict(strike=r['strike'])
        for s in ('ce', 'pe'):
            l = r[s]
            if l.get('delta') is not None:
                sgn = 1 if s == 'ce' else -1
                row[s] = rnd(abs(l['delta'])*d+.5*(l.get('gamma') or 0)*d*d)
                row[s+'_against'] = rnd(-abs(l['delta'])*d+.5*(l.get('gamma') or 0)*d*d)
                row[s+'_dir'] = sgn
        out.append(row)
    return out


def compact(tab, n=15):
    """The strikes near the money as small lists, for timestamped snapshots."""
    out = []
    for r in near(tab['rows'], tab['atm'], tab['step'], n):
        c, p = r['ce'], r['pe']
        out.append([r['strike'], c.get('oi'), p.get('oi'), c.get('ltp'), p.get('ltp'), c.get('vol'), p.get('vol'), c.get('iv'), p.get('iv')])
    return out


def snapshot_change(now_rows, then_rows):
    """OI change per strike between two snapshots (genuine intraday flows), keyed by strike: (ce, pe)."""
    then = {x[0]: x for x in then_rows or []}
    out = {}
    for x in now_rows or []:
        y = then.get(x[0])
        if y is None:
            continue
        out[x[0]] = (None if x[1] is None or y[1] is None else x[1]-y[1], None if x[2] is None or y[2] is None else x[2]-y[2])
    return out


def snapshot_walls(rows, spot):
    """(max put OI strike below the price, max call OI strike above it) from a compact snapshot."""
    below = [x for x in rows or [] if x[0] <= spot and x[2]]
    above = [x for x in rows or [] if x[0] >= spot and x[1]]
    sup = max(below, key=lambda x: x[2])[0] if below else None
    res = max(above, key=lambda x: x[1])[0] if above else None
    return sup, res
