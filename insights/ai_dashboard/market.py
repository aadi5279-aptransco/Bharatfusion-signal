"""Public, read-only market inputs. No account session or API key is used."""
import csv
import io
import json
import math
import re
import threading
import time
from http.cookiejar import CookieJar
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPCookieProcessor, Request, build_opener

import numpy as np
import pandas as pd

from insights.alpha.sessions import cash_session_bounds
from insights.config import IST

INDICES = {"NIFTY": "^NSEI", "BANKNIFTY": "^NSEBANK", "SENSEX": "^BSESN"}
INTERVALS = {"1m": "8d", "3m": "8d", "5m": "1mo", "15m": "1mo", "60m": "1y", "1d": "5y"}
JOINED = {"3m": ("1m", 3)}              # The public source has no 3-minute candles, so three 1-minute ones are joined.
NSE = "https://www.nseindia.com"
_local = threading.local()


class SourceError(RuntimeError):
    """A public source did not supply usable observations."""


def symbol(value):
    value = value.strip().upper() if isinstance(value, str) else ""
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9&.-]{0,24}", value):
        raise ValueError("Enter an NSE ticker or NIFTY, BANKNIFTY or SENSEX.")
    return value


def number(value):
    try:
        v = float(str(value).replace(",", ""))
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def get(url, timeout=8):
    if not hasattr(_local, "opener"):
        _local.opener = build_opener(HTTPCookieProcessor(CookieJar()))
    def read(address):
        req = Request(address, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
                                        "Accept": "*/*", "Accept-Language": "en-IN,en;q=0.9"})
        with _local.opener.open(req, timeout=min(timeout, 8)) as response:
            raw = response.read(12_000_001)
            if len(raw) > 12_000_000:
                raise SourceError("Public response exceeded the size limit")
            return raw
    try:
        return read(url)
    except OSError as exc:
        if urlsplit(url).hostname == "www.nseindia.com" and getattr(exc, "code", 0) in (401, 403):
            try:
                read(NSE + "/")
                return read(url)
            except OSError:
                pass
        raise SourceError("Public source unavailable: " + str(urlsplit(url).hostname)) from exc


def get_json(url, timeout=8):
    try:
        return json.loads(get(url, timeout))
    except (ValueError, UnicodeError) as exc:
        raise SourceError("Public source returned an unreadable response") from exc


def constituents():
    from insights.nifty500 import SOURCE, constituents as checked_constituents
    for url in ("https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv", SOURCE):
        try:
            raw = get(url).decode("utf-8-sig")
            members = {r["ticker"] for r in checked_constituents(raw) if r["series"] == "EQ" and not r["dummy"]}
            rows = {r["Symbol"]: r for r in csv.DictReader(io.StringIO(raw)) if r.get("Symbol") in members}
            if rows:
                return rows
        except (SourceError, ValueError, KeyError):
            continue
    raise SourceError("Nifty 500 membership unavailable")


def watch(index):
    encoded = quote(index, safe="")
    urls = [f"{NSE}/api/NextApi/apiClient/marketWatchApi?functionName=getIndicesData&symbol={encoded}",
            f"{NSE}/api/equity-stockIndices?index={encoded}"]
    for url in urls:
        try:
            body = get_json(url)
            item = body["data"]
            rows = item["data"] if isinstance(item, dict) else item
            stamp = (item.get("timestamp") if isinstance(item, dict) else None) or body.get("timestamp")
            result = {}
            for row in rows:
                ticker = row.get("symbol")
                series = row.get("series") or (row.get("meta") or {}).get("activeSeries") or []
                if not ticker or not (series == "EQ" or isinstance(series, list) and "EQ" in series):
                    continue
                last, opening, previous = [number(row.get(k)) for k in ("lastPrice", "open", "previousClose")]
                if last is None or last <= 0:
                    continue
                value = number(row.get("totalTradedValue"))
                result[ticker] = {"symbol": ticker, "name": row.get("companyName") or (row.get("meta") or {}).get("companyName") or ticker,
                                  "last": last, "open": opening, "from_open": change(last, opening),
                                  "change": change(last, previous), "turnover_cr": value / 1e7 if value is not None else None,
                                  "sector": (row.get("meta") or {}).get("industry") or row.get("industry"),
                                  "as_of": row.get("lastUpdateTime") or stamp}
            if result:
                return {"stocks": result, "as_of": stamp or next((x["as_of"] for x in result.values() if x["as_of"]), None)}
        except (SourceError, KeyError, TypeError, AttributeError):
            continue
    raise SourceError("NSE did not return quotes for " + index)


def change(last, start):
    return round((last / start - 1) * 100, 3) if last is not None and start and start > 0 else None


def indices():
    body = get_json(NSE + "/api/allIndices")
    result = {}
    for row in body.get("data", []):
        last = number(row.get("last"))
        if not row.get("index") or not last:
            continue
        result[row["index"]] = {"last": last, "today": change(last, number(row.get("previousClose"))),
                                "week": change(last, number(row.get("oneWeekAgoVal"))),
                                "month": number(row.get("perChange30d")), "advances": number(row.get("advances")),
                                "declines": number(row.get("declines")), "as_of": row.get("lastUpdateTime") or body.get("timestamp")}
    if not result:
        raise SourceError("NSE index quotes unavailable")
    return result


def index_quote(ticker):
    path = "/v8/finance/chart/" + quote(INDICES[ticker], safe="") + "?interval=1m&range=1d"
    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        try:
            meta = get_json("https://" + host + path)["chart"]["result"][0]["meta"]
            last, prev = number(meta.get("regularMarketPrice")), number(meta.get("previousClose") or meta.get("chartPreviousClose"))
            ts = meta.get("regularMarketTime")
            if last and ts:
                return {"last": last, "today": change(last, prev), "as_of": pd.to_datetime(ts, unit="s", utc=True).tz_convert(IST).isoformat()}
        except (SourceError, ValueError, KeyError, TypeError, IndexError):
            continue
    raise SourceError("Index quote unavailable for " + ticker)


def completed(rows, stamps, tf, ticker, now=None):
    now = pd.Timestamp(now or pd.Timestamp.now(tz=IST)).tz_convert(IST)
    idx = pd.to_datetime(stamps, unit="s", utc=True).tz_convert(IST)
    data = pd.DataFrame({k: rows.get(k, [None] * len(idx)) for k in ("open", "high", "low", "close", "volume")}, index=idx)
    data = data.apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
    valid = ((data.low > 0) & (data.high >= data[["open", "close"]].max(axis=1)) &
             (data.low <= data[["open", "close"]].min(axis=1)) & (data.volume.isna() | (data.volume >= 0)))
    if tf == "1d":
        end = idx.normalize() + pd.Timedelta(hours=15, minutes=40)
        valid &= end <= now
        data = data.loc[valid].dropna(subset=["open", "close", "high", "low"])
        data.index = data.index.normalize()
    else:
        step = int(tf[:-1])
        minutes = idx.hour * 60 + idx.minute
        kind = {} if ticker in INDICES else {"segment": "NSE_EQ", "instrument": "EQUITY"}
        dates = idx.date
        closes = {d: cash_session_bounds(kind, d)[0] for d in set(dates)}
        close = np.array([closes[d] for d in dates])
        end = idx.normalize() + pd.to_timedelta(np.minimum(minutes + step, close), unit="min")
        valid &= (minutes >= 555) & (minutes < close) & ((minutes - 555) % step == 0) & (end <= now)
        data = data.loc[valid].dropna(subset=["open", "close", "high", "low"])
    if data.index.has_duplicates:
        for _, values in data[data.index.duplicated(keep=False)].groupby(level=0):
            if len(values.drop_duplicates()) != 1:
                raise SourceError("Conflicting candles at the same timestamp")
    return data[~data.index.duplicated()].sort_index()


def joined(data, step, now=None):
    """Candles of `step` minutes on the 09:15 grid from one-minute candles. The one still forming is left out.

    The source can be late with the last minute. The candle then waits for it, at most two minutes, so that it never changes.
    """
    now = pd.Timestamp(now or pd.Timestamp.now(tz=IST)).tz_convert(IST)
    minutes = data.index.hour * 60 + data.index.minute - 555
    start = data.index - pd.to_timedelta(minutes % step, unit="min")
    rows = data.groupby(start).agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": lambda v: v.sum(min_count=1)})
    end = rows.index + pd.Timedelta(minutes=step)
    minute = pd.Timedelta(minutes=1)
    return rows[(end <= now) & ((end <= data.index[-1] + minute) | (end + 2*minute <= now))]


def history(ticker, tf):
    ticker = symbol(ticker)
    if tf not in INTERVALS:
        raise ValueError("Unsupported chart timeframe")
    base, step = JOINED.get(tf, (tf, 1))
    name = INDICES.get(ticker, ticker + ".NS")
    path = "/v8/finance/chart/" + quote(name, safe="") + "?" + urlencode({"interval": base, "range": INTERVALS[tf]})
    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        try:
            item = get_json("https://" + host + path)["chart"]["result"][0]
            df = completed(item["indicators"]["quote"][0], item["timestamp"], base, ticker)
            if step > 1 and not df.empty:
                df = joined(df, step)
            if not df.empty:
                return df
        except (KeyError, TypeError, IndexError, ValueError, SourceError):
            continue
    raise SourceError("No completed public candles for " + ticker + " on " + tf)
