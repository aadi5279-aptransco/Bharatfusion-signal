"""The underlying's price action on 1, 3, 5, 15, 30 and 60 minutes and daily, with Smart Money Concepts on 5 and 15 minutes.

Built on insights/technical (ta.features, smc.analyse, volume.profile, diverge.find) so the Technical Analysis tab and
this engine read the same swings, BOS/CHoCH, order blocks and fair value gaps. Added here: EMA 20 and 100, RSI 7,
Bollinger Bands, a per-timeframe regime, the 15m/60m bias against the 3m/5m execution, the liquidity map (previous
day/week, opening range, equal highs/lows, swing and internal levels), sweep and breakout checks, FVG and order-block
states, VWAP, anchored VWAP and the session volume profile.

Dhan's index candles carry no volume; for an index the volume checks read the index future's candles instead.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from insights.technical import diverge as DV, smc as SMC, ta as TA, volume as VOL
from insights.technical.report import analyse_tf

TFS = ('1m', '3m', '5m', '15m', '30m', '1h', 'daily')
HTF = (('15m', 1.), ('1h', 1.5))
EXEC = (('3m', 1.), ('5m', 1.5))


def num(x, nd=2):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return round(v, nd) if math.isfinite(v) else None


def enrich(F):
    c = F.close
    F['ema20'] = TA.ema(c, 20)
    F['ema100'] = TA.ema(c, 100)
    F['rsi7'] = TA.rsi(c, 7)
    mid = c.rolling(20, min_periods=20).mean()
    sd = c.rolling(20, min_periods=20).std()
    F['bb_up'], F['bb_lo'] = mid+2*sd, mid-2*sd
    with np.errstate(divide='ignore', invalid='ignore'):
        F['bb_w'] = (4*sd)/mid
    return F


def analysed(raw):
    """{tf: dict(f=features, s=smc)} for the timeframes that have enough candles."""
    out = {}
    for t in TFS:
        a = analyse_tf(t, raw.get(t)) if raw.get(t) is not None else None
        if a:
            enrich(a['f'])
            out[t] = a
    return out


def regime(F, S, volume):
    """dict(score -100..100, label, and the readings behind it) for one timeframe."""
    x = F.iloc[-1]
    c = float(x.close)
    emas = [float(x[k]) for k in ('ema9', 'ema20', 'ema50', 'ema100', 'ema200') if np.isfinite(x[k])]
    score = 0.
    if len(emas) >= 3:
        pairs = list(zip(emas, emas[1:]))
        score += 25*(sum(a > b for a, b in pairs)-sum(a < b for a, b in pairs))/len(pairs)
    for k in ('ema50', 'ema200'):
        if np.isfinite(x[k]):
            score += 8 if c > x[k] else -8
    if np.isfinite(x.st_dir):
        score += 12*float(x.st_dir)
    if np.isfinite(x.macd_hist):
        score += 8*np.sign(x.macd_hist)
    if np.isfinite(x.rsi):
        score += 9 if x.rsi > 55 else -9 if x.rsi < 45 else 0
    score += 20*S['trend']+10*S['internal']
    adx = float(x.adx) if np.isfinite(x.adx) else None
    if adx is not None and adx < 18:
        score *= .6
    score = float(max(-100, min(100, score)))
    a = float(x.atr) if np.isfinite(x.atr) else None
    w = F.bb_w.tail(100).dropna()
    squeeze_pct = float((w <= w.iloc[-1]).mean()*100) if len(w) >= 30 else None
    rng = float(x.high-x.low)
    rvol = float(x.rvol) if volume and np.isfinite(x.rvol) else None
    expanding = a and rng >= 1.8*a and (rvol is None or rvol >= 1.8)
    divs = DV.find(F, S['swings'], '', recent=10, volume=volume)
    bear_div = any(not d['bullish'] and d['kind'].startswith('Regular') for d in divs)
    bull_div = any(d['bullish'] and d['kind'].startswith('Regular') for d in divs)
    rsi = float(x.rsi) if np.isfinite(x.rsi) else None
    zone = (S.get('range') or {}).get('zone')
    label = 'Bullish trend' if score >= 30 else 'Bearish trend' if score <= -30 else 'Sideways consolidation'
    if squeeze_pct is not None and squeeze_pct <= 20 and (adx is None or adx < 22):
        label = 'Volatility contraction'
    elif expanding:
        label = 'Momentum expansion ' + ('up' if x.close > x.open else 'down')
    elif score >= 60 and (adx or 0) >= 25:
        label = 'Strong bullish trend'
        if (rsi and rsi > 72 and bear_div) or (zone == 'Premium' and S['internal'] < 0):
            label = 'Trend exhaustion (bullish trend tiring)' if rsi and rsi > 72 and bear_div else 'Reversal zone (premium, internal structure turned down)'
    elif score <= -60 and (adx or 0) >= 25:
        label = 'Strong bearish trend'
        if (rsi and rsi < 28 and bull_div) or (zone == 'Discount' and S['internal'] > 0):
            label = 'Trend exhaustion (bearish trend tiring)' if rsi and rsi < 28 and bull_div else 'Reversal zone (discount, internal structure turned up)'
    elif score >= 30 and np.isfinite(x.ema21) and x.low <= x.ema21*1.001 and c > x.ema21 and c > x.open:
        label = 'Pullback continuation (bullish)'
    elif score <= -30 and np.isfinite(x.ema21) and x.high >= x.ema21*.999 and c < x.ema21 and c < x.open:
        label = 'Pullback continuation (bearish)'
    flow = None
    if volume and len(F) >= 25 and a:
        g = F.tail(20)
        tight = float(g.high.max()-g.low.min()) <= 3*a
        up = g.volume[g.close > g.open].sum()
        dn = g.volume[g.close < g.open].sum()
        obv = float(g.obv.iloc[-1]-g.obv.iloc[0])
        if tight and dn > 0 and up/dn >= 1.3 and obv > 0:
            flow = 'Accumulation (tight range, more volume on up candles)'
        elif tight and up > 0 and dn/up >= 1.3 and obv < 0:
            flow = 'Distribution (tight range, more volume on down candles)'
    return dict(score=round(score), label=label, close=num(c), ema=dict(zip(('9', '20', '50', '100', '200'),
                [num(x[k]) for k in ('ema9', 'ema20', 'ema50', 'ema100', 'ema200')])), ema21=num(x.ema21),
                rsi14=num(rsi, 1), rsi7=num(x.rsi7, 1), macd_hist=num(x.macd_hist, 3), adx=num(adx, 1), atr=num(a),
                supertrend='up' if x.st_dir > 0 else 'down' if x.st_dir < 0 else None, bb_squeeze_pct=num(squeeze_pct, 0),
                rvol=num(rvol), vwap=num(x.vwap) if 'vwap' in F and volume else None, flow=flow,
                structure=dict(external=S['trend'], internal=S['internal']), asof=F.index[-1].isoformat())


def bias(regimes, which):
    got = [(regimes[t]['score'], w) for t, w in which if t in regimes]
    if not got:
        return None
    return round(sum(s*w for s, w in got)/sum(w for _, w in got))


def word(score):
    if score is None:
        return 'Unavailable'
    return ('Strong bullish' if score >= 60 else 'Bullish' if score >= 25 else 'Strong bearish' if score <= -60
            else 'Bearish' if score <= -25 else 'Neutral')


def _when(F, i):
    return F.index[i].isoformat()


def sweeps(F, S, volume):
    """Recent sweeps of swing liquidity with what happened next: displacement the other way, a CHoCH, or a close back
    beyond the sweep's extreme (invalidated)."""
    c, o, h, l = (F[k].to_numpy(float) for k in ('close', 'open', 'high', 'low'))
    atr = F.atr.to_numpy(float)
    n = len(c)
    out = []
    for w in S['liquidity']['sweeps'][-4:]:
        u = w['bar']
        bear = w['side'] == 'BSL'                                 # Took buy stops above a high: a bearish sweep.
        ext = h[u] if bear else l[u]
        disp = False
        for j in range(u, min(n, u+7)):
            a = atr[j] if np.isfinite(atr[j]) else 0
            body = (o[j]-c[j]) if bear else (c[j]-o[j])
            if a and body >= a:
                disp = True
                break
        choch = any(e['t'] >= u and e['dir'] == (-1 if bear else 1) for e in S['internal_events'][-6:]+S['events'][-3:])
        after = c[u+1:]
        gone = bool(len(after) and ((after > ext).any() if bear else (after < ext).any()))
        state = ('INVALIDATED' if gone else 'CONFIRMED' if disp and choch else 'DEVELOPING' if disp or choch else 'EARLY WARNING')
        out.append(dict(side='bearish' if bear else 'bullish', took='buy-side' if bear else 'sell-side', level=num(w['level']),
                        extreme=num(ext), when=w['when'], bars_ago=n-1-u, displacement=disp, choch=choch, stop_hunt=bool(w.get('hunt')),
                        rvol=w.get('rvol') if volume else None, state=state))
    return out


def breakout(F, level, up, volume, look=24, name=''):
    """Was the break of `level` genuine (displacement or volume, then closes that held, ideally a retest) or a grab?"""
    if level is None or F is None or len(F) < 5:
        return None
    c, o, h, l = (F[k].to_numpy(float) for k in ('close', 'open', 'high', 'low'))
    atr, rv = F.atr.to_numpy(float), F.rvol.to_numpy(float)
    n = len(c)
    beyond = c > level if up else c < level
    start = max(1, n-look)
    idx = [i for i in range(start, n) if beyond[i] and not beyond[i-1]]
    if not idx:
        return None
    i = idx[-1]
    a = atr[i] if np.isfinite(atr[i]) else abs(h[i]-l[i])
    disp = abs(c[i]-o[i]) >= .8*a or (h[i]-l[i]) >= 1.3*a
    vol_ok = bool(rv[i] >= 1.5) if volume and np.isfinite(rv[i]) else None
    after = c[i+1:]
    back = (after < level).any() if up else (after > level).any()
    now_in = not beyond[-1]
    retest = bool(len(after) and ((l[i+1:] <= level+.2*a).any() if up else (h[i+1:] >= level-.2*a).any()))
    if now_in and back:
        state = 'False breakout (closed back inside: liquidity grab)'
        verdict = -1
    elif (disp or vol_ok) and len(after) >= 2 and not back:
        state = 'Genuine breakout' + (' and retested' if retest else '')
        verdict = 1
    else:
        state = 'Breakout not yet confirmed'
        verdict = 0
    return dict(level=num(level), name=name, direction='up' if up else 'down', when=_when(F, i), bars_ago=n-1-i, displacement=bool(disp),
                volume=vol_ok, retest=retest, state=state, verdict=verdict)


def fvg_states(F, S, keep=6):
    c, h, l = (F[k].to_numpy(float) for k in ('close', 'high', 'low'))
    n = len(c)
    out = []
    for z in sorted(S['fvgs'], key=lambda z: -z['bar'])[:keep]:
        bull = z['side'] > 0
        lo, hi, ce, b = z['low'], z['high'], z['ce'], z['bar']
        state = 'Unfilled'
        if z['filled']:
            # Filled and then closed beyond its far side: it now acts the other way (inverse FVG).
            past = c[b+1:]
            inv = (past < lo).any() if bull else (past > hi).any()
            state = 'Inverse FVG (filled and broken; now ' + ('resistance' if bull else 'support') + ')' if inv else 'Filled'
        elif z['mitigated']:
            state = 'Mitigated to its 50% level (consequent encroachment)'
        touched = [j for j in range(max(b+1, n-3), n) if (l[j] <= hi and h[j] >= lo)]
        if touched and not z['filled']:
            j = touched[-1]
            if (c[j] > hi) if bull else (c[j] < lo):
                state = 'Rejected (price tapped it and closed back out)'
            elif state == 'Unfilled':
                state = 'Being tested now'
        out.append(dict(type=z['type'], side='bullish' if bull else 'bearish', low=num(lo), high=num(hi), ce=num(ce),
                        when=_when(F, b), bars_ago=n-1-b, state=state))
    return out


def block_states(F, S, keep=6):
    c, h, l = (F[k].to_numpy(float) for k in ('close', 'high', 'low'))
    n, price = len(c), float(c[-1])
    out = []
    for z in sorted(S['blocks'], key=lambda z: -z['made'])[:keep]:
        bull = z['side'] > 0
        recent = range(max(z['made']+1, n-3), n)
        retest = any(l[j] <= z['high'] and h[j] >= z['low'] for j in recent)
        held = retest and ((c[-1] > z['high']) if bull else (c[-1] < z['low']))
        state = ('Broken' if not z['valid'] else 'Retest holding' if held else 'Being retested' if retest else
                 'Untested' if not z['tested'] else 'Tested before')
        out.append(dict(type=z['type'], side='bullish' if bull else 'bearish', low=num(z['low']), high=num(z['high']),
                        when=_when(F, z['bar']), event=z['event'], state=state, distance_pct=num(100*((z['high'] if bull else z['low'])/price-1), 2)))
    return out


def smc_view(A, volume):
    F, S = A['f'], A['s']
    n = len(F)

    def ev(e, scope):
        return dict(kind=e['kind'], dir='up' if e['dir'] > 0 else 'down', level=num(e['level']), when=_when(F, e['t']), bars_ago=n-1-e['t'], scope=scope)
    events = [ev(e, 'external') for e in S['events'][-3:]]+[ev(e, 'internal') for e in S['internal_events'][-3:]]
    events.sort(key=lambda e: e['bars_ago'])
    shift = next((e for e in events if e['kind'] == 'CHoCH' and e['bars_ago'] <= 12), None)
    rng = S.get('range')
    return dict(trend=S['trend'], internal=S['internal'], events=events,
                mss=dict(shift, text=f"Market structure shift {shift['dir']} at {shift['level']} ({shift['scope']})") if shift else None,
                swings=[dict(label=w.get('label'), price=num(w['price']), when=_when(F, w['i'])) for w in S['swings'][-6:]],
                bsl=[num(x['level']) for x in S['liquidity']['bsl'][:4]], ssl=[num(x['level']) for x in S['liquidity']['ssl'][:4]],
                equal_highs=[num(x['level']) for x in S['liquidity']['equal_highs'][-3:]],
                equal_lows=[num(x['level']) for x in S['liquidity']['equal_lows'][-3:]],
                internal_highs=[num(w['price']) for w in S['internal_swings'][-8:] if w['kind'] == 'H' and w['price'] > F.close.iloc[-1]][-3:],
                internal_lows=[num(w['price']) for w in S['internal_swings'][-8:] if w['kind'] == 'L' and w['price'] < F.close.iloc[-1]][-3:],
                sweeps=sweeps(F, S, volume), fvgs=fvg_states(F, S), blocks=block_states(F, S),
                range=None if not rng else dict(high=num(rng['high']), low=num(rng['low']), eq=num(rng['eq']), zone=rng['zone'],
                                                position=rng['position']),
                strong=S.get('strong'), weak=S.get('weak'))


def session_levels(raw, now, open_minute):
    """Previous day/week high and low and today's opening range (first 15 minutes)."""
    out = {}
    d = raw.get('daily')
    f5 = raw.get('5m')
    if f5 is not None and len(f5):
        days = f5.index.normalize()
        today = f5[days == days[-1]]
        prev = f5[days < days[-1]]
        if len(prev):
            last = prev[prev.index.normalize() == prev.index.normalize()[-1]]
            out['PDH'], out['PDL'] = float(last.high.max()), float(last.low.min())
            out['PDC'] = float(last.close.iloc[-1])
        start = today.index[0].normalize()+pd.Timedelta(minutes=open_minute)
        orb = today[(today.index >= start) & (today.index < start+pd.Timedelta(minutes=15))]
        if len(orb) >= 3:
            out['ORH'], out['ORL'] = float(orb.high.max()), float(orb.low.min())
    if d is not None and len(d) >= 2 and 'PDH' not in out:
        y = d[d.index.date < now.date()]
        if len(y):
            out['PDH'], out['PDL'], out['PDC'] = float(y.high.iloc[-1]), float(y.low.iloc[-1]), float(y.close.iloc[-1])
    w = raw.get('weekly')                             # complete weeks only (technical/data.periods): the last is last week
    if w is not None and len(w) >= 1:
        out['PWH'], out['PWL'] = float(w.high.iloc[-1]), float(w.low.iloc[-1])
    return out


def liquidity_map(levels, smc5, smc15, price):
    """Every resting liquidity level with its side (buy-side above the price, sell-side below) and kind."""
    rows = []
    for k, v in levels.items():
        if v is None or k == 'PDC':
            continue
        kind = 'external' if k in ('PDH', 'PDL', 'PWH', 'PWL') else 'session'
        rows.append((k, v, kind))
    for sm, tf in ((smc15, '15m'), (smc5, '5m')):
        if not sm:
            continue
        for v in sm['bsl'][:2]:
            rows.append((f'Swing high ({tf})', v, 'external'))
        for v in sm['ssl'][:2]:
            rows.append((f'Swing low ({tf})', v, 'external'))
        for v in sm['equal_highs']:
            rows.append((f'Equal highs ({tf})', v, 'external'))
        for v in sm['equal_lows']:
            rows.append((f'Equal lows ({tf})', v, 'external'))
        for v in sm['internal_highs']:
            rows.append((f'Internal high ({tf})', v, 'internal'))
        for v in sm['internal_lows']:
            rows.append((f'Internal low ({tf})', v, 'internal'))
    out, seen = [], set()
    for name, v, kind in rows:
        if v is None or (round(v, 1), name[:5]) in seen:
            continue
        seen.add((round(v, 1), name[:5]))
        out.append(dict(name=name, level=num(v), side='BSL' if v > price else 'SSL', kind=kind, distance_pct=num(100*(v/price-1), 2)))
    out.sort(key=lambda r: abs(r['level']-price))
    return out


def vwap_view(F, open_minute):
    """Session VWAP and an anchored VWAP from today's low (for buyers) and high (for sellers), on candles with volume."""
    if F is None or not len(F) or F.volume.tail(20).sum() <= 0:
        return None
    days = F.index.normalize()
    t = F[days == days[-1]]
    if not len(t):
        return None
    tp = (t.high+t.low+t.close)/3
    v = t.volume.replace(0, np.nan)
    vw = (tp*v).cumsum()/v.cumsum()

    def anchored(i):
        g = t.iloc[i:]
        gv = g.volume.replace(0, np.nan)
        s = gv.sum()
        return float(((g.high+g.low+g.close)/3*gv).sum()/s) if s and np.isfinite(s) else None
    lo_i, hi_i = int(np.argmin(t.low.to_numpy())), int(np.argmax(t.high.to_numpy()))
    c = float(t.close.iloc[-1])
    vwap = float(vw.iloc[-1]) if np.isfinite(vw.iloc[-1]) else None
    prof = VOL.profile(t, look=len(t), bins=24) if len(t) >= 6 else None
    cross = None
    if vwap and len(t) >= 3:
        above = (t.close > vw).to_numpy()
        if above[-1] and above[-2] and not above[-3]:
            cross = 'Reclaimed VWAP (two closes above)'
        elif not above[-1] and not above[-2] and above[-3]:
            cross = 'Lost VWAP (two closes below)'
        elif not above[-1] and t.high.iloc[-1] >= vw.iloc[-1] and t.close.iloc[-1] < t.open.iloc[-1]:
            cross = 'Rejected at VWAP from below'
        elif above[-1] and t.low.iloc[-1] <= vw.iloc[-1] and t.close.iloc[-1] > t.open.iloc[-1]:
            cross = 'Held VWAP from above'
    return dict(vwap=num(vwap), price=num(c), above=bool(vwap and c > vwap), event=cross,
                avwap_low=num(anchored(lo_i)), avwap_high=num(anchored(hi_i)), anchor_low=t.index[lo_i].isoformat(),
                anchor_high=t.index[hi_i].isoformat(), profile=prof)


def analyse(raw, vol_raw, now, open_minute, index_like):
    """Everything above for one underlying. `vol_raw` holds candles with volume for an index (its future's), else the
    underlying's own. Returns dict(available=False, reason=..) when the 5-minute candles are missing."""
    A = analysed(raw)
    if '5m' not in A:
        return dict(available=False, reason='Five-minute candles of the underlying are unavailable.')
    volume = not index_like
    regimes = {t: regime(A[t]['f'], A[t]['s'], volume) for t in A}
    htf, exe = bias(regimes, HTF), bias(regimes, EXEC)
    smc5 = smc_view(A['5m'], volume)
    smc15 = smc_view(A['15m'], volume) if '15m' in A else None
    price = float(A['5m']['f'].close.iloc[-1])
    levels = session_levels(raw, now, open_minute)
    VA = analysed({'5m': vol_raw.get('5m'), '15m': vol_raw.get('15m')}) if vol_raw else {}
    vframe = VA.get('5m', {}).get('f') if VA else (A['5m']['f'] if volume else None)
    F5 = A['5m']['f']
    brk = []
    for name, up in (('PDH', True), ('PDL', False), ('ORH', True), ('ORL', False)):
        b = breakout(F5, levels.get(name), up, volume, name=name)
        if b:
            brk.append(b)
    for name, lv, up in (('Swing high (15m)', (smc15 or {}).get('bsl', [None])[:1], True), ('Swing low (15m)', (smc15 or {}).get('ssl', [None])[:1], False)):
        if lv and lv[0] is not None:
            b = breakout(F5, lv[0], up, volume, name=name)
            if b:
                brk.append(b)
    for e in smc5['events'][:2]:
        b = breakout(F5, e['level'], e['dir'] == 'up', volume, name=f"5m {e['kind']} level")
        if b and not any(abs((x['level'] or 0)-(b['level'] or 0)) < 1e-6 for x in brk):
            brk.append(b)
    conflict = htf is not None and exe is not None and abs(htf) >= 40 and abs(exe) >= 25 and (htf > 0) != (exe > 0)
    return dict(available=True, price=num(price), asof=F5.index[-1].isoformat(), regimes=regimes, htf=htf, htf_word=word(htf),
                exec=exe, exec_word=word(exe), conflict=conflict, smc5=smc5, smc15=smc15,
                levels={k: num(v) for k, v in levels.items()}, liquidity=liquidity_map(levels, smc5, smc15, price),
                breakouts=brk, vwap=vwap_view(vframe, open_minute) if vframe is not None else None,
                volume_source=('index future' if index_like else 'own candles') if vframe is not None else None,
                frames=dict(A=A, V=VA))
