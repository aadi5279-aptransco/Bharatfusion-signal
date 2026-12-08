"""Company research derived from reported fields. Missing observations stay missing."""
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
from xml.etree import ElementTree

import pandas as pd

from . import filings, industries, market, universe
from .scores import company_scores


def headlines(ticker):
    query = quote(ticker + " NSE stock")
    feeds = ("https://news.google.com/rss/search?q=" + query + "&hl=en-IN&gl=IN&ceid=IN:en",
             "https://feeds.finance.yahoo.com/rss/2.0/headline?s=" + quote(ticker) + ".NS&region=IN&lang=en-IN")
    for url in feeds:
        try:
            root = ElementTree.fromstring(market.get(url))
            rows = [{"title": r.findtext("title"), "url": r.findtext("link"), "published": r.findtext("pubDate")}
                    for r in root.findall("./channel/item")[:5] if (r.findtext("link") or "").startswith("https://")]
            if rows:
                return rows
        except (market.SourceError, ElementTree.ParseError):
            continue
    # Exchange disclosures are an additional dated source when RSS feeds are empty.
    items = market.get_json(market.NSE + "/api/corporate-announcements?index=equities&symbol=" + quote(ticker))
    if not isinstance(items, list):
        return []
    return [{"title": r.get("attchmntText") or r.get("desc"), "url": r["attchmntFile"], "published": r.get("an_dt")}
            for r in items if r.get("symbol") == ticker and (r.get("attchmntText") or r.get("desc"))
            and (r.get("attchmntFile") or "").startswith("https://")][:5]


def note(ticker, member_list, technical=None):
    def read(name, fn):
        try:
            return name, fn()
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, market.SourceError, ElementTree.ParseError):
            return name, None
    sources = {"quote": lambda: universe.quote(ticker), "filings": lambda: filings.quarters(ticker),
               "balance": lambda: filings.balance(ticker), "headline": lambda: headlines(ticker), "macro": filings.macro}
    with ThreadPoolExecutor(max_workers=4) as pool:
        inputs = dict(pool.map(lambda pair: read(*pair), sources.items()))
    q, results = inputs["quote"] or {}, inputs["filings"] or []
    if not q.get("name") and not results:
        raise market.SourceError("NSE returned neither a company quote nor quarterly filings")
    balance, macro = inputs["balance"] or {}, inputs["macro"] or {}
    member = member_list.get(ticker, {})
    group = member.get("Industry")
    peers = [k for k, v in member_list.items() if k != ticker and group and v.get("Industry") == group][:8]
    what, drivers = industries.lookup(q.get("basic"), q.get("macro"))
    wiki = filings.wiki(q.get("name"))
    latest = results[-1] if results else {}
    growth, strengths, weaknesses = {}, [], []
    if latest:
        when = pd.Timestamp(latest["date"])
        prior = next((r for r in results if r["date"][:7] == (when - pd.DateOffset(years=1)).date().isoformat()[:7]
                      and latest.get("kind") == r.get("kind")), {})
        for key in ("income", "profit"):
            now, then = latest.get(key), prior.get(key)
            if now is not None and then is not None and then > 0:
                value = (now / then - 1) * 100
                growth[key] = round(value, 2)
                if abs(value) >= 5:
                    line = f"Reported {key} {'rose' if value > 0 else 'fell'} {abs(value):.1f}% over the comparable quarter."
                    (strengths if value > 0 else weaknesses).append(line)
    pe, sector_pe = market.number(q.get("pe")), market.number(q.get("sector_pe"))
    if pe and sector_pe and min(pe, sector_pe) > 0:
        ratio = pe / sector_pe
        if ratio < .9:
            strengths.append("The reported P/E is below 90% of the reported sector P/E.")
        elif ratio > 1.4:
            weaknesses.append("The reported P/E exceeds 1.4 times the reported sector P/E.")
    if balance.get("de") is not None and q.get("macro") != "Financial Services":
        if balance["de"] < .3:
            strengths.append("Reported debt/equity was below 0.3 in the dated balance sheet.")
        elif balance["de"] > 2:
            weaknesses.append("Reported debt/equity was above 2 in the dated balance sheet.")
    economy = [{"factor": industries.FACTOR_NAMES.get(k, k), "effect": why, "direction": direction, "threshold": 1.5 if k == "inr" else 3, "change": (macro.get(k) or {}).get("chg3m")}
               for k, direction, why in drivers]
    return {"symbol": ticker, "name": q.get("name") or member.get("Company Name") or ticker,
            "industry": q.get("basic") or group, "business": (wiki or {}).get("text") or what,
            "wiki": (wiki or {}).get("url"), "results": results, "growth": growth, "balance": balance,
            "pe": pe, "sector_pe": sector_pe, "peers": peers, "peer_industry": group, "economy": economy,
            "strengths": strengths, "weaknesses": weaknesses, "news": inputs["headline"] or [],
            "score": company_scores(q, results, growth, balance, economy, technical), "technical": technical,
            "missing": [k for k, v in inputs.items() if not v]}
