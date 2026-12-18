"""Draws broker-style candle charts with KNOWN prices, so the picture reader can be scored against the truth.

The drawing follows how canvas charts (TradingView, Kite, Dhan) paint: a price p sits at y = f(p) in continuous pixel
coordinates, candle bodies fill the rows from round(f(top)) up to round(f(bottom)), wicks are one pixel wide, grid
lines sit on the row under each price label and labels are centred on f(tick). Nothing here is read back by the
engine; tests compare the engine's reading with the `truth` dict returned next to each picture.
"""
from __future__ import annotations

import io
import math
import random

from PIL import Image, ImageDraw, ImageFont

THEMES = {
    'light': dict(bg=(255, 255, 255), grid=(240, 243, 250), text=(19, 23, 34), up=(38, 166, 154), down=(239, 83, 80),
                  line=(41, 98, 255), line2=(255, 152, 0), sep=(224, 227, 235)),
    'dark': dict(bg=(19, 23, 34), grid=(42, 46, 57), text=(178, 181, 190), up=(8, 153, 129), down=(242, 54, 69),
                 line=(41, 98, 255), line2=(255, 235, 59), sep=(54, 58, 69)),
    'kite': dict(bg=(255, 255, 255), grid=(238, 238, 238), text=(68, 68, 68), up=(76, 175, 80), down=(229, 57, 53),
                 line=(33, 150, 243), line2=(156, 39, 176), sep=(221, 221, 221)),
}
MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']


def font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:                                   # Pillow < 10.1
        return ImageFont.load_default()


def random_candles(n, start=24000.0, step=0.004, seed=1):
    rnd = random.Random(seed)
    out, price = [], start
    for _ in range(n):
        o = price
        c = o * (1 + rnd.gauss(0, step))
        h = max(o, c) * (1 + abs(rnd.gauss(0, step / 2)))
        low = min(o, c) * (1 - abs(rnd.gauss(0, step / 2)))
        v = abs(rnd.gauss(1, 0.45)) * 1e6
        out.append(dict(o=o, h=h, l=low, c=c, v=v))
        price = c
    return out


def nice_step(span, count=6):
    raw = span / count
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def label(value, style, decimals):
    if style == 'plain':
        return f'{value:.{decimals}f}'
    if style == 'indian':
        whole, _, frac = f'{abs(value):.{decimals}f}'.partition('.')
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        text = ','.join(([head] if head else []) + groups + [tail])
        return ('-' if value < 0 else '') + text + (('.' + frac) if frac else '')
    return f'{value:,.{decimals}f}'


def ema(values, n):
    k, out, e = 2 / (n + 1), [], None
    for v in values:
        e = v if e is None else e + k * (v - e)
        out.append(e)
    return out


def render(candles, *, theme='light', width=900, height=500, axis_w=72, time_h=28, pitch=12, body=7, log=False,
           volume='overlay', ema_n=20, ema2_n=None, tag=True, legend=True, grid=True, price_line=True, font_size=12,
           style='comma', decimals=None, sub_pane=False, legend_green=True, fmt='png', labels=True):
    """Returns (picture bytes, truth). volume: 'overlay' (TradingView style), 'pane' (own pane at the bottom) or None."""
    t = THEMES[theme]
    plot_w, plot_h = width - axis_w, height - time_h
    pane_h = int(plot_h * 0.74) if (sub_pane or volume == 'pane') else plot_h
    n_fit = min(len(candles), (plot_w - 3 * pitch) // pitch)
    shown = candles[-n_fit:]
    lo, hi = min(c['l'] for c in shown), max(c['h'] for c in shown)
    pad = (hi - lo) * 0.08
    if log:
        lo_v, hi_v = math.log(lo / (1 + 0.08 * (hi / lo - 1))), math.log(hi * (1 + 0.08 * (hi / lo - 1)))
        tr, inv = math.log, math.exp
    else:
        lo_v, hi_v = lo - pad, hi + pad
        tr, inv = (lambda p: p), (lambda v: v)

    def f(p):                                         # price -> continuous y
        return (hi_v - tr(p)) / (hi_v - lo_v) * pane_h

    img = Image.new('RGB', (width, height), t['bg'])
    d = ImageDraw.Draw(img)
    fnt = font(font_size)
    step = nice_step(inv(hi_v) - inv(lo_v), max(4, pane_h // 55))
    if decimals is None:
        decimals = 0 if step >= 1 else max(0, -int(math.floor(math.log10(step))))
    first = math.ceil(inv(lo_v) / step) * step
    ticks = []
    v = first
    while v <= inv(hi_v):
        y = f(v)
        if 6 <= y <= pane_h - 6:
            ticks.append((v, y))
        v += step
    if log:                                         # log charts label fewer, uneven prices
        ticks = ticks[::2] if len(ticks) > 6 else ticks
    if grid:
        for v, y in ticks:
            d.line([(0, math.floor(y)), (plot_w - 1, math.floor(y))], fill=t['grid'])
    for v, y in ticks if labels else ():
        d.text((plot_w + 8, y), label(v, style, decimals), fill=t['text'], font=fnt, anchor='lm')
    x_right = plot_w - 3 * pitch
    xs = [x_right - (len(shown) - 1 - i) * pitch for i in range(len(shown))]
    vmax = max(c['v'] for c in shown)
    if volume == 'overlay':
        vol_h = pane_h * 0.22
        for x, c in zip(xs, shown):
            col = t['up'] if c['c'] >= c['o'] else t['down']
            mix = tuple(round(a * 0.5 + b * 0.5) for a, b in zip(col, t['bg']))
            top = min(pane_h - 1, round(pane_h - vol_h * c['v'] / vmax))
            d.rectangle([x - body // 2, top, x - body // 2 + body - 1, pane_h - 1], fill=mix)
    truth_candles = []
    for i, (x, c) in enumerate(zip(xs, shown)):
        col = t['up'] if c['c'] >= c['o'] else t['down']
        yh, yl = round(f(c['h'])), round(f(c['l']))
        yt, yb = round(f(max(c['o'], c['c']))), round(f(min(c['o'], c['c'])))
        d.rectangle([x, yh, x, max(yh, yl - 1)], fill=col)
        d.rectangle([x - body // 2, yt, x - body // 2 + body - 1, max(yt, yb - 1)], fill=col)
        truth_candles.append(dict(i=i, x=x, **{k: c[k] for k in 'ohlcv'}, up=c['c'] >= c['o']))
    lines = []
    for n, colour in ((ema_n, t['line']), (ema2_n, t['line2'])):
        if not n:
            continue
        series = ema([c['c'] for c in candles], n)[-len(shown):]
        pts = [(x, f(v)) for x, v in zip(xs, series)]
        d.line(pts, fill=colour, width=2 if font_size >= 12 else 1)
        lines.append(dict(n=n, colour=colour, last=series[-1], values=series))
    last = shown[-1]
    last_col = t['up'] if last['c'] >= last['o'] else t['down']
    if price_line:
        y = math.floor(f(last['c']))
        for x in range(0, plot_w, 6):
            d.line([(x, y), (min(plot_w - 1, x + 2), y)], fill=last_col)
    if tag:
        y = f(last['c'])
        box_h = font_size + 8
        d.rectangle([plot_w, round(y - box_h / 2), width - 1, round(y + box_h / 2) - 1], fill=last_col)
        d.text((plot_w + 8, y), label(last['c'], style, max(decimals, 2)), fill=(255, 255, 255), font=fnt, anchor='lm')
    if legend:
        d.text((10, 10), 'NIFTY 50 · 5 · NSE  O' + label(last['o'], 'comma', 2), fill=t['text'], font=fnt, anchor='lm')
        if legend_green:
            d.text((260, 10), '+57.10 (+0.24%)', fill=last_col, font=fnt, anchor='lm')
    if volume == 'pane' or sub_pane:
        d.line([(0, pane_h), (width - 1, pane_h)], fill=t['sep'])
        if volume == 'pane':
            vh = plot_h - pane_h - 6
            for x, c in zip(xs, shown):
                col = t['up'] if c['c'] >= c['o'] else t['down']
                top = min(plot_h - 1, round(plot_h - vh * c['v'] / vmax))
                d.rectangle([x - body // 2, top, x - body // 2 + body - 1, plot_h - 1], fill=col)
        else:                                       # an RSI-like pane with its own 30/70 labels
            for v, frac in ((70, 0.3), (30, 0.7)):
                y = pane_h + (plot_h - pane_h) * frac
                d.text((plot_w + 8, y), str(v), fill=t['text'], font=fnt, anchor='lm')
            d.line([(x, pane_h + 10 + (i * 7) % (plot_h - pane_h - 20)) for i, x in enumerate(xs)], fill=t['line2'])
    d.line([(plot_w, 0), (plot_w, height - 1)], fill=t['sep'])
    d.line([(0, plot_h), (width - 1, plot_h)], fill=t['sep'])
    for k, x in enumerate(range(xs[0] + 3 * pitch, plot_w - 40, 10 * pitch)):
        d.text((x, plot_h + time_h / 2), MONTHS[k % 12] if k % 4 else str(2025 + k // 4), fill=t['text'], font=fnt,
               anchor='mm')
    buf = io.BytesIO()
    img.save(buf, 'JPEG' if fmt == 'jpeg' else 'PNG', **({'quality': 92} if fmt == 'jpeg' else {}))
    truth = dict(candles=truth_candles, ticks=ticks, price_per_px=None if log else (hi_v - lo_v) / pane_h,
                 log=log, current=last['c'], last_up=last['c'] >= last['o'], lines=lines, plot_w=plot_w,
                 pane_h=pane_h, plot_h=plot_h, decimals=decimals, f=f, colours=dict(up=t['up'], down=t['down']))
    return buf.getvalue(), truth


def _hex(c):
    return '#%02x%02x%02x' % c


def canvas_page_data(candles, *, theme='light', w=900, h=500, ax=72, tx=28, pitch=11, body=7, ema_n=20):
    """Data for fixtures/truth_chart.html (drawn by the browser's own canvas and fonts) and the truth to score with."""
    t = THEMES[theme]
    pw, ph = w - ax, h - tx
    n_fit = min(len(candles), (pw - 3 * pitch - 10) // pitch)
    shown = candles[-n_fit:]
    lo, hi = min(c['l'] for c in shown), max(c['h'] for c in shown)
    pad = (hi - lo) * 0.08
    lo_v, hi_v = lo - pad, hi + pad

    def f(p):
        return (hi_v - p) / (hi_v - lo_v) * ph

    step = nice_step(hi_v - lo_v, max(4, ph // 55))
    ticks, v = [], math.ceil(lo_v / step) * step
    while v <= hi_v:
        if 6 <= f(v) <= ph - 6:
            ticks.append({'v': v, 'label': label(v, 'comma', 0 if step >= 1 else 2)})
        v += step
    x0 = pw - 3 * pitch - (len(shown) - 1) * pitch
    ema_vals = ema([c['c'] for c in candles], ema_n)[-len(shown):]
    last = shown[-1]
    tag = label(last['c'], 'comma', 2)
    legend = ' '.join(f"{k.upper()}{label(last[k], 'comma', 2)}" for k in 'ohlc')
    times = [{'x': x, 'label': MONTHS[k % 12]} for k, x in enumerate(range(x0 + 2 * pitch, pw - 40, 9 * pitch))]
    data = {'w': w, 'h': h, 'ax': ax, 'tx': tx, 'pitch': pitch, 'body': body, 'x0': x0, 'lo': lo_v, 'hi': hi_v,
            'candles': [{k: c[k] for k in 'ohlc'} for c in shown], 'ticks': ticks, 'ema': ema_vals, 'tag': tag,
            'legend': legend, 'emaLabel': label(ema_vals[-1], 'comma', 2), 'times': times,
            'theme': {'bg': _hex(t['bg']), 'grid': _hex(t['grid']), 'text': _hex(t['text']), 'up': _hex(t['up']),
                      'down': _hex(t['down']), 'ema': _hex(t['line']), 'sep': _hex(t['sep'])}}
    truth = {'f': f, 'price_per_px': (hi_v - lo_v) / ph, 'current': float(tag.replace(',', '')),
             'candles': [dict(x=x0 + i * pitch, up=c['c'] >= c['o'], **{k: c[k] for k in 'ohlc'}) for i, c in enumerate(shown)],
             'ema_last': ema_vals[-1], 'ema_rgb': list(t['line']), 'legend': {k: round(last[k], 2) for k in 'ohlc'}}
    return data, truth
