"""Call buildup against put buildup: which side is heavy, who is doing it, and which way that leans. Pure arithmetic.

One leg is a strike's CE or PE between two moments: its OI change, the OI it started from, its premium change and its IV
change. Three ways of reading the same legs, all from -1 (bearish) to +1 (bullish):

  writers   every new contract counts as written: puts added (or calls cut) lean up, calls added (or puts cut) lean down.
            The usual "smart money writes options" reading of an OI table.
  premium   each leg is named from its premium and OI (chain.LABELS): a falling premium with rising OI is writing, a
            rising premium with rising OI is buying.
  iv        the same names from the IV instead of the premium. A premium also falls because the index moved or time
            passed; the IV falls when the option itself is being sold and rises when it is being bought.

insights/expiry/buildup_study.py tests them on NIFTY's past option candles with these same functions.
"""
from __future__ import annotations

from insights.expiry import chain as CH

READINGS = ('writers', 'premium', 'iv')
HEAVY = .30                 # |lean| from here is a side; one side's OI added must also be clearly bigger to be "heavy"
FLAT_IV = 1.                # an IV change under 1% of itself counts as flat
REACH = 4                   # strikes either side of the money: what the back-test could see


def leg(side, d_oi, base_oi, d_prem_pct=None, d_iv_pct=None, steps_away=0., strike=None):
    return dict(side=side, d_oi=d_oi, base_oi=base_oi, d_prem_pct=d_prem_pct, d_iv_pct=d_iv_pct,
                w=1/(1+abs(steps_away)/3), strike=strike)


def lean(legs, reading):
    """(lean -1..+1 or None, OI added to calls, OI added to puts)."""
    legs = [x for x in legs if x['d_oi'] is not None]
    ce = sum(x['d_oi'] for x in legs if x['side'] == 'CE')
    pe = sum(x['d_oi'] for x in legs if x['side'] == 'PE')
    if not legs:
        return None, 0., 0.
    if reading == 'writers':
        den = abs(ce)+abs(pe)
        return ((pe-ce)/den if den else 0.), ce, pe
    top = den = 0.
    for x in legs:
        chg = x['d_prem_pct'] if reading == 'premium' else x['d_iv_pct']
        if chg is None:
            continue
        # chain.position() treats a premium change under 1% as flat; the IV uses the same 1% of itself.
        _, bias = CH.position(x['side'], chg, x['d_oi'], x['base_oi'])
        m = x['w']*abs(x['d_oi'])
        top += bias*m
        den += m
    return (top/den if den else None), ce, pe


def walls(strikes, ce_oi, pe_oi, spot):
    """(support, resistance): the strike at or below the price with the most put OI and the one above it with the most
    call OI, among the strikes given."""
    below = [(pe_oi[i], k) for i, k in enumerate(strikes) if k <= spot and pe_oi[i] and pe_oi[i] > 0]
    above = [(ce_oi[i], k) for i, k in enumerate(strikes) if k > spot and ce_oi[i] and ce_oi[i] > 0]
    return (max(below)[1] if below else None), (max(above)[1] if above else None)


MIN_RISK, MAX_RISK, MAX_GAIN, PAD, MIN_RR = .0015, .0045, .009, .001, 1.5


def index_levels(side, spot, support, resistance, scale=1.):
    """Stop and target on the index for a side taken at `spot`: the stop just past the wall behind the price, the target
    the wall ahead when it is worth 1.5 times the risk, otherwise twice the risk. The limits were set on NIFTY; `scale` widens them for something that moves more."""
    s = 1 if side == 'CE' else -1
    behind, ahead = (support, resistance) if s > 0 else (resistance, support)
    risk = MAX_RISK*scale if behind is None else s*(spot-behind)/spot+PAD
    risk = min(max(risk, MIN_RISK*scale), MAX_RISK*scale)
    gain = None if ahead is None else s*(ahead-spot)/spot
    if gain is None or gain < MIN_RR*risk:
        gain = 2*risk
    gain = min(gain, MAX_GAIN*scale)
    return dict(stop=spot*(1-s*risk), target=spot*(1+s*gain), risk_pct=100*risk, gain_pct=100*gain, rr=gain/risk)


# ------------------------------------------------------------------------------------------------------- the live guide
TESTED = dict(
    watch_only=True, study='insights/expiry/buildup_study.py',
    label='Watch-only. Tested on NIFTY\'s weekly options (nine strikes, five-minute OI, Jan 2024 to Nov 2025): the last-hour '
          'call/put buildup pointed the right way for the next hour on 57% of days, by only 0.03%. None of 27 ways to trade it '
          'reached a profit factor of 1.1 (best 0.98). On Dec 2025 to Dec 2026, read once, it was right 49% of the time and '
          'the best way lost 1.1% a trade (0.92). The biggest put and call OI strikes held no better than other strikes (about 46% '
          'against 47%). Use it to see where option writers sit, not as a signal by itself.')
NEAR = .0025                # within 0.25% of a wall counts as "at" it
CUT, BUILT = -.08, .08      # a wall's OI change against yesterday that counts as being cut or built


def _legs_from_table(rows, atm, step, reach=REACH):
    out = []
    for r in CH.near(rows, atm, step, reach):
        for side, l in (('CE', r['ce']), ('PE', r['pe'])):
            if l.get('oi_chg') is not None:
                out.append(leg(side, l['oi_chg'], l.get('prev_oi') or 0, l.get('chg_pct'), None, (r['strike']-atm)/step, r['strike']))
    return out


def _legs_from_snaps(now, then, atm, step, reach=REACH):
    """Legs between two compact snapshots: rows of [strike, ce_oi, pe_oi, ce_ltp, pe_ltp, ...]."""
    old = {x[0]: x for x in then or []}
    out = []
    for x in now or []:
        y = old.get(x[0])
        if y is None or abs(x[0]-atm) > reach*step+1e-9:
            continue
        for side, o, p in (('CE', 1, 3), ('PE', 2, 4)):
            if x[o] is None or y[o] is None:
                continue
            prem = 100*(x[p]/y[p]-1) if x[p] and y[p] else None
            out.append(leg(side, x[o]-y[o], y[o], prem, None, (x[0]-atm)/step, x[0]))
    return out


def _split(legs):
    """OI added and cut on each side, by who did it (chain.LABELS)."""
    out = {}
    for x in legs:
        name, _ = CH.position(x['side'], x['d_prem_pct'], x['d_oi'], x['base_oi'])
        if name not in ('No data', 'No clear change'):
            out[name] = out.get(name, 0)+x['d_oi']
    return dict(sorted(out.items(), key=lambda kv: -abs(kv[1])))


def window(legs, since):
    """One period's reading: which side was built, how heavily, by whom, and its lean."""
    v, ce, pe = lean(legs, 'premium')
    if v is None:
        return None
    base = sum(x['base_oi'] or 0 for x in legs) or 1
    big = max(abs(ce), abs(pe))
    ratio = max(ce, pe)/max(min(ce, pe), 1) if min(ce, pe) > 0 else None
    w = (pe-ce)/(abs(ce)+abs(pe)) if ce or pe else 0.
    if big < .02*base:
        word = 'NO CLEAR BUILDUP'
    elif ce > 0 and w <= -HEAVY:
        word = 'CALL BUILDUP HEAVY'
    elif pe > 0 and w >= HEAVY:
        word = 'PUT BUILDUP HEAVY'
    elif ce > 0 and pe > 0:
        word = 'BOTH SIDES BUILT'
    elif ce <= 0 and pe <= 0:
        word = 'BOTH SIDES CUT'
    else:
        word = 'NO CLEAR BUILDUP'
    return dict(since=since, word=word, ce_added=ce, pe_added=pe, ratio=round(ratio, 1) if ratio else None, lean=round(v, 2),
                side='BULLISH' if v >= HEAVY else 'BEARISH' if v <= -HEAVY else 'NEUTRAL', who=_split(legs))


def _wall(w, rows, side, hour=None):
    if not w:
        return None
    r = next((x for x in rows if x['strike'] == w['strike']), None)
    l = (r or {}).get(side) or {}
    prev, chg = l.get('prev_oi'), w.get('oi_chg')
    rel = chg/prev if chg is not None and prev else None
    state = 'NO DATA' if chg is None else 'BEING CUT' if rel is not None and rel <= CUT else 'BEING BUILT' if rel is None or rel >= BUILT else 'STEADY'
    return dict(strike=w['strike'], oi=w['oi'], oi_chg=chg, oi_chg_pct=round(100*rel, 1) if rel is not None else None, state=state,
                hour_chg=(hour or {}).get((side.upper(), w['strike'])))


def _beyond(rows, side, strike, up, step, reach=12):
    """The biggest OI strike past a wall: the next level once the wall gives way."""
    xs = [(r[side].get('oi') or 0, r['strike']) for r in rows
          if (r['strike'] > strike if up else r['strike'] < strike) and abs(r['strike']-strike) <= reach*step]
    return max(xs)[1] if xs and max(xs)[0] > 0 else None


def _plan(side, kind, entry, support, resistance, text, scale):
    lv = index_levels(side, entry, support, resistance, scale)
    return dict(option=side, kind=kind, trigger=text, entry=round(entry, 2), stop=round(lv['stop'], 2), target=round(lv['target'], 2), rr=round(lv['rr'], 1))


def guide(tab, walls, spot, now_rows=None, then_rows=None, since=None, expiry_day=False, live=True, scale=1.):
    """Everything the smart-money panel shows for one underlying, from the chain read now and a snapshot about an hour old."""
    rows, atm, step = tab.get('rows') or [], tab.get('atm'), tab.get('step')
    if not rows or not step or not spot:
        return dict(available=False, reason='No option chain to read.')
    day = window(_legs_from_table(rows, atm, step), 'yesterday\'s close')
    hl = _legs_from_snaps(now_rows, then_rows, atm, step) if then_rows else []
    hour = window(hl, since) if hl else None
    if day is None:
        return dict(available=False, reason='Dhan sent no OI change for the strikes near the money.')
    hour_at = {(x['side'], x['strike']): x['d_oi'] for x in hl}
    sup, res = _wall(walls.get('support'), rows, 'pe', hour_at), _wall(walls.get('resistance'), rows, 'ce', hour_at)
    ks, kr = (sup or {}).get('strike'), (res or {}).get('strike')
    if ks is not None and ks == kr:
        # The same strike is the biggest on both sides: it is a pin, not a floor and a ceiling.
        pin = ks
    else:
        pin = None
    # The side: since yesterday and the last hour must not point different ways.
    a, b = day['side'], hour['side'] if hour else None
    late = f'since {since}'                          # the real start: soon after the app starts it is less than an hour
    if a != 'NEUTRAL' and b in (None, 'NEUTRAL', a):
        side, agree = a, f'{late} agrees' if b == a else f'{late} adds no side' if b else 'the last hour is not known yet'
    elif a == 'NEUTRAL' and b in ('BULLISH', 'BEARISH'):
        side, agree = b, f'only {late}; the day as a whole is balanced'
    elif a == 'NEUTRAL':
        side, agree = 'SIDEWAYS', 'neither side leads'
    else:
        side, agree = 'MIXED', f'since yesterday {a.lower()}, {late} {b.lower()}'
    where = 'NO WALLS READ'
    if ks is not None and spot < ks*(1-PAD):
        where = 'BELOW SUPPORT'
    elif kr is not None and spot > kr*(1+PAD):
        where = 'ABOVE RESISTANCE'
    elif pin is not None and abs(spot/pin-1) <= NEAR:
        where = 'PINNED AT ONE STRIKE'
    elif ks is not None and abs(spot/ks-1) <= NEAR and (kr is None or abs(spot-ks) <= abs(spot-kr)):
        where = 'AT SUPPORT'
    elif kr is not None and abs(spot/kr-1) <= NEAR:
        where = 'AT RESISTANCE'
    elif ks is not None and kr is not None:
        where = 'BETWEEN THE WALLS'
    plans = []
    if side in ('BULLISH', 'BEARISH') and ks is not None and kr is not None and not pin:
        up = side == 'BULLISH'
        opt = 'CE' if up else 'PE'
        near_, far = (ks, kr) if up else (kr, ks)
        nxt = _beyond(rows, 'ce' if up else 'pe', far, up, step)
        word = 'support' if up else 'resistance'
        if (far-near_)*(1 if up else -1) > 0:
            plans.append(_plan(opt, 'pullback', near_, ks, kr,
                               f"Price comes back to {word} {near_:,.0f} and a 5-minute candle closes {'up' if up else 'down'} from it", scale))
            brk = far*(1+PAD if up else 1-PAD)
            plans.append(_plan(opt, 'break', brk, far if up else nxt, nxt if up else far,        # the broken wall is now behind
                               f"A 5-minute candle closes {'above resistance' if up else 'below support'} {far:,.0f} (past {brk:,.0f}) with volume", scale))
    heavy = day['word'] if day['word'] != 'NO CLEAR BUILDUP' else (hour or day)['word']
    if expiry_day:
        action = 'NO TRADE TODAY'
        why = 'It is expiry day: the app buys no options today. Use the levels to read the market only.'
    elif side == 'MIXED':
        action, why = 'WAIT', f'Since yesterday and {late} point different ways: wait until they agree.'
    elif side == 'SIDEWAYS' or pin:
        action = 'WAIT'
        why = 'Writers sit on both sides, which tends to mean a range; option buyers lose to time decay in a range.'
    elif not plans:
        action, why = 'WAIT', 'Support and resistance could not both be read, so no stop or target can be set.'
    else:
        action = f"LOOK FOR {plans[0]['option']} ONLY"
        why = 'Enter only on one of the triggers below; without a trigger there is no trade.'
        if (where, side) in (('AT RESISTANCE', 'BULLISH'), ('AT SUPPORT', 'BEARISH')):
            why = f"Price is at the opposite wall: wait for the break or for a pullback. {why}"
    text = [f"Since yesterday: calls {_lakh(day['ce_added'])}, puts {_lakh(day['pe_added'])} near the money."]
    if hour:
        text.append(f"Since {hour['since']}: calls {_lakh(hour['ce_added'])}, puts {_lakh(hour['pe_added'])}.")
    for w, name in ((sup, 'Support'), (res, 'Resistance')):
        if w and w['state'] == 'BEING CUT':
            text.append(f"{name} {w['strike']:,.0f} is weakening: its OI is being cut.")
    return dict(available=True, buildup=heavy, side=side, agree=agree, day=day, hour=hour, support=sup, resistance=res, pin=pin, where=where,
                action=action, why=why, plans=plans, text=text, notes=list(walls.get('notes') or []), spot=round(spot, 2), live=bool(live),
                expiry_day=bool(expiry_day), tested=TESTED)


def _lakh(x):
    a = abs(x)
    return ('+' if x > 0 else '-' if x < 0 else '')+(f'{a/1e7:.2f} crore' if a >= 1e7 else f'{a/1e5:.1f} lakh' if a >= 1e5 else f'{a:,.0f}')
