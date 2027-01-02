"""Today's daily candle from NSE's own end-of-day files, for the evening before Dhan publishes it.

After the close, Dhan's daily candles often stop at the session before, sometimes until late at night. Every tab that
needs the last completed session (Pre-Market, Swing Trades, Multibagger, Positional, the dashboard) then had to wait.
NSE publishes the official open, high, low, close and traded quantity of every share (the bhavcopy) and of every NSE
index (ind_close_all) in the evening. This module adds that one candle to a Dhan daily history when:

  * the time is after the close and Dhan has no candle for today,
  * NSE has published today's file (it does not exist on a holiday, so a holiday is never filled),
  * for a share, NSE's previous close agrees with Dhan's last close within 0.5%, so no session is missing in between
    and no split or bonus has changed the prices. Otherwise nothing is added and the tab waits for Dhan as before.

Files are kept in <data folder>/official_close. A file that is not published yet is asked for again after ten minutes.
"""
import csv
import io
import json
import math
import re
import threading
import time
from urllib.request import Request, urlopen

import pandas as pd

from insights.config import IST, ROOT

INDEX_FILE = 'https://nsearchives.nseindia.com/content/indices/ind_close_all_{day}.csv'
ALIASES = {'NIFTY': 'NIFTY50', 'BANKNIFTY': 'NIFTYBANK', 'FINNIFTY': 'NIFTYFINANCIALSERVICES', 'MIDCPNIFTY': 'NIFTYMIDCAPSELECT',
           'NIFTYNXT50': 'NIFTYNEXT50', 'NIFTYMIDCAP100': 'NIFTYMIDCAP100'}
RETRY = 600
AGREE = .005
SOURCE = 'NSE official end-of-day file'

_lock = threading.Lock()
_memory = {}
_tried = {}


def key(name):
    return re.sub(r'[^A-Z0-9]', '', str(name or '').upper())


def folder():
    return ROOT/'official_close'


def _get(url):
    req = Request(url, headers={'User-Agent': 'Mozilla/5.0 (research; read-only public file)', 'Accept': 'text/csv,*/*'})
    with urlopen(req, timeout=20) as r:
        if not r.geturl().startswith('https://nsearchives.nseindia.com/'):
            raise ValueError('NSE sent the request elsewhere')
        return r.read(25_000_001)


def parse_indices(raw, day):
    """Index name -> open, high, low, close, volume of `day` from NSE's ind_close_all file."""
    text = raw.decode('utf-8-sig', errors='replace')
    if '<html' in text[:400].lower():
        raise ValueError('NSE returned a web page, not the index file')
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        raise ValueError('Empty index file')
    head = [h.strip() for h in rows[0]]
    need = ('Index Name', 'Index Date', 'Open Index Value', 'High Index Value', 'Low Index Value', 'Closing Index Value')
    if not all(n in head for n in need):
        raise ValueError('The index file columns are not the expected ones')
    at = {n: head.index(n) for n in need}
    volume = head.index('Volume') if 'Volume' in head else None
    stamp = day.strftime('%d-%m-%Y')
    out = {}
    for r in rows[1:]:
        if len(r) < len(head):
            continue
        if r[at['Index Date']].strip() != stamp:
            raise ValueError('The index file is for another day')
        try:
            o, h, l, c = (float(r[at[n]]) for n in need[2:])
        except ValueError:
            continue
        try:
            v = float(r[volume]) if volume is not None else math.nan
        except ValueError:
            v = math.nan
        out[key(r[at['Index Name']])] = dict(open=o, high=h, low=l, close=c, volume=v)
    if len(out) < 20:
        raise ValueError('The index file has too few indices')
    return out


def day_rows(day, kind):
    """The parsed NSE file of `day` ('stocks' or 'indices'), or None while NSE has not published it."""
    name = f'{day.isoformat()}_{kind}'
    with _lock:
        if name in _memory:
            return _memory[name]
        path = folder()/(name+'.json')
        try:
            rows = json.loads(path.read_text(encoding='utf-8'))
            _memory[name] = rows
            return rows
        except (OSError, ValueError):
            pass
        last = _tried.get(name)
        if last is not None and 0 <= time.monotonic()-last < RETRY:
            return None
        _tried[name] = time.monotonic()
    try:
        if kind == 'stocks':
            from insights.smart_money.panel import fetch_bhavcopy, parse_bhavcopy
            got = parse_bhavcopy(fetch_bhavcopy(day), day)
            rows = {key(k): {f: v[f] for f in ('open', 'high', 'low', 'close', 'volume', 'previous')} for k, v in got.items()}
        else:
            rows = parse_indices(_get(INDEX_FILE.format(day=day.strftime('%d%m%Y'))), day)
    except Exception:                                   # Not published yet, a holiday, or NSE unreachable: wait for Dhan.
        return None
    with _lock:
        _memory[name] = rows
        try:
            folder().mkdir(parents=True, exist_ok=True)
            tmp = folder()/(name+'.tmp')
            tmp.write_text(json.dumps(rows), encoding='utf-8')
            tmp.replace(folder()/(name+'.json'))
        except OSError:
            pass
    return rows


def _number(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return math.nan
    return v


def bar_for(day, ticker, last_close):
    """One share's official candle of `day` as a dict, only when NSE's previous close agrees with `last_close`."""
    rows = day_rows(day, 'stocks')
    bar = (rows or {}).get(key(ticker))
    if not bar:
        return None
    o, h, l, c, previous = (_number(bar.get(k)) for k in ('open', 'high', 'low', 'close', 'previous'))
    if not all(math.isfinite(v) and v > 0 for v in (o, h, l, c, previous)) or not l <= min(o, c) <= max(o, c) <= h:
        return None
    if not (math.isfinite(last_close) and abs(last_close/previous-1) <= AGREE):
        return None
    v = _number(bar.get('volume'))
    return dict(open=o, high=h, low=l, close=c, volume=v if math.isfinite(v) else 0.)


def fill(frame, item, now, rows=None):
    """`frame` with today's official candle added when Dhan has none yet; otherwise `frame` unchanged."""
    segment = str(item.get('segment') or '')
    if segment not in ('NSE_EQ', 'IDX_I') or 'oi' in getattr(frame, 'columns', ()):
        return frame
    today = now.astimezone(IST).date()
    if len(frame) and frame.index[-1].date() >= today:
        return frame
    stock = segment == 'NSE_EQ'
    if rows is None:
        rows = day_rows(today, 'stocks' if stock else 'indices')
    if not rows:
        return frame
    name = key(item.get('ticker') or item.get('symbol')) if stock else ALIASES.get(key(item.get('symbol')), key(item.get('symbol')))
    bar = rows.get(name)
    if not bar:
        return frame
    o, h, l, c = (_number(bar.get(k)) for k in ('open', 'high', 'low', 'close'))
    if not all(math.isfinite(v) and v > 0 for v in (o, h, l, c)) or not l <= min(o, c) <= max(o, c) <= h:
        return frame
    if len(frame):
        last = float(frame['close'].iloc[-1])
        previous = _number(bar.get('previous'))
        if stock:
            if not math.isfinite(previous) or abs(last/previous-1) > AGREE:
                return frame                            # A session is missing or the prices were adjusted: do not guess.
        elif abs(o/last-1) > .1:
            return frame
    v = _number(bar.get('volume'))
    row = pd.DataFrame([dict(open=o, high=h, low=l, close=c, volume=v if math.isfinite(v) else 0.)],
                       index=pd.DatetimeIndex([pd.Timestamp(today).tz_localize(IST)]))
    out = pd.concat([frame, row[[k for k in frame.columns if k in row.columns] or list(row.columns)]]) if len(frame) else row
    out.attrs = dict(frame.attrs, official_fill=dict(day=today.isoformat(), source=SOURCE))
    return out
