"""The plan for the next session of NIFTY or SENSEX, as a trader writes it the evening before and finishes before the open.

What is tested (model.py, study.py): the chance of a higher close once the world's night is known, the range, the likely opening, how often a level is touched, what follows a gap.
What is read (the app's own engines, the same as on the other tabs): trends on every timeframe, trendlines, channels, patterns, Fibonacci, smart money structure, market phase,
momentum, averages, the last candle, divergences, breadth, options, futures, FII and DII, the world. Each says up, down or neither. Together they are the picture of the market,
not a forecast: on past sessions technical signs alone did not tell the next day's direction, and the page says so."""
from __future__ import annotations

import math
from datetime import date, datetime, time as dtime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from insights.config import IST
from insights.nextday import levels as L, model as M, world as W

TITLE = dict(NIFTY='NIFTY 50', SENSEX='SENSEX')
STEP = dict(NIFTY=500, SENSEX=1000)
NEW_YORK = ZoneInfo('America/New_York')
SURE = .55                                      # a chance from which a side is called
TESTED = dict(
    line='the morning call was right on 62% of the last 13 months\' days (a guess: 49%), the call after the US session on 58%. In the evening before, and after the open, there is no edge.',
    text='Fitted on sessions of 2011 to November 2025; each year from 2014 was told only from the years before it, then December 2025 to December 2026 was read once. The same for both indices within a '
         'point or two. The touch chances come from how far past days went.',
    rows=[dict(name='Close higher or lower, told at 9:00', earlier='63% right; a guess 53%', later='62%; 49%', said='an edge; most of it is the opening gap'),
          dict(name='The same after the US session, Asia still closed', earlier='59%; 53%', later='58%; 49%', said='a smaller edge'),
          dict(name='The same in the evening before', earlier='53%; 53%', later='46%; 49%', said='no edge: no direction is called'),
          dict(name='Close above or below the OPENING price', earlier='53%; 53%', later='51%; 51%', said='no edge: after the open use Index Options'),
          dict(name='Expected range for the day (made to hold 80%)', earlier='held on 81% of days', later='74%', said='holds, a little less often lately'),
          dict(name='Side of an opening gap of 0.2% or more', earlier='89% right at 9:00', later='84%', said='reliable'),
          dict(name='"Usually between" for the opening price (made to hold 80%)', earlier='set on these years', later='held on 61 to 69% of days', said='too narrow lately: expect it to open outside on one day in three')])
READ = dict(EVENING='from the close only: the world\'s night is not known yet', NIGHT='with the US session, yields and crude; Asia has not opened yet',
            MORNING='with the US session and how Tokyo and Hong Kong opened')


def _f(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def _n(x, d=0):
    """Indian digit groups: 125430.5 -> 1,25,430.5"""
    if not _f(x):
        return '—'
    text = f'{abs(x):.{d}f}'
    whole, _, rest = text.partition('.')
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts = []
        while head:
            parts.insert(0, head[-2:])
            head = head[:-2]
        whole = ','.join(parts+[tail])
    return ('-' if x < 0 else '')+whole+('.'+rest if rest else '')


def said(d):
    d = date.fromisoformat(str(d)[:10])
    return f'{d:%A} {d.day} {d:%B}'


# ------------------------------------------------------------------------------------------------------------- what is known
def finished(markets, now):
    """The candles that are over at `now`. A US day ends at 16:15 New York time, an Indian one at 15:35; of Asia only the opening price of a running day is used."""
    out, ny, here = {}, now.astimezone(NEW_YORK), now.astimezone(IST)
    for k, x in markets.items():
        if k in ('NIKKEI', 'HANGSENG'):
            out[k] = x
            continue
        t, end = (here, dtime(15, 35)) if k in ('NIFTY', 'SENSEX', 'BANKNIFTY', 'VIX') else (ny, dtime(16, 15))
        out[k] = x[x.index < pd.Timestamp(t.date())] if t.time() < end else x[x.index <= pd.Timestamp(t.date())]
    return out


def reading(row, markets, day):
    """EVENING, NIGHT or MORNING: how much of the night is in the data. A US holiday adds nothing, so it stays EVENING."""
    asia = any(np.isfinite(row.get(k, np.nan)) for k in M.ASIA)
    return 'MORNING' if asia else 'NIGHT' if np.isfinite(row.get('spx', np.nan)) else 'EVENING'


def patch(x, own):
    """The app's own candles of the last sessions (Dhan) over the public ones: the last day is often missing there for an hour or two."""
    if own is None or not len(own):
        return x
    own = own[['open', 'high', 'low', 'close']].astype(float).copy()
    own.index = pd.DatetimeIndex([pd.Timestamp(str(d)[:10]) for d in own.index])
    own = own[~own.index.duplicated(keep='last')].iloc[-10:]
    if x is None or not len(x):
        return own
    return pd.concat([x[~x.index.isin(own.index)], own]).sort_index()


# ------------------------------------------------------------------------------------------------------------ the tested part
def forecast(name, markets, day, fit=None, us_over=False):
    """Everything model.json says about the session `day` from finished candles. us_over: the New York session after the Indian close should be over by now."""
    fit = (fit or M.load())['index'][name]
    x = markets[name]
    f, v = M.known(name, markets)
    row = M.before(f, v, markets, len(x)-1, pd.Timestamp(day))
    close, when = float(x.close.iloc[-1]), reading(row, markets, day)
    s = M.sigma(fit['size'], {k: row[k] for k in M.SIZE})
    if s is None:                                                     # no India VIX: the size from the candles alone
        s = float(np.exp(np.mean([row[k] for k in ('v1', 'v5', 'v22')])))
    part = fit[when]

    def p(target):
        q = part[target]
        return float(M.chance(np.asarray(q['w']), M.table(pd.DataFrame([row]), q['names']))[0])
    k = fit['size']['k80']
    out = dict(reading=when, reading_text=READ[when], close=round(close, 2), size=s, size_pct=round(100*s, 2), range=dict(low=round(close*math.exp(-k*s), 2), high=round(close*math.exp(k*s), 2)))
    if when == 'EVENING':                                            # no edge in the test: the plain share of past days
        up, down = fit['EVENING']['up']['base'], fit['EVENING']['down']['base']
        text = ('The US market had no session since our close (holiday), so nothing new is known. The call comes on the morning of the session, after Asia has opened (from about 7:30).' if us_over else
                'From the close alone, past sessions could not be told apart. The first call comes when the US session is over (about 2:30 at night), the better one after Asia has opened (from about 7:30).')
        out.update(call=dict(side=None, word='No direction call yet', chance=None, text=text),
                   days=dict(up=round(100*up), side=round(100*(1-up-down)), down=round(100*down), usual=True), open=None, why=[])
    else:
        cc, up, down = p('cc'), p('up'), p('down')
        total = max(1., up+down)
        up, down = up/total, down/total
        side = 1 if cc >= SURE else -1 if cc <= 1-SURE else 0
        right = dict(MORNING='about 6 of 10 such calls were right', NIGHT='somewhat fewer than 6 of 10 such calls were right')[when]
        o = part['open']
        gap = float(o['w'][0]+M.table(pd.DataFrame([row]), o['names'])[0]@np.asarray(o['w'][1:]))
        out.update(call=dict(side=side, chance=round(100*cc), word={1: 'Higher close more likely', -1: 'Lower close more likely', 0: 'No clear side'}[side],
                             text=f'Chance of a close above {_n(close)}: {100*cc:.0f}%. '+(f'In the test {right}.' if side else 'That is close to a coin toss: let the open decide.')),
                   days=dict(up=round(100*up), side=max(0, 100-round(100*up)-round(100*down)), down=round(100*down), usual=False),
                   open=dict(price=round(close*math.exp(gap*s), 2), pct=round(100*(math.exp(gap*s)-1), 2), low=round(close*math.exp((gap+o['low'])*s), 2), high=round(close*math.exp((gap+o['high'])*s), 2)),
                   why=[dict(name=M.TEXT[k], push=v) for k, v in M.why(part['cc'], row, part['cc']['names'])])
        g = M.gap_name(gap*s, s)
        if g:
            x = fit['gaps'][g]
            out['gap'] = dict(name=g, filled=round(100*x['filled']), went_on=round(100*x['went_on']), n=x['n'])
    return out, fit


# ------------------------------------------------------------------------------------------------------------------ the picture
def _say(key, title, side, text, more=()):
    return dict(key=key, title=title, side=side, text=text, more=[m for m in more if m])


WAY = {'Up': 1, 'Down': -1}


def technicals(t):
    """The Technical Analysis of the app in the words of a plan."""
    out, tf = [], {f['tf']: f for f in t.get('timeframes', [])}
    weight = dict(monthly=1, weekly=2, daily=2, **{'4h': 1.5, '1h': 1})
    have = [(k, tf[k]) for k in weight if k in tf]
    if have:
        total = sum(weight[k]*WAY.get(f['trend'], 0) for k, f in have)
        words = ', '.join(f"{k} {str(f['trend']).lower()}" for k, f in have)
        out.append(_say('trend', 'Trend on every timeframe', 1 if total >= 2.5 else -1 if total <= -2.5 else 0, words[0].upper()+words[1:]+'.', [f"{k}: {f['outlook']}; support {_n(f['support'])}, resistance {_n(f['resistance'])}" for k, f in have]))
    smc = (t.get('smc') or {}).get('daily') or {}
    st = smc.get('structure') or {}
    if st:
        ev = (st.get('events') or [])
        last = max(ev, key=lambda e: str(e.get('when')), default=None)
        a, b = WAY.get(st.get('external'), 0), WAY.get(st.get('internal'), 0)
        words = f"Daily structure {str(st.get('external')).lower()}, inner swings {str(st.get('internal')).lower()}."
        if last:
            words += f" Last break: {last['kind']} {'up' if last['dir'] == 'up' else 'down'} at {_n(last['level'])} on {str(last['when'])[8:10]}/{str(last['when'])[5:7]}."
        liq = smc.get('liquidity') or {}
        out.append(_say('smc', 'Smart money structure', a if a == b else 0, words, ['Stops above: '+', '.join(_n(x) for x in (liq.get('bsl') or [])[:3]) if liq.get('bsl') else None, 'Stops below: '+', '.join(_n(x) for x in (liq.get('ssl') or [])[:3]) if liq.get('ssl') else None]))
    z = t.get('zones') or {}
    buy, sell = z.get('Buy zone') or {}, z.get('Sell zone') or {}
    if buy or sell:
        out.append(_say('zones', 'Demand and supply zones', 0, '; '.join(x for x in (f"Buyers' zone {_n(buy['low'])} to {_n(buy['high'])} ({str(buy.get('kind')).lower()})" if buy.get('low') else '', f"sellers' zone {_n(sell['low'])} to {_n(sell['high'])} ({str(sell.get('kind')).lower()})" if sell.get('low') else '') if x)+'.'))
    ph, pw = t.get('phase') or {}, t.get('phase_weekly') or {}
    if ph.get('phase'):
        out.append(_say('phase', 'Market phase', 1 if ph.get('bullish') else -1 if ph.get('bullish') is False else 0, f"Daily: {ph['phase'].lower()}"+(f"; weekly: {pw['phase'].lower()}." if pw.get('phase') else '.'), [ph.get('confirm'), ph.get('next')]))
    rows = {r['name']: r for r in ((t.get('indicators') or {}).get('daily') or {}).get('rows', [])}
    ma = [(n, rows.get(f'EMA {n}') or {}) for n in (21, 50, 200)]
    if any(r.get('value') for _, r in ma):
        above = [n for n, r in ma if 'above' in str(r.get('read'))]
        out.append(_say('averages', 'Moving averages', 1 if len(above) == 3 else -1 if not above else 0, 'Above the '+(', '.join(f'EMA {n}' for n in above) if above else 'none of EMA 21, 50, 200')+('; below the '+', '.join(f'EMA {n}' for n, _ in ma if n not in above) if 0 < len(above) < 3 else '')+'.',
                        [f'EMA {n}: {_n(r.get("value"))}' for n, r in ma if r.get('value')]+([f"Supertrend {_n(rows['Supertrend 10/3']['value'])}: {rows['Supertrend 10/3']['read']}"] if rows.get('Supertrend 10/3') else [])))
    rsi, macd, adx = rows.get('RSI 14') or {}, rows.get('MACD 12/26/9') or {}, rows.get('ADX 14 / +DI / -DI') or {}
    if _f(rsi.get('value')):
        hist, v = (macd.get('value') or {}).get('hist'), rsi['value']
        side = 1 if v >= 55 and (hist or 0) > 0 else -1 if v <= 45 and (hist or 0) < 0 else 0
        out.append(_say('momentum', 'Momentum', side, f"RSI {v:.0f} ({rsi.get('read')}); MACD: {str(macd.get('read') or 'not known').lower()}.", [f"ADX: {adx.get('read')}" if adx.get('read') else None, f"Stochastic RSI: {(rows.get('Stochastic RSI') or {}).get('read')}" if rows.get('Stochastic RSI') else None]))
    dv = [d for d in t.get('divergences') or [] if d.get('timeframe') in ('daily', '4h', '1h', '30m', '15m')]
    if dv:
        up = sum(1 if d['bullish'] else -1 for d in dv)
        out.append(_say('divergence', 'Divergences', (up > 0)-(up < 0), '; '.join(f"{d['kind']} on {d['indicator']}, {d['timeframe']}" for d in dv[:3])+'.'))
    b = (t.get('breakouts') or {}).get('daily')
    if b and (b.get('bars_ago') or 0) <= 5:
        out.append(_say('breakout', 'Breakouts and traps', -b['side'] if b.get('failed') else b['side'], f"{b['type']} at {_n(b['level'])}, {b['bars_ago']} session{'s' if b['bars_ago'] != 1 else ''} ago."))
    return out


def lines(daily, hourly, close, s):
    """Trendlines, channels, patterns and Fibonacci from the app's drawings, projected to the next candle. A line further than three expected moves away says nothing about tomorrow."""
    say, items = [], []
    near = lambda p: _f(p) and p > 0 and abs(math.log(p/close)) <= 3*s
    for name, d in (('daily', daily), ('hourly', hourly)):
        words, side = [], 0
        for x in (d or {}).get('drawings') or []:
            status, kind = str(x.get('status') or ''), x.get('type')
            if kind == 'trendline' and near(x.get('next_value')):
                short = str(x['name']).split(' (')[0].lower()
                items.append((x['next_value'], f'{name} {short}', 'line'))
                broken = status.startswith('BROKEN')
                words.append(f"{short} at {_n(x['next_value'])} ({'broken' if broken else 'intact'})")
                rising_support = 'support' in short or x.get('direction', 0) < 0                # the break direction of an intact support line is down
                side += (-1 if rising_support else 1) if broken else 0
            elif kind == 'channel' and isinstance(x.get('breakout_level'), dict):
                if not near(x['breakout_level'].get('up')) and not near(x['breakout_level'].get('down')):
                    continue
                for way in ('up', 'down'):
                    if _f(x['breakout_level'].get(way)):
                        items.append((x['breakout_level'][way], f"{name} channel {'top' if way == 'up' else 'bottom'}", 'line'))
                words.append(f"{str(x['name']).split(' (')[0].lower()} {_n(x['breakout_level'].get('down'))} to {_n(x['breakout_level'].get('up'))}")
            elif kind == 'fibonacci' and name == 'daily':
                found = [(v['price'], v['label']) for v in x.get('levels') or [] if _f(v.get('price'))]
                items += [(p, f'Fibonacci {label}', 'fib') for p, label in found]
                say.append(_say('fib', 'Fibonacci', 0, f"Last daily leg {'up' if x.get('direction', 0) > 0 else 'down'}: "+', '.join(f'{label} at {_n(p)}' for p, label in found[:5])+'.'))
            elif kind in ('pattern', 'harmonic') and status:
                words.append(f"{str(x['name']).split(' (')[0]}: {status.lower()}")
        if d:
            text = '; '.join(words[:4]) or f'no {name} line or channel near the price'
            say.append(_say('lines-'+name, f'Trendlines and channels, {name}', (side > 0)-(side < 0), text[0].upper()+text[1:]+'.', words[4:10]))
    return say, items


def candle(day, before):
    """The last daily candle in words."""
    o, h, l, c = (float(day[k]) for k in ('open', 'high', 'low', 'close'))
    size, body = max(h-l, 1e-9), c-o
    at, part = (c-l)/size, abs(body)/size
    po, pc, ph, pl = (float(before[k]) for k in ('open', 'close', 'high', 'low'))
    name, side = ('an up day' if body > 0 else 'a down day'), 0
    if h < ph and l > pl:
        name = 'an inside day: smaller than the day before, often the calm before a move'
    elif body > 0 > pc-po and c >= po and o <= pc:
        name, side = 'a bullish engulfing candle', 1
    elif body < 0 < pc-po and c <= po and o >= pc:
        name, side = 'a bearish engulfing candle', -1
    elif part < .15:
        name = 'a doji: buyers and sellers were even'
    elif at > .7 and part < .4:
        name, side = 'a hammer: sellers were turned back', 1
    elif at < .3 and part < .4:
        name, side = 'a shooting star: buyers were turned back', -1
    elif part > .6:
        side = 1 if body > 0 else -1
        name = 'a strong up day that closed near its high' if body > 0 else 'a strong down day that closed near its low'
    return _say('candle', 'The last candle', side, f'{name[0].upper()+name[1:]}. High {_n(h)}, low {_n(l)}, close {_n(c)} ({100*at:.0f}% up in the day\'s range).')


def options(x):
    """The option chain and the future after the close."""
    out, items = [], []
    c, fut = x.get('chain') or {}, x.get('futures') or {}
    if c.get('available'):
        walls, pcr, bias, atm = c.get('walls') or {}, c.get('pcr') or {}, c.get('bias') or {}, c.get('atm_view') or {}
        calls = [w for w in walls.get('max_call_oi') or [] if w['strike'] >= (x.get('spot') or 0)][:2]
        puts = [w for w in walls.get('max_put_oi') or [] if w['strike'] <= (x.get('spot') or 9e9)][:2]
        items += [(w['strike'], 'most calls written', 'wall') for w in calls[:1]]+[(w['strike'], 'many calls written', 'pivot') for w in calls[1:]]
        items += [(w['strike'], 'most puts written', 'wall') for w in puts[:1]]+[(w['strike'], 'many puts written', 'pivot') for w in puts[1:]]
        if _f(c.get('max_pain')):
            items.append((c['max_pain'], 'max pain', 'pain'))
        score = bias.get('score') or 0
        words = f"Expiry {x.get('expiry')}: resistance at {_n(calls[0]['strike']) if calls else '—'} (calls), support at {_n(puts[0]['strike']) if puts else '—'} (puts), put-call ratio {pcr.get('oi')}, max pain {_n(c.get('max_pain'))}."
        out.append(_say('options', 'Option chain', 1 if score >= .15 else -1 if score <= -.15 else 0, words,
                        [f"Options price a move of ±{_n(atm.get('move_straddle'))} points until expiry ({atm.get('days')} days); at-the-money volatility {atm.get('iv')}%." if atm.get('available') else None, (c.get('migration') or {}).get('text')]))
    if fut.get('available'):
        d = fut.get('day') or {}
        out.append(_say('futures', 'Index future', (d.get('bias', 0) > 0)-(d.get('bias', 0) < 0), f"{d.get('label')}: price {d.get('price_pct'):+.2f}%, open interest {d.get('oi_pct'):+.1f}%."+(f" The future stands {_n(fut.get('basis'), 0)} points {'above' if fut.get('basis', 0) >= 0 else 'below'} the index." if _f(fut.get('basis')) else '') if _f(d.get('price_pct')) and _f(d.get('oi_pct')) else str(d.get('label'))))
    return out, items


def money(service, now):
    """FII and DII: cash, and their positions in index futures and options."""
    out = []
    try:
        obs = service.tab_evidence_store.observations('MARKET', now) if hasattr(service, 'tab_evidence_store') else service.tab_sources.store.observations('MARKET', now)
        fii, dii = (obs.get('fii_net_cr') or {}).get('value'), (obs.get('dii_net_cr') or {}).get('value')
        if _f(fii) and _f(dii):
            out.append(_say('cash', 'FII and DII in shares', (fii > 500)-(fii < -500), f"FII {'bought' if fii >= 0 else 'sold'} ₹{_n(abs(fii))} crore, DII {'bought' if dii >= 0 else 'sold'} ₹{_n(abs(dii))} crore on {said(str(obs['fii_net_cr']['asof']))}."))
    except Exception:
        pass
    try:
        t = service.participant_trend(now)
        rows = {r['participant']: r['impact'] for r in t.get('rows') or []}
        words = ', '.join(f"{k} {'up' if v['way'] > 0 else 'down' if v['way'] < 0 else 'neither'}" for k, v in rows.items())
        both = rows.get('FII', {}).get('way', 0)+rows.get('Pro', {}).get('way', 0)
        out.append(_say('positions', 'Futures and options positions', (both > 1)-(both < -1), f"Changes of {said(t['date'])} lean: {words}.", ['FII and professionals on one side, retail on the other, is the usual pattern.']))
    except Exception:
        pass
    return out


def breadth(service, name):
    """How the members of the index stand: from NSE's member list and the evening table."""
    try:
        rows = {r['symbol']: r for r in service.strong.table().get('rows', [])}
        mine = [rows[s] for s, _ in service.expiry.breadth.lists().get('NIFTY', []) if s in rows]
    except Exception:
        return None
    if len(mine) < 35:
        return None
    up, above = sum((r.get('change') or 0) > 0 for r in mine), sum(1 for r in mine if _f(r.get('sma50')) and r['close'] > r['sma50'])
    pct = 100*above/len(mine)
    return _say('breadth', 'Breadth', 1 if pct >= 60 and up*2 >= len(mine) else -1 if pct <= 40 and up*2 <= len(mine) else 0,
                f"{up} of {len(mine)} NIFTY 50 shares rose; {above} stand above their 50-day average."+(' (For the SENSEX the NIFTY 50 shares stand in.)' if name == 'SENSEX' else ''))


def around(markets, raw, last, day, now):
    """The world table: each market's last price and its change since the Indian close."""
    rows = []
    for k, title in W.NAMES.items():
        x = raw.get(k)
        if x is None or not len(x):
            continue
        asia = k in ('NIKKEI', 'HANGSENG')
        ch = W.asia_open(x, day) if asia else W.since_close(markets.get(k), last, day)
        before = float(x.close.iloc[-2]) if len(x) > 1 else float('nan')
        rows.append(dict(key=k, name=title, price=round(float(x.close.iloc[-1]), 2), day=str(x.index[-1].date()), day_pct=round(100*(float(x.close.iloc[-1])/before-1), 2) if before else None,
                         since=round(ch, 2) if np.isfinite(ch) else None, what='opening' if asia else 'since our close'))
    return rows


def world_view(rows):
    w = {'SPX': 2, 'NASDAQ': 1, 'NIKKEI': 1, 'HANGSENG': 1.5, 'CRUDE': -.5, 'US10Y': -.5, 'USVIX': -.3}
    got = [(r, w[r['key']]) for r in rows if r['key'] in w and _f(r['since'])]
    if not got:
        return _say('world', 'World markets', 0, 'Nothing new since the Indian close yet.')
    scale = dict(USVIX=6, US10Y=1.5, CRUDE=1.5)
    total = sum(v*max(-2., min(2., r['since']/scale.get(r['key'], .6))) for r, v in got)
    return _say('world', 'World markets', 1 if total >= 1.5 else -1 if total <= -1.5 else 0, ', '.join(f"{r['name']} {r['since']:+.2f}%" for r, _ in got)+' since the Indian close.')


def volatility(markets, fc, name):
    v = markets.get('VIX')
    if v is None or len(v) < 60:
        return None
    now, past = float(v.close.iloc[-1]), v.close.iloc[-250:]
    place = round(100*float((past <= now).mean()))
    word = 'calm' if place <= 30 else 'nervous' if place >= 70 else 'usual'
    return _say('vix', 'India VIX and the size of the day', 0, f"India VIX {now:.2f} ({100*(now/float(v.close.iloc[-2])-1):+.1f}%), higher than on {place}% of the last year's days: {word}. A usual move now is ±{fc['size_pct']:.2f}%, about {_n(fc['close']*fc['size'])} points.")


def events(service, day, now):
    """Scheduled events from now to the end of the session, and the expiry."""
    try:
        end = datetime.combine(day, dtime(15, 30), IST).timestamp()
        return [dict(at=datetime.fromtimestamp(x['at'], IST).strftime('%d %b %H:%M'), title=x['title']) for x in service.event_center.snapshot().get('events', []) if now.timestamp() <= x['at'] <= end][:6]
    except Exception:
        return []


# ---------------------------------------------------------------------------------------------------------------------- the plan
def scenarios(fc, above, below, s):
    """Three ways the day can go, each with its level, its targets and where it is wrong."""
    up, dn = L.key(above, s), L.key(below, s)
    days = fc['days']
    name = lambda x: f"{_n(x['price'])} ({', '.join(x['names'][:2])})"

    def after(rows, first):
        rest = [x for x in rows if abs(x['distance_pct']) > abs(first['distance_pct'])]
        return [dict(price=x['price'], chance=x['chance'], names=x['names'][:2]) for x in rest[:3]]
    out = []
    if up:
        out.append(dict(key='up', title='Up day', share=days['up'], trigger=f"A 15-minute candle closes above {name(up)}", level=up['price'], targets=after(above, up), wrong=f"A 15-minute close back under {_n(up['price'])}"))
    if up and dn:
        out.append(dict(key='side', title='Sideways day', share=days['side'], trigger=f"It stays between {_n(dn['price'])} and {_n(up['price'])}", level=None, targets=[], wrong='A 15-minute close outside. Option buyers lose to time decay on such a day.'))
    if dn:
        out.append(dict(key='down', title='Down day', share=days['down'], trigger=f"A 15-minute candle closes below {name(dn)}", level=dn['price'], targets=after(below, dn), wrong=f"A 15-minute close back above {_n(dn['price'])}"))
    return out


def steps(fc, above, below, s, expiry_today):
    """What to do in the first minutes."""
    up, dn, o = L.key(above, s), L.key(below, s), fc.get('open')
    out = []
    if o and abs(o['pct']) >= .1:
        g = fc.get('gap')
        out.append(f"Likely opening near {_n(o['price'])} ({o['pct']:+.2f}%), usually between {_n(o['low'])} and {_n(o['high'])}."+(f" After a gap like this the last close ({_n(fc['close'])}) was traded again on {g['filled']}% of days, and the day closed beyond its open on {g['went_on']}%: do not chase the gap." if g else ''))
    elif o:
        out.append(f"Likely a flat opening near {_n(o['price'])}.")
    else:
        out.append('The likely opening is worked out when the US session is over, and again when Asia has opened.')
    if up and dn:
        out.append(f"Mark {_n(dn['price'])} and {_n(up['price'])}. Between them there is no trade: wait for a 15-minute close outside.")
    out.append('No trade in the first 15 minutes. After the open no sign of this page tells the direction: take a trade only when the plan on Index Options says CONFIRMED.')
    out.append(f"The day usually stays between {_n(fc['range']['low'])} and {_n(fc['range']['high'])} (so it was on 8 of 10 past days, a little less often in the last year). A target outside it needs an unusual day.")
    if expiry_today:
        out.append('It is an expiry day: no option is bought (your rule).')
    return out


def build(service, name, day, now, markets, raw, own=None, full=True):
    """The whole report. markets: finished candles; raw: as received (for the world table); own: dict(daily, five, technical, options, lines1d, lines1h) from the app's engines."""
    own = own or {}
    last_day = markets[name].index[-1]
    over = now.astimezone(NEW_YORK) >= datetime.combine(last_day.date(), dtime(16, 15), NEW_YORK)
    fc, fit = forecast(name, markets, day, us_over=over)
    x, s = markets[name], fc['size']
    last, before, close = x.iloc[-1], x.iloc[-2], fc['close']
    pv = L.pivots(float(last.high), float(last.low), float(last.close))
    items = [(pv[k], k, 'pivot') for k in ('R1', 'S1', 'R2', 'S2', 'R3', 'S3')]+[(pv['P'], 'pivot', 'pivot')]
    items += [(float(last.high), "last session's high", 'PDH'), (float(last.low), "last session's low", 'PDL')]
    items += [(r, f'round {_n(r)}', 'round') for r in L.rounds(close, STEP[name])]
    for n in (20, 50, 200):
        items.append((float(x.close.ewm(span=n, adjust=False).mean().iloc[-1]), f'{n}-day average', 'ema'))
    week = x[x.index >= x.index[-1]-pd.Timedelta(days=x.index[-1].weekday())] if pd.Timestamp(day).isocalendar()[1] != x.index[-1].isocalendar()[1] else x[(x.index < x.index[-1]-pd.Timedelta(days=x.index[-1].weekday()))].iloc[-5:]
    if len(week):
        items += [(float(week.high.max()), "last week's high", 'PWH'), (float(week.low.min()), "last week's low", 'PWL')]
    first = pd.Timestamp(day).replace(day=1)
    month = x[(x.index < first) & (x.index >= first-pd.DateOffset(months=1))]
    if len(month) > 10:
        items += [(float(month.high.max()), "last month's high", 'PMH'), (float(month.low.min()), "last month's low", 'PML')]
    looks, missing = [], []
    t = own.get('technical')
    if t:
        looks += technicals(t)
        for side, word in (('bsl', 'stops above'), ('ssl', 'stops below')):
            items += [(p, word, 'liquidity') for p in (((t.get('smc') or {}).get('daily') or {}).get('liquidity') or {}).get(side, [])[:3]]
        for k, word in (('Buy zone', "buyers' zone"), ('Sell zone', "sellers' zone")):
            z = (t.get('zones') or {}).get(k) or {}
            if z.get('low'):
                items.append((z['high'] if k == 'Buy zone' else z['low'], word, 'zone'))
    elif full:
        missing.append('the technical analysis')
    if own.get('lines1d') or own.get('lines1h'):
        say, more = lines(own.get('lines1d'), own.get('lines1h'), close, s)
        looks, items = looks+say, items+more
    elif full:
        missing.append('trendlines')
    looks.append(candle(last, before))
    looks.append(_say('cpr', 'Pivot and CPR', 1 if close > pv['TC'] else -1 if close < pv['BC'] else 0, f"Central range {_n(pv['BC'])} to {_n(pv['TC'])} ({pv['width']:.2f}% wide). The close is {'above' if close > pv['TC'] else 'below' if close < pv['BC'] else 'inside'} it. R1 {_n(pv['R1'])}, S1 {_n(pv['S1'])}."))
    expiry_today = False
    if own.get('options'):
        say, more = options(own['options'])
        looks, items = looks+say, items+more
        expiry_today = str(own['options'].get('expiry')) == str(day)
    elif full:
        missing.append('the option chain')
    if full:
        looks += money(service, now)
        looks.append(breadth(service, name))
    looks.append(volatility(markets, fc, name))
    bank = markets.get('BANKNIFTY')
    if bank is not None and bank.index[-1] == x.index[-1]:
        a, b = 100*(float(bank.close.iloc[-1])/float(bank.close.iloc[-2])-1), 100*(close/float(before.close)-1)
        looks.append(_say('bank', 'Bank Nifty', (a-b > .3)-(a-b < -.3), f"Bank Nifty {a:+.2f}% against {b:+.2f}% for the {TITLE[name]}: banks {'led' if a-b > .1 else 'held it back' if a-b < -.1 else 'moved with it'}."))
    rows = around(markets, raw, x.index[-1], day, now)
    looks.append(world_view(rows))
    looks = [v for v in looks if v]
    above, below = L.ladder(close, s, fit['size'], items)
    order = ('trend', 'lines-daily', 'lines-hourly', 'smc', 'zones', 'phase', 'averages', 'momentum', 'candle', 'divergence', 'breakout', 'cpr', 'fib', 'options', 'futures', 'positions', 'cash', 'breadth', 'bank', 'vix', 'world')
    looks.sort(key=lambda v: order.index(v['key']) if v['key'] in order else 99)
    gift = None
    try:
        g = (service.tab_sources.store.observations('MARKET', now) or {}).get('gift_nifty') if name == 'NIFTY' and full else None
        if g and _f(g.get('value')):
            gift = dict(price=g['value'], asof=g['asof'], pct=round(100*(g['value']/close-1), 2))
    except Exception:
        pass
    return dict(name=name, title=TITLE[name], day=str(day), day_text=said(day), built=now.isoformat(timespec='seconds'), last=dict(day=str(x.index[-1].date()), day_text=said(x.index[-1].date()), open=round(float(last.open), 2), high=round(float(last.high), 2), low=round(float(last.low), 2), close=close,
                change=round(close-float(before.close), 2), change_pct=round(100*(close/float(before.close)-1), 2)), **{k: v for k, v in fc.items() if k != 'close'}, above=above, below=below, pivots={k: round(v, 2) for k, v in pv.items()},
                scenarios=scenarios(fc, above, below, s), steps=steps(fc, above, below, s, expiry_today), looks=looks, votes=dict(up=sum(v['side'] > 0 for v in looks), down=sum(v['side'] < 0 for v in looks), flat=sum(v['side'] == 0 for v in looks)),
                world=rows, gift=gift, events=events(service, day, now) if full else [], expiry_today=expiry_today, missing=missing, tested=TESTED)
