"""Daily candles of the indices and the world markets, and what of them is known before an Indian session."""
from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from urllib.parse import quote
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd

CODES = dict(NIFTY='^NSEI', SENSEX='^BSESN', BANKNIFTY='^NSEBANK', VIX='^INDIAVIX', SPX='^GSPC', NASDAQ='^IXIC', USVIX='^VIX', US10Y='^TNX', CRUDE='BZ=F', GOLD='GC=F', USDINR='INR=X', DXY='DX-Y.NYB',
             NIKKEI='^N225', HANGSENG='^HSI')
NAMES = dict(SPX='S&P 500', NASDAQ='Nasdaq', USVIX='US VIX', US10Y='US 10-year yield', CRUDE='Brent crude', GOLD='Gold', USDINR='US dollar in rupees', DXY='Dollar index', NIKKEI='Nikkei 225', HANGSENG='Hang Seng')
HOSTS = ('query1.finance.yahoo.com', 'query2.finance.yahoo.com')


def fetch(key, since='2 years', opener=urlopen):
    """One market's daily candles: DataFrame(open, high, low, close) by local date, and the time of the newest price."""
    first = int(time.time())-int(since.split()[0])*366*86400
    problem = None
    for host in HOSTS:
        try:
            with opener(Request(f'https://{host}/v8/finance/chart/{quote(CODES[key])}?interval=1d&period1={first}&period2={int(time.time())+86400}', headers={'User-Agent': 'Mozilla/5.0'}), timeout=15) as r:
                d = json.loads(r.read(8_000_000))['chart']['result'][0]
            return frame(d)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            problem = exc
    raise OSError(f'{key}: {type(problem).__name__}')


def frame(d):
    q = d['indicators']['quote'][0]
    at = pd.to_datetime(d['timestamp'], unit='s', utc=True).tz_convert(d['meta'].get('exchangeTimezoneName') or 'UTC')
    x = pd.DataFrame({c: pd.to_numeric(pd.Series(q[c]), errors='coerce').to_numpy() for c in ('open', 'high', 'low', 'close')}, index=pd.DatetimeIndex(at.date))
    x = x[~x.index.duplicated(keep='last')].dropna()
    x = x[(x > 0).all(axis=1)]
    when = d['meta'].get('regularMarketTime')
    x.attrs['at'] = datetime.fromtimestamp(when, timezone.utc).isoformat() if when else None
    return x


def gather(keys=CODES, since='2 years', get=fetch):
    """(key -> candles, key -> problem)"""
    out, bad = {}, {}

    def one(k):
        try:
            return k, get(k, since)
        except OSError as exc:
            return k, str(exc)
    with ThreadPoolExecutor(4) as pool:
        for k, x in pool.map(one, keys):
            (bad if isinstance(x, str) else out)[k] = x
    return out, bad


def since_close(x, day, before):
    """Change in % of a market from its last close before the Indian session `day` ended to its last close before the morning of `before`.
    US and European sessions of `day` itself end after the Indian close, so they are news for the next session."""
    if x is None or not len(x):
        return np.nan
    a, b = x.index.searchsorted(pd.Timestamp(day))-1, x.index.searchsorted(pd.Timestamp(before))-1
    return np.nan if a < 0 or b <= a else 100*(x.close.iloc[b]/x.close.iloc[a]-1)


def asia_open(x, before):
    """Change in % of an Asian market's opening price on the morning of `before`, against its close before."""
    k = x.index.searchsorted(pd.Timestamp(before)) if x is not None and len(x) else 0
    if not k or k >= len(x) or x.index[k] != pd.Timestamp(before):
        return np.nan
    return 100*(x.open.iloc[k]/x.close.iloc[k-1]-1)


def iso(d):
    return d.isoformat() if isinstance(d, date) else str(d)
