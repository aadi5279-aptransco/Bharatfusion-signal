"""The weekly watchlist of Swing Trades: Super Trend + EMA 34 band + MACD on daily candles, made once a week (the user's picture of 1 January 2027, "How to
build a weekly swing trading watchlist in 15 minutes every Sunday").

Each point of the picture as a rule, on the last session of the week and with nothing after it:
  strong trend         Super Trend (10, 3) is up and the EMA 34 band (the 34 EMA of the highs and of the lows) is higher than ten sessions ago
  healthy pullback     three closes in a row above the band within the last 20 sessions, then a low back at or inside the band in the last five
  clean structure      no close under the band in the last ten sessions and Super Trend up on all of them
  confirmation         closed above the middle of the band, and MACD (12, 26, 9) is above its signal line
  focus 5 to 10        the ten whose close is nearest to the upper edge of the band, in ATRs, among shares trading 6 crore a day or more
The picture gives no entry and no stop. Ours, the version that did best on the earlier period (weekly_watch_study.py): buy next week above the week's high; out
on a daily close under the band (SL1, sold at the next open), at 3 ATR under the last session's high (SL2), at three times the risk, or after 20 sessions.

The list is made whenever the app is open after the week's last close (Friday, or Thursday before a Friday holiday), as soon as the evening's price table has that day, and through
the weekend until the next open; if the app did not run then, at the next start. `Weekly` is the clock of that,
the work is done in a process of its own:  python -m insights.smart_money.weekly_watch
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from insights.smart_money import own_setups as OS

FAST, SLOW, SIGNAL, BAND = 12, 26, 9, 34
ST_LEN, ST_MULT = 10, 3.
TOP = 10


def super_trend(h, l, c, n=ST_LEN, k=ST_MULT):
    """(up as a table of True/False, the line) for days x shares, the usual definition with Wilder's ATR. Days without a price keep the last state."""
    a = OS.wilder(dict(h=h, l=l, c=c), n).to_numpy()
    mid, px = ((h+l)/2).to_numpy(), c.to_numpy()
    days, shares = px.shape
    up, line = np.zeros(px.shape, bool), np.full(px.shape, np.nan)
    lo, hi, d, last = np.full(shares, np.nan), np.full(shares, np.nan), np.ones(shares, bool), np.full(shares, np.nan)
    with np.errstate(invalid='ignore'):
        for i in range(days):
            good = np.isfinite(px[i]) & np.isfinite(a[i]) & np.isfinite(mid[i])
            nlo, nhi = mid[i]-k*a[i], mid[i]+k*a[i]
            flat = np.where(np.isfinite(lo) & (last > lo), np.maximum(nlo, lo), nlo)
            roof = np.where(np.isfinite(hi) & (last < hi), np.minimum(nhi, hi), nhi)
            d = np.where(good, np.where(d, ~(px[i] < flat), px[i] > roof), d)          # as technical/ta.py and TradingView: today's close against today's line
            lo, hi, last = np.where(good, flat, lo), np.where(good, roof, hi), np.where(good, px[i], last)
            up[i], line[i] = d & np.isfinite(lo), np.where(d, lo, hi)
    frame = lambda x: pd.DataFrame(x, index=c.index, columns=c.columns)
    return frame(up), frame(line)


def week_ends(days, finished=True):
    """True on the last session of each calendar week. finished: the last day counts only when it is a Friday (or when the caller knows the week is over)."""
    d = pd.to_datetime([str(x) for x in days])
    wk = (d.isocalendar().year*100+d.isocalendar().week).to_numpy()
    out = np.r_[wk[1:] != wk[:-1], [finished is True or d[-1].weekday() == 4]]
    return out


def parts(t):
    x = t['x']
    c, h, l = x['c'], x['h'], x['l']
    up, line = super_trend(h, l, c)
    macd = OS.ema(c, FAST)-OS.ema(c, SLOW)
    sig = macd.ewm(span=SIGNAL, adjust=False, min_periods=SIGNAL).mean()
    top, bot = OS.ema(h, BAND), OS.ema(l, BAND)
    return dict(c=c, h=h, l=l, o=x['o'], up=up, line=line, macd=macd, sig=sig, top=top, bot=bot, mid=(top+bot)/2, a14=OS.wilder(x), rs=t['rs'],
                liquid=(c*x['v']).rolling(50, min_periods=40).median() >= OS.LIQUID)


def checks(p):
    """Every check of the picture as its own table, for the card."""
    c, top, bot = p['c'], p['top'], p['bot']
    every = lambda on, n: on.astype(float).rolling(n, min_periods=n).min() == 1
    some = lambda on, n: on.astype(float).rolling(n, min_periods=1).max() == 1
    return dict(trend=p['up'] & (p['mid'] > p['mid'].shift(10)),
                pullback=some(every(c > top, 3), 20) & some(p['l'] <= top, 5),
                structure=every((c >= bot) | c.isna(), 10) & every(p['up'], 10),
                momentum=(p['macd'] > p['sig']) & (c > p['mid']))


def rule(p):
    """(on, trigger, stop) on every day; the list uses the last session of a week."""
    on = p['liquid']
    for v in checks(p).values():
        on = on & v
    return on.fillna(False).astype(bool), p['h'], p['l'].rolling(5, min_periods=3).min()


def best(on, rs, top=TOP):
    """Only the `top` shares with the highest relative strength of each day."""
    r = rs.where(on).rank(axis=1, ascending=False, method='first')
    return on & (r <= top)


# ------------------------------------------------------------------------------------------------------------------ the list on the tab
FILE, KEEP, HOLD, MULT, REWARD = 'weekly_watch.json', 4, 20, 3., 3.
RISK = (.5, 15.)
# weekly_watch_study.py, 1 January 2027: (trades, won %, average net %, low, high), EARLIER and LATER.
RESULT = dict(drawn=((343, 32, -2.29, -3.57, -1.01), (257, 40, -.99, -2.49, .51)), best=((105, 42, .50, -1.84, 2.83), (79, 41, .64, -1.82, 3.10)))
RULE = ('From your picture: Super Trend (10, 3) up and the EMA 34 band rising, a pullback to the band, no close under it, and MACD above its signal line. Up to ten shares nearest to the band are listed. '
        'Your picture gives no entry or stop, so these are ours: buy next week above this week\'s high, and sell when a day closes under the band.')
LINE = 'about break-even: +0.5% and +0.6% a trade in the two periods, on few trades. That can be luck. Watch only.'


def text():
    (a, b), (c, d) = RESULT['drawn'], RESULT['best']
    return (f'On every liquid NSE share, July 2024 to December 2026, after 0.5% costs. First try, the ten strongest shares bought above the last day\'s high with the stop at the five-session low: {a[2]:+.2f}% a trade to '
            f'November 2025 ({a[0]} trades, {a[1]}% won) and {b[2]:+.2f}% in the year after ({b[0]}, {b[1]}% won). 2,448 changes were tried on the first period and nearly all lost. The best one is the version on this list, for the five '
            f'shares nearest to the band: {c[2]:+.2f}% a trade ({c[0]} trades, {c[1]}% won), then {d[2]:+.2f}% ({d[0]}, {d[1]}% won). The real average can be anywhere from {c[3]:+.1f}% to {c[4]:+.1f}%, and in the last year it did '
            'not beat the average share. So it is a list to watch, not a proven strategy.')


OVER = (15, 40)                                                    # the last daily candle of a session is there


def week_end(now, closed=None):
    """The last session of the last finished week. A week is finished when its last session has closed: on a Friday from 15:40 (on the Thursday when Friday is a holiday), and through
    the weekend to the next open. now: a datetime, or a date for a moment before its close."""
    if closed is None:
        from insights import holidays as HOL
        closed = lambda d: HOL.name(d, 'NSE')
    day, over = (now.date(), (now.hour, now.minute) >= OVER) if isinstance(now, datetime) else (now, False)
    friday = day+timedelta(days=4-day.weekday())
    for week in range(2):                                           # this week, then the one before
        for back in range(5):
            d = friday-timedelta(days=7*week+back)
            if not closed(d):
                if d < day or (d == day and over):
                    return d
                break
    return None                                                     # a week without a session


def follow(o, h, l, c, bot, i, j, trigger, stop, hold=HOLD):
    """The tested trade on the candles after the list day i: WAITING, CANCELLED, GAPPED, EXPIRED, IN TRADE, SELL (at the next open), STOP, BAND, TARGET, TIME."""
    n = len(c)
    for d in range(i+1, min(i+1+OS.WAIT, n)):
        if not np.isfinite(o[d, j]):
            continue
        if l[d, j] <= stop and h[d, j] <= trigger:
            return dict(state='CANCELLED', at=d)
        if h[d, j] <= trigger:
            continue
        if o[d, j] > trigger*(1+OS.CHASE):
            return dict(state='GAPPED', at=d)
        entry = float(max(o[d, j], trigger))
        target, last = entry+REWARD*(entry-stop), d+hold-1
        out = dict(entry=entry, entry_at=d)
        end = lambda state, z, px: dict(out, state=state, at=z, exit=float(px), net=100*(float(px)/entry-1)-OS.COST)
        for z in range(d, min(last, n-1)+1):
            if not np.isfinite(l[z, j]):
                continue
            if l[z, j] <= stop:
                return end('STOP', z, min(o[z, j], stop) if z > d else stop)
            if z > d and h[z, j] >= target:
                return end('TARGET', z, max(o[z, j], target))
            if z > d and np.isfinite(bot[z, j]) and c[z, j] < bot[z, j]:
                q = next((q for q in range(z+1, min(z+4, n)) if np.isfinite(o[q, j])), None)
                return end('BAND', q, o[q, j]) if q is not None else dict(out, state='SELL', at=z)
        return end('TIME', last, c[last, j]) if last < n and np.isfinite(c[last, j]) else dict(out, state='IN TRADE', left=max(0, last-(n-1)))
    return dict(state='WAITING', left=OS.WAIT-(n-1-i)) if n-1-i < OS.WAIT else dict(state='EXPIRED')


def one_list(p, days, symbols, dhan, industry, i):
    """The list made after session i, with what has happened to each share since."""
    c, top, bot, a = p['c'], p['top'], p['bot'], p['a14']
    near = -(c-top).abs()/a
    on = best(p['on'], near).to_numpy()[i]
    week_high = p['h'].iloc[max(0, i-4):i+1].max().to_numpy()
    o, h, l, cl, b = (p[k].to_numpy() for k in ('o', 'h', 'l', 'c', 'bot'))
    g = lambda k, j, at=i: float(p[k].iat[at, j])
    rows = []
    for j in sorted(np.nonzero(on)[0], key=lambda j: -near.iat[i, j]):
        trigger, stop = float(week_high[j]), g('h', j)-MULT*g('a14', j)
        if not (np.isfinite(trigger) and np.isfinite(stop)) or not RISK[0] <= 100*(trigger-stop)/trigger <= RISK[1]:
            continue
        s = follow(o, h, l, cl, b, i, j, trigger, stop)
        entry = s.get('entry') or trigger
        risk, band = entry-stop, float(b[-1, j])
        sym = str(symbols[j])
        rs = p['rs'].iat[i, j]
        row = dict(symbol=sym, id=dhan.get(sym), listed=str(days[i]), sector=industry.get(sym.upper()), rank=len(rows)+1, first=len(rows) < 5, trigger=round(trigger, 2), entry=round(entry, 2), stop=round(stop, 2),
                   band=round(band if stop < band < entry else (entry+stop)/2, 2), on_band=bool(stop < band < entry), risk_pct=round(100*risk/entry, 1), close=round(float(cl[-1, j]), 2), rs=None if not np.isfinite(rs) else int(rs),
                   why=[f'Super Trend up at {g("line", j):,.2f}', f'band {g("bot", j):,.2f} to {g("top", j):,.2f}, close {100*(g("c", j)/g("top", j)-1):+.1f}% from its upper edge', 'no close under the band for ten sessions',
                        f'MACD {g("macd", j):,.2f} above its signal {g("sig", j):,.2f}'], state=s['state'], **{f'target{k}': round(entry+k*risk, 2) for k in (1, 2, 3)})
        row.update({k: round(s[k], 2) for k in ('exit', 'net') if k in s}, **({'left': s['left']} if 'left' in s else {}))
        for k, at in (('entry_day', 'entry_at'), ('day', 'at')):
            if s.get(at) is not None:
                row[k] = str(days[s[at]])
        rows.append(row)
    return dict(week=str(days[i]), rows=rows)


def build(t, pn, dhan, home, industry, now=None, closed=None):
    """Write the list of the last finished week and the KEEP lists before it. None, and the old file stays, while that week's last prices are missing."""
    now = now or datetime.now()
    end = week_end(now, closed)
    days = [str(d) for d in pn.days]
    if end is None or str(end) not in days:
        return None
    p = parts(t)
    p['on'] = rule(p)[0]
    last = days.index(str(end))
    ends = [i for i in np.flatnonzero(week_ends(pn.days)) if i < last][-KEEP:]
    old = load(home) or {}
    out = dict(week=str(end), made=old.get('made') if old.get('week') == str(end) else now.isoformat(timespec='seconds'), asof=days[-1], built=now.isoformat(timespec='seconds'),
               rows=one_list(p, pn.days, pn.symbols, dhan, industry, last)['rows'], earlier=[one_list(p, pn.days, pn.symbols, dhan, industry, int(i)) for i in reversed(ends)])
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


_QUOTES = dict(at=-1e9, data={})


def snapshot(home, broker=None, now=None, live=False, every=60):
    base = dict(title='Weekly watchlist', rule=RULE, line=LINE, tested=text(), wait=OS.WAIT, chase_pct=round(100*OS.CHASE), hold=HOLD)
    d = load(home)
    if d is None:
        return dict(base, status='WAITING', rows=[], earlier=[], note='The list is being made. This takes about a minute.')
    rows = d['rows']
    if live and broker is not None and now is not None and str(now.date()) > d['asof']:
        if time.monotonic()-_QUOTES['at'] > every:
            _QUOTES['at'] = time.monotonic()
            items = [dict(segment='NSE_EQ', id=r['id'], kind='stock', symbol=r['symbol']) for r in rows if r['state'] in ('WAITING', 'IN TRADE') and r.get('id')]
            try:
                got = broker.market_quotes(items, now) if items else {}
            except Exception:
                got = {}
            if got:
                _QUOTES['data'] = got
            elif items:                                            # refused or empty: the last prices stay, and it is asked again soon
                _QUOTES['at'] = time.monotonic()-every+10
        rows = [OS.today(r, _QUOTES['data'].get(str(r.get('id'))) or {}) if r['state'] in ('WAITING', 'IN TRADE') else r for r in rows]
    done = [r for w in d.get('earlier') or [] for r in w['rows'] if r.get('net') is not None]
    return dict(base, status='OK', week=d['week'], made=d.get('made'), asof=d['asof'], live=live, rows=rows, earlier=d.get('earlier') or [],
                record=dict(trades=len(done), won=sum(r['net'] > 0 for r in done), avg=round(sum(r['net'] for r in done)/len(done), 2)) if done else None)


class Weekly:
    """Makes the list from the last close of the week to the next open while the app runs, or at the next start when it did not run then. Called every half minute by the smart money thread."""
    RETRY = 1800.

    def __init__(self, root, panel_day, building=lambda: False, tell=None, spawn=None, closed=None):
        self.home, self.root, self.panel_day, self.building, self.tell, self.closed = Path(root)/'smart_money', Path(root), panel_day, building, tell, closed
        self.spawn, self._proc, self._last, self._told = spawn or self._spawn, None, -1e9, set()

    def due(self, now):
        end = week_end(now, self.closed)
        d = load(self.home) or {}
        return end is not None and d.get('week', '') < str(end) and (self.panel_day() or '') >= str(end)

    def tick(self, now):
        if self._proc is not None and self._proc.poll() is None:
            return
        self._proc = None
        d = load(self.home)
        if d and d['week'] not in self._told:
            self._told.add(d['week'])
            fresh = (now.replace(tzinfo=None)-datetime.fromisoformat(d['made']).replace(tzinfo=None)) < timedelta(days=1)
            if self.tell and fresh and d['rows']:
                names = ', '.join(r['symbol'] for r in d['rows'][:10])
                self.tell(f"weekly-watch:{d['week']}", f"Weekly watchlist ready: {len(d['rows'])} shares", f'{names}. Each has a buy-above price, SL1, SL2 and three targets for the coming week. Watch only; no order is placed.', 'Swing Trades')
        if not self.building() and time.monotonic()-self._last > self.RETRY and self.due(now):
            self._last = time.monotonic()
            self._proc = self.spawn()

    def _spawn(self):
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
        return subprocess.Popen([sys.executable, '-m', 'insights.smart_money.weekly_watch'], cwd=str(Path(__file__).resolve().parents[2]), env=dict(os.environ, BHARATSIGNAL_INSIGHTS_HOME=str(self.root)),
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)


def main():
    from insights.config import IST, ROOT
    from insights.sector_flow import industry_map
    from insights.smart_money import engine as E, panel as P, scans as S
    home = E.folder(ROOT)
    pn = P.Panel.load(home/'panel.npz')
    out = build(S.everything(pn), pn, E.ids(ROOT), home, industry_map(ROOT), datetime.now(IST))
    print(f"{FILE}: {len(out['rows'])} shares of the week to {out['week']}, prices to {out['asof']}" if out else 'The prices of the last finished week are not here yet.')


if __name__ == '__main__':
    sys.exit(main())
