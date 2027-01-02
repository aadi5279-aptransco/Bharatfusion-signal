"""Greeks on the forward (Black's formula), used only when Dhan's chain carries none for a strike.

`sigma` is the yearly implied volatility as a fraction (0.12 for 12%), `years` the time left. Theta is per calendar
day and vega per one volatility point, the units Dhan's chain uses, so the two sources can sit in one table.
"""
from __future__ import annotations

from math import exp, isfinite, log, pi, sqrt

from insights.option_math import RATE, delta as bs_delta, implied, normal, price

__all__ = ['greeks', 'implied', 'price']


def _pdf(x):
    return exp(-x*x/2)/sqrt(2*pi)


def greeks(forward, strike, years, sigma, side, rate=RATE):
    """dict(delta, gamma, theta, vega) or None when the inputs cannot give them."""
    if not all(isinstance(v, (int, float)) and isfinite(v) for v in (forward, strike, years, sigma)):
        return None
    if forward <= 0 or strike <= 0 or years <= 0 or sigma <= 0:
        return None
    spread = sigma*sqrt(years)
    d1 = log(forward/strike)/spread+spread/2
    d2 = d1-spread
    disc = exp(-rate*years)
    gamma = disc*_pdf(d1)/(forward*spread)
    vega = disc*forward*_pdf(d1)*sqrt(years)/100
    decay = -disc*forward*_pdf(d1)*sigma/(2*sqrt(years))
    if side == 'CE':
        theta = decay+rate*disc*(forward*normal(d1)-strike*normal(d2))
    else:
        theta = decay+rate*disc*(strike*normal(-d2)-forward*normal(-d1))
    return dict(delta=bs_delta(forward, strike, years, sigma, side, rate), gamma=gamma, theta=theta/365, vega=vega)
