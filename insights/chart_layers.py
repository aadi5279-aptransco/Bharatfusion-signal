"""What is drawn over the candle and Renko charts: Smart Money Concepts and traps, from completed candles by fixed rules (technical/smc.py and
ai_dashboard/traps.py, the same as in the Technical Analysis and Stock Research tabs). Only the newest and nearest marks, so the candles stay readable.
Nothing here is a signal, and candles cannot show who traded."""
from __future__ import annotations

import logging

from insights.ai_dashboard import traps as TR
from insights.technical import smc as SMC, ta as TA

log = logging.getLogger(__name__)
EVENTS, SWEEPS, TRAPS, EACH = 8, 4, 6, 2
SHORT = {'Bullish order block': 'Order block', 'Bearish order block': 'Order block'}
NOTE = ('BOS: a close beyond the last swing with the trend. CHoCH: the first one against it. Order block: the last opposite candle before such a break. FVG: a gap '
        'between three candles. Sweep: a wick beyond a swing that closes back. Premium is the upper half of the last range, discount the lower. Traps: a '
        'breakout that failed within three candles.')


def read(f, tf='5m', share=False):
    """dict(smc, traps) for one chart; empty parts when there are too few candles or a part fails, so the chart itself never depends on them."""
    return dict(smc=_smc(f), traps=_traps(f, tf, share), note=NOTE)


def _traps(f, tf, share):
    try:
        r = TR.read(f, tf, share)
        return dict(rows=[{k: x[k] for k in ('kind', 'time', 'broke_at', 'level', 'grade', 'score', 'move_since_pct')} for x in r['traps'][-TRAPS:]], waiting=r['waiting'])
    except Exception as exc:
        log.warning('Chart traps failed (%s)', type(exc).__name__)
        return dict(rows=[], waiting=[])


def _smc(f):
    if f is None or len(f) < 60:
        return None
    try:
        g = TA.features(f.tail(600), False)
        m = SMC.analyse(g)
    except Exception as exc:
        log.warning('Chart SMC failed (%s)', type(exc).__name__)
        return None
    at = lambda i: int(g.index[int(i)].timestamp())
    price = float(g.close.iloc[-1])
    num = lambda v: round(float(v), 2)
    events = sorted([dict(e, scope='main') for e in m['events']]+[dict(e, scope='inner') for e in m['internal_events']], key=lambda e: (e['t'], e['scope'] == 'inner'))
    seen, rows = set(), []
    for e in reversed(events):                                     # the same break is often a wide and a narrow one: the wide one counts
        key = (e['t'], e['dir'])
        if key in seen:
            continue
        seen.add(key)
        main = next((x for x in events if x['t'] == e['t'] and x['dir'] == e['dir'] and x['scope'] == 'main'), e)
        rows.append(dict(kind=main['kind'], up=main['dir'] > 0, time=at(main['t']), since=at(main['swing']), level=num(main['level']), scope=main['scope']))
        if len(rows) == EVENTS:
            break

    def near(zones):
        out = []
        for side in (1, -1):
            ok = [z for z in zones if z['side'] == side and z.get('valid', True) and not z.get('filled') and (z['low'] <= price if side > 0 else z['high'] >= price)]
            ok.sort(key=lambda z: abs(price-(z['high'] if side > 0 else z['low'])))
            picked = []
            for z in ok:
                if all(z['high'] < p['low'] or z['low'] > p['high'] for p in picked):
                    picked.append(z)
                if len(picked) == EACH:
                    break
            out += picked
        return [dict(name=SHORT.get(z['type'], z['type'].replace('Bullish ', '').replace('Bearish ', '').capitalize() if 'FVG' not in z['type'] else 'FVG'), side='BUY' if z['side'] > 0 else 'SELL',
                     low=num(z['low']), high=num(z['high']), start=at(z['bar']), tested=bool(z.get('tested') or z.get('mitigated'))) for z in out]
    r = m['range']
    level = lambda x: x and dict(name=x['kind'], price=num(x['price']))
    return dict(trend='Up' if m['trend'] > 0 else 'Down' if m['trend'] < 0 else 'Not clear', inner='Up' if m['internal'] > 0 else 'Down' if m['internal'] < 0 else 'Not clear',
                events=rows[::-1], blocks=near(m['blocks']), gaps=near(m['fvgs']),
                sweeps=[dict(side=s['side'], level=num(s['level']), time=at(s['bar']), hunt=s['hunt']) for s in m['liquidity']['sweeps'][-SWEEPS:]],
                range=r and dict(high=num(r['high']), low=num(r['low']), middle=num(r['eq']), zone=r['zone']), strong=level(m['strong']), weak=level(m['weak']))
