"""Trap and trend-change checks from the chart's own candles (Phase 10, standalone engine).

Works on any candle series: the candles read off a screenshot (any broker, TradingView, any market) or, for the
back-test, saved Dhan candles. One set of pure functions for both, so what is tested is what runs. Every check at
candle j uses candles 0..j only; a swing point is known K candles after it (its right side), never earlier.

Traps (what to avoid):
  BULL TRAP / BEAR TRAP   a close beyond the last swing high (low), then within TRAP_LOOK candles a close back inside:
                          the breakout failed and its buyers (sellers) are trapped
  SWEEP HIGH / SWEEP LOW  a wick through the last swing high (low) that closes back inside with at least half of the
                          candle's range as wick beyond the body: stops above (below) were taken, then rejected
                          ("liquidity sweep", "stop hunt"); flagged as a liquidity pool when two swing points sit together
  EXTENDED                the close is more than EXTENDED_ATR average ranges from its 20-candle average: chasing risk
Trend change, early (what may come next):
  CHOCH UP / CHOCH DOWN   in a down-trend the first close above the last swing high (in an up-trend below the last
                          swing low): the change of character that comes before a new trend
  BULL / BEAR DIVERGENCE  a lower swing low (higher swing high) with a higher (lower) RSI 14 than the swing before it,
                          at least DIV_GAP candles apart, noted when volume also fell into the newer swing
  COMPRESSION             the 5-candle average range below COMPRESS of the 20-candle one: a move is building; its first
                          close out of the last 10 candles' range is COMPRESSION BREAKOUT UP / DOWN
No check predicts the future; each one's back-test result after costs (insights/chart_signals_study.py in the app)
is attached to it, and a kind that did not make money is shown as watch-only.
"""
from __future__ import annotations

# The back-test verdicts (insights/chart_signals_study.py in the app, run 19 Dec 2026 on 129 instruments, rules fixed
# before the run): by the chart's timeframe. Intraday charts use the 15-minute test, daily charts the swing test.
VERDICTS = {
 "intraday": {
  "BULL TRAP": {
   "works": False,
   "line": "Intraday (15-minute): 2024-25 18,337 trades, -0.10% a trade after costs, profit factor 0.73; Dec 2025-Dec 2026 9,833 trades, -0.09%, PF 0.75"
  },
  "BEAR TRAP": {
   "works": False,
   "line": "Intraday (15-minute): 2024-25 19,560 trades, -0.12% a trade after costs, profit factor 0.67; Dec 2025-Dec 2026 11,157 trades, -0.09%, PF 0.74"
  },
  "SWEEP HIGH": {
   "works": False,
   "line": "Intraday (15-minute): 2024-25 17,879 trades, -0.08% a trade after costs, profit factor 0.77; Dec 2025-Dec 2026 9,108 trades, -0.08%, PF 0.75"
  },
  "SWEEP LOW": {
   "works": False,
   "line": "Intraday (15-minute): 2024-25 19,458 trades, -0.13% a trade after costs, profit factor 0.63; Dec 2025-Dec 2026 9,919 trades, -0.13%, PF 0.63"
  },
  "CHOCH UP": {
   "works": False,
   "line": "Intraday (15-minute): 2024-25 12,852 trades, -0.10% a trade after costs, profit factor 0.7; Dec 2025-Dec 2026 7,286 trades, -0.11%, PF 0.67"
  },
  "CHOCH DOWN": {
   "works": False,
   "line": "Intraday (15-minute): 2024-25 12,866 trades, -0.06% a trade after costs, profit factor 0.8; Dec 2025-Dec 2026 7,063 trades, -0.07%, PF 0.76"
  },
  "BULL DIVERGENCE": {
   "works": False,
   "line": "Intraday (15-minute): 2024-25 7,463 trades, -0.08% a trade after costs, profit factor 0.79; Dec 2025-Dec 2026 4,157 trades, -0.11%, PF 0.71"
  },
  "BEAR DIVERGENCE": {
   "works": False,
   "line": "Intraday (15-minute): 2024-25 7,647 trades, -0.08% a trade after costs, profit factor 0.79; Dec 2025-Dec 2026 3,901 trades, -0.08%, PF 0.77"
  },
  "COMPRESSION BREAKOUT UP": {
   "works": False,
   "line": "Intraday (15-minute): 2024-25 984 trades, -0.05% a trade after costs, profit factor 0.84; Dec 2025-Dec 2026 293 trades, -0.09%, PF 0.63"
  },
  "COMPRESSION BREAKOUT DOWN": {
   "works": False,
   "line": "Intraday (15-minute): 2024-25 1,187 trades, -0.08% a trade after costs, profit factor 0.72; Dec 2025-Dec 2026 313 trades, -0.07%, PF 0.71"
  },
  "EXTENDED": {
   "works": False,
   "line": "Intraday (15-minute): 2024-25 120,008 trades, -0.11% a trade after costs, profit factor 0.56; Dec 2025-Dec 2026 76,592 trades, -0.10%, PF 0.56"
  }
 },
 "daily": {
  "BULL TRAP": {
   "works": False,
   "line": "Swing (daily, up to 10 days): 2024-25 1,046 trades, -0.17% a trade after costs, profit factor 0.92; Dec 2025-Dec 2026 593 trades, -0.09%, PF 0.95"
  },
  "BEAR TRAP": {
   "works": True,
   "line": "Swing (daily, up to 10 days): 2024-25 1,088 trades, +0.40% a trade after costs, profit factor 1.2; Dec 2025-Dec 2026 780 trades, +0.10%, PF 1.04; weaker on the later year, but better than buying on any day on both periods"
  },
  "SWEEP HIGH": {
   "works": False,
   "line": "Swing (daily, up to 10 days): 2024-25 876 trades, -0.01% a trade after costs, profit factor 0.99; Dec 2025-Dec 2026 408 trades, +0.08%, PF 1.05"
  },
  "SWEEP LOW": {
   "works": True,
   "line": "Swing (daily, up to 10 days): 2024-25 793 trades, +0.29% a trade after costs, profit factor 1.15; Dec 2025-Dec 2026 545 trades, +0.00%, PF 1.0; weaker on the later year, but better than buying on any day on both periods"
  },
  "CHOCH UP": {
   "works": False,
   "line": "Swing (daily, up to 10 days): 2024-25 654 trades, -0.38% a trade after costs, profit factor 0.79; Dec 2025-Dec 2026 449 trades, +0.18%, PF 1.13"
  },
  "CHOCH DOWN": {
   "works": False,
   "line": "Swing (daily, up to 10 days): 2024-25 701 trades, -0.69% a trade after costs, profit factor 0.63; Dec 2025-Dec 2026 376 trades, +0.16%, PF 1.11"
  },
  "BULL DIVERGENCE": {
   "works": False,
   "line": "Swing (daily, up to 10 days): 2024-25 261 trades, -0.75% a trade after costs, profit factor 0.72; Dec 2025-Dec 2026 169 trades, +0.80%, PF 1.41"
  },
  "BEAR DIVERGENCE": {
   "works": False,
   "line": "Swing (daily, up to 10 days): 2024-25 430 trades, -0.65% a trade after costs, profit factor 0.71; Dec 2025-Dec 2026 172 trades, -0.05%, PF 0.97"
  },
  "COMPRESSION BREAKOUT UP": {
   "works": False,
   "line": "Swing (daily, up to 10 days): 2024-25 1 trades, -2.51% a trade after costs, profit factor 0.0; Dec 2025-Dec 2026 no trades"
  },
  "COMPRESSION BREAKOUT DOWN": {
   "works": False,
   "line": "Swing (daily, up to 10 days): 2024-25 10 trades, +1.76% a trade after costs, profit factor 3.85; Dec 2025-Dec 2026 3 trades, -2.30%, PF 0.0"
  },
  "EXTENDED": {
   "works": False,
   "line": "Swing (daily, up to 10 days): 2024-25 3,387 trades, +0.09% a trade after costs, profit factor 1.09; Dec 2025-Dec 2026 2,320 trades, -0.24%, PF 0.79"
  }
 }
}
TESTED = ('Back-tested after costs on 129 NSE shares, indices and crude (2024-2026): on 15-minute candles every check lost; on '
          'daily candles held up to 10 days only a bear trap and a sweep of the lows (both bought) passed, with a small edge that '
          'was weaker on the later year. Skipping breakouts that had an opposing warning did not improve them. Watch-only otherwise.')


def verdict(kind, tf):
    """The back-test verdict of one check on a chart of timeframe tf (minutes and hours: intraday; 1D: daily)."""
    t = str(tf or '')
    horizon = 'daily' if t in ('1D', 'D', '1d', 'daily') else 'intraday' if t[:-1].isdigit() and t[-1:] in ('m', 'h') else None
    if horizon is None:
        return dict(works=False, line='Not tested on this timeframe (tested on 15-minute and daily candles): watch-only.')
    return VERDICTS[horizon].get(kind)

K = 3
RSI_N = 14
TRAP_LOOK = 3
SWEEP_WICK = .5
DIV_GAP = 5
DIV_RSI = 2.0
COMPRESS = .6
EXTENDED_ATR = 2.5
POOL_ATR = .1


def _ema(xs, n):
    out, k, e = [], 2/(n+1), None
    for x in xs:
        e = x if e is None else e+k*(x-e)
        out.append(e)
    return out


def _atr(h, l, c, n):
    out, a = [], None
    for i in range(len(c)):
        tr = h[i]-l[i] if i == 0 else max(h[i]-l[i], abs(h[i]-c[i-1]), abs(l[i]-c[i-1]))
        a = tr if a is None else a+(tr-a)/n
        out.append(a)
    return out


def _rsi(c, n=RSI_N):
    out, up, dn = [50.0], None, None
    for i in range(1, len(c)):
        d = c[i]-c[i-1]
        u, w = max(d, 0.), max(-d, 0.)
        up = u if up is None else up+(u-up)/n
        dn = w if dn is None else dn+(w-dn)/n
        out.append(100. if dn == 0 else 100-100/(1+up/dn))
    return out


def series(o, h, l, c, v=None):
    """Everything the checks need, worked out once and causally."""
    n = len(c)
    swings = []
    for i in range(K, n-K):
        left, right = range(i-K, i), range(i+1, i+K+1)
        if h[i] > max(h[j] for j in left) and h[i] >= max(h[j] for j in right):
            swings.append(dict(kind='H', i=i, price=h[i], known=i+K))
        if l[i] < min(l[j] for j in left) and l[i] <= min(l[j] for j in right):
            swings.append(dict(kind='L', i=i, price=l[i], known=i+K))
    swings.sort(key=lambda s: s['known'])
    return dict(o=o, h=h, l=l, c=c, v=v, n=n, swings=swings, atr=_atr(h, l, c, 14), atr5=_atr(h, l, c, 5), atr20=_atr(h, l, c, 20),
                rsi=_rsi(c), ema=_ema(c, 20))


class Known:
    """The swing points known at each candle, advanced one candle at a time (no look-ahead)."""

    def __init__(self, S):
        self.S, self.p, self.hs, self.ls = S, 0, [], []

    def at(self, j):
        sw = self.S['swings']
        while self.p < len(sw) and sw[self.p]['known'] <= j:
            (self.hs if sw[self.p]['kind'] == 'H' else self.ls).append(sw[self.p])
            self.p += 1
        return self.hs, self.ls


def trend_of(hs, ls):
    if len(hs) < 2 or len(ls) < 2:
        return 0
    if hs[-1]['price'] > hs[-2]['price'] and ls[-1]['price'] > ls[-2]['price']:
        return 1
    if hs[-1]['price'] < hs[-2]['price'] and ls[-1]['price'] < ls[-2]['price']:
        return -1
    return 0


def _p(x):
    return f'{x:,.2f}'.rstrip('0').rstrip('.')


def events(S, j, known):
    """The checks that fire on candle j (its close), each with kind, dir (+1 up, -1 down), level and a plain sentence."""
    o, h, l, c, v, atr = S['o'], S['h'], S['l'], S['c'], S['v'], S['atr'][j]
    hs, ls = known.at(j)
    out = []
    if j < 1 or atr <= 0:
        return out
    # traps: a break of the last swing that failed within TRAP_LOOK candles
    for sw, d in ((hs[-1] if hs else None, 1), (ls[-1] if ls else None, -1)):
        if not sw:
            continue
        lv = sw['price']
        back_in = c[j] < lv if d > 0 else c[j] > lv
        was_out = c[j-1] > lv if d > 0 else c[j-1] < lv
        if back_in and was_out:
            start = max(sw['known'], j-TRAP_LOOK)
            broke = [b for b in range(start, j) if (c[b] > lv if d > 0 else c[b] < lv)]
            if broke and j-broke[0] <= TRAP_LOOK:
                ext = max(h[broke[0]:j+1]) if d > 0 else min(l[broke[0]:j+1])
                kind = 'BULL TRAP' if d > 0 else 'BEAR TRAP'
                out.append(dict(kind=kind, group='trap', dir=-d, level=ext, i=j,
                                text=f"{kind.title()}: closed {'above' if d > 0 else 'below'} the swing {'high' if d > 0 else 'low'} {_p(lv)}, "
                                     f"then back {'below' if d > 0 else 'above'} it: avoid {'buying' if d > 0 else 'selling'} this break"))
    # liquidity sweeps: a wick through the last swing that closes back inside
    rng = h[j]-l[j]
    if rng > 0:
        if hs and h[j] > hs[-1]['price'] and c[j] < hs[-1]['price'] and (h[j]-max(o[j], c[j])) >= SWEEP_WICK*rng:
            pool = len(hs) > 1 and abs(hs[-1]['price']-hs[-2]['price']) <= POOL_ATR*atr
            out.append(dict(kind='SWEEP HIGH', group='trap', dir=-1, level=h[j], i=j,
                            text=f"Sweep of the highs {_p(hs[-1]['price'])}{' (equal highs: a liquidity pool)' if pool else ''}: wick through, close back below — stops taken, then rejected"))
        if ls and l[j] < ls[-1]['price'] and c[j] > ls[-1]['price'] and (min(o[j], c[j])-l[j]) >= SWEEP_WICK*rng:
            pool = len(ls) > 1 and abs(ls[-1]['price']-ls[-2]['price']) <= POOL_ATR*atr
            out.append(dict(kind='SWEEP LOW', group='trap', dir=1, level=l[j], i=j,
                            text=f"Sweep of the lows {_p(ls[-1]['price'])}{' (equal lows: a liquidity pool)' if pool else ''}: wick through, close back above — stops taken, then rejected"))
    # change of character against the trend
    tr = trend_of(hs, ls)
    if tr > 0 and ls and c[j] < ls[-1]['price'] <= c[j-1]:
        out.append(dict(kind='CHOCH DOWN', group='trend', dir=-1, level=ls[-1]['price'], i=j,
                        text=f"Change of character down: the up-trend's last higher low {_p(ls[-1]['price'])} closed below — an early sign the trend may turn"))
    if tr < 0 and hs and c[j] > hs[-1]['price'] >= c[j-1]:
        out.append(dict(kind='CHOCH UP', group='trend', dir=1, level=hs[-1]['price'], i=j,
                        text=f"Change of character up: the down-trend's last lower high {_p(hs[-1]['price'])} closed above — an early sign the trend may turn"))
    # momentum divergence, on the candle a swing becomes known
    rsi = S['rsi']
    for lst, d in ((hs, -1), (ls, 1)):
        if len(lst) >= 2 and lst[-1]['known'] == j and lst[-1]['i']-lst[-2]['i'] >= DIV_GAP:
            a, b = lst[-2], lst[-1]
            higher = b['price'] > a['price']
            if (d < 0 and higher and rsi[b['i']] < rsi[a['i']]-DIV_RSI) or (d > 0 and not higher and rsi[b['i']] > rsi[a['i']]+DIV_RSI):
                vol = ''
                if v:
                    va = sum(v[max(0, a['i']-4):a['i']+1])/len(v[max(0, a['i']-4):a['i']+1])
                    vb = sum(v[max(0, b['i']-4):b['i']+1])/len(v[max(0, b['i']-4):b['i']+1])
                    if vb < va:
                        vol = ' on lower volume'
                kind = 'BEAR DIVERGENCE' if d < 0 else 'BULL DIVERGENCE'
                out.append(dict(kind=kind, group='trend', dir=d, level=b['price'], i=j,
                                text=f"{kind.title()}: {'higher high' if d < 0 else 'lower low'} {_p(b['price'])} with {'lower' if d < 0 else 'higher'} RSI "
                                     f"({rsi[b['i']]:.0f} against {rsi[a['i']]:.0f}){vol} — momentum fading"))
    # compression and its breakout; chasing risk
    a5, a20 = S['atr5'][j], S['atr20'][j]
    if j >= 20 and a20 > 0 and a5/a20 < COMPRESS:
        lo, hi = min(l[j-10:j]), max(h[j-10:j])
        out.append(dict(kind='COMPRESSION', group='trend', dir=0, level=None, low=lo, high=hi, i=j,
                        text=f"Compression: the last 5 candles' average range is {100*a5/a20:.0f}% of the last 20's — a move is building between {_p(lo)} and {_p(hi)}"))
    if j >= 21 and S['atr20'][j-1] > 0 and S['atr5'][j-1]/S['atr20'][j-1] < COMPRESS:
        lo, hi = min(l[j-11:j-1]), max(h[j-11:j-1])
        if c[j] > hi >= c[j-1]:
            out.append(dict(kind='COMPRESSION BREAKOUT UP', group='trend', dir=1, level=hi, i=j, text=f"First close above the compression range {_p(lo)}-{_p(hi)}"))
        elif c[j] < lo <= c[j-1]:
            out.append(dict(kind='COMPRESSION BREAKOUT DOWN', group='trend', dir=-1, level=lo, i=j, text=f"First close below the compression range {_p(lo)}-{_p(hi)}"))
    ext = (c[j]-S['ema'][j])/atr
    if abs(ext) > EXTENDED_ATR:
        out.append(dict(kind='EXTENDED', group='trap', dir=-1 if ext > 0 else 1, level=c[j], i=j,
                        text=f"Extended: {abs(ext):.1f} average ranges {'above' if ext > 0 else 'below'} the 20-candle average — chasing {'buys' if ext > 0 else 'sells'} here often gets caught"))
    return out


def scan(items, volume=None, last=3):
    """The checks on the last few completed candles of a picture: (signals, context)."""
    o, h, l, c = ([float(x[k]) for x in items] for k in ('o', 'h', 'l', 'c'))
    v = [float(x) for x in volume] if volume and len(volume) == len(items) else None
    S = series(o, h, l, c, v)
    kn = Known(S)
    found = []
    for j in range(1, len(c)):
        ev = events(S, j, kn)
        if j >= len(c)-last:
            found += ev
    hs, ls = kn.at(len(c)-1)
    ctx = dict(trend={1: 'up-trend', -1: 'down-trend', 0: 'range'}[trend_of(hs, ls)], rsi=round(S['rsi'][-1], 1),
               atr=round(S['atr'][-1], 2), compression=round(S['atr5'][-1]/S['atr20'][-1], 2) if S['atr20'][-1] else None)
    return found, ctx
