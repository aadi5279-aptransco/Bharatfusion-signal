"""Weighted company-research rubric adapted from Market Lab. Display evidence coverage."""
import math
from statistics import mean

from . import industries, market


def scale(value, low, high):
    return None if value is None else max(0., min(10., (value-low)*10/(high-low)))


def average(values):
    used = [v for v in values if v is not None]
    return mean(used) if used else None


def company_scores(quote, results, growth, balance, drivers, technical):
    weights = {"Business":15, "Growth":20, "Profitability":15, "Financial health":15,
               "Valuation":15, "Industry & economy":10, "Momentum":10}
    mcap = market.number(quote.get("mcap"))
    profits = [row["profit"] for row in results if row.get("profit") is not None]
    consistency = 10 * sum(p > 0 for p in profits) / len(profits) if profits else None
    pct = growth.get("profit")
    pe, sector = market.number(quote.get("pe")), market.number(quote.get("sector_pe"))
    valuation = None
    if pe and sector and min(pe, sector) > 0:
        ratio = pe/sector
        valuation = next(v for bound, v in ((.7,9),(.9,7.5),(1.1,6),(1.4,4.5),(2,3),(math.inf,1.5)) if ratio <= bound)
        if pct is not None and pct > 25 and ratio < 1.6:
            valuation = min(10., valuation + 1.5)
    tail = results[-4:]
    margin = None
    if len(tail) == 4 and len({row.get("kind") for row in tail}) == 1 and all(row.get("income") is not None and row.get("profit") is not None for row in tail):
        # Four consecutive reporting quarters are required for a trailing-year margin.
        from pandas import Period
        dates = [Period(row["date"], freq="Q").ordinal for row in tail]
        income = sum(row["income"] for row in tail)
        if income > 0 and dates == list(range(dates[0], dates[0]+4)):
            margin = sum(row["profit"] for row in tail)*100/income
    debt = market.number(balance.get("de"))
    debt_score = None if debt is None else next(v for bound, v in ((.3,10),(.6,8),(1,6),(2,3.5),(math.inf,1)) if debt < bound)
    observed = [d for d in drivers if d["change"] is not None and d["direction"]]
    pushes = sum(d["direction"]*(1 if d["change"]>0 else -1) for d in observed if abs(d["change"]) >= d["threshold"])
    tech = technical or {}
    momentum = None
    if tech.get("rs63") is not None and tech.get("from_high") is not None:
        momentum = (4 if tech["uptrend"] else 0) + .3*scale(tech["from_high"], -30, 0) + (3 if tech["rs63"]>0 else 0)
    parts = {"Business":average([scale(math.log10(mcap/1e7),2.5,5.3) if mcap and mcap>0 else None, consistency]),
             "Growth":average([scale(growth.get("income"),-10,25),scale(pct,-20,40)]),
             "Profitability":scale(margin,0,2*industries.MARGIN_NORM.get(quote.get("macro"),8)),
             "Financial health":consistency if quote.get("macro")=="Financial Services" else average([debt_score,consistency]),
             "Valuation":valuation, "Industry & economy":max(0,min(10,5+1.5*pushes)) if observed else None,
             "Momentum":momentum}
    weight = sum(weights[k] for k,v in parts.items() if v is not None)
    total = round(10*sum(weights[k]*v for k,v in parts.items() if v is not None)/weight) if weight else None
    return {"total":total,"covered_weight":weight,"components":{k:round(v,1) if v is not None else None for k,v in parts.items()},"weights":weights}
