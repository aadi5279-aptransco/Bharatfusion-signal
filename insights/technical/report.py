"""The Technical Analysis of one share, in the 13 steps of the tab: overview, every timeframe, Smart Money Concepts,
volume, divergences, indicators, phase, zones, breakouts, trade plans, the decision and what to watch.

`build` takes candles and works offline (it is what the tests and the back-test call); `run` fetches the candles first.
Higher timeframes set the direction, lower ones only time the entry: weights monthly 3, weekly 3, daily 3, 4 hours 2,
1 hour 2, 30 and 15 minutes 1, 5 minutes 1, 3 and 1 minute 0.5.
"""
from __future__ import annotations

import math
import time
from datetime import datetime

import numpy as np

from insights.config import IST
from insights.technical import data as DA, diverge as D, phase as PH, plan as PL, smc, ta, volume as V
from insights.technical.ta import num

ORDER = ('1m', '3m', '5m', '15m', '30m', '1h', '4h', 'daily', 'weekly', 'monthly')
INTRADAY = {'1m', '3m', '5m', '15m', '30m', '1h', '4h'}
K = {'1m': (5, 2), '3m': (5, 2), '5m': (5, 2), '15m': (5, 2), '30m': (4, 2), '1h': (4, 2), '4h': (3, 2),
     'daily': (5, 2), 'weekly': (3, 2), 'monthly': (2, 1)}
NEED = {'monthly': 24, 'weekly': 40}
WEIGHT = {'monthly': 3, 'weekly': 3, 'daily': 3, '4h': 2, '1h': 2, '30m': 1, '15m': 1, '5m': 1, '3m': .5, '1m': .5}
ROLE = {'1m': 'Precise intraday entry', '3m': 'Scalping and short-term momentum', '5m': 'Intraday trend and entry confirmation',
        '15m': 'Intraday structure and trend', '30m': 'Short-term market structure', '1h': 'Swing trend', '4h': 'Swing and positional structure',
        'daily': 'Main trend and key zones', 'weekly': 'Long-term trend and positioning', 'monthly': 'Major accumulation/distribution'}
STYLES = {
    'intraday': dict(trade='15m', confirm=('5m', '3m'), bias=(('daily', 2), ('1h', 2), ('15m', 2), ('5m', 1)), top='daily'),
    'swing': dict(trade='daily', confirm=('1h', '4h'), bias=(('weekly', 2), ('daily', 3), ('4h', 1.5), ('1h', 1)), top='weekly'),
    'positional': dict(trade='weekly', confirm=('daily',), bias=(('monthly', 2), ('weekly', 3), ('daily', 2)), top='monthly'),
}
WORD = {1: 'Up', -1: 'Down', 0: 'Sideways'}
OI_WHERE = {'share': 'Open interest of this share\'s futures (if it is in F&O) is on the F&O Stocks tab.',
            'index': 'Open interest of this index\'s options (NIFTY, BANK NIFTY, FINNIFTY, MIDCAP NIFTY, SENSEX) is on the Index Options tab.',
            'commodity': 'Open interest of the Crude Oil options is on the Index Options tab.'}
DISCLAIMER = ('Rule-based technical research from completed Dhan candles, not investment advice. Patterns and zones describe '
              'what the candles show; they do not prove institutional orders. Trading carries risk of loss; no orders are placed.')


def clean(o):
    """JSON-safe: NaN and infinity become None, numpy numbers become Python numbers."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        v = float(o)
        return v if math.isfinite(v) else None
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def analyse_tf(name, raw):
    if raw is None or len(raw) < NEED.get(name, 60):
        return None
    f = ta.features(raw, intraday=name in INTRADAY)
    ke, ki = K[name]
    return dict(f=f, s=smc.analyse(f, ke, ki))


def _z(z):
    if not z:
        return None
    return dict(type=z.get('type') or z.get('name'), low=num(z['low']), high=num(z['high']), valid=z.get('valid', True),
                tested=z.get('tested'), filled=z.get('filled'))


def summarise(name, a):
    f, s = a['f'], a['s']
    x = f.iloc[-1]
    c, n = float(x.close), len(f)
    ema = {k: float(x[k]) for k in ('ema9', 'ema21', 'ema50', 'ema200') if np.isfinite(x[k])}
    stack = 'Mixed'
    vals = [ema.get(k) for k in ('ema9', 'ema21', 'ema50', 'ema200') if k in ema]
    if len(vals) >= 3 and all(a_ > b_ for a_, b_ in zip(vals, vals[1:])):
        stack = 'Bullish'
    elif len(vals) >= 3 and all(a_ < b_ for a_, b_ in zip(vals, vals[1:])):
        stack = 'Bearish'
    rsi = float(x.rsi) if np.isfinite(x.rsi) else None
    hist = float(x.macd_hist) if np.isfinite(x.macd_hist) else 0.
    score = 30*s['trend']+10*s['internal']+(20 if stack == 'Bullish' else -20 if stack == 'Bearish' else 0)
    if 'ema50' in ema:
        score += 10 if c > ema['ema50'] else -10
    score += 10 if hist > 0 else -10 if hist < 0 else 0
    score += 10*int(x.st_dir) if np.isfinite(x.st_dir) else 0
    if rsi is not None:
        score += 10 if rsi > 55 else -10 if rsi < 45 else 0
    score = int(max(-100, min(100, score)))
    ev = s['events'][-1] if s['events'] else None
    fresh = ev is not None and n-1-ev['t'] <= 10
    outlook = ('Possible reversal ' + ('up' if ev['dir'] > 0 else 'down') if ev['kind'] == 'CHoCH' else
               'Continuation ' + ('up' if ev['dir'] > 0 else 'down')) if fresh else 'No fresh break of structure'
    zones = s['blocks']+s['fvgs']
    sup = [w['level'] for w in s['liquidity']['ssl']]+[z['high'] for z in s['blocks'] if z['side'] > 0 and z['valid'] and z['high'] < c]
    res = [w['level'] for w in s['liquidity']['bsl']]+[z['low'] for z in s['blocks'] if z['side'] < 0 and z['valid'] and z['low'] > c]
    adx = float(x.adx) if np.isfinite(x.adx) else None
    g = f.tail(20)
    upv, dnv = g.volume[g.close > g.close.shift()].sum(), g.volume[g.close < g.close.shift()].sum()
    return dict(tf=name, role=ROLE[name], asof=f.index[-1].isoformat(), bars=n, close=num(c), trend=WORD[s['trend']],
                internal=WORD[s['internal']], score=score,
                swings=[dict(label=w['label'], price=num(w['price']), when=f.index[w['i']].isoformat()) for w in s['swings'][-4:]],
                event=dict(kind=ev['kind'], dir='up' if ev['dir'] > 0 else 'down', level=num(ev['level']), when=f.index[ev['t']].isoformat(),
                           bars_ago=n-1-ev['t']) if ev else None,
                support=num(max(sup)) if sup else None, resistance=num(min(res)) if res else None,
                demand=_z(smc.nearest(zones, c, 1)), supply=_z(smc.nearest(zones, c, -1)),
                ma=dict(stack=stack, above=[k.upper() for k, v in ema.items() if c > v], below=[k.upper() for k, v in ema.items() if c <= v]),
                rsi=num(rsi, 1), macd='above signal' if hist > 0 else 'below signal', adx=num(adx, 1),
                strength='trending' if adx and adx >= 25 else 'building' if adx and adx >= 20 else 'weak',
                rvol=num(x.rvol), up_down=num(upv/dnv) if dnv > 0 else None, outlook=outlook,
                volume_ok=bool(dnv > 0 and ((upv/dnv >= 1.1) if s['trend'] > 0 else (upv/dnv <= .9) if s['trend'] < 0 else False)))


def align(summ, weights):
    use = [(summ[t]['score'], w) for t, w in weights if t in summ]
    tot = sum(w for _, w in use)
    return sum(sc*w for sc, w in use)/tot if tot else 0.


def turned(a, side):
    if not a:
        return False
    f, s = a['f'], a['s']
    n = len(f)
    fresh = [e for e in s['internal_events'] if n-1-e['t'] <= 6]
    if fresh and fresh[-1]['dir'] == side:
        return True
    c, e9 = float(f.close.iloc[-1]), float(f.ema9.iloc[-1])
    return s['internal'] == side and ((c > e9) if side > 0 else (c < e9))


def profiles(A, vt=None):
    out = {}
    for t, look in (('daily', 120), ('weekly', 104), ('15m', 75), ('5m', 225)):
        if t in A and (vt is None or t in vt):
            out[t] = V.profile(A[t]['f'], look)
    return out


def extra_levels(A, prof):
    lv = {}
    for t, (hi, lo) in (('daily', ('PDH', 'PDL')), ('weekly', ('PWH', 'PWL')), ('monthly', ('PMH', 'PML'))):
        if t in A:
            x = A[t]['f'].iloc[-1]
            lv[hi], lv[lo] = float(x.high), float(x.low)
    if 'daily' in A:
        d = A['daily']['f'].tail(250)
        lv['52W high'], lv['52W low'] = float(d.high.max()), float(d.low.min())
    for t in ('daily', '15m'):
        p = prof.get(t)
        if p:
            lv[f'POC ({t})'] = p['poc']
    return lv


def style_plan(style, A, summ, levels, prof, vol_points=0, kind='share', vt=None):
    spec = STYLES[style]
    t = spec['trade']
    if t not in A:
        return dict(style=style, status='No trade', reason=f'{t} candles are unavailable.', direction='—')
    al = align(summ, spec['bias'])
    f, s = A[t]['f'], A[t]['s']
    side = 1 if al > 0 else -1 if al < 0 else (s['trend'] or 1)
    top = summ.get(spec['top'])
    conflicts = [f"{spec['top']} trend is {top['trend'].lower()} (score {top['score']:+d})"] if top and top['score']*side <= -40 else []
    zone = PL.zone_pick(f, s, side, prof.get(t), vol_points)
    pull = PL.pullback_zone(f, s, side, intraday=t in INTRADAY)
    brk = PL.breakout(f, s, 'daily' if t in ('daily', 'weekly') else t, kind, volume=vt is None or t in vt)
    ok = any(turned(A.get(c), side) for c in spec['confirm'])
    keys = {'intraday': ('PDH', 'PDL', 'POC (15m)'), 'swing': ('PWH', 'PWL', 'PDH', 'PDL', '52W high', '52W low', 'POC (daily)'),
            'positional': ('PMH', 'PML', 'PWH', 'PWL', '52W high', '52W low')}[style]
    p = PL.plan(style, side, f, s, zone, pull, brk, ok, [levels[k] for k in keys if levels.get(k)], prof.get(t), conflicts, al, vol_points)
    p.update(alignment=round(al), timeframe=t, confirm_tf=[c for c in spec['confirm'] if c in A], bias_tf=[x for x, _ in spec['bias'] if x in summ])
    return p


def overview(raw, A, info, bench, sector_bench, live, now, close=DA.CLOSE):
    daily = raw.get('daily')
    vol = DA.has_volume(daily) or any(DA.has_volume(raw.get(t)) for t in ('1m', '5m', '15m'))
    latest = None
    for t in ('1m', '5m', '15m'):
        fr = raw.get(t)
        if fr is not None and len(fr):
            step = {'1m': 1, '5m': 5, '15m': 15}[t]
            when = fr.index[-1]+np.timedelta64(step, 'm')
            if latest is None or when > latest[0]:
                latest = (when, float(fr.close.iloc[-1]), t)
    if daily is not None and len(daily):
        dwhen = daily.index[-1].normalize()+np.timedelta64(close, 'm')
        if latest is None or dwhen > latest[0]:
            latest = (dwhen, float(daily.close.iloc[-1]), 'daily')
    if latest is None:
        return dict(available=False)
    when, price, src = latest
    session = when.date()
    out = dict(available=True, price=num(price), price_time=when.isoformat(), price_source=f'last completed {src} candle',
               session=session.isoformat(), market='LIVE' if live else 'CLOSED')
    if daily is not None and len(daily):
        before = daily[daily.index.date < session]
        out['prev_close'] = num(before.close.iloc[-1]) if len(before) else None
        intr = None
        for t in ('1m', '5m', '15m'):
            fr = raw.get(t)
            if fr is not None and len(fr):
                intr = fr[fr.index.date == session]
                if len(intr):
                    break
        if intr is not None and len(intr):
            out.update(open=num(intr.open.iloc[0]), high=num(intr.high.max()), low=num(intr.low.min()), volume=int(intr.volume.sum()))
        else:
            today = daily[daily.index.date == session]
            if len(today):
                x = today.iloc[-1]
                out.update(open=num(x.open), high=num(x.high), low=num(x.low), volume=int(x.volume))
        if out.get('prev_close'):
            out['change'] = num(price-out['prev_close'])
            out['change_pct'] = num(100*(price/out['prev_close']-1))
        y = daily.tail(250)
        out['high_52w'] = num(max(float(y.high.max()), out.get('high') or 0))
        out['low_52w'] = num(min(float(y.low.min()), out.get('low') or float('inf')))
        done = before if len(before) else daily
        if vol:
            out['avg_volume_20'] = int(done.volume.tail(20).mean())
            out['avg_volume_50'] = int(done.volume.tail(50).mean())
            # Rupee value traded only for shares; an MCX future's volume counts lots of 100 barrels.
            out['avg_value_cr'] = num((done.close*done.volume).tail(20).mean()/1e7, 1) if info.get('kind', 'share') == 'share' else None
        else:
            out['volume'] = None
        rs = {}
        for label, b in (('NIFTY 50', bench), (info.get('sector_index') or 'Sector', sector_bench)):
            if b is None or not len(b):
                continue
            j = daily.close.to_frame('s').join(b.close.rename('b'), how='inner')
            if len(j) < 130:
                continue
            row = {}
            for k, d in (('1M', 21), ('3M', 63), ('6M', 126)):
                st, bm = DA.returns(j.s, d), DA.returns(j.b, d)
                row[k] = dict(stock=st, bench=bm, excess=num(st-bm) if st is not None and bm is not None else None)
            line = j.s/j.b
            row['rs_line'] = 'rising' if line.iloc[-1] > line.rolling(50).mean().iloc[-1] else 'falling'
            rs[label] = row
        out['relative_strength'] = rs
    out.update(company=info.get('name'), industry=info.get('industry'), sector=info.get('sector'), market_cap_cr=info.get('market_cap'),
               market_cap_source=info.get('cap_source'), kind=info.get('kind', 'share'), has_volume=vol, expiry=info.get('expiry'))
    return out


def direction(summ):
    use = [(summ[t]['score'], w) for t, w in (('daily', .5), ('weekly', .3), ('monthly', .2)) if t in summ]
    if not use:
        return 'Unknown', []
    sc = sum(a*w for a, w in use)/sum(w for _, w in use)
    word = 'Strong Bullish' if sc >= 60 else 'Bullish' if sc >= 25 else 'Strong Bearish' if sc <= -60 else 'Bearish' if sc <= -25 else 'Sideways'
    why = [f"{t.title()}: {summ[t]['trend'].lower()} structure, {summ[t]['ma']['stack'].lower()} moving averages, RSI {summ[t]['rsi']} (score {summ[t]['score']:+d})"
           for t in ('monthly', 'weekly', 'daily') if t in summ]
    return word, why


def indicators(a, intraday=False, volume=True):
    f = a['f']
    x, p = f.iloc[-1], f.iloc[-2]
    c = float(x.close)
    a_ = float(x.atr)
    rows = []

    def row(name, value, read):
        rows.append(dict(name=name, value=value, read=read))
    for k in (9, 21, 50, 200):
        v = x[f'ema{k}']
        row(f'EMA {k}', num(v), ('price above' if c > v else 'price below') if np.isfinite(v) else 'not enough candles')
    for k in (20, 50, 200):
        v = x[f'sma{k}']
        row(f'SMA {k}', num(v), ('price above' if c > v else 'price below') if np.isfinite(v) else 'not enough candles')
    cross = None
    for i in range(1, 6):
        a1, b1 = f.ema9.iloc[-i], f.ema21.iloc[-i]
        a0, b0 = f.ema9.iloc[-i-1], f.ema21.iloc[-i-1]
        if np.isfinite([a1, b1, a0, b0]).all() and np.sign(a1-b1) != np.sign(a0-b0):
            cross = f"EMA9 crossed {'above' if a1 > b1 else 'below'} EMA21 {i-1} candles ago"
            break
    row('EMA 9/21', None, cross or ('EMA9 above EMA21' if x.ema9 > x.ema21 else 'EMA9 below EMA21'))
    r = float(x.rsi) if np.isfinite(x.rsi) else None
    row('RSI 14', num(r, 1), 'not enough candles' if r is None else 'overbought (>70): stretched, not a sell signal by itself' if r > 70 else
        'strong momentum (60-70)' if r >= 60 else 'positive (50-60)' if r >= 50 else 'weak (40-50)' if r >= 40 else
        'oversold (<30): stretched, not a buy signal by itself' if r < 30 else 'bearish momentum (30-40)')
    row('MACD 12/26/9', dict(macd=num(x.macd), signal=num(x.macd_signal), hist=num(x.macd_hist)), D.macd_state(f) or '—')
    row('Stochastic RSI', dict(k=num(x.stoch_k, 1), d=num(x.stoch_d, 1)),
        'overbought (>80)' if x.stoch_k > 80 else 'oversold (<20)' if x.stoch_k < 20 else 'neutral')
    adx = float(x.adx) if np.isfinite(x.adx) else None
    row('ADX 14 / +DI / -DI', dict(adx=num(adx, 1), plus=num(x.pdi, 1), minus=num(x.mdi, 1)),
        ('strong trend' if adx and adx >= 25 else 'trend building' if adx and adx >= 20 else 'no trend (range)') +
        (', buyers in control (+DI above -DI)' if x.pdi > x.mdi else ', sellers in control (-DI above +DI)'))
    row('ATR 14', num(a_), f'{100*a_/c:.2f}% of price per candle' if np.isfinite(a_) else '—')
    row('Supertrend 10/3', num(x.st), ('up: support at the line' if x.st_dir > 0 else 'down: resistance at the line') if np.isfinite(x.st) else '—')
    ob_e = f.obv.ewm(span=20, adjust=False).mean().iloc[-1]
    row('OBV', None, ('OBV above its 20-candle average: volume flowing in' if x.obv > ob_e else 'OBV below its 20-candle average: volume flowing out')
        if volume else 'not available: index candles carry no volume')
    if intraday and 'vwap' in f and np.isfinite(x.vwap):
        today = f[f.index.date == f.index[-1].date()]
        above = int((today.close > today.vwap).tail(6).sum())
        row('Session VWAP', num(x.vwap), f"price {'above' if c > x.vwap else 'below'} VWAP; {above} of the last {min(6, len(today))} candles closed above (acceptance)"
            if above >= 4 or above <= 2 else f"price {'above' if c > x.vwap else 'below'} VWAP; chopping around it")
    stretch = (c-float(x.ema21))/a_ if np.isfinite(a_) and a_ > 0 and np.isfinite(x.ema21) else 0.
    ext = (f'Overextended: {stretch:+.1f} ATR from EMA21' if abs(stretch) > 2.5 else f'Not overextended ({stretch:+.1f} ATR from EMA21)')
    pull = None
    if np.isfinite(x.ema50) and x.close > x.ema50 and x.close < p.close:
        quiet = x.volume < x.vol20 if np.isfinite(x.vol20) else False
        if not volume:
            pull = ('Pullback above EMA50 with RSI above 40: healthy so far (no volume to check)' if (r or 0) > 40
                    else 'Pullback with weak RSI: watch for trend weakness')
        else:
            pull = ('Healthy pullback: above EMA50, RSI above 40, volume below average' if quiet and (r or 0) > 40
                    else 'Pullback with heavy volume or weak RSI: watch for trend weakness')
    return dict(rows=rows, extension=ext, pullback=pull, asof=f.index[-1].isoformat())


def chart(a, zones=(), levels=(), last=120):
    f = a['f'].tail(last)
    return dict(t=[i.isoformat() for i in f.index], o=[num(v) for v in f.open], h=[num(v) for v in f.high], l=[num(v) for v in f.low],
                c=[num(v) for v in f.close], v=[int(v) for v in f.volume], ema21=[num(v) for v in f.ema21], ema50=[num(v) for v in f.ema50],
                zones=[z for z in zones if z], levels=[dict(name=k, price=num(v)) for k, v in levels if v])


def daily_plans(daily, now, delivery=(None, None), styles=('swing', 'positional')):
    """The swing and positional plans from daily candles alone (weeks and months built from them), as the back-test uses them.
    The live tab adds 1-hour and 4-hour candles, which can move a plan from Developing to Confirmed."""
    w, _ = DA.periods(daily, 'W', now)
    m, _ = DA.periods(daily, 'M', now)
    A = {t: a for t, fr in (('daily', daily), ('weekly', w), ('monthly', m)) for a in [analyse_tf(t, fr)] if a}
    if 'daily' not in A:
        return []
    summ = {t: summarise(t, A[t]) for t in A}
    prof = profiles(A)
    levels = extra_levels(A, prof)
    dlv = V.delivery(daily, *delivery) if delivery[0] else None
    ph = PH.classify(A['daily']['f'], A['daily']['s'], V.vsa(A['daily']['f'])['bias'], (dlv or {}).get('read'), None)
    return [style_plan(st, A, summ, levels, prof, ph.get('points', 0)) for st in styles]


def build(raw, why, forming, meta, now, live, bench=None, sector_bench=None, delivery=(None, None), close=DA.CLOSE):
    """The analysis from candles. `raw` maps timeframe names to candle tables (None when missing). `meta['kind']` is share,
    index or commodity; timeframes without volume (Dhan's index candles) leave the volume checks out."""
    kind = meta.get('kind', 'share')
    A = {t: a for t in ORDER for a in [analyse_tf(t, raw.get(t))] if a}
    vt = {t for t in A if DA.has_volume(A[t]['f'])}
    missing = {t: why.get(t) or ('not enough candles' if raw.get(t) is not None else 'unavailable') for t in ORDER if t not in A}
    summ = {t: summarise(t, A[t]) for t in A}
    for t in summ:
        if t not in vt:
            summ[t].update(rvol=None, up_down=None, volume_ok=None)
    ov = overview(raw, A, meta, bench, sector_bench, live, now, close)
    word, dwhy = direction(summ)
    ov.update(direction=word, direction_why=dwhy)
    prof = profiles(A, vt)
    levels = extra_levels(A, prof)
    # Volume
    vol = {}
    for t in ('daily', '15m'):
        if t in vt:
            f, s = A[t]['f'], A[t]['s']
            vol[t] = dict(vpa=V.vpa(f), vsa=V.vsa(f), profile=prof.get(t), leg=V.legs(f, s['internal_swings']))
    dlv = V.delivery(raw['daily'], *delivery) if raw.get('daily') is not None and delivery[0] else None
    rs3 = None
    for v in (ov.get('relative_strength') or {}).values():
        rs3 = (v.get('3M') or {}).get('excess')
        break
    vsa_d = vol.get('daily', {}).get('vsa', {}).get('bias', 0)
    vnote = None if vt else ('Index candles from Dhan carry no traded volume, so RVOL, VPA, VSA, OBV, the volume profile and volume '
                             'footprints are left out; the volume check in breakouts is shown as not available.')
    # Phase
    ph = PH.classify(A['daily']['f'], A['daily']['s'], vsa_d, (dlv or {}).get('read'), rs3) if 'daily' in A else None
    phw = PH.classify(A['weekly']['f'], A['weekly']['s'], V.vsa(A['weekly']['f'])['bias'] if 'weekly' in vt else 0, None, None) if 'weekly' in A else None
    vpts = (ph or {}).get('points', 0)
    # SMC detail for the daily and 15-minute charts
    smc_out = {}
    for t in ('daily', '1h', '15m'):
        if t not in A:
            continue
        f, s = A[t]['f'], A[t]['s']
        c = float(f.close.iloc[-1])
        dem = smc.nearest(s['blocks']+s['fvgs'], c, 1)
        sup = smc.nearest(s['blocks']+s['fvgs'], c, -1)
        inducement = None
        ins = [w for w in s['internal_swings'] if w['kind'] == ('L' if s['trend'] >= 0 else 'H')]
        poi = dem if s['trend'] >= 0 else sup
        if poi and ins:
            cand = [w for w in ins if (poi['high'] < w['price'] < c if s['trend'] >= 0 else c < w['price'] < poi['low'])]
            if cand:
                w = cand[-1]
                inducement = (f"Inducement at {w['price']:.2f}: the nearest {'swing low above the demand zone' if s['trend'] >= 0 else 'swing high below the supply zone'}. "
                              f"Early traders' stops sit there; a run through it into the zone is the classic entry.")
        smc_out[t] = dict(
            structure=dict(external=WORD[s['trend']], internal=WORD[s['internal']], strong=s['strong'], weak=s['weak'],
                           events=[dict(kind=e['kind'], dir='up' if e['dir'] > 0 else 'down', level=num(e['level']), when=f.index[e['t']].isoformat(), scope='external')
                                   for e in s['events'][-4:]]+[dict(kind=e['kind'], dir='up' if e['dir'] > 0 else 'down', level=num(e['level']),
                                                                    when=f.index[e['t']].isoformat(), scope='internal') for e in s['internal_events'][-3:]]),
            liquidity=dict(bsl=[num(x['level']) for x in s['liquidity']['bsl'][:4]], ssl=[num(x['level']) for x in s['liquidity']['ssl'][:4]],
                           equal_highs=[num(x['level']) for x in s['liquidity']['equal_highs'][-3:]],
                           equal_lows=[num(x['level']) for x in s['liquidity']['equal_lows'][-3:]],
                           sweeps=[dict(w, level=num(w['level'])) for w in s['liquidity']['sweeps'][-4:]], inducement=inducement,
                           swept_before=_swept_story(s, f)),
            blocks=[dict(_z(z), when=f.index[z['bar']].isoformat(), event=z['event']) for z in sorted(s['blocks'], key=lambda z: -z['made'])[:10]],
            fvgs=[dict(_z(z), ce=num(z['ce']), depth=z['depth'], when=f.index[z['bar']].isoformat()) for z in sorted(s['fvgs'], key=lambda z: -z['bar'])[:8]],
            range=None if not s['range'] else dict(high=num(s['range']['high']), low=num(s['range']['low']), eq=num(s['range']['eq']),
                                                   position=s['range']['position'], zone=s['range']['zone'],
                                                   ote_long=[num(v) for v in s['range']['ote_long']], ote_short=[num(v) for v in s['range']['ote_short']]),
            footprints=V.footprints(f, dem, sup) if t in vt else None)
    # Divergences
    divs, notes = [], {}
    for t in ('5m', '15m', '1h', '4h', 'daily', 'weekly'):
        if t in A:
            divs += D.find(A[t]['f'], A[t]['s']['swings'], t, volume=t in vt)
    for t in ('daily', '15m'):
        if t in vt:
            notes[t] = D.volume_price(A[t]['f'])
    ind = {t: indicators(A[t], t in INTRADAY, t in vt) for t in ('15m', 'daily', 'weekly') if t in A}
    # Zones and breakouts
    zones = {}
    if 'daily' in A:
        f, s = A['daily']['f'], A['daily']['s']
        for side in (1, -1):
            for z in (PL.zone_pick(f, s, side, prof.get('daily'), vpts), PL.pullback_zone(f, s, side)):
                if z:
                    zones[z['name']] = _detail(z, side, f, s, levels, prof.get('daily'))
    brks = {t: PL.breakout(A[t]['f'], A[t]['s'], t, kind, volume=t in vt) for t in ('daily', '1h', '15m') if t in A}
    plans = [style_plan(st, A, summ, levels, prof, vpts, kind, vt) for st in ('intraday', 'swing', 'positional')]
    decision = decide(plans, ph, brks.get('daily'), zones, summ, ov, A, levels)
    watch = monitor(A, summ, plans, divs, brks, zones, ph, dlv, levels)
    charts = {}
    if 'daily' in A:
        charts['daily'] = chart(A['daily'], [dict(name=k, low=v['low'], high=v['high'], side=v['side']) for k, v in zones.items()],
                                [(k, levels.get(k)) for k in ('PWH', 'PWL', '52W high', '52W low')])
    if '15m' in A:
        charts['15m'] = chart(A['15m'], [], [(k, levels.get(k)) for k in ('PDH', 'PDL', 'POC (15m)')], 100)
    return clean(dict(
        built=now.astimezone(IST).isoformat(timespec='seconds'), market='LIVE' if live else 'CLOSED', overview=ov,
        timeframes=[summ[t] for t in ORDER if t in summ], missing=missing, forming=forming,
        alignment={st: round(align(summ, STYLES[st]['bias'])) for st in STYLES},
        conflicts=_conflicts(summ), smc=smc_out, volume=dict(by_tf=vol, delivery=dlv, order_flow=V.ORDER_FLOW, note=vnote,
                                                              oi=OI_WHERE.get(kind, OI_WHERE['share'])),
        divergences=divs, momentum_notes=notes, indicators=ind, phase=ph, phase_weekly=phw, zones=zones, breakouts=brks,
        plans=plans, decision=decision, monitor=watch, levels={k: num(v) for k, v in levels.items()}, charts=charts, disclaimer=DISCLAIMER))


def _swept_story(s, f):
    sw = s['liquidity']['sweeps']
    if not sw:
        return 'No liquidity sweep in the last 30 candles.'
    w = sw[-1]
    side = 'buy-side (stops above highs)' if w['side'] == 'BSL' else 'sell-side (stops below lows)'
    after = 'down' if w['side'] == 'BSL' else 'up'
    return (f"{'Stop hunt' if w['hunt'] else 'Sweep'} of {side} liquidity at {w['level']:.2f} on {w['when'][:16].replace('T', ' ')}: "
            f"a reversal {after} is more likely while price stays back inside.")


def _detail(z, side, f, s, levels, prof):
    a = float(f.atr.iloc[-1])
    deep = .5 if z.get('kind') == 'pullback' else .25
    stop = z['low']-deep*a if side > 0 else z['high']+deep*a
    entry = (z['low']+z['high'])/2
    tg = PL.targets(entry, stop, side, PL._levels(s, side, [v for v in levels.values() if v], prof))
    conds = (['Price comes into the zone', 'Selling volume shrinks as it arrives (no supply)' if side > 0 else 'Buying volume shrinks as it arrives (no demand)',
              ('A bullish' if side > 0 else 'A bearish') + ' candle or a lower-timeframe CHoCH inside the zone'])
    return dict(name=z['name'], side=side, low=num(z['low']), high=num(z['high']), kind=z['kind'], reasons=z['reasons'], points=z['points'],
                inside=z['inside'], conditions=conds,
                trigger=(f"Buy on a close back above {z['high']:.2f} after the turn" if side > 0 else f"Sell on a close back below {z['low']:.2f} after the turn"),
                entry=num(entry), stop=num(stop), targets=tg)


def _conflicts(summ):
    out = []
    hi = [t for t in ('monthly', 'weekly', 'daily') if t in summ]
    lo = [t for t in ('4h', '1h', '30m', '15m', '5m') if t in summ]
    for h in hi:
        for l_ in lo:
            if summ[h]['score']*summ[l_]['score'] <= -900:            # Both at least 30 points, opposite ways.
                out.append(f"{l_} is {summ[l_]['trend'].lower()} ({summ[l_]['score']:+d}) against the {h} {summ[h]['trend'].lower()} ({summ[h]['score']:+d}): "
                           f"the {h} has priority; treat the {l_} move as a pullback until the {h} structure breaks.")
                break
    return out


def decide(plans, ph, brk, zones, summ, ov, A, levels):
    rank = {'Confirmed': 0, 'Developing': 1, 'Watchlist': 2, 'No trade': 3}
    ok = sorted([p for p in plans if p.get('status') in ('Confirmed', 'Developing')], key=lambda p: (rank[p['status']], -p.get('confidence', 0)))
    watch = sorted([p for p in plans if p.get('status') == 'Watchlist'], key=lambda p: -p.get('confidence', 0))
    cls = (ph or {}).get('group', 'Sideways')
    if brk and not brk.get('failed') and ('Genuine' in brk['type'] or 'retest' in brk['type']):
        cls = 'Breakout' if brk['side'] > 0 else 'Breakdown'
    elif ph and ph.get('ranging') and ph.get('points') == 0:
        cls = 'Sideways'
    side = 1 if 'daily' in summ and summ['daily']['score'] > 0 else -1
    zone = 'Neutral Zone'
    for name, label in (('Buy zone', 'Buy Zone'), ('Bullish pullback zone', 'Bullish Pullback Zone'), ('Sell zone', 'Sell Zone'),
                        ('Bearish pullback zone', 'Bearish Pullback Zone')):
        z = zones.get(name)
        if z and z['inside'] and z['side'] == side:                # A zone counts only with the daily trend behind it.
            zone = ('Strong ' + label) if label in ('Buy Zone', 'Sell Zone') and z['points'] >= 5 else label
            break
    else:
        rng = (A.get('daily') or {}).get('s', {}).get('range') if 'daily' in A else None
        if rng and rng['position'] < .45 and side > 0:
            zone = 'Buy Zone'
        elif rng and rng['position'] > .55 and side < 0:
            zone = 'Sell Zone'
    recs = [f"{p['style'].title()} {p['direction']}" for p in ok]
    if not recs:
        if watch:
            recs = ['Wait for Pullback']
        elif ph and ph['phase'] in ('Breakout Preparation', 'Breakdown Preparation', 'Accumulation', 'Re-Accumulation'):
            recs = ['Wait for Breakout']
        else:
            recs = ['No Trade']
    prim = ok[0] if ok else (watch[0] if watch else None)
    table = []
    for p in plans:
        if p.get('entry') is not None:
            dec = f"{p['direction']} · {p['status']}" if p['status'] != 'No trade' else f"No trade (levels if it changes: {p['direction'].lower()})"
            table.append(dict(category=p['style'].title(), decision=dec, entry=p['entry'], stop=p['stop'], targets=[t['price'] for t in p['targets']],
                              confidence=p['confidence'] if p['status'] != 'No trade' else None, reason=p.get('reason')))
        else:
            table.append(dict(category=p['style'].title(), decision='No trade', reason=p.get('reason')))
    if ph:
        acc = ph['group'] == 'Accumulation'
        table.append(dict(category='Accumulation', decision='Yes: ' + ph['phase'] if acc else 'No', range=ph['range'] if acc else None,
                          reason=ph['confirm'] if acc else None, stop=ph['invalidation'] if acc else None))
        dis = ph['group'] == 'Distribution'
        table.append(dict(category='Distribution', decision='Yes: ' + ph['phase'] if dis else 'No', range=ph['range'] if dis else None,
                          reason=ph['confirm'] if dis else None, stop=ph['invalidation'] if dis else None))
    pz = zones.get('Bullish pullback zone' if side > 0 else 'Bearish pullback zone')
    table.append(dict(category='Pullback', decision=(pz['name'] + (' · price inside now' if pz['inside'] else '')) if pz else 'No pullback level within 2.5 ATR',
                      entry=pz['entry'] if pz else None, stop=pz['stop'] if pz else None, targets=[t['price'] for t in pz['targets']] if pz else []))
    d = summ.get('daily') or {}
    w = summ.get('weekly') or {}
    rng = ((A.get('daily') or {}).get('s') or {}).get('range') or {}
    bz, sz = zones.get('Buy zone'), zones.get('Sell zone')
    s_d = A['daily']['s'] if 'daily' in A else None
    key = dict(immediate_support=d.get('support'), major_support=w.get('support') or num(rng.get('low')),
               immediate_resistance=d.get('resistance'), major_resistance=w.get('resistance') or num(rng.get('high')),
               breakout_level=(ph['range'][1] if ph and ph.get('ranging') else num((s_d['liquidity']['bsl'][0]['level']) if s_d and s_d['liquidity']['bsl'] else rng.get('high'))),
               breakdown_level=(ph['range'][0] if ph and ph.get('ranging') else num((s_d['liquidity']['ssl'][0]['level']) if s_d and s_d['liquidity']['ssl'] else rng.get('low'))),
               demand_zone=[bz['low'], bz['high']] if bz else None, supply_zone=[sz['low'], sz['high']] if sz else None,
               liquidity_above=num(s_d['liquidity']['bsl'][0]['level']) if s_d and s_d['liquidity']['bsl'] else None,
               liquidity_below=num(s_d['liquidity']['ssl'][0]['level']) if s_d and s_d['liquidity']['ssl'] else None)
    buy = [p for p in plans if p.get('side') == 1 and p.get('entry') is not None]
    sell = [p for p in plans if p.get('side') == -1 and p.get('entry') is not None]
    price = ov.get('price') if isinstance(ov, dict) else None

    def ans_side(ps, word):
        live = [p for p in ps if p['status'] in ('Confirmed', 'Developing')]
        if live:
            p = live[0]
            return f"Yes, as a {p['style']} {word.lower()} ({p['status'].lower()}): {p['how']}. Entry about {p['entry']}, stop {p['stop']}."
        later = [p for p in ps if p['status'] == 'Watchlist']
        if later:
            p = later[0]
            return f"Not at {price}. A {p['style']} {word.lower()} is planned only at {p['zone']['low']}-{p['zone']['high']} (stop {p['stop']})."
        return f'No: no timeframe set-up supports a {word.lower()} now.'
    verdict = [
        dict(q='Is it worth buying now?', a=ans_side(buy, 'Buy')),
        dict(q='Is it better to sell or short?', a=ans_side(sell, 'Sell')),
        dict(q='Is it better to wait for a pullback?', a=('Yes: ' + ', '.join(f"{p['style']} at {p['zone']['low']}-{p['zone']['high']}" for p in watch)) if watch else
             'No pullback plan pending: either price is already at a zone or no direction is clear.'),
        dict(q='Is accumulation or distribution taking place?', a=(f"{ph['phase']} ({'; '.join(ph['evidence'][:3])})" if ph else 'Not enough daily candles.')),
        dict(q='Which trading style has the highest probability?', a=(f"{prim['style'].title()} ({prim['status'].lower()}, rule score {prim['confidence']}/100; not a win probability)" if prim else 'None right now: no style passes the checks.')),
        dict(q='What exact price confirms the next trade?', a=(f"{prim['conservative']} ({prim['trigger']})" if prim else (ph['confirm'] if ph else '—'))),
        dict(q='What price invalidates the analysis?', a=(f"{prim['stop']}: {prim['invalidation']}" if prim else (f"{ph['invalidation']}" if ph else '—'))),
    ]
    why = None
    if prim:
        why = (f"{prim['style'].title()} {prim['direction'].lower()} from {prim['zone']['name'].lower()} {prim['zone']['low']}-{prim['zone']['high']}: "
               f"{', '.join(prim['zone']['reasons'][:4]) or 'zone'}; bias timeframes {', '.join(prim['bias_tf'])} score {prim['alignment']:+d}; "
               f"reward to T2 {prim['rr'][1]}R.")
    else:
        why = 'No set-up passes every check (timeframe agreement, a zone to trade from, at least 1.5R to T2, normal volatility). Waiting is the decision.'
    return dict(classification=cls, zone=zone, recommendations=recs, primary=recs[0], primary_why=why, table=table, key_levels=key, verdict=verdict)


def monitor(A, summ, plans, divs, brks, zones, ph, dlv, levels):
    out = []

    def add(state, text):
        out.append(dict(state=state, text=text))
    for t in ('daily', '1h', '15m'):
        s = summ.get(t)
        if s and s['event'] and s['event']['bars_ago'] <= 3:
            add('Confirmed', f"{t}: {s['event']['kind']} {s['event']['dir']} through {s['event']['level']} ({s['event']['bars_ago']} candles ago)")
    for t, b in brks.items():
        if b and b.get('bars_ago', 99) <= 5 and b.get('checks'):
            add('Confirmed' if 'Genuine' in b['type'] or 'trap' in b['type'] else 'Developing', f"{t}: {b['type']} at {b['level']}")
    for t in ('daily', '15m'):
        if t in A:
            for w in A[t]['s']['liquidity']['sweeps'][-2:]:
                if w['bar'] >= len(A[t]['f'])-3:
                    add('Confirmed', f"{t}: {'stop hunt' if w['hunt'] else 'sweep'} of {w['side']} at {w['level']:.2f}")
    for d in divs:
        add(d['state'], f"{d['timeframe']}: {d['kind'].lower()} divergence on {d['indicator']}")
    for p in plans:
        if p.get('status') in ('Confirmed', 'Developing'):
            add(p['status'], f"{p['style'].title()} {p['direction'].lower()}: {p['how']}")
        elif p.get('status') == 'Watchlist':
            add('Watchlist', f"{p['style'].title()} {p['direction'].lower()} if price reaches {p['zone']['low']}-{p['zone']['high']}; trigger: {p['trigger']}")
    d = summ.get('daily')
    if d:
        if d['resistance']:
            add('Watchlist', f"Daily close above {d['resistance']} would be a break of structure up" +
                ('; needs at least 1.5x usual volume' if d.get('rvol') is not None else ''))
        if d['support']:
            add('Watchlist', f"Daily close below {d['support']} would be a break of structure down")
    m = summ.get('15m')
    if m and m['swings']:
        hs = [w for w in m['swings'] if w['label'] in ('LH', 'HH', 'EQH', 'H')]
        ls = [w for w in m['swings'] if w['label'] in ('HL', 'LL', 'EQL', 'L')]
        if hs:
            add('Watchlist', f"15m close above {hs[-1]['price']} flips intraday structure up (CHoCH/BOS)")
        if ls:
            add('Watchlist', f"15m close below {ls[-1]['price']} flips intraday structure down")
    if '15m' in A and 'vwap' in A['15m']['f']:
        x = A['15m']['f'].iloc[-1]
        if np.isfinite(x.vwap):
            add('Watchlist', f"VWAP {x.vwap:.2f}: price {'holding above' if x.close > x.vwap else 'below'}; a cross the other way changes the intraday bias")
    if 'daily' in A:
        x = A['daily']['f'].iloc[-1]
        add('Watchlist', f"EMA9 {x.ema9:.2f} vs EMA21 {x.ema21:.2f} on the daily: a cross {'below' if x.ema9 > x.ema21 else 'above'} would shift momentum")
    if dlv and dlv.get('avg20'):
        add('Watchlist', f"Delivery above {dlv['avg20']+10:.0f}% on an up day (20-day average {dlv['avg20']}%) would add accumulation evidence")
    if ph:
        add('Watchlist', f"Phase {ph['phase']}: confirmed by {ph['confirm'][0].lower()+ph['confirm'][1:]}; cancelled by a close beyond {ph['invalidation']}")
    return out


def run(service, symbol, now=None, holidays=None):
    """Fetch the candles of `symbol` (a share, an index or Crude Oil) and build its analysis."""
    from insights.service import _norm
    now = (now or datetime.now(IST)).astimezone(IST)
    item = resolve(service, symbol, now, _norm)
    kind = 'commodity' if item.get('kind') == 'commodity' else 'index' if item.get('segment') == 'IDX_I' else 'share'
    if kind == 'share':
        nse = (item.get('ticker') or symbol).upper()
        info = DA.company(service.root, nse)
        if info.get('name') is None and item.get('display_name'):
            info['name'] = item.get('display_name')
    elif kind == 'index':
        nse = str(item.get('symbol') or symbol).upper()
        info = dict(name=f'{nse} index', industry=None, market_cap=None, sector=None, cap_source=None)
    else:
        nse = 'CRUDEOIL'
        info = dict(name=f"Crude Oil (MCX future, expiry {item.get('expiry')})", industry=None, market_cap=None, sector=None,
                    cap_source=None, expiry=item.get('expiry'))
    info['kind'] = kind
    sec = DA.sector_name(info) if kind == 'share' else None
    info['sector_index'] = sec
    t0 = time.monotonic()
    raw, why, forming, fetched = DA.frames(service.broker, item, now)
    t1 = time.monotonic()
    # Relative strength against NIFTY 50 for shares and other indices; none for NIFTY 50 itself or crude oil.
    bench = DA.benchmark(service.broker, DA.NIFTY, now) if kind == 'share' or (kind == 'index' and _norm(nse) not in NIFTY_NAMES) else None
    sector_bench = None
    if sec:
        try:
            sitem = service._lookup(sec)
            sector_bench = DA.benchmark(service.broker, sitem, now) if sitem else None
        except Exception:
            sector_bench = None
    dlv = DA.panel_delivery(service.root, [nse, symbol, item.get('symbol')]) if kind == 'share' else (None, None)
    live = DA.market_open(now, holidays, item)
    close = DA.hours(item, now.date())[1]
    t2 = time.monotonic()
    out = build(raw, why, forming, info, now, live, bench, sector_bench, dlv, close)
    t3 = time.monotonic()
    if kind in ('index', 'commodity'):
        out.update(option_cards(service, item, kind, out.get('plans') or [], raw, now, close, live, _norm))
    out.update(symbol=nse, name=info.get('name') or item.get('symbol'), kind=kind, sector_index=sec, expiry=info.get('expiry'),
               notes=fetched['notes'], timing=dict(candles=round(t1-t0, 1), benchmarks=round(t2-t1, 1), analysis=round(t3-t2, 1),
                                                   options=round(time.monotonic()-t3, 1), requests=fetched['seconds']))
    return out


def option_cards(service, item, kind, plans, raw, now, close, live, norm):
    """CE/PE suggestions at the ATM strike for the intraday and swing plans of an index or Crude Oil (insights/technical/options.py)."""
    from insights.technical import options as OPT
    spot = next((float(raw[t].close.iloc[-1]) for t in ('1m', '5m', '15m', '1h', 'daily') if raw.get(t) is not None and len(raw[t])), None)
    try:
        import data as legacy
        master = getattr(legacy, '_MASTER', None)
    except Exception:
        master = None
    try:
        cards, note = OPT.suggest(service.broker, item, kind, plans, spot, now, norm, master, close, live, getattr(service, 'root', None))
    except Exception:
        cards, note = [], 'The option suggestion could not be built just now; try Refresh.'
    return dict(options=cards, options_note=note, underlying_id=str(item.get('id') or '') or None, underlying_segment=item.get('segment'))


NIFTY_NAMES = {'NIFTY', 'NIFTY50'}
# What people type -> the names Dhan's instrument list uses.
ALIASES = {'NIFTY50': ('NIFTY', 'NIFTY 50'), 'NIFTY': ('NIFTY', 'NIFTY 50'), 'BANKNIFTY': ('BANKNIFTY', 'NIFTY BANK'),
           'NIFTYBANK': ('BANKNIFTY', 'NIFTY BANK'), 'FINNIFTY': ('FINNIFTY', 'NIFTY FIN SERVICE', 'NIFTY FINANCIAL SERVICES'),
           'NIFTYFINANCIALSERVICES': ('FINNIFTY', 'NIFTY FINANCIAL SERVICES'), 'MIDCPNIFTY': ('MIDCPNIFTY', 'NIFTY MIDCAP SELECT'),
           'NIFTYMIDCAPSELECT': ('MIDCPNIFTY', 'NIFTY MIDCAP SELECT'), 'SENSEX': ('SENSEX',)}
CRUDE_NAMES = {'CRUDE', 'CRUDEOIL', 'CRUDEOILMCX', 'MCXCRUDE'}


def resolve(service, symbol, now, norm):
    if not isinstance(symbol, str) or not 0 < len(symbol.strip()) <= 40:
        raise ValueError('Enter an NSE symbol such as RELIANCE, an index such as NIFTY, or CRUDEOIL.')
    key = norm(symbol)
    if key in CRUDE_NAMES:
        from insights.analyse_workflow import find
        item = find(service, 'CRUDEOIL', now)
        if item is None:
            raise ValueError('The MCX Crude Oil future was not found in today\'s Dhan contract list.')
        return item
    item = None
    for name in ALIASES.get(key, ()):
        item = service._lookup(name)
        if item is not None:
            break
    if item is None:
        item = service._lookup(symbol.strip())
    if item is None and getattr(service, 'nifty500', None) is not None:
        members, _ = service.nifty500.resolve(now)
        matches = [x for x in members if key in (norm(x.get('symbol', '')), norm(x.get('ticker', '')))]
        if len({(x['segment'], str(x['id'])) for x in matches}) == 1:
            item = matches[0]
    if item is None:
        # Any other NSE share: the evening build's symbol -> Dhan id list (about 3,000 shares, the one the 09:30 lists use).
        # QUICKHEAL, 44% above its 20-day average on 21 Dec 2026, could not be opened anywhere else in the app.
        try:
            from insights.smart_money import engine as SME
            ids = SME.ids(getattr(service, 'root', None) or '')
        except Exception:
            ids = {}
        hit = next((s for s in ids if norm(s) == key), None)
        if hit:
            item = dict(segment='NSE_EQ', id=str(ids[hit]), kind='stock', instrument='EQUITY', symbol=hit, ticker=hit,
                        exchange='NSE', source='evening share list')
    if item is None or item.get('kind') == 'volatility':
        raise ValueError(f'{symbol.strip().upper()} was not found in the Dhan instrument list. Try an NSE symbol (RELIANCE), an index '
                         '(NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY, SENSEX, NIFTY IT) or CRUDEOIL.')
    return item
