"""The rules, on the whole table of shares at once. Every value on a row uses prices up to that row's close only.

RS rating, stages, trend template, breadth and the scans follow the published methodology of getmarketstrength.com
(read on 15 December 2026): RS = 0.4 x 3-month + 0.2 x 6, 9 and 12-month return, ranked 1-99 across liquid shares;
Weinstein stages on the 150-day average with a 5-session hold; Minervini's eight-point trend template; VCP, Darvas box,
pocket pivot and the 10 EMA box with that site's numbers. Accumulation measures add the institutional footprint:
volume on up days against down days, money flow, and the NSE delivery percentage where it is known.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

LIQUID = 1e7                          # Average traded value of the last 20 sessions, rupees: one crore.
NAMES = dict(
    leaders='Trend template leaders', stage2='Just entered Stage 2', vcp='VCP setups', darvas='Darvas box breakouts',
    pocket='Pocket pivots', ema10='10 EMA box breakouts', rsline='RS line new highs', near='Near breakout',
    multiyear='Multi-year breakouts', volume='Volume breakouts', pullback='Pullback to the 50-day average',
    accumulation='Smart money accumulation')


def frame(a, panel):
    return pd.DataFrame(a, index=panel.days, columns=panel.symbols)


def basics(panel):
    """Averages, returns, highs and lows, liquidity and the market, as tables of days x shares."""
    c, h, l, v = (frame(panel.data[n], panel) for n in ('close', 'high', 'low', 'volume'))
    o = frame(panel.data['open'], panel)
    filled = c.ffill(limit=5)
    x = dict(o=o, h=h, l=l, c=c, v=v)
    for n in (50, 150, 200):
        x[f'sma{n}'] = filled.rolling(n, min_periods=n).mean()
    for n in (10, 21, 50):
        x[f'ema{n}'] = filled.ewm(span=n, adjust=False, min_periods=n).mean()
    for n in (21, 63, 126, 189, 252):
        x[f'r{n}'] = filled/filled.shift(n)-1
    x['high252'] = h.rolling(252, min_periods=200).max()
    x['low252'] = l.rolling(252, min_periods=200).min()
    x['high504'] = c.rolling(504, min_periods=480).max()
    x['value'] = (c*v).rolling(20, min_periods=15).mean()
    x['liquid'] = x['value'] >= LIQUID
    daily = filled.pct_change(fill_method=None).where(x['liquid'].shift(1, fill_value=False))
    x['market_ret'] = daily.clip(-.2, .2).mean(axis=1).fillna(0)          # Equal weight of liquid shares: the benchmark.
    x['market'] = (1+x['market_ret']).cumprod()
    x['breadth'] = ((c > x['sma50']) & x['liquid']).sum(axis=1)/x['liquid'].sum(axis=1).replace(0, np.nan)
    x['breadth200'] = ((c > x['sma200']) & x['liquid']).sum(axis=1)/x['liquid'].sum(axis=1).replace(0, np.nan)
    return x


def rs_rating(x):
    """0.4 x 3-month + 0.2 x 6, 9 and 12-month return; the 6-month return fills a missing 9 or 12. Ranked 1-99 among liquid shares."""
    r126 = x['r126']
    w = .4*x['r63']+.2*r126+.2*x['r189'].fillna(r126)+.2*x['r252'].fillna(r126)
    w = w.where(x['liquid'] & r126.notna())
    pct = w.rank(axis=1, pct=True)
    return (1+np.floor(pct*98.999)).where(w.notna())


def stages(x, hold=5):
    """Weinstein stage on the 150-day average, changed only after the new stage held for `hold` sessions."""
    m, c = x['sma150'], x['c']
    slope = m/m.shift(20)-1
    dist = c/m-1
    rising, falling = slope > .01, slope < -.01
    flat = ~rising & ~falling
    older = m > m.shift(120)
    raw = pd.DataFrame(np.nan, index=m.index, columns=m.columns)
    raw = raw.mask(flat & (dist >= -.10) & ~older, 1).mask(falling & (dist >= 0), 1)
    raw = raw.mask(flat & (dist >= -.10) & older, 3).mask(rising & (dist <= -.05) & (dist >= -.15), 3)
    raw = raw.mask((falling & (dist < 0)) | (~rising & (dist < -.10)) | (rising & (dist < -.15)), 4)
    raw = raw.mask(rising & (dist > -.05), 2)
    raw = raw.where(m.notna() & m.shift(120).notna())
    a = raw.to_numpy()
    out = np.full(a.shape, np.nan)
    for j in range(a.shape[1]):
        cur, run, last = np.nan, 0, np.nan
        for i in range(a.shape[0]):
            s = a[i, j]
            if np.isnan(s):
                cur, run, last = np.nan, 0, np.nan
                continue
            run = run+1 if s == last else 1
            last = s
            if np.isnan(cur) or (s != cur and run >= hold):
                cur = s
            out[i, j] = cur
    return pd.DataFrame(out, index=m.index, columns=m.columns)


def template(x, rs):
    """Eight points: the first seven are the price checks, the eighth is an RS rating of 70 or more."""
    c = x['c']
    checks = [(c > x['sma150']) & (c > x['sma200']), x['sma150'] > x['sma200'], x['sma200'] > x['sma200'].shift(21),
              (x['sma50'] > x['sma150']) & (x['sma50'] > x['sma200']), c > x['sma50'], c >= 1.3*x['low252'], c >= .75*x['high252']]
    price = sum(k.astype(int) for k in checks)
    return price, price+(rs >= 70).astype(int)


def accumulation(x, panel):
    """Institutional footprint: volume on up days against down days over 50 sessions, 20-day money flow, delivery."""
    c, h, l, v = x['c'], x['h'], x['l'], x['v']
    move = c.diff()
    up = v.where(move > 0, 0).rolling(50, min_periods=40).sum()
    down = v.where(move < 0, 0).rolling(50, min_periods=40).sum()
    ud = up/down.replace(0, np.nan)
    span = (h-l).replace(0, np.nan)
    flow = (((c-l)-(h-c))/span*v).rolling(20, min_periods=15).sum()/v.rolling(20, min_periods=15).sum().replace(0, np.nan)
    d = frame(panel.data['delivery'], panel) if 'delivery' in panel.data else c*np.nan
    deliv = d.rolling(5, min_periods=3).mean()/d.rolling(60, min_periods=20).mean()
    return dict(updown=ud, flow=flow, delivery=d, delivery_ratio=deliv, vol_ratio=v.rolling(10).mean()/v.rolling(50, min_periods=40).mean())


def pocket(x):
    """An up close on more volume than any down day of the previous ten, above a rising 50-day average."""
    c, v = x['c'], x['v']
    down = v.where(c.diff() < 0, 0).rolling(10, min_periods=10).max().shift(1)
    return (c.diff() > 0) & (v > down) & (c > x['sma50']) & (x['sma50'] > x['sma50'].shift(10))


# ---------------------------------------------------------------- patterns that need a share's own swings

def swings(h, l, n=5):
    """Swing highs and lows (index, side, price), each known n sessions after it."""
    out = []
    for i in range(n, len(h)-n):
        if not (np.isfinite(h[i]) and np.isfinite(l[i])):
            continue
        wh, wl = h[i-n:i+n+1], l[i-n:i+n+1]
        if h[i] >= np.nanmax(wh) and h[i] > np.nanmax(np.r_[h[i-n:i], -np.inf]):
            out.append((i, 1, float(h[i])))
        if l[i] <= np.nanmin(wl) and l[i] < np.nanmin(np.r_[l[i-n:i], np.inf]):
            out.append((i, -1, float(l[i])))
    return out


def vcp_at(h, l, c, v, t, n=5):
    """VCP at the close of session t: 'VCP', 'Forming' or None, with the pivot and the stop."""
    a = max(0, t-126)
    if t-a < 60:
        return None
    hh = h[a:t+1]
    top = a+int(np.nanargmax(hh))
    a0 = max(0, top-n)
    pts = [(i+a0, side, price) for i, side, price in swings(h[a0:t+1], l[a0:t+1], n) if i+a0 >= top and i+a0+n <= t]
    if not pts or pts[0][1] != 1:
        pts = [(top, 1, float(h[top]))]+[p for p in pts if p[0] > top]
    pulls, last_high = [], None
    for i, side, price in pts:
        if side == 1:
            last_high = (i, price)
        elif last_high is not None:
            pulls.append((last_high[1], price, last_high[0], i))
            last_high = None
    if not 2 <= len(pulls) <= 5:
        return None
    depth = [(hi-lo)/hi for hi, lo, _, _ in pulls]
    if not .08 <= depth[0] <= .40 or any(depth[k] > depth[k-1]+1e-9 for k in range(1, len(depth))) or depth[0] < 1.5*depth[-1]:
        return None
    if any(pulls[k][1] < pulls[k-1][1] for k in range(1, len(pulls))):
        return None
    pivot = float(np.nanmax(h[pulls[-1][2]:t+1]))
    base = float(np.nanmax(hh))
    if pivot < .9*base:
        return None
    stop = float(np.nanmin(l[pulls[-1][2]:t+1]))
    dry = np.nanmean(v[t-9:t+1]) <= np.nanmean(v[t-49:t+1])
    tight, near = depth[-1] <= .08, .92*pivot <= c[t] <= 1.02*pivot
    if tight and near and dry:
        return dict(state='VCP', pivot=pivot, stop=stop, pullbacks=[round(100*d, 1) for d in depth])
    if depth[-1] <= .12 and c[t] >= .85*pivot:
        return dict(state='Forming', pivot=pivot, stop=stop, pullbacks=[round(100*d, 1) for d in depth])
    return None


def darvas_at(h, l, c, high252, t):
    """The latest Darvas box at session t: top a high within 5% of the 52-week high not exceeded for 3 sessions,
    bottom the lowest low after it that held for 3 sessions."""
    for top_i in range(t-3, max(0, t-60), -1):
        top = h[top_i]
        if not np.isfinite(top) or not np.isfinite(high252[top_i]) or top < .95*high252[top_i]:
            continue
        if np.nanmax(h[top_i+1:top_i+4]) > top:
            continue
        if top_i > 0 and np.nanmax(h[max(0, top_i-3):top_i]) > top:
            continue
        seg = l[top_i+1:t+1]
        if len(seg) < 4:
            return None
        for k in range(len(seg)-3):
            b = top_i+1+k
            if l[b] == np.nanmin(l[top_i+1:b+4]) and np.nanmin(l[b+1:b+4]) >= l[b]:
                bottom = float(l[b])
                return dict(top=float(top), bottom=bottom, start=top_i, set=b+3, tall=(top-bottom)/top)
        return None
    return None


def ema10_box_at(c, h, l, ema10, ema21, ema50, t):
    """10 EMA box breakout at t: a run of 4-15 closes at or above the 10 EMA, no deeper than 10%, after a run-up,
    and a close above the box within the last 3 sessions with every close since above the box high and the 10 EMA."""
    for b in range(t, max(t-3, 0)-1, -1):            # b: the breakout session
        end = b-1
        if end < 45:
            return None
        run = 0
        while end-run >= 0 and c[end-run] >= ema10[end-run]:
            run += 1
            if run > 15:
                break
        if not 4 <= run <= 15:
            continue
        first = end-run+1
        top, bottom = float(np.nanmax(h[first:end+1])), float(np.nanmin(l[first:end+1]))
        if (top-bottom)/top > .10:
            continue
        if not (ema10[first] > ema21[first] > ema50[first]):
            continue
        before = c[first-1]
        if first-31 < 0 or before < 1.10*np.nanmin(c[first-31:first-1]):
            continue
        if not c[b] > top:
            continue
        if any(c[k] <= top or c[k] < ema10[k] for k in range(b, t+1)):
            continue
        return dict(top=top, bottom=bottom, length=run, depth=(top-bottom)/top, breakout=b)
    return None


def light(panel):
    """Only what the pattern search needs: liquidity, three EMAs, the 52-week high, RS and the seven price checks."""
    c, h, l, v = (frame(panel.data[n], panel) for n in ('close', 'high', 'low', 'volume'))
    filled = c.ffill(limit=5)
    x = dict(c=c, h=h, l=l)
    for n in (50, 150, 200):
        x[f'sma{n}'] = filled.rolling(n, min_periods=n).mean()
    for n in (10, 21, 50):
        x[f'ema{n}'] = filled.ewm(span=n, adjust=False, min_periods=n).mean()
    for n in (63, 126, 189, 252):
        x[f'r{n}'] = filled/filled.shift(n)-1
    x['high252'] = h.rolling(252, min_periods=200).max()
    x['low252'] = l.rolling(252, min_periods=200).min()
    x['liquid'] = (c*v).rolling(20, min_periods=15).mean() >= LIQUID
    rs = rs_rating(x)
    price, _ = template(x, rs)
    return dict(x=x, rs=rs, price_checks=price)


# ---------------------------------------------------------------- everything for one day or for every day

def everything(panel):
    """All tables the scans need."""
    x = basics(panel)
    rs = rs_rating(x)
    price, score = template(x, rs)
    st = stages(x)
    acc = accumulation(x, panel)
    rsl = x['c'].div(x['market'], axis=0)
    return dict(x=x, rs=rs, rs_change=rs-rs.shift(21), template=score, price_checks=price, stage=st, acc=acc,
                pocket=pocket(x), rsline=rsl, rsline_high=rsl >= rsl.rolling(252, min_periods=200).max())


def all_lists(t):
    """The scans that need no swings, as tables of days x shares."""
    x, rs = t['x'], t['rs']
    liquid, c = x['liquid'], x['c']
    st = t['stage']
    out = {}
    out['leaders'] = liquid & (t['template'] == 8) & (rs >= 80)
    out['stage2'] = liquid & (st == 2) & (st.shift(5) != 2) & st.shift(5).notna() & (rs >= 50)
    out['pocket'] = liquid & t['pocket'] & (rs >= 70)
    out['rsline'] = liquid & t['rsline_high'] & (rs >= 70)
    out['near'] = liquid & (rs >= 80) & (c >= .95*x['high252']) & (c < x['high252'])
    out['multiyear'] = liquid & (c > x['high504'].shift(1)) & (rs >= 70)
    h50 = x['h'].rolling(50).max().shift(1)
    out['volume'] = liquid & (c > h50) & (x['v'] >= 2*x['v'].rolling(50).mean().shift(1)) & (rs >= 60)
    near50 = (x['l'] <= 1.02*x['sma50']) & (c > x['sma50'])
    out['pullback'] = liquid & (t['price_checks'] >= 6) & (rs >= 70) & near50
    acc = t['acc']
    out['accumulation'] = liquid & (rs >= 60) & (acc['updown'] >= 1.5) & (acc['flow'] >= .15) & (st == 2)
    return {k: v.fillna(False).astype(bool) for k, v in out.items()}


def simple_lists(t, day):
    """The same scans for one row."""
    return {k: v.loc[day] for k, v in all_lists(t).items()}


def pattern_lists(panel, t, day, candidates=None):
    """VCP, Darvas and 10 EMA box for row `day`, checked only where the trend allows them."""
    x = t['x']
    k = int(np.searchsorted(panel.days, day))
    rs = t['rs'].loc[day]
    trend = (t['price_checks'].loc[day] == 7) & x['liquid'].loc[day]
    rows = dict(vcp={}, darvas={}, ema10={})
    a = {n: panel.data[n] for n in ('high', 'low', 'close', 'volume')}
    e10, e21, e50 = (x[n].to_numpy() for n in ('ema10', 'ema21', 'ema50'))
    hi252 = x['high252'].to_numpy()
    for j, s in enumerate(panel.symbols):
        if candidates is not None and s not in candidates:
            continue
        if not x['liquid'].iat[k, j]:
            continue
        h, l, c, v = (a[n][:k+1, j] for n in ('high', 'low', 'close', 'volume'))
        if trend.iat[j] and rs.iat[j] >= 70:
            got = vcp_at(h, l, c, v, k)
            if got:
                rows['vcp'][s] = got
        if rs.iat[j] >= 70:
            box = darvas_at(h, l, c, hi252[:k+1, j], k)
            if box and any(c[i] > box['top'] for i in range(max(box['set'], k-4), k+1)):
                rows['darvas'][s] = box
        if np.isfinite(e50[k, j]):
            got = ema10_box_at(c, h, l, e10[:k+1, j], e21[:k+1, j], e50[:k+1, j], k)
            if got:
                rows['ema10'][s] = got
    return rows
