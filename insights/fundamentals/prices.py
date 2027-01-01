"""Returns over 1, 2 and 5 years for the company, its industry and the NIFTY 50, from Dhan daily candles.

Industry = the equal-weighted average of the listed peers (Screener's peer table, else the same NSE industry in the
NIFTY 500 list): each peer's own return over the period, then the average. Prices are adjusted for splits and bonus
issues found as a one-day gap of 30% or more that matches a split ratio; the company's results are checked against the
published stock-price CAGR.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import threading

import numpy as np
import pandas as pd

from insights.data_layer.transport import first, is_first

YEARS = (1, 2, 5)
DAYS = 5*366+45
RATIOS = (1/2, 1/3, 1/4, 1/5, 1/10, 2/3, 2, 3, 4, 5, 10, 1.5)
NIFTY = dict(segment='IDX_I', id='13', instrument='INDEX', kind='index', symbol='NIFTY 50')


def adjust(frame):
    """Close prices adjusted backwards for split- or bonus-like gaps. Returns (series, [(day, ratio)])."""
    c = frame['close'].astype(float)
    o = frame['open'].astype(float)
    gap = (o/c.shift(1)).to_numpy()
    factor = np.ones(len(c))
    found = []
    for i in range(1, len(c)):
        g = gap[i]
        if np.isfinite(g) and (g <= .7 or g >= 1.43):
            r = min(RATIOS, key=lambda x: abs(g/x-1))
            if abs(g/r-1) <= .04:
                factor[:i] *= r
                found.append((str(c.index[i].date()), round(r, 3)))
    return pd.Series(c.to_numpy()*factor, index=c.index), found


def period_return(close, years, end=None):
    """(total return %, CAGR %) over the last `years` years, or (None, None) when the history is shorter."""
    if close is None or close.empty:
        return None, None
    end = end or close.index[-1]
    start = end-timedelta(days=round(365.25*years))
    before = close[close.index <= start]
    if before.empty or (start-before.index[-1]).days > 10:
        return None, None
    a, b = float(before.iloc[-1]), float(close[close.index <= end].iloc[-1])
    if a <= 0:
        return None, None
    total = b/a-1
    return round(100*total, 1), round(100*((1+total)**(1/years)-1), 1)


def table(company, industry, nifty):
    """{years: {company|industry|nifty: dict(total, cagr)}}; industry is a list of peer series."""
    end = company.index[-1] if company is not None and not company.empty else None
    out = {}
    for y in YEARS:
        row = {}
        for key, s in (('company', company), ('nifty', nifty)):
            t, c = period_return(s, y, end)
            row[key] = dict(total=t, cagr=c)
        peers = [period_return(s, y, end)[0] for s in industry]
        peers = [p for p in peers if p is not None]
        if peers:
            total = float(np.mean(peers))
            row['industry'] = dict(total=round(total, 1), cagr=round(100*((1+total/100)**(1/y)-1), 1), peers=len(peers))
        else:
            row['industry'] = dict(total=None, cagr=None, peers=0)
        out[y] = row
    return out


def risk(company, nifty):
    """Volatility, beta against the NIFTY 50 (weekly, 2 years), worst fall over 5 years, 200-day average and 52-week range."""
    if company is None or len(company) < 60:
        return {}
    w = company.resample('W-FRI').last().pct_change()
    out = dict(volatility=round(float(company.pct_change().tail(252).std()*np.sqrt(252)*100), 1))
    if nifty is not None and len(nifty) > 60:
        n = nifty.resample('W-FRI').last().pct_change()
        both = pd.concat([w, n], axis=1).dropna().tail(104)
        if len(both) > 30 and both.iloc[:, 1].var() > 0:
            out['beta'] = round(float(both.cov().iloc[0, 1]/both.iloc[:, 1].var()), 2)
    peak = company.cummax()
    out['max_drawdown'] = round(float((company/peak-1).min()*100), 1)
    out['dma200'] = round(float(company.tail(200).mean()), 2)
    last = company.tail(252)
    out.update(high52=round(float(last.max()), 2), low52=round(float(last.min()), 2), close=round(float(company.iloc[-1]), 2),
               asof=str(company.index[-1].date()))
    return out


def load(broker, ids, symbol, peers, now, limit=8, cache=None):
    """Daily closes from Dhan: (company, [peer series], nifty, notes)."""
    notes = []
    lock = threading.Lock()

    def get(item):
        key = f"{item['segment']}-{item['id']}-{now.date()}"
        f = cache.get(key) if cache is not None else None
        if f is None:
            f = broker.daily(item, now, days=DAYS)
            if cache is not None:
                with lock:
                    cache[key] = f
        s, splits = adjust(f)
        s.index = pd.to_datetime([t.date() for t in s.index])
        for day, r in splits:
            with lock:
                notes.append(f"{item['symbol']}: price adjusted for a split or bonus on {day} (ratio {r}).")
        return s

    sid = ids.get(symbol)
    if not sid:
        raise ValueError(f'{symbol} is not in the Dhan share list')
    items = [dict(segment='NSE_EQ', id=sid, instrument='EQUITY', kind='stock', symbol=symbol), NIFTY]
    items += [dict(segment='NSE_EQ', id=ids[p], instrument='EQUITY', kind='stock', symbol=p) for p in peers if p != symbol and p in ids][:limit]

    def safe(item):
        try:
            return get(item)
        except Exception as exc:
            return exc
    with ThreadPoolExecutor(4,initializer=first,initargs=(is_first(),)) as pool:              # Dhan's data limit is well above 4 requests at a time.
        got = list(pool.map(safe, items))
    if isinstance(got[0], Exception):
        raise got[0]
    nifty = None if isinstance(got[1], Exception) else got[1]
    if nifty is None:
        notes.append(f'NIFTY 50 candles unavailable: {got[1]}')
    series = []
    for item, s in zip(items[2:], got[2:]):
        if isinstance(s, Exception):
            notes.append(f"{item['symbol']}: candles unavailable, left out of the industry average.")
        else:
            series.append(s)
    return got[0], series, nifty, notes
