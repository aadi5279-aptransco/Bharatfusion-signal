"""What the extension draws over the broker's chart (Phase 5): the reading's period levels, drawings and higher-timeframe
drawings as plain shapes in the picture's own pixels. The extension turns them into page pixels (the picture is the
chart area, so a pixel of the picture is a fixed fraction of the chart area on screen) and draws them on a layer that
never takes a click and is hidden at the moment of every screenshot.

Shapes: rect (x1, y1, x2, y2, fill), seg (a straight line x1, y1, x2, y2), poly (points), each with its layer, colour,
dash and an optional label. Layers: levels, zones, trendlines, channels, pitchfork, fibonacci, patterns, harmonics, htf
(the higher timeframes), oi (the strikes where call and put writers sit), tl (the Trendlines button, engine/trendlines.py: shown alone,
and only while that button is on). Nothing here is new analysis: it is the reading, drawn.
"""
from __future__ import annotations

LEVEL_COLOURS = {'previous_week': '#f59e0b', 'previous_day': '#38bdf8', 'current_day': '#a78bfa', 'opening_range': '#f472b6',
                 'previous_month': '#34d399', 'previous_quarter': '#fb7185'}
LAYER_COLOURS = {'trendlines': '#f59e0b', 'channels': '#22d3ee', 'pitchfork': '#c084fc', 'fibonacci': '#facc15',
                 'patterns': '#e879f9', 'harmonics': '#a3e635', 'htf': '#e5e7eb'}
ZONE_RGB = {'resistance': (248, 113, 113), 'support': (52, 211, 153), 'inside': (96, 165, 250)}
LAYERS = ('verdict', 'levels', 'zones', 'trendlines', 'channels', 'pitchfork', 'fibonacci', 'patterns', 'harmonics', 'htf', 'signals', 'oi', 'tl')
SIGNAL_COLOURS = {1: '#22c55e', -1: '#ef4444', 0: '#94a3b8'}
KEY_FIB = ('0%', '38.2%', '50%', '61.8%', '78.6%', '100%')


def _money(v):
    try:
        return f'{float(v):,.2f}'.rstrip('0').rstrip('.')
    except (TypeError, ValueError):
        return '—'


def _rgba(rgb, a):
    return f'rgba({rgb[0]},{rgb[1]},{rgb[2]},{a})'


def _item_shapes(d, layer=None, prefix=''):
    """Shapes of one placed drawing (engine/enrich.place_drawings or place_htf)."""
    dw = d.get('draw') or {}
    layer = layer or d.get('layer')
    out = []
    kind = dw.get('shape')
    if kind == 'rect':
        rgb = ZONE_RGB.get(d.get('role'), ZONE_RGB['inside'])
        b = d.get('boundaries') or {}
        role = {'resistance': 'R', 'support': 'S'}.get(d.get('role'), 'Z')
        out.append(dict(layer=layer, type='rect', x1=dw['x1'], y1=dw['y1'], x2=dw['x2'], y2=dw['y2'],
                        color=_rgba(rgb, .75), fill=_rgba(rgb, .13 if not prefix else .07),
                        label=f"{prefix}{role} {_money(b.get('low'))}-{_money(b.get('high'))}"))
    elif kind == 'lines':
        col = LAYER_COLOURS.get(layer, '#e5e7eb')
        broken = str(d.get('status') or '').startswith('BROKEN')
        for k, s in enumerate(dw.get('segments') or []):
            out.append(dict(layer=layer, type='seg', x1=s['x1'], y1=s['y1'], x2=s['x2'], y2=s['y2'], color=col,
                            dash=[6, 4] if broken else [3, 3] if s.get('role') not in (None, 'median', 'resistance', 'support',
                                                                                         'neckline', 'trigger') else [],
                            label=f"{prefix}{str(d.get('name', '')).split(' (')[0]} {_money(s.get('price_right'))}" if k == 0 else None))
    elif kind == 'poly':
        col = LAYER_COLOURS.get(layer, '#e5e7eb')
        out.append(dict(layer=layer, type='poly', points=dw.get('points') or [], color=col, dash=[6, 3],
                        label=f"{prefix}{str(d.get('name', '')).split(' (')[0]} {_money(dw.get('price_right'))}"))
    elif kind == 'levels':
        col = LAYER_COLOURS['fibonacci']
        for row in dw.get('rows') or []:
            if row.get('visible') and (not prefix or row.get('label') in KEY_FIB):
                out.append(dict(layer=layer, type='seg', x1=dw['x1'], y1=row['y'], x2=dw['x2'], y2=row['y'], color=col,
                                dash=[2, 3], label=f"{prefix}{row['label']} {_money(row['price'])}"))
    elif kind == 'harmonic':
        col = LAYER_COLOURS['harmonics']
        z = dw.get('prz')
        if z:
            out.append(dict(layer=layer, type='rect', x1=z['x1'], y1=z['y1'], x2=z['x2'], y2=z['y2'], color=col,
                            fill='rgba(163,230,53,.12)',
                            label=f"{d.get('name')} PRZ · {str(d.get('status', '')).lower().replace('prz', 'PRZ')}"))
        pts = dw.get('points') or []
        if len(pts) > 1:
            out.append(dict(layer=layer, type='poly', points=[{'x': p['x'], 'y': p['y'], 'label': p.get('label')} for p in pts],
                            color=col, dash=[], label=None))
    return out


def _verdict_shapes(reading):
    """A STRONG call's entry, stop and target across the price pane (engine/verdict.py). NO TRADE draws nothing."""
    v = reading.get('verdict') or {}
    m = (reading.get('price_scale') or {}).get('map')
    pane = (reading.get('layout') or {}).get('price_pane')
    if not str(v.get('call', '')).startswith('STRONG') or not m or not pane:
        return []
    from .coords import Map
    mp = Map.from_dict(m)
    x1, x2 = pane[0], pane[2]
    buy = v.get('side') == 'BUY'
    out = []
    for key, col, dash, name in (('entry', '#e5e7eb', [], ('BUY above ' if buy else 'SELL below ') if v.get('waiting') else ('BUY ' if buy else 'SELL ')),
                                 ('stop', '#f87171', [6, 4], 'Stop '), ('target', '#34d399', [6, 4], 'Target ')):
        price = v.get(key)
        if isinstance(price, (int, float)):
            y = mp.y(price)
            if y == y and pane[1] <= y <= pane[3]:
                label = (v['call'] + ' · ' if key == 'entry' else '') + name + _money(price)
                out.append(dict(layer='verdict', type='seg', x1=x1, y1=round(y, 1), x2=x2, y2=round(y, 1), color=col, dash=dash, label=label))
    return out


def _oi_shapes(reading):
    """The strikes with the most call OI (resistance) and put OI (support) across the price pane (engine/enrich._options)."""
    o = reading.get('options') or {}
    m = (reading.get('price_scale') or {}).get('map')
    pane = (reading.get('layout') or {}).get('price_pane')
    if o.get('status') != 'READ' or not o.get('draw') or not m or not pane:
        return []
    from .coords import Map
    mp = Map.from_dict(m)
    out = []
    for key, col, name in (('resistance', '#fb7185', 'Call OI resistance'), ('support', '#2dd4bf', 'Put OI support')):
        w = o.get(key) or {}
        if isinstance(w.get('strike'), (int, float)):
            y = mp.y(w['strike'])
            if y == y and pane[1] <= y <= pane[3]:
                state = {'BEING BUILT': ' (being built)', 'BEING CUT': ' (being cut)'}.get(w.get('state'), '')
                out.append(dict(layer='oi', type='seg', x1=pane[0], y1=round(y, 1), x2=pane[2], y2=round(y, 1), color=col, dash=[10, 4],
                                label=f"{name} {_money(w['strike'])}{state}"))
    return out


def build(reading):
    """Everything to draw for one reading, in picture pixels, with the counts per layer."""
    shapes = []
    lv = reading.get('levels') or {}
    if lv.get('status') == 'READ':
        for g in lv.get('groups') or []:
            if g.get('status') != 'READ':
                continue
            col = LEVEL_COLOURS.get(g.get('id'), '#e5e7eb')
            for l in g.get('levels') or []:
                if l.get('visible') and l.get('y') is not None and l.get('x_from') is not None:
                    shapes.append(dict(layer='levels', type='seg', x1=l['x_from'], y1=l['y'], x2=l['x_to'], y2=l['y'], color=col,
                                       dash=[6, 4] if str(l.get('key', '')).endswith('E') else [],
                                       label=f"{l['key']} {_money(l['value'])}"))
    dr = reading.get('drawings') or {}
    if dr.get('status') == 'READ':
        for d in dr.get('items') or []:
            if d.get('draw') and d.get('visible'):
                shapes += _item_shapes(d)
    mt = reading.get('mtf') or {}
    for d in mt.get('items') or []:
        if d.get('draw') and d.get('visible'):
            shapes += _item_shapes(d, layer='htf', prefix=f"{d.get('htf')} ")
    pitch = (reading.get('candles') or {}).get('pitch_px') or 8
    for e in (reading.get('signals') or {}).get('items') or []:
        col = SIGNAL_COLOURS.get(e.get('dir'), '#94a3b8')
        name = str(e.get('kind', '')).title().replace('Choch', 'CHoCH')
        if e.get('y_low') is not None and e.get('y_high') is not None:
            shapes.append(dict(layer='signals', type='rect', x1=e['x'] - 10 * pitch, y1=e['y_high'], x2=e['x'] + pitch, y2=e['y_low'],
                               color=col, fill='rgba(148,163,184,.08)', dash=[3, 3], label=name))
        elif e.get('y') is not None:
            shapes.append(dict(layer='signals', type='seg', x1=e['x'] - 2 * pitch, y1=e['y'], x2=e['x'] + 3 * pitch, y2=e['y'],
                               color=col, dash=[], label=name + ('' if (e.get('tested') or {}).get('works') else ' (watch-only)')))
    shapes += _oi_shapes(reading)
    shapes += _verdict_shapes(reading)
    shapes += (reading.get('trendlines') or {}).get('shapes') or []
    counts = {k: 0 for k in LAYERS}
    for s in shapes:
        counts[s['layer']] = counts.get(s['layer'], 0) + 1
    size = reading.get('size') or [0, 0]
    pane = (reading.get('layout') or {}).get('price_pane')
    return dict(size={'w': size[0], 'h': size[1]}, pane=pane, shapes=shapes, counts=counts)


def _trend(t):
    if not t or t.get('status') != 'READ':
        return None
    d = t['direction']
    first = lambda side, name: f"{name} " + ', '.join(_money(z['price']) for z in t[side]) if t[side] else f'No {name.lower()} near the price'
    return {'word': d['word'], 'strong': d['strong'], 'lines': [first('resistance', 'Resistance'), first('support', 'Support'), t.get('turn') or '', t['tested']]}


def payload(reading, summary=None):
    """The /api/overlay answer: the shapes plus a few lines of the guide for the toolbar's tooltip."""
    if not reading or reading.get('status') == 'DATA INSUFFICIENT':
        return {'ok': True, 'frame_id': (reading or {}).get('frame_id'), 'status': 'NOTHING TO DRAW',
                'reason': (reading or {}).get('reason') or 'The picture has not been read yet.', 'shapes': [], 'counts': {}}
    o = build(reading)
    g = (reading.get('drawings') or {}).get('guide') or {}
    mt = reading.get('mtf') or {}
    oi = reading.get('options') or {}
    writers = [f"Option writers, {oi.get('symbol')}: {oi.get('buildup')}, {oi.get('side')}; {oi.get('action')} (watch-only)."] if oi.get('status') == 'READ' else []
    return {'ok': True, 'frame_id': reading.get('frame_id'), 'read_at': reading.get('read_at'), 'status': 'READY',
            'size': o['size'], 'pane': o['pane'], 'shapes': o['shapes'], 'counts': o['counts'],
            'matched': (reading.get('chart_map') or {}).get('status') == 'MATCHED',
            'guide': writers + (g.get('summary') or [])[:2] + [w.get('text') for w in (g.get('watch') or [])[:3]],
            'alignment': (mt.get('alignment') or {}).get('text'), 'tested': g.get('tested'),
            'writers': {k: oi.get(k) for k in ('symbol', 'buildup', 'side')} if oi.get('status') == 'READ' else None,
            'trend': _trend(reading.get('trendlines')),
            'verdict': {k: (reading.get('verdict') or {}).get(k) for k in ('call', 'side', 'entry', 'stop', 'target', 'waiting')}}
