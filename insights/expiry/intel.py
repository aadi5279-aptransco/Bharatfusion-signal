"""Institutional Expiry Intelligence: the six engines, the core chain, the contract and the hard gates of the user's guide (1 January 2027), for one underlying.

  Institutional positioning 20 · SMC and market structure 20 · price action and volume 20 · expiry mathematics and Greeks 15 · market regime and breadth 10 ·
  trap-free confirmation 15. A call (CE) and a put (PE) score are worked out separately. 80 and more is a strong candidate, 70 to 79 a candidate with half the
  size, 60 to 69 watch only, below 60 no trade. An input that is missing is named and left out of its engine; it never counts for or against a side.

The centre is the core chain: positioning -> liquidity sweep -> CHoCH or BOS after it -> volume behind the move -> the option's price answers -> enough reward
for the risk. A gate (stale data, a bad quote, the option's price not following, no room, too late, no clear regime, an event, a loss limit, expiry day) forces
NO TRADE whatever the score says, and on an index the plan of the four tools (agree.py) has the last word (settle). Why: intel_study.py and RESULT below.

Pure arithmetic on what the engine has read (engine.py): no requests here. Open interest shows contracts, not who holds them; gamma exposure is an estimate.
"""
from __future__ import annotations

import math
from datetime import datetime

from insights.expiry import chain as CH, futures as FU, setup as SU, timing as TM, traps as TR
from insights.expiry.reasons import count

WEIGHTS = dict(positioning=20, smc=20, price=20, greeks=15, regime=10, trap=15)
NAMES = dict(positioning='Institutional positioning', smc='SMC and market structure', price='Price action and volume', greeks='Expiry mathematics and Greeks',
             regime='Market regime and breadth', trap='Trap-free confirmation')
CORE = ('Positioning', 'Liquidity sweep', 'CHoCH or BOS after it', 'Volume behind it', "Option's price follows", 'Reward for the risk')
STRONG, CANDIDATE, WATCH = 80, 70, 60
QUALITY = dict(liquidity=25, spread=20, delta=20, gamma=15, iv_theta=10, momentum=10)
YES, NO, NONE = 'YES', 'NO', 'NO DATA'
VOLUME, SOME_VOLUME = 1.5, 1.2              # times the average of the 20 candles before
RESPONSE, WEAK = .6, .35                    # part of the move that delta and gamma promise
MOVED = .0005                               # the underlying moved enough to judge the option's answer
DISAGREE = .0015                            # from here a missing answer is a gate
NEED_RR = 1.5                               # target 2 against the risk, after costs
DEPTH = 5                                   # lots on the bid and on the ask
SCHEDULE = ((480, 540, 'Preparation', 'Global cues, events and the calendar are checked.'),
            (540, 555, 'Before the open', 'Contracts and the last session are loaded.'),
            (555, 570, 'Opening', 'The first 15 minutes are only watched.'),
            (570, 585, 'Opening range', 'The opening range and the first positions are built.'),
            (585, 630, 'First confirmed setups', 'The first complete setups are judged.'),
            (630, 720, 'Continuation or reversal', 'Positions are followed; new ones only with a complete setup.'),
            (720, 810, 'Range and decay', 'Often a range: a bought option mostly loses time value.'),
            (810, 870, 'Possible expansion', 'New positions and a range break are watched for.'),
            (870, 900, 'Late session', 'Only a strong candidate (80 and more) counts.'),
            (900, 930, 'No new entries', 'After 15:00 no new trade is started.'))


def _f(x):
    return isinstance(x, (int, float)) and x == x and abs(x) != math.inf


def band(score):
    return 'Strong candidate' if score >= STRONG else 'Candidate, half size' if score >= CANDIDATE else 'Watch only' if score >= WATCH else 'No trade'


def phase(minute):
    got = next((x for x in SCHEDULE if x[0] <= minute < x[1]), None)
    return dict(name=got[2], text=got[3], start=got[0], end=got[1]) if got else dict(name='Market closed', text='The levels are for review.', start=None, end=None)


def expiry_type(expiry, expiries):
    """Monthly when no later expiry of that month is listed (read from the contract list, never from a weekday)."""
    if not expiry:
        return None
    later = [e for e in expiries or [] if e[:7] == expiry[:7] and e > expiry]
    return 'weekly' if later else 'monthly'


class Part:
    """The points of one engine for one side, with the reasons for and against and what was missing."""
    def __init__(self, key):
        self.key, self.top = key, WEIGHTS[key]
        self.got, self.have = 0., 0.
        self.pro, self.con, self.miss = [], [], []
        self.cap = None

    def add(self, points, of, text=None, against=None):
        self.have += of
        self.got += max(0., min(of, points))
        if text and points > .5*of:
            self.pro.append(text)
        elif against and points < .25*of:                      # neutral is not against: only what is named as such
            self.con.append(against)

    def missing(self, text):
        self.miss.append(text)

    def points(self):
        if self.have < .4*self.top:
            return 0.
        p = self.top*self.got/self.have
        return min(p, self.cap) if self.cap is not None else p

    def out(self):
        return dict(points=round(self.points(), 1), pro=self.pro, con=self.con, missing=self.miss)


# ---------------------------------------------------------------------------------------------------------------- readings used by several engines
def _sweep(P, s, bars=24):
    """The newest sweep for side s that still stands (two hours at most)."""
    got = [w for w in (P.get('smc5') or {}).get('sweeps', []) if (w['side'] == 'bullish') == (s > 0) and w['state'] != 'INVALIDATED' and w['bars_ago'] <= bars]
    return min(got, key=lambda w: w['bars_ago']) if got else None


def _events(sm, s, bars):
    return [e for e in (sm or {}).get('events', []) if e['bars_ago'] <= bars and (e['dir'] == 'up') == (s > 0)]


def push(vol, s, bars=6):
    """The strongest candle with volume in the side's direction of the last half hour: (times the average of the 20 before, time), or None without volume."""
    if vol is None or len(vol) < 26 or 'volume' not in vol:
        return None
    o, c, v = (vol[k].to_numpy(float) for k in ('open', 'close', 'volume'))
    n, best = len(c), (0., None)
    if not v[-20:].sum() > 0:
        return None
    for i in range(n-bars, n):
        base = v[i-20:i].mean()
        if base > 0 and (c[i]-o[i])*s > 0 and v[i]/base > best[0]:
            best = (float(v[i]/base), vol.index[i].strftime('%H:%M'))
    return best


def response(past, strike, s, spot, leg, now_ts):
    """How the option answered the underlying's move of about the last half hour: dict(ratio, moved, actual, promised, minutes) or None when it cannot be judged."""
    d, now = leg.get('delta'), leg.get('ltp') or leg.get('mid')
    if not _f(d) or not now or not spot:
        return None
    got = [x for x in past or [] if 900 <= now_ts-x['ts'] <= 3000 and x.get('spot')]
    if not got:
        return None
    x = min(got, key=lambda y: abs(now_ts-y['ts']-1800))
    row = next((r for r in x['rows'] or [] if r[0] == strike), None)
    then = row[3 if s > 0 else 4] if row else None
    if not then:
        return None
    ds, hours = spot-x['spot'], (now_ts-x['ts'])/3600
    promised = d*ds+.5*(leg.get('gamma') or 0.)*ds*ds
    moved = s*ds/x['spot']
    return dict(ratio=(now-then)/promised if abs(promised) > .002*then else None, moved=moved, actual=100*(now/then-1), promised=100*promised/then, minutes=round(hours*60))


def oi_trap(past, rows, atm, step):
    """Open interest that was built today and mostly cut again within 90 minutes: [(side it speaks against, text)]. Call writers leaving speaks against a put,
    put writers leaving against a call."""
    if not past or len(past) < 3 or atm is None or not step:
        return []
    out, last = [], past[-1]['ts']
    for r in rows:
        if abs(r['strike']-atm) > 3*step+1e-9:
            continue
        for key, col, against in (('ce', 1, -1), ('pe', 2, 1)):
            path = [(x['ts'], next((y[col] for y in x['rows'] or [] if y[0] == r['strike']), None)) for x in past]
            path = [(t, v) for t, v in path if v]
            now = r[key].get('oi')
            if len(path) < 3 or not now:
                continue
            base, (t, peak) = path[0][1], max(path, key=lambda y: y[1])
            if peak-base >= .15*base and peak-now >= .5*(peak-base) and last-t <= 5400:
                out.append((peak-base, against, f"{'Call' if key == 'ce' else 'Put'} open interest at {r['strike']:g} rose by {count(peak-base)[1:]} today and "
                                                f"{100*(peak-now)/(peak-base):.0f}% of that was cut again: the position behind it is leaving"))
    best = {}
    for size, against, text in sorted(out, reverse=True):
        best.setdefault(against, text)
    return list(best.items())


def session_move(spot, iv, minutes):
    """One standard deviation of the underlying in the minutes that are left today, from the option's own volatility."""
    return spot*iv/100*math.sqrt(max(0., minutes)/(252*375)) if spot and iv else None


def key_levels(P, raw, now, prior=None):
    """The levels of the guide, nearest first: yesterday, last week, today's open and opening range, the day of the last expiry (`prior`, from the kept readings), VWAP."""
    lv, out, price = P.get('levels') or {}, [], P.get('price')
    add = lambda name, v: out.append(dict(name=name, level=round(float(v), 2), distance_pct=round(100*(float(v)/price-1), 2))) if _f(v) and price else None
    for name, k in (("Yesterday's high", 'PDH'), ("Yesterday's low", 'PDL'), ("Yesterday's close", 'PDC'), ("Last week's high", 'PWH'), ("Last week's low", 'PWL'), ('Opening range high', 'ORH'), ('Opening range low', 'ORL')):
        add(name, lv.get(k))
    w, d, f = raw.get('weekly'), raw.get('daily'), raw.get('5m')
    if w is not None and len(w):
        add("Last week's close", w.close.iloc[-1])
    if f is not None and len(f):
        today = f[f.index.date == now.date()]
        if len(today):
            add("Today's open", today.open.iloc[0])
    if d is not None and len(d) and prior:
        day = d[[str(x)[:10] == prior for x in d.index]]
        if len(day):
            add(f'High of the last expiry day, {prior}', day.high.iloc[-1])
            add(f'Low of the last expiry day, {prior}', day.low.iloc[-1])
    add('VWAP', (P.get('vwap') or {}).get('vwap'))
    return sorted(out, key=lambda x: abs(x['distance_pct']))


# ---------------------------------------------------------------------------------------------------------------- market regime
def regime(P, fut, ch, radar, breadth, vix, vol):
    """One of the guide's five regimes with its direction (+1, -1, 0) and what speaks for it, or Unclear."""
    r5, r15 = (P.get('regimes') or {}).get('5m') or {}, (P.get('regimes') or {}).get('15m') or {}
    sm5, sm15 = P.get('smc5') or {}, P.get('smc15') or {}
    fb, ftext = FU.agreement(fut)
    vw, adx = P.get('vwap') or {}, r5.get('adx')
    up = (breadth or {}).get('up_pct')
    facts = [f"5m {r5.get('label', 'not read').lower()}, 15m {r15.get('label', 'not read').lower()}"]
    if _f(adx):
        facts.append(f"ADX {adx:.0f}, RSI {r5.get('rsi14') or 0:.0f}")
    if _f(up):
        facts.append(breadth['text'])
    if (vix or {}).get('text'):
        facts.append(vix['text'])
    turned = [x for x in radar if x['name'] in ('Liquidity sweep then CHoCH', 'Failed breakout, then reversal') and x['state'] == 'CONFIRMED' and x['side'] in ('bullish', 'bearish')]
    votes = {}
    for s in (1, -1):
        v = [(sm15.get('trend') == s and sm5.get('internal') != -s, f"{'higher highs and lows' if s > 0 else 'lower highs and lows'} on 15 minutes"),
             (vw.get('vwap') is not None and vw.get('above') == (s > 0), f"price {'above' if s > 0 else 'below'} VWAP"),
             (_f(up) and (up >= 55 if s > 0 else up <= 45), f"breadth {up:.0f}% of its shares up" if _f(up) else ''),
             (s*fb >= .3, ftext.lower()),
             (s*(P.get('htf') or 0) >= 25, f"15m and 60m bias {P.get('htf_word', '').lower()}")]
        votes[s] = [t for ok, t in v if ok]
    lead = 1 if len(votes[1]) >= len(votes[-1]) else -1
    wide = next(((1 if r['label'].endswith('up') else -1) for r in (r5, r15) if str(r.get('label', '')).startswith('Momentum expansion')), 0)
    big = push(vol, wide) if wide else None
    iv = (ch or {}).get('iv_change')
    pin = (ch or {}).get('pinning')
    flat = r5.get('label') in ('Sideways consolidation', 'Volatility contraction') and r15.get('label') in ('Sideways consolidation', 'Volatility contraction')
    if turned:
        s = 1 if turned[0]['side'] == 'bullish' else -1
        return dict(name='Reversal', side=s, why=[turned[0]['name']]+turned[0]['evidence'][:2], facts=facts)
    if wide and (big is None or big[0] >= VOLUME):
        return dict(name='Volatility expansion', side=wide, why=['a wide candle out of the range'] + ([f'volume {big[0]:.1f} times usual at {big[1]}'] if big else []) +
                    ([f'IV {iv:+.0f}% since the first reading'] if _f(iv) else []), facts=facts)
    if len(votes[lead]) >= 3 and len(votes[-lead]) <= 1:
        return dict(name='Trending up' if lead > 0 else 'Trending down', side=lead, why=votes[lead], facts=facts)
    if pin or flat and (adx or 0) < 20:
        return dict(name='Range or pinning', side=0, why=[pin['text']] if pin else ['both timeframes move sideways with a weak ADX'], facts=facts)
    return dict(name='Unclear', side=0, why=[f"{len(votes[1])} of 5 signs point up, {len(votes[-1])} down"], facts=facts)


# ---------------------------------------------------------------------------------------------------------------- the contract
def book(leg, kind, lot):
    """The smaller side of the best bid and ask in units, or None. MCX gives quantities in lots, NSE and BSE in units."""
    if not _f(leg.get('bid_qty')) or not _f(leg.get('ask_qty')):
        return None
    return min(leg['bid_qty'], leg['ask_qty'])*((lot or 1) if kind == 'commodity' else 1)


def contracts(tab, s, kind, lot, past=None, now_ts=None, reach=2):
    """The strikes from two in the money to two out of it, the best first, each with its quality from 0 to 100 (the guide's weights) and why it is refused."""
    opt, atm, step = 'ce' if s > 0 else 'pe', tab.get('atm'), tab.get('step')
    rows = [r for r in tab.get('rows') or [] if step and abs(r['strike']-atm) <= reach*step+1e-9]
    near = [r[opt] for r in CH.near(tab.get('rows') or [], atm, step, 5)]
    mid = lambda xs: sorted(xs)[len(xs)//2] if xs else None
    oi_, vol_ = mid([x['oi'] for x in near if x.get('oi')]), mid([x['vol'] for x in near if x.get('vol')])
    top_gamma = max([r[opt]['gamma'] for r in rows if r[opt].get('gamma')] or [0]) or None
    limit = SU.MAX_SPREAD.get(kind, 2.)
    old = min((x for x in past or [] if now_ts and 900 <= now_ts-x['ts'] <= 3000), key=lambda x: abs(now_ts-x['ts']-1800), default=None)
    out = []
    for r in rows:
        l, got, bad = r[opt], {}, []
        q = lambda x: max(0., min(1., x))
        if not l.get('mid'):
            bad.append('no price')
        if not l.get('vol'):
            bad.append('no volume today')
        if oi_ and (l.get('oi') or 0) < .2*oi_:
            bad.append('thin open interest')
        depth = book(l, kind, lot)
        parts = [q((l.get('oi') or 0)/oi_) if oi_ else None, q((l.get('vol') or 0)/vol_) if vol_ else None, q(depth/(DEPTH*lot)) if depth is not None and lot else None]
        parts = [p for p in parts if p is not None]
        got['liquidity'] = sum(parts)/len(parts) if parts else None
        if depth is not None and lot and depth < lot:
            bad.append('less than one lot on the bid or the ask')
        if l.get('spread_pct') is not None:
            got['spread'] = q(1-l['spread_pct']/limit)
            if l['spread_pct'] > limit:
                bad.append(f"spread {l['spread_pct']}% of the price")
        d = abs(l['delta']) if _f(l.get('delta')) else None
        if d is not None:
            got['delta'] = 1. if .45 <= d <= .65 else q((d-.25)/.2) if d < .45 else q((.9-d)/.25)
        if top_gamma and l.get('gamma'):
            got['gamma'] = l['gamma']/top_gamma
        decay = -100*l['theta']/l['mid'] if _f(l.get('theta')) and l.get('mid') else None
        if decay is not None:
            got['iv_theta'] = q((50-decay)/30)
        then = next((y[3 if s > 0 else 4] for y in (old or {}).get('rows') or [] if y[0] == r['strike']), None)
        if then and l.get('ltp'):
            got['momentum'] = q(.5+(l['ltp']/then-1)/.2)
        elif _f(l.get('chg_pct')):
            got['momentum'] = q(.5+l['chg_pct']/100)
        have = {k: v for k, v in got.items() if v is not None}
        w = sum(QUALITY[k] for k in have)
        steps = round((r['strike']-atm)/step)*s
        out.append(dict(strike=r['strike'], option=opt.upper(), where='at the money' if not steps else f"{abs(steps)} {'out of' if steps > 0 else 'in'} the money",
                        quality=round(100*sum(QUALITY[k]*v for k, v in have.items())/w) if w else 0, parts={k: round(100*v) for k, v in have.items()}, refused=bad, premium=l.get('mid'),
                        spread_pct=l.get('spread_pct'), delta=l.get('delta'), theta_pct=round(decay, 1) if decay is not None else None, iv=l.get('iv'), depth=depth))
    return sorted(out, key=lambda x: (bool(x['refused']), -x['quality']))


def slippage(leg, lot, kind='index', lots=1):
    """Estimated rupees lost between the shown and the real price, buying and selling again: the spread, and more when the book is thinner than the order."""
    spread, need = leg.get('spread'), (lot or 1)*lots
    if spread is None or not leg.get('mid'):
        return None
    deep = book(leg, kind, lot)
    extra = 1. if deep is None or deep >= need else min(4., need/max(deep, 1))
    per = max(spread, .05)*extra
    return dict(per_unit=round(per, 2), rupees=round(per*need), pct=round(100*per/leg['mid'], 2))


# ---------------------------------------------------------------------------------------------------------------- the engines
def positioning(s, P, ch, fut, built, ctx):
    p = Part('positioning')
    fb, ftext = FU.agreement(fut)
    if (fut or {}).get('available'):
        p.add(7*s*fb, 7, 'futures: '+ftext.lower(), 'futures: '+ftext.lower() if s*fb <= -.3 else None)
    else:
        p.missing('futures open interest')
    rows = (ch.get('table') or {}).get('rows')
    cb = ((ch or {}).get('bias') or {}).get('score')
    if rows and _f(cb) and ((ch.get('bias') or {}).get('buckets')):
        top = list(ch['bias']['buckets'].items())[0]
        text = f'option chain: most of the change is {top[0].lower()} ({count(top[1])})'
        p.add(6*s*cb/.4, 6, text, text if s*cb <= -.1 else None)
    else:
        p.missing('change in open interest across the chain')
    hour = (built or {}).get('hour')
    if hour:
        want = 'BULLISH' if s > 0 else 'BEARISH'
        text = f"last hour: calls {count(hour['ce_added'])}, puts {count(hour['pe_added'])} near the money"
        p.add(4 if hour['side'] == want else 2 if hour['side'] == 'NEUTRAL' else 0, 4, text, text)
    else:
        p.missing('open interest of an hour ago')
    mg, pc = (ch or {}).get('migration') or {}, (ch or {}).get('pcr') or {}
    shift = (mg.get('support_shift') or 0) or (mg.get('resistance_shift') or 0)
    if shift:
        text = str(mg['text']).replace('->', 'to')
        p.add(3 if s*shift > 0 else 0, 3, text, text)
    elif pc.get('oi') and (mg.get('pcr_from') or pc.get('previous')):
        was = mg.get('pcr_from') or pc['previous']
        p.add(1.5+(1.5 if s*(pc['oi']-was) > .02 else -1.5 if s*(pc['oi']-was) < -.02 else 0), 3, f"put-call ratio {was} to {pc['oi']}", f"put-call ratio {was} to {pc['oi']}")
    else:
        p.missing('walls and put-call ratio earlier today')
    return p


def structure(s, P, ctx):
    p, word = Part('smc'), 'bullish' if s > 0 else 'bearish'
    w = _sweep(P, s)
    p.add({'CONFIRMED': 7, 'DEVELOPING': 4, 'EARLY WARNING': 1.5}.get(w['state'], 0) if w else 0, 7,
          f"liquidity {'below' if s > 0 else 'above'} {w['level']:,.2f} was swept and reclaimed, {w['bars_ago']} candles ago ({w['state'].lower()})" if w else None,
          None if w else f"no liquidity sweep {'below' if s > 0 else 'above'} in the last two hours")
    a, b = _events(P.get('smc15'), s, 8), _events(P.get('smc5'), s, 12)
    first = (a or b or [None])[0]
    p.add((4 if a else 0)+(3 if b else 0), 7, f"{'15m' if a else '5m'} {first['kind']} {first['dir']} at {first['level']:,.2f}" if first else None, None if first else 'no fresh CHoCH or BOS this way')
    z = next((z for z in (P.get('smc5') or {}).get('fvgs', []) if z['side'] == word and z['state'].startswith('Rejected') and z['bars_ago'] <= 30), None) or \
        next((z for z in (P.get('smc5') or {}).get('blocks', []) if z['side'] == word and z['state'] == 'Retest holding'), None)
    p.add(3 if z else 0, 3, f"{z['type']} {z['low']:,.2f} to {z['high']:,.2f} held" if z else None)
    zone = ((P.get('smc15') or {}).get('range') or {}).get('zone')
    if zone:
        text = f'price in the {zone.lower()} part of the 15m range'
        p.add(3 if zone == ('Discount' if s > 0 else 'Premium') else 1.5 if zone == 'Equilibrium' else 0, 3, text, text)
    else:
        p.missing('15-minute range')
    opp = [e for e in _events(P.get('smc5'), -s, 6) if e['kind'] == 'CHoCH']
    if opp:
        p.cap = 6.
        p.con.append(f"a fresh 5m CHoCH {opp[0]['dir']} at {opp[0]['level']:,.2f} is against it")
    return p


def action(s, P, vol):
    p = Part('price')
    h, x = P.get('htf'), P.get('exec')
    if h is not None:
        p.add(6*s*h/60, 6, f"15m and 60m {P['htf_word'].lower()} ({h:+d})", f"15m and 60m {P['htf_word'].lower()} ({h:+d})" if s*h <= -25 else None)
    else:
        p.missing('15- and 60-minute candles')
    if x is not None:
        p.add(4*s*x/50, 4, f"3m and 5m {P['exec_word'].lower()} ({x:+d})", f"3m and 5m {P['exec_word'].lower()} ({x:+d})" if s*x <= -25 else None)
    vw = P.get('vwap') or {}
    if vw.get('vwap') is not None:
        text = f"price {'above' if vw.get('above') else 'below'} VWAP {vw['vwap']:,.2f}"
        p.add(3 if vw.get('above') == (s > 0) else 0, 3, text, text)
    else:
        p.missing('VWAP')
    F = P['frames']['A']['5m']['f'].iloc[-1]
    e = [float(F[k]) for k in ('ema9', 'ema21', 'ema50')]
    if all(map(_f, e)):
        on = (e[0]-e[1])*s > 0, (e[1]-e[2])*s > 0
        p.add(sum(on), 2, f"EMA 9, 21 and 50 in order {'up' if s > 0 else 'down'}" if all(on) else None)
    v = push(vol, s)
    if v is None:
        p.missing('volume')
    else:
        p.add(5 if v[0] >= VOLUME else 2.5 if v[0] >= SOME_VOLUME else 0, 5, f"volume {v[0]:.1f} times usual on a {'rising' if s > 0 else 'falling'} candle at {v[1]}" if v[1] else None,
              'no volume behind a move this way in the last half hour')
    return p


def mathematics(s, ch, leg, ctx, need):
    p = Part('greeks')
    r = ctx.get('response', {}).get(s)
    if r is None or r['ratio'] is None:
        p.missing("the option's answer to the last half hour")
    elif r['moved'] < MOVED:
        p.add(3, 6)
    else:
        p.add(6*min(1., max(0., r['ratio'])/RESPONSE), 6, f"the option moved {r['actual']:+.1f}% in {r['minutes']} minutes, {r['promised']:+.1f}% was due",
              f"the option moved only {r['actual']:+.1f}% in {r['minutes']} minutes although {r['promised']:+.1f}% was due")
    pct = ((ch or {}).get('iv_rank') or {}).get('percentile')
    if pct is None:
        p.missing('a year of IV to compare with')
    else:
        p.add(3 if pct < 70 else 1.5 if pct <= 90 else 0, 3, f'IV is higher than on {pct:.0f}% of the days of its year', f'IV is higher than on {pct:.0f}% of the days of its year')
    decay = -100*leg['theta']/leg['mid'] if _f(leg.get('theta')) and leg.get('mid') else None
    if decay is None:
        p.missing('time decay')
    else:
        p.add(3 if decay <= 20 else 1.5 if decay <= 35 else 0, 3, f'time decay {decay:.0f}% of the price a day', f'time decay {decay:.0f}% of the price a day')
    left = ctx.get('left_move')
    if left and need:
        p.add(3*min(1., left/need), 3, f'target 1 needs {need:,.1f} points, about {left:,.1f} are usual in the time left', f'target 1 needs {need:,.1f} points, only about {left:,.1f} are usual in the time left')
    else:
        p.missing('the move needed to target 1')
    return p


def regime_points(s, R, breadth, vix):
    p = Part('regime')
    text = f"{R['name'].lower()}: {R['why'][0]}" if R['why'] else R['name'].lower()
    p.add(6 if R['side'] == s else 1 if R['name'] == 'Unclear' else 0, 6, text, text if R['name'] != 'Unclear' else f'no clear market regime: {text[9:]}')
    up = (breadth or {}).get('up_pct')
    if _f(up):
        good = up if s > 0 else 100-up
        p.add(3 if good >= 60 else 1.5 if good >= 50 else 0, 3, breadth['text'], breadth['text'])
    else:
        p.missing('breadth of the index members')
    chg = (vix or {}).get('change')
    if _f(chg):
        p.add(1 if s*chg <= 3 else 0, 1, None, f'India VIX {chg:+.1f}% today')
    else:
        p.missing('India VIX')
    return p


def traps(s, P, ch, trap, xtraps, leg, ctx, need):
    """Starts at 15 and loses points for each trap that speaks against the side. Every one says what was seen, what is open and what ends it."""
    p = Part('trap')
    p.have = p.got = 15.
    found, opt = [], 'CE' if s > 0 else 'PE'

    def hit(points, name, seen, open_, ends):
        p.got = max(0., p.got-points)
        p.con.append(f'{name}: {seen}')
        found.append(dict(name=name, side=opt, seen=seen, open=open_, ends=ends))
    for b in P.get('breakouts') or []:
        if b['verdict'] == -1 and (b['direction'] == 'up') == (s > 0) and b['bars_ago'] <= 24:
            hit(6, 'Bull trap' if s > 0 else 'Bear trap', f"the break {'above' if s > 0 else 'below'} {b['name']} {b['level']:,.2f} failed and price is back inside",
                'whether the other side now pushes on', f"a close {'above' if s > 0 else 'below'} {b['level']:,.2f} with volume")
            break
    done = {'Fake break of a key level'} if found else set()
    for t in TR.against(xtraps or [], s):
        if t['rule'] not in done:
            done.add(t['rule'])
            hit({'Weaker volume at a new extreme': 3}.get(t['rule'], 4 if t['side'] else 5), t['rule'], t['text'][0].lower()+t['text'][1:], 'whether it goes on', 'a close beyond the level with volume'
                if t['side'] else 'a clean move out of the range')
    r = ctx.get('response', {}).get(s)
    if r and r['ratio'] is not None and r['moved'] >= MOVED and r['ratio'] < RESPONSE:
        hit(4, 'Premium divergence', f"the underlying moved {100*r['moved']:+.2f}% this way, the option only {r['actual']:+.1f}% ({r['promised']:+.1f}% was due)",
            'whether falling IV, time decay or the spread explains it', "the option's price catching up with the move")
    for against, text in ctx.get('oi_traps') or []:
        if against == s:
            hit(4, 'Open-interest trap', text[0].lower()+text[1:], 'whether price and futures follow', 'new open interest on that strike')
    left = ctx.get('left_move')
    if left and need and need > 1.5*left:
        hit(5, 'Late entry', f'target 1 needs {need:,.1f} points and only about {left:,.1f} are usual in the time left', 'a strong move can still come', 'a nearer target or a new setup')
    slip = ctx.get('slip', {}).get(s)
    if leg.get('spread_pct') is not None and leg['spread_pct'] > SU.MAX_SPREAD.get(ctx['kind'], 2.) or slip and slip['pct'] > 2*SU.MAX_SPREAD.get(ctx['kind'], 2.):
        hit(5, 'Execution trap', f"the gap between buyers and sellers costs about {(slip or dict(pct=leg['spread_pct']))['pct']}% of the option's price", 'whether the quote becomes better', 'a narrower spread')
    if not found:
        p.pro.append('no trap against this side found')
    return p, found


def chain_of(s, P, points, vol, r, lv):
    """The six steps of the guide's core signal, in order."""
    w, out = _sweep(P, s), []
    pos = points['positioning']
    ok = pos.have >= .4*pos.top
    out.append((YES if ok and pos.points() >= 12 else NO if ok else NONE, (pos.pro or pos.con or ['not enough positions read'])[0]))
    good = w and w['state'] in ('CONFIRMED', 'DEVELOPING')
    out.append((YES if good else NO, f"{w['level']:,.2f} swept and reclaimed, {w['bars_ago']} candles ago" if good else 'none in the last two hours'))
    since = w['bars_ago'] if good else 12
    ev = [e for e in _events(P.get('smc5'), s, max(1, since))]+[e for e in _events(P.get('smc15'), s, max(1, math.ceil(since/3)))]
    out.append((YES if ev else NO, f"{ev[0]['kind']} {ev[0]['dir']} at {ev[0]['level']:,.2f}" if ev else 'no break of structure this way yet'))
    v = push(vol, s)
    out.append((NONE if v is None else YES if v[0] >= VOLUME else NO, 'no volume data' if v is None else f'{v[0]:.1f} times usual at {v[1]}' if v[1] else 'no candle with volume this way'))
    judged = r is not None and r['ratio'] is not None
    out.append((NONE if not judged else YES if r['moved'] >= MOVED and r['ratio'] >= RESPONSE else NO,
                'not enough readings yet' if not judged else f"{r['actual']:+.1f}% in {r['minutes']} minutes, {r['promised']:+.1f}% was due"))
    rr = (lv or {}).get('rr_net') or []
    out.append((NONE if not lv else YES if len(rr) > 1 and rr[1] >= NEED_RR else NO, 'no entry trigger yet' if not lv else f'{rr[1]:.1f} to 1 at target 2, after costs'))
    return [dict(name=n, state=a, text=t) for n, (a, t) in zip(CORE, out)]


def read(P, ch, fut, radar, trap, xtraps, built, ctx):
    """The whole reading. ctx: name, kind, now, live, spot, opt_spot, years, lot, exchange, expiry, expiries, expiry_day, data, past (today's snapshots), vol (five-minute
    candles with volume), breadth, vix, event, close (minute), chart_stop (back-test)."""
    if not P.get('available') or not (ch.get('table') or {}).get('rows'):
        return dict(available=False, reason=P.get('reason') or ch.get('reason') or 'Candles or option prices are not available.')
    now, kind, tab = ctx['now'], ctx['kind'], ch['table']
    minute, ts = now.hour*60+now.minute, now.timestamp()
    R = regime(P, fut, ch, radar, ctx.get('breadth'), ctx.get('vix'), ctx.get('vol'))
    ctx = dict(ctx, response={}, slip={}, oi_traps=oi_trap(ctx.get('past'), tab['rows'], tab['atm'], tab['step']),
               left_move=session_move(ctx['opt_spot'], ((ch.get('atm') or {}).get('iv')), (ctx.get('close') or 930)-minute))
    sides = {}
    for s in (1, -1):
        opt = 'CE' if s > 0 else 'PE'
        ranked = contracts(tab, s, kind, ctx.get('lot'), ctx.get('past'), ts)
        money = next((x for x in ranked if x['where'] == 'at the money'), None)
        use = money if ctx.get('at_the_money') else next((x for x in ranked if not x['refused']), None) or money
        row = next((r for r in tab['rows'] if use and r['strike'] == use['strike']), None)
        leg = row[opt.lower()] if row else {}
        ctx['response'][s] = response(ctx.get('past'), row['strike'], s, ctx['opt_spot'], leg, ts) if row else None
        ctx['slip'][s] = slippage(leg, ctx.get('lot'), kind)
        trg, lv, need = SU.trigger(P, radar, s), None, None
        if trg and row:
            _, entry, stop, _ = trg
            a5 = float(P['frames']['A']['5m']['f'].atr.iloc[-1])
            if abs(entry-stop) < .8*a5:
                stop = entry-s*.8*a5
            tg = SU.targets(P, ch, s, entry, stop)
            lv = SU.premium_levels(leg, row['strike'], opt, tab['forward'] or ctx['spot'], ctx['opt_spot'], ctx['years'], entry, stop, tg, ctx.get('lot') or 1, ctx['exchange'], ctx.get('chart_stop', False))
            need = abs(tg[0]['price']-entry)
            if lv:
                lv.update(underlying_entry=round(entry, 2), underlying_stop=round(stop, 2), underlying_targets=tg, trigger=trg[0], why=trg[3], far=round(abs(entry-stop)/a5, 1))
        points = dict(positioning=positioning(s, P, ch, fut, built, ctx), smc=structure(s, P, ctx), price=action(s, P, ctx.get('vol')), greeks=mathematics(s, ch, leg, ctx, need),
                      regime=regime_points(s, R, ctx.get('breadth'), ctx.get('vix')))
        points['trap'], found = traps(s, P, ch, trap, xtraps, leg, ctx, need)
        core = chain_of(s, P, points, ctx.get('vol'), ctx['response'][s], lv)
        sides[s] = dict(option=opt, points=points, score=round(sum(p.points() for p in points.values())), core=core, steps=sum(x['state'] == YES for x in core), traps=found, contracts=ranked, use=use,
                        row=row, leg=leg, levels=lv, gates=gates(s, P, R, leg, use, lv, core, ctx))
    common = market_gates(ctx, minute, kind, ch)
    best = max((1, -1), key=lambda s: (sides[s]['score'], sides[s]['steps']))
    b, o = sides[best], sides[-best]
    stops = common+b['gates']
    late = kind != 'commodity' and 870 <= minute < 900
    if late and b['score'] < STRONG:
        stops.append(f'After 14:30 only a strong candidate counts (80 and more); this one has {b["score"]}')
    if b['score'] >= CANDIDATE and o['score'] >= CANDIDATE:
        stops.append(f"Both sides score 70 or more (CE {sides[1]['score']}, PE {sides[-1]['score']}): they contradict each other")
    candidate = b['option'] if b['score'] >= CANDIDATE and b['steps'] >= CORE_NEED and b['levels'] and not stops else None
    missing = sorted({m for p in b['points'].values() for m in p.miss})
    leg = b['leg']
    return dict(available=True, name=ctx.get('name'), kind=kind, decision=candidate or 'NO TRADE', candidate=candidate, plan=None, side=b['option'], band=band(b['score']), scores=dict(CE=sides[1]['score'], PE=sides[-1]['score']),
                steps=dict(CE=sides[1]['steps'], PE=sides[-1]['steps']), need=CORE_NEED, core=b['core'], other_core=o['core'],
                engines=[dict(key=k, name=NAMES[k], max=WEIGHTS[k], CE=sides[1]['points'][k].out(), PE=sides[-1]['points'][k].out()) for k in WEIGHTS],
                regime=R, gates=stops, pro=_top(b['points'], 'pro'), con=_top(b['points'], 'con'), missing=missing, traps=sides[1]['traps']+sides[-1]['traps'],
                phase=phase(minute) if kind != 'commodity' else None, expiry=ctx.get('expiry'), expiry_type=expiry_type(ctx.get('expiry'), ctx.get('expiries')), expiry_day=bool(ctx.get('expiry_day')),
                settlement='delivery of shares' if kind == 'share' else 'cash', levels=b['levels'], contracts=b['contracts'][:5], slippage=ctx['slip'][best], response=_round(ctx['response'][best]),
                left_move=ctx['left_move'] and round(ctx['left_move'], 1),
                contract=dict(strike=b['row'] and b['row']['strike'], option=b['option'], sid=leg.get('sid'), bid=leg.get('bid'), ask=leg.get('ask'), premium=leg.get('mid'), spread_pct=leg.get('spread_pct'),
                              delta=leg.get('delta'), gamma=leg.get('gamma'), theta=leg.get('theta'), vega=leg.get('vega'), iv=leg.get('iv'), greeks=leg.get('greeks'), quality=(b['use'] or {}).get('quality'),
                              where=(b['use'] or {}).get('where'), lot=ctx.get('lot')),
                quote_at=now.isoformat(timespec='seconds'), breadth=ctx.get('breadth'), event=ctx.get('event'))


def settle(x, plan):
    """The last word. For an index or Crude Oil a candidate is a CE or PE only when the plan of the four tools (agree.py) is CONFIRMED on the same side: on past NIFTY
    options the guide's rules alone made no money, together with that plan they did in the test's first period (RESULT). Shares have no such plan. Returns the fields that change."""
    if not x.get('available'):
        return x
    own = [g for g in x['gates'] if not g.startswith(PLAN)]
    out = dict(x, gates=own, decision=x['candidate'] or 'NO TRADE', plan=None)
    if x['kind'] != 'share':
        ok = bool(plan and plan.get('confirmed') and plan.get('side') == x['candidate'])
        out['plan'] = dict(status=plan.get('status'), side=plan.get('side'), agree=plan.get('agree'), of=plan.get('of')) if plan and plan.get('available') else None
        if x['candidate'] and not ok:
            out.update(decision='NO TRADE', gates=own+[PLAN+(f": {plan.get('agree')} of {plan.get('of')} tools agree on the {plan.get('side')}" if out['plan'] else ': it is not worked out yet')])
    out['tested'] = TESTED['share' if x['kind'] == 'share' else 'index' if x.get('name') == 'NIFTY' else 'other']
    return out


def _round(r):
    return None if not r else {k: round(v, 3) if isinstance(v, float) else v for k, v in r.items()}


def _top(points, side, n=6):
    """The reasons of every engine in turn, so one engine does not fill the list."""
    lists = [getattr(p, side) for p in sorted(points.values(), key=lambda p: -p.top)]
    return [x[i] for i in range(3) for x in lists if i < len(x)][:n]


def gates(s, P, R, leg, use, lv, core, ctx):
    """What forces NO TRADE for one side."""
    out, opt = [], 'CE' if s > 0 else 'PE'
    if use and use['refused']:
        out.append(f"No {opt} near the money can be traded well: {', '.join(use['refused'])}")
    r = ctx['response'][s]
    if r and r['ratio'] is not None and r['moved'] >= DISAGREE and r['ratio'] < WEAK:
        out.append(f"The {opt} does not follow: the underlying moved {100*r['moved']:+.2f}%, the option {r['actual']:+.1f}% where {r['promised']:+.1f}% was due")
    if not lv:
        out.append('No entry trigger yet: a retest, a zone that held, a VWAP reclaim or a sweep reversal')
    else:
        if len(lv['rr_net']) < 2 or lv['rr_net'][1] < NEED_RR:
            out.append(f"Too little room: {lv['rr_net'][1] if len(lv['rr_net']) > 1 else 0:.1f} to 1 at target 2 after costs, {NEED_RR} is needed")
        if lv.get('far', 0) > 4:
            out.append(f"Too late: price has run {lv['far']} ATR from where the setup fails")
    if R['side'] != s:
        out.append(f"The market regime does not fit a {opt}: {R['name'].lower()} ({'; '.join(R['why'][:2])})")
    blind = [x['name'].lower() for x in core if x['state'] == NONE and x['name'] != CORE[5]]
    if len(blind) >= 2:
        out.append(f"Too much is not known: {' and '.join(blind)}")
    opp = [e for e in _events(P.get('smc5'), -s, 6) if e['kind'] == 'CHoCH']
    if opp:
        out.append(f"A fresh 5-minute CHoCH {opp[0]['dir']}, {opp[0]['bars_ago']} candles ago, is against it")
    return out


def market_gates(ctx, minute, kind, ch):
    """What forces NO TRADE for both sides."""
    out, data = [], ctx.get('data') or {}
    if not ctx.get('live'):
        out.append('The market is closed: the levels are for review')
    old = [w for w, k in (('option chain', 'chain_fresh'), ('candles', 'candles_fresh')) if not data.get(k)]
    if old:
        out.append('Old or missing data: '+' and '.join(old))
    if ctx.get('expiry_day'):
        out.append('Expiry day: no option is bought today (your rule of 18 December). On past NIFTY expiry days these trades lost 3.6% and 13.3% each')
    if kind != 'commodity' and ctx.get('live'):
        if minute < 585:
            out.append('Before 09:45 the opening range is still being built')
        elif minute >= 900:
            out.append('After 15:00 no new trade is started')
    if kind != 'share' and ctx.get('live') and not TM.signal_time(ctx.get('name'), ctx['now']):
        out.append('Quiet time of this market: a bought option mostly loses time value now (your rule of 1 January)')
    pct = ((ch or {}).get('iv_rank') or {}).get('percentile')
    if _f(pct) and pct > 90:
        out.append(f'The option prices are inflated: IV is higher than on {pct:.0f}% of the days of its year')
    if ctx.get('event'):
        out.append(ctx['event'])
    out.extend(ctx.get('risk_gates') or [])
    return out


# ---------------------------------------------------------------------------------------------------------------- what the back-test said (intel_study.py)
CORE_NEED = 4
PLAN = 'The plan of the four tools does not confirm it'
TESTED = dict(
    index="Tested on past NIFTY options after costs: these rules alone lost 2.1% a trade to November 2025 and made 3.8% in the year after, so they are not reliable alone. Confirmed by the plan of "
          "the four tools as well, between 09:45 and 10:45, they made 5.3% (35 trades) and 6.8% (21). Few trades: a lead, not proof.",
    other="Tested on NIFTY options only: alone not reliable (-2.1% and +3.8% a trade in the two periods), together with the plan of the four tools +5.3% and +6.8% on few trades. Not tested on this "
          "market: paper trade it first.",
    share="Not tested on shares: there are no past prices of their options. On NIFTY options the same rules alone lost 2.1% a trade in the first period and made 3.8% in the second. Paper trade only.")


def _past(name, a, b):
    """Two rows of the record: trades, won %, average, range, profit factor and the biggest fall to November 2025 and in the year after."""
    keys = ('trades', 'won', 'avg', 'low', 'high', 'pf', 'drawdown')
    return [dict(zip(keys, v), name=f'{name}, {when}') for v, when in ((a, 'to Nov 2025'), (b, 'the year after'))]


RESULT = dict(
    text='Every rule of the guide was tested on NIFTY options of January 2024 to December 2026, with the live code, after all costs. A higher score did not do better: when everything has confirmed, the move has '
         'mostly run. So an index needs the plan of the four tools as well before this tool says CE or PE. On expiry days these trades lost in both periods, and no option is bought then.',
    rows=_past('Guide alone (70 points, 5 steps)', (221, 20, -2.06, -6.04, 1.92, .82, 862), (118, 30, 3.83, -2.40, 10.06, 1.42, 406))
    + _past('With the four tools, 09:45 to 10:45', (35, 26, 5.29, -7.14, 17.71, 1.55, 98), (21, 24, 6.76, -9.87, 23.39, 1.90, 107))
    + _past('Guide alone on expiry days', (51, 10, -3.57, -17.87, 10.73, .79, 473), (29, 3, -13.26, -21.07, -5.45, .21, 368)))
