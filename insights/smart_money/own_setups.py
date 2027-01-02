"""The user's own strategies as rules on daily candles (1 January 2027): two for Swing Trades, one for Positional.

inside     "Check for an inside candle which formed in stocks which are in the leading sector on that day, after the 9 EMA crossed the 21 EMA;
           on a break of that inside candle's high take entry, with the SL at the inside candle's low."
           9 EMA above 21 EMA, crossed from below at most `window` sessions ago; the day's candle lies inside the one before (high not higher, low
           not lower, and not the same candle); the share's industry is one of the day's `top` by the middle share's change, ahead of the market.
pullback   "Price moving above the 9-21 EMA should come inside this 9-21 EMA band and again cross above the 21 EMA; entry above the crossing
           candle, SL the crossing candle's low."
           9 EMA above 21 EMA; within ten sessions three closes in a row above both averages, then a close between or below them; then a candle
           that traded at or under the 21 EMA, or opened from a close under it, and closed above it.
squeeze    The user's Chartink screen: close above the upper Bollinger band (20, 2); the band's width one and four sessions ago at most 2 x ATR(14);
           yesterday's close under today's upper band and above today's lower band; close above the 200-day average. (Price to book above 0.1, which
           only leaves out companies with a negative book value, is read from the company page where the app has it.)

A signal uses prices to that day's close only. As written all three lost money in own_setups_study.py, so each is shown with the repair that did best on
the earlier period there (PLAN): what to wait for, how far the stop is, and which shares count. The rule as written stays visible beside it.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

LIQUID = 6e7                            # median traded value of 50 sessions, as the other swing setups
MIN_MEMBERS = 4                         # an industry needs this many shares with a price that day
LOOK, RUN = 10, 3
WAIT, CHASE = 5, .03                    # sessions a signal waits for its entry; an open further above the trigger is skipped

# The version shown on the tabs: chosen on 1 July 2024 - 30 November 2025 (own_setups_study.py), before the year after was read.
#   confirm  the entry is the open after the first close above the trigger, not the first touch
#   atr      the stop is at least this many ATR(14) under the trigger (the rule's own stop when that is further)
PLAN = dict(
    inside=dict(tab='swing', title='Inside candle after the 9-21 EMA cross', window=20, top=5, confirm=True, atr=2., only='strong', hold=20, target=3., line=None, risk=(.5, 15.), gap=5),
    pullback=dict(tab='swing', title='9-21 EMA pullback', cross='close', confirm=False, atr=3., only='volume', hold=20, target=1.5, line=None, risk=(.5, 15.), gap=5),
    squeeze=dict(tab='positional', title='Bollinger squeeze breakout', stop='low', confirm=False, atr=2., only='high', hold=60, target=1.5, line='sma20', risk=(.5, 15.), gap=10))
BIG = 5e8                               # the pullback repair: median traded value of 50 sessions of 50 crore or more


def ema(c, n):
    return c.ffill(limit=5).ewm(span=n, adjust=False, min_periods=n).mean()


def wilder(x, n=14):
    prev = x['c'].shift(1)
    tr = np.maximum(x['h']-x['l'], np.maximum((x['h']-prev).abs(), (x['l']-prev).abs()))
    return tr.ewm(alpha=1/n, adjust=False, min_periods=n).mean()


def sector_rank(x, industry):
    """(rank of the share's industry that day, 1 = the strongest; its lead over the market in per cent), both days x shares."""
    c = x['c']
    change = 100*(c/c.ffill(limit=5).shift(1)-1)
    names = pd.Series({s: industry.get(str(s).upper()) for s in c.columns}).dropna()
    known = change[names.index]
    market = known.median(axis=1)
    g = known.T.groupby(names)
    med = g.median().T.where(g.count().T >= MIN_MEMBERS)
    lead = med.sub(market, axis=0)
    rank = lead.rank(axis=1, ascending=False, method='first')
    col = names.reindex(c.columns)
    spread = lambda d: pd.DataFrame({s: d[col[s]] if isinstance(col[s], str) and col[s] in d else np.nan for s in c.columns}, index=c.index)
    return spread(rank), spread(lead)


def parts(t, industry):
    """Everything the three rules need, worked out once."""
    x = t['x']
    c, h, l = x['c'], x['h'], x['l']
    e9, e21 = ema(c, 9), ema(c, 21)
    up = e9 > e21
    cross = up & ~up.shift(1, fill_value=False) & e21.shift(1).notna()
    idx = np.arange(len(c))[:, None]
    since = pd.DataFrame(np.where(cross, idx, np.nan), index=c.index, columns=c.columns).ffill()
    ago = (idx-since).where(up)                                       # sessions since the 9 crossed above the 21, while it stays there
    rank, lead = sector_rank(x, industry)
    return dict(c=c, h=h, l=l, o=x['o'], e9=e9, e21=e21, up=up, ago=ago, rank=rank, lead=lead, a14=wilder(x), sma200=x['sma200'],
                liquid=(c*x['v']).rolling(50, min_periods=40).median() >= LIQUID)


def inside(p, window=10, top=3):
    """(on, trigger, stop)."""
    h, l = p['h'], p['l']
    is_in = (h <= h.shift(1)) & (l >= l.shift(1)) & ((h < h.shift(1)) | (l > l.shift(1)))
    on = p['liquid'] & (p['ago'] <= window) & is_in & (p['rank'] <= top) & (p['lead'] > 0)
    return on.fillna(False).astype(bool), h, l


def pullback(p, cross='any'):
    """(on, trigger, stop). cross: 'close' wants yesterday's close under the 21 EMA, 'touch' a low at or under it, 'any' either."""
    c, e9, e21 = p['c'], p['e9'], p['e21']
    above = (c > e9) & (c > e21)
    ran = above.astype(int).rolling(RUN).sum() == RUN                  # three closes in a row above both averages, ending that day
    ran = ran.shift(1).astype(float).rolling(LOOK-1, min_periods=1).max() == 1
    came = (c < e9)                                                    # closed inside the band, or through it
    came = came.shift(1).astype(float).rolling(5, min_periods=1).max() == 1
    was = dict(close=c.shift(1) <= e21.shift(1), touch=p['l'] <= e21)
    under = was['close'] | was['touch'] if cross == 'any' else was[cross]
    on = p['liquid'] & p['up'] & ran & came & under & (c > e21)
    return on.fillna(False).astype(bool), p['h'], p['l']


def bands(p, n=20, k=2.):
    f = p['c'].ffill(limit=5)
    mid = f.rolling(n, min_periods=n).mean()
    sd = f.rolling(n, min_periods=n).std(ddof=0)
    return mid, mid+k*sd, mid-k*sd


def squeeze(p, stop='mid'):
    """(on, trigger, stop) of the screen. stop: 'mid' the 20-day average, 'low' the signal day's low, 'lower' the lower band, 'atr' 2 ATR."""
    c = p['c']
    mid, up, lo = bands(p)
    width, a = up-lo, p['a14']
    on = p['liquid'] & (c > up) & (width.shift(1) <= 2*a.shift(1)) & (width.shift(4) <= 2*a.shift(4)) & (c.shift(1) < up) & (c.shift(1) > lo) & (c > p['sma200'])
    at = dict(mid=mid, low=p['l'], lower=lo, atr=c-2*a)[stop]
    return on.fillna(False).astype(bool), p['h'], at


def extras(p, t):
    """The filters of the repairs as tables: 'strong' stage 2 with RS 70 or more, 'volume' the signal day on 1.5 times its usual volume in a share trading
    50 crore a day or more, 'high' within 10% of the 52-week high."""
    v = t['x']['v']
    value = (p['c']*v).rolling(50, min_periods=40).median()
    return dict(strong=(t['stage'] == 2) & (t['rs'] >= 70), volume=(v >= 1.5*v.rolling(50, min_periods=40).mean()) & (value >= BIG),
                high=p['c'] >= .9*p['h'].rolling(252, min_periods=200).max())


def rule(name, p):
    """(on, trigger, stop) as the user wrote it."""
    c = PLAN[name]
    return inside(p, c['window'], c['top']) if name == 'inside' else pullback(p, c['cross']) if name == 'pullback' else squeeze(p, c['stop'])


def repaired(name, p, more):
    """(on, trigger, stop) of the version that is shown."""
    c = PLAN[name]
    on, tg, sp = squeeze(p, 'atr') if name == 'squeeze' else rule(name, p)
    return on & more[c['only']].fillna(False).astype(bool), tg, np.minimum(sp, tg-c['atr']*p['a14'])


# ------------------------------------------------------------------------------------------------------------------ the lists on the tabs
FILE = 'own_setups.json'
COST = .5
# Average net per cent a trade: as written (3R) and repaired, EARLIER and LATER: (trades, won %, average, profit factor). own_setups_study.py, 1 January 2027.
RESULT = dict(
    inside=dict(written=((851, 24, -.71, .69), (701, 20, -.97, .58)), repaired=((113, 49, .78, 1.22), (138, 43, -.68, .83))),
    pullback=dict(written=((3465, 26, -1.01, .70), (2584, 25, -.88, .74)), repaired=((237, 49, .24, 1.07), (172, 42, -1.44, .68))),
    squeeze=dict(written=((202, 16, -2.56, .45), (181, 20, -2.08, .53)), repaired=((115, 31, -.20, .94), (116, 27, -1.79, .54))))
RULE = dict(
    inside='After the 9 EMA crosses above the 21 EMA (at most 20 sessions ago), a day whose candle lies inside the one before, in a share of one of the five strongest sectors of that day. Buy on a break of '
           'that candle\'s high, SL1 at its low.',
    pullback='Price ran above the 9 and 21 EMA, came back inside that band, and closed above the 21 EMA again. Buy above the high of that crossing candle, SL1 at its low.',
    squeeze='Your screen: close above the upper Bollinger band (20, 2) after the band was no wider than 2 x ATR(14) one and four sessions ago, yesterday\'s close inside the band, above the 200-day average, price to '
            'book above 0.1. Your screen gives no entry or stop, so these are ours: buy above the day\'s high, SL1 at the day\'s low.')
BETTER = dict(
    inside='strong share (stage 2, relative strength 70 or more): wait for a close above the high and use the wider stop',
    pullback='the crossing day had 1.5 times the usual volume in a share trading 50 crore a day or more: use the wider stop',
    squeeze='within 10% of its 52-week high: use the wider stop, sell on a close under the 20-day average')


def text(name):
    (n1, w1, a1, _), (n2, w2, a2, _) = RESULT[name]['written']
    (m1, _, b1, _), (m2, _, b2, _) = RESULT[name]['repaired']
    return (f'As you wrote it, on every liquid NSE share from July 2024 to December 2026, after 0.5% costs: {a1:+.2f}% a trade to November 2025 ({n1:,} trades, {w1}% won) and {a2:+.2f}% in the year after '
            f'({n2:,} trades, {w2}% won). Its stop is close, so most trades hit it before they move. 1,296 changes were tried on the first period; the best one ({BETTER[name]}) made {b1:+.2f}% there ({m1} trades) '
            f'but {b2:+.2f}% in the year after ({m2} trades). Neither version made money in both periods, so this list is watch only.')


def line(name):
    return f"lost {abs(RESULT[name]['written'][0][2]):.1f}% and {abs(RESULT[name]['written'][1][2]):.1f}% a trade in the two periods; the repaired version lost in the last year too. Watch only."


def follow(o, h, l, c, i, j, trigger, stop, hold):
    """The rule as written on the candles after the signal day i: WAITING, CANCELLED, GAPPED, EXPIRED, IN TRADE, STOP or TIME."""
    n = len(c)
    for d in range(i+1, min(i+1+WAIT, n)):
        if not np.isfinite(o[d, j]):
            continue
        if l[d, j] <= stop and h[d, j] <= trigger:
            return dict(state='CANCELLED', at=d)
        if h[d, j] > trigger:
            if o[d, j] > trigger*(1+CHASE):
                return dict(state='GAPPED', at=d)
            entry, last = float(max(o[d, j], trigger)), min(d+hold-1, n-1)
            out = dict(entry=round(entry, 2), entry_at=d)
            for z in range(d, last+1):
                if np.isfinite(l[z, j]) and l[z, j] <= stop:
                    px = float(min(o[z, j], stop) if z > d else stop)
                    return dict(out, state='STOP', at=z, exit=round(px, 2), net=round(100*(px/entry-1)-COST, 2))
            if last-d < hold-1:
                return dict(out, state='IN TRADE', left=d+hold-1-(n-1))
            return dict(out, state='TIME', at=last, exit=round(float(c[last, j]), 2), net=round(100*(float(c[last, j])/entry-1)-COST, 2))
    return dict(state='WAITING', left=WAIT-(n-1-i)) if n-1-i < WAIT else dict(state='EXPIRED')


def why(name, p, i, j, sector):
    g = lambda k: float(p[k].iat[i, j])
    if name == 'inside':
        return [f'9 EMA crossed above 21 EMA {int(g("ago"))} session{"" if g("ago") == 1 else "s"} before' if g('ago') else '9 EMA crossed above 21 EMA that day', f'{sector} was sector no. {int(g("rank"))} of the day, {g("lead"):+.1f}% against the market']
    if name == 'pullback':
        return [f'closed above the 21 EMA ({g("e21"):,.2f}) after coming back inside the band', f'9 EMA {g("e9"):,.2f}']
    return [f'closed {100*(g("c")/g("upper")-1):.1f}% above the upper band after a squeeze', f'{100*(g("c")/g("sma200")-1):.0f}% above the 200-day average']


def rows_for(t, days, symbols, dhan, industry):
    p = parts(t, industry)
    p['upper'] = bands(p)[1]
    more = extras(p, t)
    o, h, l, c = (p[k].to_numpy() for k in 'ohlc')
    rs, a14, n, out = t['rs'].to_numpy(), p['a14'].to_numpy(), len(days), []
    for name, plan in PLAN.items():
        on, tg, sp = rule(name, p)
        a, tg, sp, good = on.to_numpy(), tg.to_numpy(), sp.to_numpy(), more[plan['only']].fillna(False).to_numpy()
        before = np.zeros_like(a)
        for s in range(1, plan['gap']+1):
            before[s:] |= a[:-s]
        first = a & ~before
        for i in range(max(0, n-WAIT-plan['hold']-6), n):
            for j in np.nonzero(first[i])[0]:
                trigger, stop = float(tg[i, j]), float(sp[i, j])
                if not (np.isfinite(trigger) and np.isfinite(stop)) or not .2 <= 100*(trigger-stop)/trigger <= plan['risk'][1]:
                    continue
                s = follow(o, h, l, c, i, j, trigger, stop, plan['hold'])
                if s['state'] in ('EXPIRED', 'CANCELLED', 'GAPPED') or (s['state'] in ('STOP', 'TIME') and n-1-s['at'] > 5):
                    continue
                sym = str(symbols[j])
                entry = s.get('entry') or trigger
                risk = entry-stop
                wide = min(stop, trigger-plan['atr']*a14[i, j])
                if wide > stop-.25*risk:                              # the rule's own stop is as far already: the second one a half further
                    wide = stop-.5*risk
                row = dict(symbol=sym, id=dhan.get(sym), setup=name, listed=str(days[i]), sector=industry.get(sym.upper()), trigger=round(trigger, 2), entry=round(entry, 2), stop=round(stop, 2),
                           wide=round(float(wide), 2), risk_pct=round(100*risk/entry, 1), better=bool(good[i, j]), close=round(float(c[n-1, j]), 2),
                           rs=None if not np.isfinite(rs[i, j]) else int(rs[i, j]), why=why(name, p, i, j, industry.get(sym.upper())), **{f'target{k}': round(entry+k*risk, 2) for k in (1, 2, 3)},
                           **{k: s[k] for k in ('state', 'left', 'exit', 'net') if k in s})
                if s.get('entry_at') is not None:
                    row['entry_day'] = str(days[s['entry_at']])
                if s.get('at') is not None:
                    row['day'] = str(days[s['at']])
                out.append(row)
    order = {'WAITING': 0, 'IN TRADE': 1}
    out.sort(key=lambda r: (order.get(r['state'], 2), not r['better'], -(r['rs'] or 0)))
    return out


def build(t, pn, dhan, home, industry, now=None):
    rows = rows_for(t, pn.days, pn.symbols, dhan, industry)
    out = dict(asof=str(pn.days[-1]), built=(now or datetime.now()).isoformat(timespec='seconds'), rows=rows)
    home = Path(home)
    home.mkdir(parents=True, exist_ok=True)
    tmp = home/(FILE+f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(out), 'utf-8')
    os.replace(tmp, home/FILE)
    return out


def load(home):
    try:
        return json.loads((Path(home)/FILE).read_text('utf-8'))
    except (OSError, ValueError):
        return None


def today(row, q):
    """Today's prices on a saved row: bought or stopped out since the evening, by the same rule."""
    px, hi, lo, op = (q.get(k) for k in ('last_price', 'day_high', 'day_low', 'day_open'))
    if not px:
        return row
    row = dict(row, price=px)
    hi, lo = hi or px, lo or px
    if row['state'] == 'WAITING':
        if hi > row['trigger']:
            if op and op > row['trigger']*(1+CHASE):
                row.update(state='GAPPED', live=True)
            else:
                row.update(state='IN TRADE', live=True, entry=round(max(op or row['trigger'], row['trigger']), 2))
        elif lo <= row['stop']:
            row.update(state='CANCELLED', live=True)
    if row['state'] == 'IN TRADE' and px <= row['stop']:
        row.update(state='STOP', live=True, exit=row['stop'], net=round(100*(row['stop']/row['entry']-1)-COST, 2))
    return row


_QUOTES = dict(at=-1e9, data={})


def snapshot(home, tab, book=None, broker=None, now=None, live=False, every=60):
    """The lists of one tab. book: fundamentals.book.Book, for the price to book of the squeeze."""
    from time import monotonic
    names = [n for n, p in PLAN.items() if p['tab'] == tab]
    base = dict(setups=[dict(key=n, title=PLAN[n]['title'], rule=RULE[n], better=BETTER[n], tested=text(n), line=line(n), hold=PLAN[n]['hold']) for n in names], wait=WAIT, chase_pct=round(100*CHASE))
    d = load(home)
    if d is None:
        return dict(base, status='WAITING', rows=[], note='The list is being worked out. This takes about a minute the first time, then it is done every evening.')
    rows = [r for r in d['rows'] if r['setup'] in names]
    if live and broker is not None and now is not None and str(now.date()) > d['asof']:
        if monotonic()-_QUOTES['at'] > every:
            items = {r['id']: dict(segment='NSE_EQ', id=r['id'], kind='stock', symbol=r['symbol']) for r in d['rows'] if r['state'] in ('WAITING', 'IN TRADE') and r.get('id')}
            _QUOTES['at'] = monotonic()
            try:
                got = broker.market_quotes(list(items.values())[:500], now) if items else {}
            except Exception:
                got = {}
            if got:
                _QUOTES['data'] = got
            elif items:                                            # refused or empty: the last prices stay, and it is asked again soon
                _QUOTES['at'] = monotonic()-every+10
        rows = [today(r, _QUOTES['data'].get(str(r.get('id'))) or {}) if r['state'] in ('WAITING', 'IN TRADE') else r for r in rows]
    pages = book.rows() if book is not None and 'squeeze' in names else {}
    out = []
    for r in rows:
        if r['setup'] == 'squeeze':
            b = pages.get(r['symbol']) or {}
            bv = b.get('book_value')
            pb = round(r['close']/bv, 2) if isinstance(bv, (int, float)) and bv else None
            if bv is not None and (pb is None or pb <= .1):
                continue                                           # the screen's own last condition
            r = dict(r, pb=pb)
        out.append(r)
    return dict(base, status='OK', asof=d['asof'], built=d['built'], live=live, rows=out)


def main():
    from insights.config import ROOT
    from insights.sector_flow import industry_map
    from insights.smart_money import engine as E, panel as P, scans as S
    home = E.folder(ROOT)
    pn = P.Panel.load(home/'panel.npz')
    out = build(S.everything(pn), pn, E.ids(ROOT), home, industry_map(ROOT))
    print(f"{FILE}: {len(out['rows'])} setups as of {out['asof']}")


if __name__ == '__main__':
    sys.exit(main())
