"""Daily candles of every NSE share as one table: rows are trading days, columns are shares.

It starts from the daily candles collected for the gap study (Dhan, adjusted for splits and bonuses) and is kept current
from the NSE bhavcopy, one public file a day for every share, which also carries the delivery percentage. On the day a
share goes ex split or bonus the older prices are scaled by the same ratio here: from NSE's previous close when it was
adjusted, and otherwise from NSE's corporate-actions list (actions.py) or the opening price (splits.py), because NSE leaves
the previous close of most splits as it was.
repair() does the same for the days that were saved before 28 December 2026.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import numpy as np

from insights.smart_money.actions import between
from insights.smart_money.splits import announced, split_ratio

FIELDS = ('open', 'high', 'low', 'close', 'volume', 'delivery')
BHAVCOPY = 'https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{day}.csv'
KEEP_DAYS = 800                       # About three years and two months: enough for a two-year high and a year of RS.


class SourceError(ValueError):
    pass


@dataclass
class Panel:
    days: np.ndarray                  # 'YYYY-MM-DD', ascending
    symbols: np.ndarray               # NSE symbols
    data: dict = field(default_factory=dict)       # name -> float array (days x shares), NaN where unknown

    def __getattr__(self, name):
        if name in FIELDS:
            return self.data[name]
        raise AttributeError(name)

    def upto(self, day):
        """The table as it was known at the close of `day`."""
        k = int(np.searchsorted(self.days, day, side='right'))
        return Panel(self.days[:k], self.symbols, {n: a[:k] for n, a in self.data.items()})

    def save(self, path):
        path = Path(path)
        tmp = path.with_suffix('.tmp.npz')
        np.savez_compressed(tmp, days=self.days.astype('U10'), symbols=self.symbols.astype('U32'), **{n: a.astype(np.float32) for n, a in self.data.items()})
        os.replace(tmp, path)

    @classmethod
    def load(cls, path):
        with np.load(path, allow_pickle=False) as z:
            return cls(z['days'], z['symbols'], {n: z[n].astype(float) for n in FIELDS if n in z.files})


def from_gap_study(folder, since='2023-06-01'):
    """The seed: one compressed file of daily candles per share, named by Dhan's security id."""
    folder = Path(folder)
    names = {x['id']: x['symbol'] for x in json.loads((folder/'shares.json').read_text('utf-8'))}
    rows = {}
    for path in sorted((folder/'daily').glob('*.npz')):
        symbol = names.get(path.stem)
        if not symbol:
            continue
        with np.load(path, allow_pickle=False) as z:
            rows[symbol] = {k: z[k] for k in ('day', 'open', 'high', 'low', 'close', 'volume')}
    days = np.array(sorted({d for r in rows.values() for d in r['day'] if d >= since}), dtype='U10')
    # A day on which fewer than a fifth of the shares traded is not a full session (a special session or bad data).
    count = {d: 0 for d in days}
    for r in rows.values():
        for d in r['day']:
            if d in count:
                count[d] += 1
    days = np.array([d for d in days if count[d] >= .2*len(rows)], dtype='U10')
    symbols = np.array(sorted(rows), dtype='U32')
    at = {d: i for i, d in enumerate(days)}
    data = {n: np.full((len(days), len(symbols)), np.nan) for n in FIELDS}
    for j, s in enumerate(symbols):
        r = rows[s]
        idx = np.array([at.get(d, -1) for d in r['day']])
        ok = idx >= 0
        for n in ('open', 'high', 'low', 'close', 'volume'):
            data[n][idx[ok], j] = r[n][ok]
    return Panel(days, symbols, data)


def fetch_bhavcopy(day, timeout=20):
    """One NSE file with every share's prices, traded quantity and delivery for `day`."""
    url = BHAVCOPY.format(day=day.strftime('%d%m%Y'))
    req = Request(url, headers={'User-Agent': 'Mozilla/5.0 (research; read-only public file)', 'Accept': 'text/csv,*/*',
                                'Referer': 'https://www.nseindia.com/all-reports'})
    try:
        with urlopen(req, timeout=timeout) as r:
            if not r.geturl().startswith('https://nsearchives.nseindia.com/'):
                raise SourceError('NSE sent the request elsewhere')
            raw = r.read(20_000_001)
    except HTTPError as exc:
        raise SourceError(f'NSE bhavcopy for {day} is not available (HTTP {exc.code})') from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise SourceError(f'NSE bhavcopy for {day} could not be read') from exc
    return raw


def parse_bhavcopy(raw, day):
    """Rows of the EQ, BE and BZ series: symbol -> open, high, low, close, volume, delivery %, previous close."""
    text = raw.decode('utf-8-sig', errors='replace')
    if '<html' in text[:400].lower():
        raise SourceError('NSE returned a web page, not the bhavcopy')
    reader = csv.reader(io.StringIO(text))
    head = [re.sub(r'\s+', '', h).upper() for h in next(reader, [])]
    need = ('SYMBOL', 'SERIES', 'DATE1', 'PREV_CLOSE', 'OPEN_PRICE', 'HIGH_PRICE', 'LOW_PRICE', 'CLOSE_PRICE', 'TTL_TRD_QNTY', 'DELIV_PER')
    if not all(n in head for n in need):
        raise SourceError('The bhavcopy columns are not the expected ones')
    at = {n: head.index(n) for n in need}
    out = {}
    stamp = day.strftime('%d-%b-%Y').upper()
    for row in reader:
        if len(row) < len(head):
            continue
        if row[at['SERIES']].strip() not in ('EQ', 'BE', 'BZ'):
            continue
        if row[at['DATE1']].strip().upper() != stamp:
            raise SourceError('The bhavcopy is for another day')
        num = lambda n: float(row[at[n]].strip()) if row[at[n]].strip() not in ('', '-') else np.nan
        try:
            out[row[at['SYMBOL']].strip()] = dict(open=num('OPEN_PRICE'), high=num('HIGH_PRICE'), low=num('LOW_PRICE'), close=num('CLOSE_PRICE'),
                                                   volume=num('TTL_TRD_QNTY'), delivery=num('DELIV_PER'), previous=num('PREV_CLOSE'))
        except ValueError:
            continue
    if len(out) < 500:
        raise SourceError('The bhavcopy has too few shares')
    return out


def _rescale(data, k, j, ratio):
    """Puts the first k sessions of share j on a new price scale. Volumes go the other way, so the traded value stays."""
    for n in ('open', 'high', 'low', 'close'):
        data[n][:k, j] *= ratio
    data['volume'][:k, j] /= ratio


def repair(panel):
    """Takes the splits, bonuses and data jumps out of a saved table: (table, [(day, symbol, ratio), ...]). The opening of a
    session is compared with the last close before it, also across days without trading. A repaired table has none left, so
    running it again changes nothing."""
    o, c = panel.open, panel.close
    if len(panel.days) < 2:
        return panel, []
    at = np.where(np.isfinite(c), np.arange(len(c))[:, None], 0)
    before = np.take_along_axis(c, np.maximum.accumulate(at, axis=0), axis=0)[:-1]
    with np.errstate(divide='ignore', invalid='ignore'):
        gap = o[1:]/before
        jumps = np.argwhere((gap < .7) | (gap > 1.6))
    found = [(int(i)+1, int(j), split_ratio(gap[i, j])) for i, j in jumps]
    found = [x for x in found if x[2] != 1.]
    if not found:
        return panel, []
    data = {n: a.copy() for n, a in panel.data.items()}
    for i, j, ratio in found:
        _rescale(data, i, j, ratio)
    return Panel(panel.days, panel.symbols, data), [(str(panel.days[i]), str(panel.symbols[j]), round(ratio, 4)) for i, j, ratio in found]


def catch_up(panel, events):
    """Announced splits and bonuses that a saved table missed, for the first evening with NSE's list. Only where the opening is
    close to the announced ratio (within a third of the way to no change): Dhan's older candles are adjusted already."""
    col = {str(s): j for j, s in enumerate(panel.symbols)}
    data, found = None, []
    for s, day in sorted({(e['symbol'], e['day']) for e in events}):
        if s not in col or day > str(panel.days[-1]):
            continue
        c = (data or panel.data)['close'][:, col[s]]
        known = np.flatnonzero(np.isfinite(c))
        n = int(np.searchsorted(panel.days[known], day)) if len(known) else 0
        ratio = between([e for e in events if (e['symbol'], e['day']) == (s, day)], '', day)[s]
        if not 0 < n < len(known) or ratio <= 0 or ratio == 1.:
            continue
        gap = (data or panel.data)['open'][known[n], col[s]]/c[known[n-1]]
        if not np.isfinite(gap) or gap <= 0 or abs(np.log(gap/ratio)) > abs(np.log(ratio))/3:
            continue
        data = data or {k: a.copy() for k, a in panel.data.items()}
        _rescale(data, known[n], col[s], ratio)
        found.append((str(panel.days[known[n]]), s, round(ratio, 4)))
    return (Panel(panel.days, panel.symbols, data) if found else panel), found


def add_day(panel, day, rows, events=()):
    """Append one session. Older prices are scaled, and volumes the other way, when the share went ex split or bonus: NSE's
    previous close differs from ours by more than 2%, the change was announced (`events`, from actions.py), or the opening is a
    jump no market can make (split_ratio).

    When more than 5% of all shares differ, a session is missing from the table and the differences are that day's ordinary
    moves, so only the split-sized ones count."""
    key = day.isoformat() if isinstance(day, date) else str(day)
    if len(panel.days) and key <= panel.days[-1]:
        return panel, []
    symbols = list(panel.symbols)
    new = [s for s in rows if s not in set(symbols)]
    symbols += new
    width = len(symbols)
    data = {}
    for n in FIELDS:
        a = panel.data.get(n, np.full((len(panel.days), len(panel.symbols)), np.nan))
        a = np.concatenate([a, np.full((len(panel.days), width-a.shape[1]), np.nan)], axis=1)
        data[n] = np.concatenate([a, np.full((1, width), np.nan)], axis=0)
    adjusted = []
    col = {s: j for j, s in enumerate(symbols)}
    ours, notice = {}, {}
    coming = {e['symbol'] for e in events}
    for s in rows:
        last = data['close'][:-1, col[s]]
        known = np.flatnonzero(np.isfinite(last))
        if len(known):
            ours[s] = float(last[known[-1]])
            if s in coming:                            # Since this share last traded, which can be before the last session.
                notice[s] = between([e for e in events if e['symbol'] == s], panel.days[known[-1]], key).get(s)
    nse = {s: rows[s]['previous']/x for s, x in ours.items() if np.isfinite(rows[s]['previous']) and rows[s]['previous'] > 0}
    missing = len(nse) >= 100 and sum(abs(x-1) > .02 for x in nse.values()) > .05*len(nse)
    for s, r in rows.items():
        j = col[s]
        if s in ours:
            ratio = nse.get(s, 1.)
            ratio = split_ratio(ratio) if missing else ratio if abs(ratio-1) > .02 else 1.
            first = r['open'] if np.isfinite(r['open']) and r['open'] > 0 else r['close']
            if notice.get(s) is not None:
                ratio = announced(notice[s], first/ours[s])
            else:
                ratio *= split_ratio(first/(ours[s]*ratio))
            if ratio != 1.:
                _rescale(data, len(panel.days), j, ratio)
                adjusted.append((s, round(float(ratio), 4)))
        for n in FIELDS:
            data[n][-1, j] = r[n]
    days = np.append(panel.days, key).astype('U10')
    out = Panel(days, np.array(symbols, dtype='U32'), data)
    if len(days) > KEEP_DAYS:
        out = Panel(days[-KEEP_DAYS:], out.symbols, {n: a[-KEEP_DAYS:] for n, a in data.items()})
    return out, adjusted
