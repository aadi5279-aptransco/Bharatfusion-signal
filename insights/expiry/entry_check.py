"""Seven things to check before an option entry, for the call and the put side of every index (the user, 30 December 2026).

    1  Market direction        5-minute and 15-minute trend of the index
    2  Option chain            open interest added near the money today and in the last hour
    3  FII and PRO             their index futures and options since the last weekly expiry (NSE's report of the evening before)
    4  Price action            liquidity sweep, BOS, CHoCH and fair value gap
    5  Volume                  futures build-up, volume expansion and divergence
    6  Volatility              India VIX, the option's IV and its Greeks
    7  Risk plan               the option's own premium: entry, stop, target 1 and target 2

Each check says YES (it backs this side), NO (it speaks against it), WAIT (neither) or NO DATA, with the figures it read.
Nothing here is a new indicator: 1, 2, 4, 5 and 7 come from the expiry engine's own parts, 3 from the Dashboard's participant
table and 6 from Dhan's India VIX candles and the option chain. The thresholds were written down before the test in
entry_check_study.py; TESTED says what that test found.
"""
from __future__ import annotations

from insights.expiry import diverge as DIV, futures as FU, setup as SU

SHARE_THIRD = 'Institutions'               # for a share: its volume footprint stands where FII and PRO stand for an index
NAMES = ('Market direction', 'Option chain', 'FII and PRO', 'Price action', 'Volume and futures', 'Volatility', 'Risk plan')
YES, NO, WAIT, NONE = 'YES', 'NO', 'WAIT', 'NO DATA'
TREND = 25                               # a timeframe's trend score (-100 to 100) from here is a side
FLOW = 2                                 # FII and PRO: at least this many more actions on one side (participant_trend.score)
RICH, HOT = 70, 90                       # percentile of the past year from which options are dear, and too dear
DECAY, DECAY_MAX = 20., 35.              # one day of time decay, % of the premium
DELTA = (.35, .70)
FALLING = -5.                            # India VIX today, %: premiums are deflating
NEED = 6                                 # checks that must back the side, with none against
TESTED = dict(watch=True, text=(
    'Watch-only. Tested on past NIFTY weekly option setups after all costs, with six of the seven checks (futures build-up has no history): with no check '
    'against and at least three behind them, 335 trades made +2.6% of the premium each to Nov 2025, but 183 trades lost 2.0% each in the year after, so it '
    'did not hold up. One part did in both periods: when the volatility check said no (India VIX very high, or time decay over 35% a day), trades lost '
    '7.1% and 6.0%. Stay out then.'))


def _f(x):
    return isinstance(x, (int, float)) and x == x


def _row(name, state, text):
    return dict(name=name, state=state, text=text)


def direction(regimes, side):
    a, b = (regimes or {}).get('5m'), (regimes or {}).get('15m')
    if not a or not b:
        return _row(NAMES[0], NONE, '5-minute or 15-minute candles unavailable')
    word = lambda x: 'up' if x >= TREND else 'down' if x <= -TREND else 'sideways'
    text = f"5m {word(a['score'])} ({a['score']:+d}), 15m {word(b['score'])} ({b['score']:+d})"
    five, fifteen = side*a['score'], side*b['score']
    return _row(NAMES[0], YES if five >= TREND and fifteen >= TREND else NO if fifteen <= -TREND or five <= -TREND else WAIT, text)


def _lakh(x):
    return '—' if not _f(x) else f'{x/1e5:+.1f} lakh'


def chain(built, side):
    if not (built or {}).get('available'):
        return _row(NAMES[1], NONE, (built or {}).get('reason') or 'Option chain unavailable')
    d, h = built.get('day') or {}, built.get('hour') or {}
    text = f"near the money today: calls {_lakh(d.get('ce_added'))}, puts {_lakh(d.get('pe_added'))}"
    if h:
        text += f"; last hour: calls {_lakh(h.get('ce_added'))}, puts {_lakh(h.get('pe_added'))}"
    want, against = ('BULLISH', 'BEARISH') if side > 0 else ('BEARISH', 'BULLISH')
    now = built.get('side')
    return _row(NAMES[1], WAIT if now == want and built.get('buildup') == 'NO CLEAR BUILDUP' else YES if now == want else NO if now == against else WAIT, f"{built.get('buildup', '').capitalize() or 'No clear buildup'} · {text}")


def participants(flow, side):
    """flow: dict(score, fii, pro, since, date) from participant_flow(), or None."""
    if not flow or flow.get('score') is None:
        return _row(NAMES[2], NONE, (flow or {}).get('reason') or 'NSE participant report unavailable')
    s = side*flow['score']
    if flow.get('text'):
        return _row(SHARE_THIRD, YES if s >= FLOW else NO if s <= -FLOW else WAIT, flow['text'])
    text = f"FII: {flow['fii']}. PRO: {flow['pro']}. {flow['since']} (report of {flow['date']})"
    return _row(NAMES[2], YES if s >= FLOW else NO if s <= -FLOW else WAIT, text)


def price_action(smc5, smc15, side):
    if not smc5:
        return _row(NAMES[3], NONE, '5-minute structure unavailable')
    up = side > 0
    word = 'bullish' if up else 'bearish'
    fresh = lambda sm, s, bars: [e for e in (sm or {}).get('events', []) if e['bars_ago'] <= bars and (e['dir'] == 'up') == (s > 0)]
    breaks = [('15m', e) for e in fresh(smc15, side, 8)]+[('5m', e) for e in fresh(smc5, side, 12)]
    against = [e for e in fresh(smc5, -side, 6) if e['kind'] == 'CHoCH']
    swept = [w for w in smc5.get('sweeps', []) if w['side'] == word and w['state'] in ('CONFIRMED', 'DEVELOPING')]
    gaps = [z for z in smc5.get('fvgs', []) if z['side'] == word and z['bars_ago'] <= 30 and not z['state'].startswith(('Filled', 'Inverse'))]
    said = []
    if breaks:
        tf, e = breaks[0]
        said.append(f"{tf} {e['kind']} {e['dir']} at {e['level']:,.0f}")
    if swept:
        said.append(f"{'sell' if up else 'buy'}-side liquidity swept at {swept[-1]['level']:,.0f} ({swept[-1]['state'].lower()})")
    if gaps:
        said.append(f"open fair value gap {gaps[0]['low']:,.0f}–{gaps[0]['high']:,.0f}")
    if against:
        said.append(f"but a 5m CHoCH {against[0]['dir']} at {against[0]['level']:,.0f}, {against[0]['bars_ago']} candles ago")
    state = NO if against else YES if breaks and (swept or gaps) else WAIT
    if state == WAIT and not breaks and fresh(smc15, -side, 8):
        state = NO
        e = fresh(smc15, -side, 8)[0]
        said.append(f"15m {e['kind']} {e['dir']} at {e['level']:,.0f} is against it")
    return _row(NAMES[3], state, '; '.join(said) or 'no fresh break, sweep or gap this way')


def volume(fut, div_rows, side):
    b, text = FU.agreement(fut)
    known = bool((fut or {}).get('available'))
    if not known and not div_rows:
        return _row(NAMES[4], NONE, 'Futures volume and open interest unavailable')
    grew = [r for r in div_rows or [] if r['type'] == 'Relative volume expansion']
    pro, con = DIV.score(div_rows or [], side), DIV.score(div_rows or [], -side)
    said = [text]
    if grew:
        said.append(f"volume expanded {'with' if grew[0]['bias'] == side else 'against' if grew[0]['bias'] == -side else 'without direction in'} this side")
    against = [r for r in div_rows or [] if r['bias'] == -side and 'divergence' in str(r['type']).lower()]
    if against:
        said.append(f"{against[0]['indicator']} {against[0]['type'].lower()} against it")
    strong = side*b
    if strong >= .3 and not against:
        state = YES
    elif strong <= -.3 or (against and con > pro and strong <= 0):
        state = NO
    else:
        state = WAIT
    return _row(NAMES[4], state, '; '.join(said))


def volatility(vix, iv_rank, leg, days_left, side):
    """For a buyer of options: not too dear, not deflating, and time decay that a move can beat."""
    v, pct, l = vix or {}, (iv_rank or {}).get('percentile'), leg or {}
    prem, theta, delta, iv = l.get('mid') or l.get('ltp'), l.get('theta'), l.get('delta'), l.get('iv')
    rank = v.get('percentile') if v.get('percentile') is not None else pct
    if rank is None and not _f(theta):
        return _row(NAMES[5], NONE, 'India VIX and option Greeks unavailable')
    decay = 100*abs(theta)/prem if _f(theta) and _f(prem) and prem > 0 else None
    said = []
    if _f(v.get('value')):
        said.append(f"India VIX {v['value']:.1f}" + (f" ({v['change']:+.1f}% today)" if _f(v.get('change')) else '') +
                    (f", higher than on {v['percentile']:.0f}% of the past year's days" if _f(v.get('percentile')) else ''))
    if _f(iv):
        said.append(f'IV {iv:.1f}%')
    if _f(delta):
        said.append(f'delta {delta:+.2f}')
    if decay is not None:
        said.append(f'time decay {decay:.0f}% of the premium a day')
    bad = (_f(rank) and rank >= HOT) or (decay is not None and decay > DECAY_MAX)
    good = (not _f(rank) or rank < RICH) and (decay is None or decay <= DECAY) and (not _f(delta) or DELTA[0] <= abs(delta) <= DELTA[1]) and \
        not (_f(v.get('change')) and v['change'] <= FALLING)
    return _row(NAMES[5], NO if bad else YES if good else WAIT, ' · '.join(said))


def plan(P, ch, radar, side, spot, opt_spot, years, lot, exchange, kind='index'):
    """(levels on the option's premium, the trigger or None, the option row, reason when there are none). With no trigger the
    levels are what an entry at the present price would look like. The stop is the smallest one (stops.py)."""
    tab = (ch or {}).get('table') or {}
    if not tab.get('rows') or not (P or {}).get('available') or not spot:
        return None, None, None, 'Option prices or candles unavailable'
    opt = 'CE' if side > 0 else 'PE'
    row, _, note = SU.pick_strike(tab, spot, side, kind)
    if not row:
        return None, None, None, note or 'No strike near the money'
    a = float(P['frames']['A']['5m']['f'].atr.iloc[-1])
    trg = SU.trigger(P, radar or [], side)
    entry, stop = (trg[1], trg[2]) if trg else (P['price'], P['price']-side*1.5*a)
    if abs(entry-stop) < .8*a:
        stop = entry-side*.8*a
    tg = SU.targets(P, ch, side, entry, stop)
    lv = SU.premium_levels(row[opt.lower()], row['strike'], opt, tab.get('forward') or spot, opt_spot or spot, years, entry, stop, tg, lot or 1, exchange)
    if not lv:
        return None, trg, row, f'The {opt} premium could not be read'
    return dict(lv, option=opt, strike=row['strike'], underlying_entry=round(entry, 2), underlying_stop=round(stop, 2), note=note, wide=abs(entry-stop) > 4*a), trg, row, None


def risk(lv, trg, why, spread=None, spread_max=1.):
    if not lv:
        return _row(NAMES[6], NONE, why or 'No premium levels')
    rr = lv['rr_net'][1] if len(lv.get('rr_net') or []) > 1 else 0
    text = (f"{lv['strike']:g} {lv['option']} at ₹{lv['entry']:,.2f}: stop ₹{lv['stop']:,.2f}, target 1 ₹{lv['targets'][0]:,.2f}, target 2 ₹{lv['targets'][1]:,.2f}" +
            (f", target 3 ₹{lv['targets'][2]:,.2f}" if len(lv['targets']) > 2 else '')+
            "; "
            f"target 2 pays {rr} times the risk after costs")
    if _f(spread) and spread > spread_max:
        return _row(NAMES[6], NO, f'The gap between buyers and sellers is {spread:.1f}% of the price ({spread_max:g}% is the most): it costs too much to get in and out. {text}')
    if rr < 1.5:
        return _row(NAMES[6], NO, f'The reward is too small for the risk: {text} (1.5 is the least)')
    if lv.get('wide'):
        away = abs(lv['underlying_entry']-lv['underlying_stop'])
        return _row(NAMES[6], WAIT, f'{text}. But price has already run {away:,.0f} index points from where this setup fails: wait for a pullback, a small stop is easily hit here')
    if not trg:
        return _row(NAMES[6], WAIT, text+'. No entry trigger yet: these are the levels of an entry at the present price')
    return _row(NAMES[6], YES, f'{trg[0]}: {text}')


def verdict(rows, expiry_day=False, live=True):
    n = sum(r['state'] == YES for r in rows)
    against = [r['name'] for r in rows if r['state'] == NO]
    if expiry_day:
        word = 'NO ENTRY: EXPIRY DAY'
    elif against:
        word = 'NO ENTRY'
    elif n >= NEED:
        word = 'CHECKS MET'
    elif n >= NEED-1:
        word = 'ALMOST'
    else:
        word = 'WAIT'
    if word == 'CHECKS MET' and not live:
        word = 'MARKET CLOSED'
    return dict(word=word, yes=n, against=against)


def warnings(trap, side, extra=()):
    """False breakouts, sweeps and trapped traders that speak against buying this side now."""
    t = trap or {}
    out = list(t.get('buyers' if side > 0 else 'sellers') or [])+list(t.get('false_breakout_risk') or [])+[x['text'] for x in extra if x.get('side') in (side, 0) and x.get('text')]
    return list(dict.fromkeys(out))[:4]


def check(P, ch, fut, div_rows, radar, built, flow, vix, ctx, trap=None):
    """Both sides of one underlying. ctx: spot, opt_spot, years, lot, exchange, live, expiry_day, kind, expiry_traps."""
    out = {}
    for side, opt in ((1, 'CE'), (-1, 'PE')):
        lv, trg, row, why = plan(P, ch, radar, side, ctx.get('spot'), ctx.get('opt_spot'), ctx['years'], ctx.get('lot'), ctx.get('exchange'), ctx.get('kind', 'index'))
        leg = (row or {}).get(opt.lower()) or {}
        rows = [direction((P or {}).get('regimes'), side), chain(built, side), participants(flow, side), price_action((P or {}).get('smc5'), (P or {}).get('smc15'), side),
                volume(fut, div_rows, side), volatility(vix, (ch or {}).get('iv_rank'), leg, ctx['years']*365, side),
                risk(lv, trg, why, leg.get('spread_pct'), SU.MAX_SPREAD.get(ctx.get('kind', 'index'), 2.))]
        out[opt] = dict(checks=rows, levels=lv, warnings=warnings(trap, side, ctx.get('expiry_traps') or ()), trigger=trg[0] if trg else None, **verdict(rows, ctx.get('expiry_day'), ctx.get('live', True)))
    a, b = out['CE'], out['PE']
    key = lambda x: (x['yes']-len(x['against']), x['yes'])
    return dict(available=True, sides=out, better='CE' if key(a) > key(b) else 'PE' if key(b) > key(a) else None)


# --------------------------------------------------------------------------------------------- the two new inputs
def participant_flow(data):
    """From the Dashboard's FII/PRO table (participant_trend.table): the running total since the last weekly expiry. On the first
    day after one there is no total yet, and that day's option changes are mostly contracts that expired: the futures alone
    are read, and both must agree."""
    if not data or not data.get('rows'):
        return dict(score=None, reason=(data or {}).get('status') or 'NSE participant report unavailable')
    current = next((x for x in data.get('expiries') or [] if not x.get('complete')), None)
    if current and current.get('changes'):
        return flow_of({c['code']: c for c in current['changes']}, f"Since the expiry of {current['after']}", current.get('last'))
    name = dict(Future='future', CE='call', PE='put')
    day = {r['code']: {name[c['instrument']]: c['change'] for c in r['cells'] if c['instrument'] in name} for r in data['rows']}
    return flow_of(day, 'Futures only, the weekly options have just expired', data.get('date'), futures_only=True)


def flow_of(got, since, day, futures_only=False):
    from insights.participant_trend import score
    if not got.get('FII') or not got.get('PRO'):
        return dict(score=None, reason='The report has no FII or PRO rows')
    if futures_only:
        got = {k: dict(future=v.get('future'), call=None, put=None) for k, v in got.items()}
    return dict(score=score(got), fii=_said(got['FII']), pro=_said(got['PRO']), since=since, date=day)


def _said(c):
    words = dict(future='futures', call='calls', put='puts')
    return ', '.join(f"{'bought' if c[k] > 0 else 'sold'} {abs(c[k])/1000:,.0f}k {words[k]}" for k in words if c.get(k)) or 'no change'


def vix_view(closes, now_value=None):
    """closes: daily closes, oldest first, without today; now_value: today's value when known."""
    closes = [c for c in closes if _f(c) and c > 0]
    if len(closes) < 60:
        return None
    value = now_value if _f(now_value) and now_value > 0 else closes[-1]
    before = closes[-1] if _f(now_value) and now_value > 0 else closes[-2]
    year = closes[-250:]
    return dict(value=round(value, 2), change=round(100*(value/before-1), 2), percentile=round(100*sum(c < value for c in year)/len(year)))
