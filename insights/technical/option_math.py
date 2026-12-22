"""Underlying plan -> option premium levels. Pure arithmetic, no broker calls.

A buy plan on the index (or crude) becomes a CE, a sell plan a PE. `levels` asks a pricing function what the premium
would be at the plan's underlying entry, stop and targets after part of the holding time. insights/technical/options.py
passes Black's formula with the strike's implied volatility (insights/option_math.py); when the chain gives no
volatility, the premium moves by delta x d + gamma x d^2 / 2 for an underlying move d instead (delta is negative for a
PE, so a fall raises a PE). Either way these are estimates: volatility moves too, so the underlying stop stays the exit.
"""
from __future__ import annotations

import math

MIN_TICK = .05
# Charges for one lot bought and sold, as fractions of the premium turnover; brokerage is Dhan's flat Rs 20 an order.
# STT (CTT on MCX) is paid on the sale. Rates as reviewed in December 2026; treat the total as an estimate.
FEES = dict(NSE=dict(tax_sell=.0015, exchange=.0003503), BSE=dict(tax_sell=.0015, exchange=.000325),
            MCX=dict(tax_sell=.0005, exchange=.000418))
BROKERAGE, SEBI, STAMP_BUY, GST = 20., .000001, .00003, .18


def nearest_strike(strikes, price):
    """The listed strike closest to `price` (ties go to the lower one), or None."""
    xs = sorted(float(s) for s in strikes if s is not None and math.isfinite(float(s)))
    if not xs:
        return None
    return min(xs, key=lambda s: (abs(s-price), s))


def premium_at(premium, delta, gamma, spot, price, theta=0., days=0.):
    """Delta-gamma estimate of the premium if the underlying moves from `spot` to `price` after `days` (theta per day)."""
    d = price-spot
    est = premium+delta*d+.5*(gamma or 0.)*d*d+(theta or 0.)*days
    return max(MIN_TICK, round(est/MIN_TICK)*MIN_TICK)


def round_cost(premium, lot, exchange='NSE', spread=None):
    """Estimated rupees to buy and later sell one lot: brokerage, taxes and fees, plus the bid-ask spread."""
    f = FEES.get(exchange, FEES['NSE'])
    turnover = 2*premium*lot
    fees = 2*BROKERAGE+turnover*(f['exchange']+SEBI)
    cost = fees*(1+GST)+premium*lot*(f['tax_sell']+STAMP_BUY)
    gap = spread if spread is not None and spread >= 0 else .005*premium
    return round(cost+gap*lot, 0)


def levels(side, spot, plan, quote, lot, hold_days=0., cost_per_lot=0., worth=None):
    """Premium entry, stop and targets for one plan.

    side      +1 buy (CE) or -1 sell (PE) on the underlying
    plan      dict with entry, stop and targets [{'price': ..}, ..] on the underlying
    quote     dict with premium (now), and delta, gamma and theta for the delta-gamma estimate
    lot       units in one lot (index units or crude barrels)
    worth     optional f(underlying price, days from now) -> premium; used instead of the delta-gamma estimate
    Returns a dict, or None when there is no premium or the stop would not be below the entry.
    """
    p = quote.get('premium')
    if not p or p <= 0:
        return None
    delta = quote.get('delta')
    guessed = delta is None or not math.isfinite(delta) or delta == 0
    if guessed:
        delta = .5*side                                   # ATM default when the chain carries no greeks.
    gamma = quote.get('gamma') or 0.
    theta = quote.get('theta') or 0.
    if worth is None:
        def worth(price, days):
            return premium_at(p, delta, gamma, spot, price, theta, days)
        model = 'an assumed 0.5 delta' if guessed else 'delta and gamma'
    else:
        guessed = False
        model = "Black's formula at the strike's implied volatility"
    e, s = float(plan['entry']), float(plan['stop'])
    entry = worth(e, 0.)
    stop = worth(s, hold_days/2)
    tg = [worth(float(t['price']), hold_days/2) for t in plan.get('targets', [])]
    risk = entry-stop
    if risk <= 0:
        return None
    return dict(entry=round(entry, 2), stop=round(stop, 2), targets=[round(t, 2) for t in tg],
                risk_per_unit=round(risk, 2), risk_per_lot=round(risk*lot+cost_per_lot, 0),
                reward_per_lot=[round((t-entry)*lot-cost_per_lot, 0) for t in tg],
                rr=[round((t-entry)/risk, 2) for t in tg], lot=lot, cost_per_lot=round(cost_per_lot, 0),
                delta=round(float(delta), 3), gamma=round(float(gamma), 6), theta=round(float(theta), 2) if theta else None,
                spot=round(spot, 2), estimated=guessed, model=model)
