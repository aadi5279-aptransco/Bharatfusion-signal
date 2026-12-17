"""Public Market Lab views, isolated from the Dhan scheduler and the trading journal."""
from concurrent.futures import ThreadPoolExecutor
import logging

from . import analysis, company, market, signals, traps, universe
from .cache import Cache
from .lab import SwingLab

log = logging.getLogger(__name__)


class Dashboard:
    def __init__(self, root):
        self.cache = Cache(64)
        self.series = Cache(36)
        self.lab = SwingLab(root, self.fresh_history, self.lab_universe)

    def fresh_history(self, ticker, tf):
        data, _, warning = self.series.load((ticker, tf), 900 if tf == "1d" else 45, lambda: market.history(ticker, tf))
        if warning:
            raise market.SourceError(warning)
        return data

    def membership(self):
        data, _, warning = self.cache.load("members", 86400, market.constituents)
        if warning:
            raise market.SourceError(warning)
        return data

    def lab_universe(self):
        stocks, _, issue = self.cache.load("fno", 45, lambda: market.watch("SECURITIES IN F&O"))
        if issue:
            raise market.SourceError(issue)
        return set(self.membership()) | set(stocks["stocks"])

    def tape(self):
        basket, fetched, warning = self.cache.load("fno", 45, lambda: market.watch("SECURITIES IN F&O"))
        try:
            members = self.membership()
        except market.SourceError:
            members = {}
        rows = []
        for key, item in basket["stocks"].items():
            industry = members.get(key, {}).get("Industry") or item.get("sector")
            sector = universe.sector_of(key, industry) if industry else "Unclassified"
            rows.append(dict(item, sector=sector))
        ranked = sorted((s for s in rows if s["from_open"] is not None), key=lambda s: (-s["from_open"], s["symbol"]))
        up = sum(x["from_open"] > 0 for x in ranked)
        down = sum(x["from_open"] < 0 for x in ranked)
        return {"rows": ranked, "covered": len(ranked), "quoted": len(rows), "up": up, "down": down, "flat": len(ranked)-up-down,
                "source": "NSE F&O stock watch", "fetched": fetched, "as_of": basket["as_of"], "warning": warning}

    def index_tiles(self):
        def one(ticker):
            try:
                quote, _, issue = self.cache.load(("index", ticker), 60, lambda: market.index_quote(ticker))
                return ticker, {**quote, "warning": issue}
            except market.SourceError as exc:
                return ticker, {"warning": str(exc)}
        with ThreadPoolExecutor(max_workers=3) as pool:
            tiles = dict(pool.map(one, market.INDICES))
        return {"tiles": stale_marked(tiles)}

    def sectors(self):
        indices, fetched, warning = self.cache.load("indices", 60, market.indices)
        b = indices.get("NIFTY 50", {})
        rows = []
        for sec in universe.SECTORS:
            values = indices.get(sec["index"], {})
            row = {"name": sec["name"], "index": sec["index"], "group": sec["group"], **values}
            for tf in ("today", "week", "month"):
                v, base = values.get(tf), b.get(tf)
                row[tf + "_relative"] = round(v-base, 2) if v is not None and base is not None else None
            rows.append(row)
        index_tiles = {key: indices[key] for key in ("NIFTY 50", "NIFTY BANK") if key in indices}
        return {"rows": rows, "nifty": b, "tiles": index_tiles, "as_of": b.get("as_of"), "fetched": fetched,
                "warning": warning, "source": "NSE sector indices"}

    def sector(self, index):
        if index not in {s["index"] for s in universe.SECTORS}:
            raise ValueError("Unknown sector index")
        item, stamp, issue = self.cache.load(("sector", index), 90, lambda: market.watch(index))
        return {"rows": list(item["stocks"].values()), "fetched": stamp, "as_of": item["as_of"], "warning": issue}

    def chart(self, ticker, tf, strategy, mode):
        if tf not in market.INTERVALS or strategy not in analysis.swing.STRATS or mode not in analysis.EXIT_LABELS:
            raise ValueError("Unsupported timeframe, strategy or exit")
        ticker = market.symbol(ticker)
        def build():
            df = self.fresh_history(ticker, tf)
            daily = None
            if tf != "1d":
                try:
                    daily = self.fresh_history(ticker, "1d")
                except market.SourceError:
                    pass
            out = analysis.chart_read(df, tf, daily)
            out.update(symbol=ticker, timeframe=tf, source="Yahoo Finance public chart", signals=[], trades=[], layers=traps.read(df, tf, ticker not in market.INDICES))
            try:
                from insights import zones as zone_finder
                out["zones"] = zone_finder.current(df.tail(600))
            except Exception as exc:                          # The chart must stay readable without them.
                log.warning("Zones failed (%s)", type(exc).__name__)
                out["zones"] = []
            try:
                if tf == "1d" and ticker not in market.INDICES:
                    f = analysis.swing_input(df, self.fresh_history("NIFTY", "1d"))
                    out["signals"] = analysis.radar(f)
                    out["trades"] = analysis.replay(f, strategy, mode)[-60:]
                elif tf == "5m":
                    try:
                        idx = df if ticker == "NIFTY" else self.fresh_history("NIFTY", tf)
                    except market.SourceError:
                        idx = None
                    if daily is None:
                        raise market.SourceError("Daily trend history unavailable")
                    out["signals"] = analysis.intraday_signals(df, daily, idx)
            except (ValueError, market.SourceError) as exc:
                out["strategy_note"] = str(exc)
            share = ticker not in market.INDICES
            try:
                nifty = self.fresh_history("NIFTY", tf) if share and tf in signals.DAY else None
            except market.SourceError:
                nifty = None
            try:
                out["calls"] = signals.read(df, tf, share, nifty)
            except Exception as exc:                          # The chart itself must stay readable.
                log.warning("Chart signals failed (%s)", type(exc).__name__)
                out["calls"] = signals.empty(tf, share, "Signals could not be worked out for this chart.")
            return out
        data, stamp, issue = self.cache.load(("chart", ticker, tf, strategy, mode), 900 if tf == "1d" else 45, build, partial_ttl=25)
        return {**data, "fetched": stamp, "warning": issue}

    def research(self, ticker):
        ticker = market.symbol(ticker)
        if ticker in market.INDICES:
            raise ValueError("Select a stock for company filings")
        def build():
            try:
                members = self.membership()
            except market.SourceError:
                members = {}
            technical = None
            try:
                daily = self.fresh_history(ticker, "1d")
                bench = self.fresh_history("NIFTY", "1d")
                f = analysis.swing_input(daily, bench)
                relative = market.number(f["rs63"][-1])
                if relative is not None and f["hh252"][-1] > 0:
                    technical = {"uptrend": bool(f["uptrend"][-1]), "rs63": round(relative, 2),
                                 "from_high": market.change(f["c"][-1], f["hh252"][-1])}
            except (ValueError, market.SourceError):
                pass
            return company.note(ticker, members, technical)
        row, stamp, issue = self.cache.load(("company", ticker), 43200, build)
        return {**row, "fetched": stamp, "warning": issue}


def stale_marked(tiles):
    """A tile whose quote is from an earlier day than the newest tile was not updated by the source today (Yahoo can
    lag on SENSEX after the open): its day change would read 0%, so it is withheld and the tile says why. A tile more
    than 10 minutes behind the newest on the same day is marked as delayed."""
    import pandas as pd
    stamps = {}
    for k, v in tiles.items():
        try:
            stamps[k] = pd.Timestamp(v["as_of"])
        except (KeyError, TypeError, ValueError):
            continue
    if not stamps:
        return tiles
    newest = max(stamps.values())
    for k, t in stamps.items():
        if t.date() < newest.date():
            tiles[k] = {**tiles[k], "today": None,
                        "warning": "Not updated today by the source yet; this is the " + str(t.date()) + " close."}
        elif (newest-t).total_seconds() > 600:
            tiles[k] = {**tiles[k], "warning": "Delayed by the source: price from " + t.strftime("%H:%M") + "."}
    return tiles
