"""Adds candle times and period levels to a picture reading, from the BharatSignal app (engine/link.py).

chart_link   whether the chart could be linked (symbol and timeframe the app knows) and why not
chart_map    the picture's candles matched to the app's: times, exact prices, a refined price scale (engine/coords.py)
levels       previous week / day, current day, opening range, previous month / quarter: values from the app, each with
             where it is drawn on the picture (y, from which candle) and whether it is inside the visible price range
"""
from __future__ import annotations

from datetime import datetime, timedelta

from . import config
from .coords import ChartMap, Map, app_symbol, app_timeframe, match

TF_SECONDS = {'1m': 60, '3m': 180, '5m': 300, '15m': 900, '30m': 1800, '1h': 3600, '4h': 14400, '1D': 86400,
              '1W': 7 * 86400, '1Mo': 31 * 86400}
FINISHED = ('previous_week', 'previous_day', 'previous_month', 'previous_quarter')


def _day_start(d):
    y, m, dd = (int(v) for v in str(d)[:10].split('-'))
    return int(datetime(y, m, dd, tzinfo=config.IST).timestamp())


def _x_from(cmap, group, x_left, app_times):
    """Where a level line starts: a finished period's levels from the first candle after it (last week's high is drawn
    across this week), today's from today's first candle. app_times: the app's candle times, which reach further left
    than the picture."""
    if not cmap.slots:
        return x_left, 'no candle dates: drawn across the whole chart'
    start = _day_start(group['last']) + 86400 if group['id'] in FINISHED else _day_start(group['first'])
    after = [t for t in app_times if t >= start]
    note = None
    if not after and group['id'] in FINISHED:       # the next session is not on the picture yet (before the open)
        after = [t for t in app_times if t >= _day_start(group['first'])]
        note = 'the next session has not started: drawn from the period itself'
    if not after:
        return None, 'starts after the last candle on the picture'
    if after[0] < cmap.slots[0]['t']:
        return x_left, note or 'starts before the first candle on the picture'
    hit = next((r for r in cmap.slots if r['t'] == after[0]), None)
    return (hit['x'], note) if hit else (None, 'starts after the last matched candle')


def link_reading(reading, parsed, link, *, opening=None):
    """Adds chart_link, chart_map and levels to `reading` in place; returns it."""
    opening = int(opening or config.OPENING_MINUTES)
    parsed = parsed if isinstance(parsed, dict) else {}
    scale_d = (reading.get('price_scale') or {}).get('map')
    if not scale_d:
        reading['chart_link'] = {'status': 'NOT LINKED', 'reason': 'No price scale on this picture.'}
        return reading
    sym, why_s = app_symbol(parsed.get('instrument'))
    tf, why_t = app_timeframe(parsed.get('timeframe'))
    state = {'status': 'LINKED', 'symbol': sym, 'timeframe': tf, 'app': getattr(link, 'url', None)}
    if link is None or not getattr(link, 'enabled', False):
        state.update(status='OFF', reason=getattr(link, 'why_off', None) or 'The link to the BharatSignal app is off.')
    elif why_s or why_t:
        state.update(status='NOT LINKED', reason=why_s or why_t)
    reading['chart_link'] = state
    insufficient = lambda why: {'status': 'DATA INSUFFICIENT', 'reason': why, 'groups': []}
    if state['status'] != 'LINKED':
        reading['levels'] = insufficient(state['reason'] + ' Period levels need the app (the picture shows no dates).')
        return reading

    candles = reading.get('candles') or {}
    items = candles.get('items') or []
    pitch = candles.get('pitch_px')
    scale = Map.from_dict(scale_d)
    pane = (reading.get('layout') or {}).get('price_pane') or [0, 0, 0, 0]
    x_left, top, x_right, bottom = pane
    got, err = link.candles(sym, tf, max(150, min(1000, len(items) + 100)))
    m = {'status': 'NOT MATCHED', 'reason': err or 'No candles from the app.'}
    if got and got.get('ok') and got.get('candles'):
        m = match(items, got['candles'], scale, pitch,
                  use_body=bool(candles.get('count', 0) >= 10 and candles.get('wicks_seen') == 0))
    matched = m.get('status') == 'MATCHED'
    cmap = ChartMap(Map.from_dict(m['map']) if matched else scale, pitch, items[-1]['x'] if items else None,
                    m.get('slots') if matched else None, TF_SECONDS.get(tf))
    by_i = {r['i']: r for r in m.get('slots') or []}
    for c in items:
        r = by_i.get(c.get('i'))
        if r:
            c['time'] = r['t']
            c['app'] = {k: r[k] for k in ('o', 'h', 'l', 'c')}
    reading['chart_map'] = {**cmap.as_dict(), 'status': m['status'], 'reason': m.get('reason'),
                            'pairs': m.get('pairs'), 'miss_px': m.get('miss_px'), 'next_px': m.get('next_px'),
                            'source': 'picture candles matched by shape to Dhan candles from the BharatSignal app',
                            'last_app_candle_forming': bool(got and got.get('last_forming'))}
    if matched:
        reading.setdefault('cross_checks', []).append(
            {'what': f"Picture candles match the app's {tf} candles (Dhan)", 'ok': True, 'detail': m['reason']})
        if items and 'time' in items[-1]:
            reading['time_note'] = 'Each matched candle has its start time (IST) from the app.'
    elif m.get('pairs') and (m.get('miss_px') or 0) > 3:
        reading.setdefault('warnings', []).append(
            f"The picture's candles do not match the app's {sym} {tf} candles ({m.get('reason')}). The chart may show "
            'another symbol, timeframe or session than the page title says.')

    app_times = [c['t'] for c in (got or {}).get('candles') or []] if matched else []
    got, err = link.levels(sym, opening)
    if not got or not got.get('ok'):
        reading['levels'] = insufficient(err or (got or {}).get('error') or 'The app gave no levels.')
        return reading
    groups = []
    for g in got.get('groups') or []:
        g = dict(g)
        if g.get('status') == 'READ':
            x0, note = _x_from(cmap, g, x_left, app_times)
            draws = []
            for lv in g.get('levels') or []:
                y = cmap.y(lv['value'])
                draws.append({**lv, 'y': round(y, 1) if y == y else None,
                              'visible': bool(y == y and top <= y <= bottom and x0 is not None),
                              'x_from': x0, 'x_to': x_right})
            g['levels'] = draws
            if note:
                g['draw_note'] = note
        groups.append(g)
    reading['levels'] = {'status': 'READ', 'source': got.get('source'), 'as_of': got.get('as_of'),
                         'opening_minutes': got.get('opening_minutes'), 'notes': got.get('notes') or [],
                         'drawn_with': 'matched scale' if matched else 'picture scale', 'groups': groups}
    return reading
